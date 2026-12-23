"""The model client: OpenAI-compatible chat completions against the local model server.

Behaviour:
- request body {model, messages, temperature, max_tokens}: system messages merged into one ("\\n\\n"-joined, first);
  max_tokens clamped to the context left: max(1, min(asked, context - estimate(messages) - margin)), where the
  estimate counts 4 per message, 1 per non-ASCII character and 0.3 per other character (rounded down per text), and
  margin = max(256, min(2048, max(1024, 2% of context))). A `schema` adds response_format;
- reply text: the message content, else its reasoning_content, else "". finish_reason and usage are kept too;
- attempts: at most 3. Answers 429/502/503/504, read/write/pool timeouts and network or protocol errors are tried
  again after 0.5 s; any other non-2xx answer fails at once. A connect failure is tried again once; a second one in a
  row marks the server down for 20 s, during which every call fails at once. Every call (and every failed one) goes to the call store when one is given."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import httpx


RETRY_STATUSES = (429, 502, 503, 504)
ATTEMPTS = 3
RETRY_DELAY = 0.5
CONNECT_TIMEOUT = 10.0
DOWN_AFTER = 2            # connect failures in a row
DOWN_FOR = 20.0           # seconds
DEFAULT_CONTEXT = 128000  # when the server reports none


# Outage class, secret scrub and call store.
_SECRET = re.compile(r"(?i)(bearer\s+|api[_-]?key[\"'=:\s]+|token[\"'=:\s]+)[A-Za-z0-9._-]{8,}")


class ModelUnavailable(RuntimeError):
    """The model server did not answer (HTTP error status, timeout, connection): an infrastructure failure, not the
    writer's."""


def scrub(text: str) -> str:
    return _SECRET.sub(r"\1[redacted]", text)


def _exact(text, secrets, count):
    for v in secrets:
        if v and isinstance(text, str) and v in text:
            count[0] += text.count(v)
            text = text.replace(v, "[redacted]")
    return text


def _counted(new, old, count):
    if new != old:
        count[0] += 1
    return new


def _walk(value, fn):
    """fn on every string inside lists and dicts; never raises."""
    try:
        if isinstance(value, str):
            return fn(value)
        if isinstance(value, list):
            return [_walk(v, fn) for v in value]
        if isinstance(value, dict):
            return {k: _walk(v, fn) for k, v in value.items()}
        return value
    except Exception:
        return "[unstorable]"


class CallStore:
    """secrets: exact values (e.g. the endpoint token) removed wherever they appear; params and errors also get the
    key-pattern scrub. Prompts and replies are otherwise stored as sent, so replays stay exact."""

    def __init__(self, path: str, secrets: Optional[List[str]] = None):
        self.path = path
        self.secrets = [s for s in (secrets or []) if s]
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

    def add(self, kind: str, messages: List[dict], params: dict, reply: str, secs: float, error: str = "",
            finish: str = "", usage: Optional[dict] = None) -> None:
        key = hashlib.sha256(json.dumps([messages, params], sort_keys=True).encode()).hexdigest()
        count = [0]
        messages = _walk(messages, lambda t: _exact(t, self.secrets, count))     # prompts stay as sent, but known
        reply = _exact(reply, self.secrets, count)                               # secret values never stored
        params = _walk(params, lambda t: _counted(scrub(_exact(t, self.secrets, count)), t, count))
        row = {"t": time.time(), "kind": kind, "key": key, "messages": messages, "params": params, "reply": reply,
               "secs": round(secs, 3), "finish": finish, "usage": usage or {}, "error": scrub(error),
               "redactions": count[0]}
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def server_info(endpoint: str, timeout: float = 30.0) -> dict:
    """The server's /props: context size, build, model, draft settings."""
    import httpx
    try:
        r = httpx.get(endpoint.rstrip("/") + "/props", timeout=timeout)
        return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}
    except Exception as e:
        return {"error": scrub(f"{type(e).__name__}: {e}")}


class ModelError(ModelUnavailable):     # an outage, as the writer scripts already treat it
    def __init__(self, status: int, detail: str, attempts: int):
        super().__init__(f"HTTP {status}: {detail}")
        self.status, self.detail, self.attempts = status, detail, attempts


@dataclass
class Reply:
    text: str
    finish: str = ""
    usage: Dict = field(default_factory=dict)
    attempts: int = 1
    secs: float = 0.0


def merge_system(messages: List[dict]) -> List[dict]:
    system = [m.get("content") or "" for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    return ([{"role": "system", "content": "\n\n".join(system)}] if system else []) + rest


def text_tokens(text) -> int:
    text = text if isinstance(text, str) else str(text or "")
    wide = sum(1 for ch in text if ord(ch) > 127)
    return wide + int((len(text) - wide) * 0.3)


def estimate(messages: List[dict]) -> int:
    total = 0
    for m in messages:
        total += 4
        c = m.get("content", "")
        if isinstance(c, str):
            total += text_tokens(c)
        elif isinstance(c, list):
            total += sum(text_tokens(p.get("text", "")) for p in c if isinstance(p, dict) and p.get("type") == "text")
    return total


def margin(context: int) -> int:
    return 256 if context <= 0 else max(256, min(2048, max(1024, int(context * 0.02))))


def fit_max_tokens(asked: int, context: int, messages: List[dict]) -> int:
    if asked <= 0 or context <= 0:
        return asked
    return max(1, min(asked, context - estimate(messages) - margin(context)))


def server_context(endpoint: str, model: str, timeout: float = 5.0,
                   transport: Optional[httpx.BaseTransport] = None) -> Optional[int]:
    """The context size the server runs `model` with: the router's model entry (--ctx-size in its arguments, else
    meta n_ctx, else a context_length field), else /props n_ctx. None when the server reports none."""
    base = re.sub(r"/v1/.*$", "", endpoint.rstrip("/"))
    with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as c:
        try:
            for m in c.get(base + "/v1/models").json().get("data", []):
                if m.get("id") != model and model not in (m.get("aliases") or []):
                    continue
                args = (m.get("status") or {}).get("args") or []     # the running context first: the entry's
                for i, a in enumerate(args[:-1]):                     # context_length is the trained one (262144
                    if a in ("--ctx-size", "-c"):                     # for a model run at 65536)
                        return int(args[i + 1])
                n = (m.get("meta") or {}).get("n_ctx")
                if isinstance(n, int) and n > 0:
                    return n
                for k in ("context_length", "context_window", "max_model_len"):
                    if isinstance(m.get(k), int) and m[k] > 0:
                        return m[k]
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        try:
            n = c.get(base + "/props").json().get("default_generation_settings", {}).get("n_ctx")
            return n if isinstance(n, int) and n > 0 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None


QUERY_TIMEOUT = 90.0
WRITER_KINDS = ("section", "borrowed", "cross", "prose", "proceedings", "relevance")   # prose
WRITER_MIN_TIMEOUT = 180.0
WRITER_SLOW_TOKS = 15.0       # tokens per second a writer reply is given time for


def call_timeout(kind: str, max_tokens: int) -> float:
    """Seconds to wait for a reply (no streaming so the whole generation)."""
    if kind in WRITER_KINDS:
        return max(WRITER_MIN_TIMEOUT, max_tokens / WRITER_SLOW_TOKS)
    return QUERY_TIMEOUT


# The settings the program's results were obtained with, sent with every request so that a server started otherwise answers
# the same way. They are the program's constants, not part of what is asked: the key of a saved reply leaves them out.
SAMPLING = {"top_p": 0.8, "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5, "chat_template_kwargs": {"enable_thinking": False}}


NO_THINKING = {"reasoning_effort": "none"}     # a server that is not llama.cpp does not read chat_template_kwargs


def not_llama(get) -> str:
    """What a server that is not llama.cpp is: "ollama" (its /api/version answers), "other" (another server with the
    same chat address: LM Studio and the like), or "" when neither answers. `get(path)` -> (status, JSON body or None)."""
    code, body = get("/api/version")
    if code == 200 and isinstance(body, dict) and "version" in body:
        return "ollama"
    return "other" if get("/v1/models")[0] == 200 else ""


def llama_health(code: int, body) -> bool:
    """llama.cpp's answer at /health: 200 and a status of ok, or 503 while a model loads. The one place that says so,
    for the check and for a run. (LM Studio answers 200 with an "error" to every address it does not have.)"""
    return code == 503 or (code == 200 and isinstance(body, dict) and body.get("status") == "ok")


def server_kind(endpoint: str, timeout: float = 5.0, transport: Optional[httpx.BaseTransport] = None) -> str:
    """What answers at the model address: "llama.cpp" (llama_health), "ollama" or "other" (not_llama)."""
    base = re.sub(r"/v1(/.*)?$", "", endpoint.rstrip("/"))
    with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as c:
        def get(path):
            try:
                r = c.get(base + path)
                return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else None)
            except (httpx.HTTPError, ValueError):
                return 0, None
        code, body = get("/health")
        if code == 0 or llama_health(code, body):
            return "llama.cpp"
        return not_llama(get) or "llama.cpp"


def fixed_fields(kind: str) -> dict:
    """The request fields that are the same in every request to a server of this kind."""
    return dict(SAMPLING) if kind == "llama.cpp" else {**SAMPLING, **NO_THINKING}


class LLMClient:
    """chat(kind, messages, schema=None, temperature=0.2, max_tokens=4096, timeout=call_timeout) -> reply text (the Model seam);
    call(...) -> Reply with finish_reason, usage and attempts."""

    def __init__(self, endpoint: str, model: str, *, context: Optional[int] = None, concurrency: int = 1,
                 store: Optional[CallStore] = None, transport: Optional[httpx.BaseTransport] = None,
                 headers: Optional[dict] = None, sleep=time.sleep, progress=None, extra: Optional[dict] = None,
                 kind: str = "llama.cpp"):
        self.url = endpoint if endpoint.rstrip("/").endswith("/chat/completions") \
            else endpoint.rstrip("/") + "/v1/chat/completions"
        self.model, self.store, self.sleep, self.progress = model, store, sleep, progress
        self.extra = dict(extra or {})     # writer-only request fields, e.g. a reasoning switch
        self.fixed = fixed_fields(kind)    # sent with every request: the server's kind decides how thinking is switched off
        self.context = context if context is not None else (server_context(self.url, model) or DEFAULT_CONTEXT)
        self.slots = threading.Semaphore(max(1, concurrency))
        self.http = httpx.Client(transport=transport, trust_env=False, headers=headers or {})
        self._lock = threading.Lock()
        self._connect_fails, self._down_until = 0, 0.0
        self.last_finish, self.last_usage = "", {}

    def chat(self, kind: str, messages: List[dict], schema: Optional[dict] = None, **fields) -> str:
        r = self.call(kind, messages, schema, **fields)
        self.last_finish, self.last_usage = r.finish, r.usage
        return r.text

    def call(self, kind: str, messages: List[dict], schema: Optional[dict] = None, temperature: float = 0.2,
             max_tokens: int = 4096, timeout: Optional[float] = None) -> Reply:
        if timeout is None:
            timeout = call_timeout(kind, max_tokens)
        body, params = self.request(kind, messages, schema, temperature, max_tokens)
        t0 = time.time()
        try:
            with self.slots:
                reply = self._attempts(body, timeout)
        except ModelError as e:
            if self.store:
                self.store.add(kind, messages, params, "", time.time() - t0, scrub(str(e)))
            if self.progress is not None:      # the run's tripwires count model errors and empty replies
                self.progress.emit("model", kind=kind, error=f"HTTP {e.status}", chars=0, attempts=e.attempts,
                                   secs=round(time.time() - t0, 2))
            raise
        reply.secs = time.time() - t0
        if self.progress is not None:
            self.progress.emit("model", kind=kind, error="", chars=len(reply.text.strip()), attempts=reply.attempts,
                               secs=round(reply.secs, 2), finish=reply.finish)
        if self.store:
            self.store.add(kind, messages, params, reply.text, reply.secs, finish=reply.finish, usage=reply.usage)
        return reply

    def request(self, kind: str, messages: List[dict], schema: Optional[dict], temperature: float,
                max_tokens: int) -> Tuple[Dict, Dict]:
        """(the request body, its fields other than the messages: what the call store keys on with the messages)."""
        sent = merge_system(messages)
        body: Dict = {"model": self.model, "messages": sent, "temperature": temperature,
                      "max_tokens": fit_max_tokens(max_tokens, self.context, sent)}
        if schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": kind, "schema": schema}}
        if kind in WRITER_KINDS:
            body.update(self.extra)
        return {**getattr(self, "fixed", SAMPLING), **body}, {k: v for k, v in body.items() if k != "messages"}

    def _attempts(self, body: dict, timeout: float) -> Reply:
        limits = httpx.Timeout(connect=CONNECT_TIMEOUT, read=float(timeout), write=10.0, pool=5.0)
        for attempt in range(1, ATTEMPTS + 1):
            with self._lock:
                if time.time() < self._down_until:
                    raise ModelError(503, "model server marked down after connect failures", attempt - 1)
            try:
                r = self.http.post(self.url, json=body, timeout=limits)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                with self._lock:
                    self._connect_fails += 1
                    down = self._connect_fails >= DOWN_AFTER
                    if down:
                        self._down_until = time.time() + DOWN_FOR
                if down or attempt == ATTEMPTS:
                    raise ModelError(503, scrub(f"cannot reach the model server: {e}"), attempt)
                self.sleep(RETRY_DELAY)
                continue
            except (httpx.TimeoutException, httpx.NetworkError, httpx.ProtocolError) as e:
                status = 504 if isinstance(e, httpx.TimeoutException) else 502
                if attempt == ATTEMPTS:
                    raise ModelError(status, f"{type(e).__name__} after {ATTEMPTS} attempts", attempt)
                self.sleep(RETRY_DELAY)
                continue
            if not r.is_success:
                if r.status_code in RETRY_STATUSES and attempt < ATTEMPTS:
                    self.sleep(RETRY_DELAY)
                    continue
                raise ModelError(r.status_code, scrub(r.text[:300]), attempt)
            with self._lock:
                self._connect_fails, self._down_until = 0, 0.0
            try:
                data = r.json()
            except ValueError:
                raise ModelError(502, scrub(f"reply is not JSON: {r.text[:200]}"), attempt) from None
            if isinstance(data, dict) and data.get("error"):
                err = data["error"]
                status = err.get("code") if isinstance(err, dict) and isinstance(err.get("code"), int) else 400
                detail = (err.get("message") or err.get("type") or str(err)) if isinstance(err, dict) else str(err)
                raise ModelError(status, scrub(detail), attempt)
            try:
                choice = data["choices"][0]
                msg = choice["message"]
                text = msg.get("content") or msg.get("reasoning_content") or ""
            except (KeyError, IndexError, TypeError, AttributeError):
                raise ModelError(502, scrub(f"unexpected reply: {json.dumps(data)[:300]}"), attempt) from None
            return Reply(text if isinstance(text, str) else str(text), choice.get("finish_reason") or "",
                         data.get("usage") or {}, attempt)
        raise AssertionError("unreachable")


def request_key(messages: List[dict], params: dict) -> str:
    """The call store's key: the whole request (messages and every other field: model, temperature, reply limit,
    schema)."""
    return hashlib.sha256(json.dumps([messages, params], sort_keys=True).encode()).hexdigest()


class StoreReplay(LLMClient):
    """A writer that answers from a saved call store (zero GPU): each request is matched by its whole-request key;
    a key asked again gets the store's next reply for it, in recorded order. A request the store does not hold stops
    the run (ReplayMiss); `unused()` lists recorded calls never asked for, to check at the end. Failed recorded calls
    (no reply) are replayed as the same failure."""

    def __init__(self, path: str, model: str, *, context: int, progress=None, extra: Optional[dict] = None):
        self.model, self.context, self.extra, self.progress = model, context, dict(extra or {}), progress
        self.store, self.slots, self.last_finish, self.last_usage = None, threading.Semaphore(1), "", {}
        self.rows: Dict[str, List[dict]] = {}
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                row = json.loads(line)
                self.rows.setdefault(row["key"], []).append(row)
        self.used: Dict[str, int] = {}

    def call(self, kind: str, messages: List[dict], schema: Optional[dict] = None, temperature: float = 0.2,
             max_tokens: int = 4096, timeout: Optional[float] = None) -> Reply:
        _, params = self.request(kind, messages, schema, temperature, max_tokens)
        key = request_key(messages, params)
        rows, k = self.rows.get(key, []), self.used.get(key, 0)
        if k >= len(rows):
            raise ReplayMiss(f"no saved reply for this {kind} request (key {key[:12]}, asked {k + 1} time(s))")
        row = rows[k]
        self.used[key] = k + 1
        if self.progress is not None:
            self.progress.emit("model", kind=kind, error=row.get("error") or "", chars=len((row.get("reply") or "").strip()),
                               attempts=1, secs=0.0, finish=row.get("finish") or "")
        if row.get("error") and not row.get("reply"):
            raise ModelError(503, f"replayed failure: {row['error'][:200]}", 1)
        return Reply(row["reply"], row.get("finish") or "", row.get("usage") or {}, 1)

    def unused(self) -> List[str]:
        return [f"{rows[0]['kind']} {key[:12]} x{len(rows) - self.used.get(key, 0)}"
                for key, rows in self.rows.items() if self.used.get(key, 0) < len(rows)]


class ReplayMiss(RuntimeError):
    pass

"""Checks before a run that uses the local model (read only: nothing here changes the machine). Each check gives
{name, ok, value, hard}; a failed hard check refuses the run (unless the operator skips the preflight, which the record
says). The model server: /health, /props (a model loaded, its context), /slots (none busy), /metrics (tokens per second,
for the record); the GPU's free memory; the model server's uptime (a long-running server slows down: over 6 hours is
refused unless allowed; an uptime that cannot be read is refused too); the GPU lock. For runs on the live web: the VPN
client's status (read, never changed) and one probe search, which the record counts as a search. The reserve search is
never probed (it costs money): whether its key is set is recorded."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Callable, Dict, List, Optional
from urllib.parse import urlencode, urlparse

import httpx

from .llm import llama_health, not_llama

MIN_FREE_MIB = 1500
MIN_ROOM = 20000          # tokens a request needs: the largest seen was about 18,000 with its reply
MAX_UPTIME_S = 6 * 3600
PROBE_QUERY = "annual report"


def _run(cmd: List[str]) -> str:
    """A command's output, or raises OSError / CalledProcessError (the caller makes that a failed check)."""
    return subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=15).stdout


def check(name: str, ok: bool, value, hard: bool) -> dict:
    return {"name": name, "ok": bool(ok), "value": value, "hard": hard}


def _base(endpoint: str) -> str:
    base = endpoint.rstrip("/")
    return base[: -len("/v1/chat/completions")] if base.endswith("/v1/chat/completions") else base


def model_port(endpoint: str, model: str, http: httpx.Client) -> Optional[int]:
    """The port of the process serving `model`: a router server lists its models with their own processes' arguments
    (/models); a single-model server is its own process."""
    try:
        r = http.get(_base(endpoint) + "/models", timeout=10)
        for m in (r.json().get("data") or []) if r.status_code == 200 else []:
            args = ((m.get("status") or {}).get("args") or []) if isinstance(m, dict) else []
            if m.get("id") == model and "--port" in args:
                return int(args[args.index("--port") + 1])
    except (httpx.HTTPError, ValueError, AttributeError, IndexError):
        pass
    return urlparse(endpoint).port or 80


def model_checks(endpoint: str, http: httpx.Client, model: str = "", tried: Optional[dict] = None) -> List[dict]:
    """A router server answers /props, /slots and /metrics for one of its models when asked with ?model=NAME."""
    base = _base(endpoint)
    out = []
    q = "?" + urlencode({"model": model}) if model else ""

    def get(path):
        r = http.get(base + path + (q if path != "/health" else ""), timeout=10)
        return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text)
    try:
        code, body = get("/health")
        ok = code == 200 and isinstance(body, dict) and body.get("status") == "ok"
        kind = "" if llama_health(code, body) else other_server(base, http)
        if kind:                                    # not a llama.cpp server: it has none of the pages below, so it is tried
            return compatible_checks(base, http, model, kind, tried)
        out.append(check("model_health", ok, body if ok or code == 503 else {"answered": code, "server": kind}, True))
        if not ok and code != 503:
            return out
    except (httpx.HTTPError, ValueError) as e:
        out.append(check("model_health", False, f"{type(e).__name__}: {e}"[:200], True))
        return out                                  # nothing else answers without the server
    try:
        code, body = get("/props")
        settings = (body or {}).get("default_generation_settings") or {}
        ctx = settings.get("n_ctx") or (body or {}).get("n_ctx")
        value = {"model_path": os.path.basename((body or {}).get("model_path", "")), "n_ctx": ctx, "build": (body or {}).get("build_info", "")}
        if code != 200:                             # a router that does not have the model says so, and lists the ones it has
            value = {"answered": code, "models": served(base, http)}
        out.append(check("model_props", code == 200 and bool((body or {}).get("model_path") or ctx), value, True))
        if code == 200 and ctx:
            out.append(check("model_room", ctx >= MIN_ROOM, ctx, True))
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        out.append(check("model_props", False, f"{type(e).__name__}: {e}"[:200], True))
    try:
        code, body = get("/slots")
        if code == 200 and isinstance(body, list):
            busy = [s.get("id") for s in body if isinstance(s, dict) and s.get("is_processing")]
            out.append(check("model_slots_idle", not busy, {"slots": len(body), "busy": busy}, True))
        else:                                       # slots endpoint switched off on the server: not known
            out.append(check("model_slots_idle", False, f"HTTP {code}", False))
    except (httpx.HTTPError, ValueError) as e:
        out.append(check("model_slots_idle", False, f"{type(e).__name__}: {e}"[:200], False))
    try:
        code, text = get("/metrics")
        rates = dict(re.findall(r"^llamacpp:(\w*tokens_seconds)\s+([\d.eE+-]+)$", text if isinstance(text, str) else "",
                                re.M))
        out.append(check("model_metrics", code == 200 and bool(rates), rates or f"HTTP {code}", False))
    except httpx.HTTPError as e:
        out.append(check("model_metrics", False, f"{type(e).__name__}: {e}"[:200], False))
    return out


TRY_SENTENCE = "The harbour is owned by the town. "       # about 8 tokens
TRY_TIMES = 2500                                          # about 20,000 tokens: the room a request of a run needs (MIN_ROOM)
TRY_WORDS = ("amber", "quartz", "willow", "copper", "lantern")     # before the text, at each quarter of it, and after it
SCHEMA_WORDS = {"type": "object", "properties": {"words": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": len(TRY_WORDS)}},
                "required": ["words"], "additionalProperties": False}


def _ask_words(base: str, http: httpx.Client, model: str, words, filler: int, timeout: float):
    """One request in the form every request of a run has: code words through a text, to be given back in a JSON
    schema, thinking off. -> (status, the words given back or None, the reply's text, tokens the server read, thinking seen)."""
    part = TRY_SENTENCE * (filler // max(1, len(words) - 1))
    text = part.join(f"\nCode word {k} is {w}.\n" for k, w in enumerate(words, 1))
    prompt = text + f'\nAnswer in JSON only: {{"words": [the {len(words)} code words, in order]}}.'
    r = http.post(base + "/v1/chat/completions", timeout=timeout, json={
        "model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 200, "reasoning_effort": "none",
        "response_format": {"type": "json_schema", "json_schema": {"name": "x", "schema": SCHEMA_WORDS, "strict": True}}})
    if r.status_code != 200:
        return r.status_code, None, "", None, False
    d = r.json()
    msg = ((d.get("choices") or [{}])[0].get("message") or {})
    try:
        got = json.loads(msg.get("content") or "").get("words")
    except (ValueError, AttributeError):
        got = None
    return 200, got if isinstance(got, list) else None, (msg.get("content") or "")[:120], (d.get("usage") or {}).get("prompt_tokens"), \
        bool(msg.get("reasoning_content") or msg.get("reasoning"))


def compatible_checks(base: str, http: httpx.Client, model: str, kind: str, tried: Optional[dict] = None) -> List[dict]:
    """Ollama, LM Studio and other servers with the same chat address. They have no page that says what a request may
    hold, and some cut a long request without saying so. Ollama and LM Studio say what context the model is loaded
    with once it is loaded: a short request loads it, and that number decides. Any other server is tried with one
    request as long as a run needs room for, with code words through it that must all come back. `tried`: the caller's own dict, so that
    a command that runs its checks twice tries the server once."""
    key = (base, model, kind)
    if tried is not None and key in tried:
        return [dict(c) for c in tried[key]]
    out, t = [check("model_health", True, {"status": "ok", "server": kind}, True)], time.time()
    try:
        code, got, text, read, thought = _ask_words(base, http, model, TRY_WORDS[:1], 0, 600)
        n_ctx = loaded_context(base, http, model, kind) if code == 200 else None
        long = code == 200 and n_ctx is None                 # nothing says the context: only a long request shows it
        if long:
            code, got, text, read, thought = _ask_words(base, http, model, TRY_WORDS, TRY_TIMES, 600)
    except httpx.TimeoutException:
        return out + [check("model_props", False, {"slow": 600, "server": kind}, True)]
    except (httpx.HTTPError, ValueError) as e:
        return out + [check("model_props", False, {"error": f"{type(e).__name__}: {e}"[:200], "server": kind}, True)]
    if code != 200:                             # most often a model the server does not have: it lists the ones it has
        return out + [check("model_props", False, {"answered": code, "models": served(base, http), "server": kind}, True)]
    want = list(TRY_WORDS if long else TRY_WORDS[:1])
    cut = (isinstance(read, int) and read < TRY_TIMES * 6) if long else n_ctx < MIN_ROOM
    value = {"server": kind, "n_ctx": n_ctx, "tried": (read or f"about {TRY_TIMES * 8}") if long else None, "secs": round(time.time() - t, 1)}
    out.append(check("model_props", True, value, True))
    out.append(check("model_form", got is not None, text, True))
    out.append(check("model_room", not cut, {"server": kind, "sent": f"about {TRY_TIMES * 8}" if long else None, "read": read if long else None, "n_ctx": n_ctx}, True))
    if got is not None and not cut:             # a whole request whose code words do not all come back
        out.append(check("model_recall", got == want, {"asked": len(want), "given": got[:len(TRY_WORDS)], "long": long}, True))
    out.append(check("model_thinking_off", not thought, thought, False))
    if tried is not None and all(c["ok"] for c in out if c["hard"]):
        tried[key] = [dict(c) for c in out]
    return out


def loaded_context(base: str, http: httpx.Client, model: str, kind: str) -> Optional[int]:
    """The context the model is loaded with, where the server says it (Ollama: /api/ps; LM Studio: /api/v1/models, by
    the name the model is loaded under, else by the name of its file's entry)."""
    try:
        if kind == "ollama":
            for m in http.get(base + "/api/ps", timeout=5).json().get("models") or []:
                if model in (m.get("name"), m.get("model"), str(m.get("name", "")).removesuffix(":latest")):
                    n = m.get("context_length")
                    return n if isinstance(n, int) and n > 0 else None
        elif kind == "other":
            loaded = [(i.get("id"), m.get("key"), i.get("config") or {})
                      for m in http.get(base + "/api/v1/models", timeout=5).json().get("models") or []
                      for i in m.get("loaded_instances") or []]
            mine = [c for i, _, c in loaded if i == model] or [c for _, k, c in loaded if k == model]
            sizes = [c.get("context_length") for c in mine]
            if not sizes or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in sizes):
                return None
            n, several = min(sizes), any(isinstance(c.get("parallel"), int) and c["parallel"] > 1 for c in mine)
            return None if several and n >= MIN_ROOM else n
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        pass
    return None


def other_server(base: str, http: httpx.Client) -> str:
    """What answers at an address that is not a llama.cpp server: "ollama", "other", or "" when unknown (llm.not_llama)."""
    def get(path):
        try:
            r = http.get(base + path, timeout=5)
            return r.status_code, (r.json() if r.headers.get("content-type", "").startswith("application/json") else None)
        except (httpx.HTTPError, ValueError):
            return 0, None
    return not_llama(get)


def served(base: str, http: httpx.Client) -> List[str]:
    try:
        return [m.get("id") for m in http.get(base + "/v1/models", timeout=5).json().get("data") or [] if isinstance(m, dict)]
    except (httpx.HTTPError, ValueError, AttributeError):
        return []


def vram_check(run: Callable[[List[str]], str]) -> dict:
    try:
        free = [int(x) for x in run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"]).split()]
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return check("gpu_free_mib", False, f"{type(e).__name__}: {e}"[:200], False)
    return check("gpu_free_mib", bool(free) and max(free) >= MIN_FREE_MIB, free, True)


def uptime_check(port: Optional[int], run: Callable[[List[str]], str], allow_long: bool) -> dict:
    """The model's process uptime: the process listening on its port, by `ss` and `ps`."""
    try:
        listing = run(["ss", "-ltnpH", f"sport = :{port}"])
        pids = sorted({int(p) for p in re.findall(r"pid=(\d+)", listing)})
        if not pids:
            raise LookupError(f"no process seen listening on port {port}")
        secs = max(int(run(["ps", "-o", "etimes=", "-p", str(p)]).strip() or 0) for p in pids)
    except (OSError, subprocess.SubprocessError, ValueError, LookupError) as e:
        return check("model_uptime_s", allow_long, f"unknown: {type(e).__name__}: {e}"[:200], not allow_long)
    return check("model_uptime_s", allow_long or secs < MAX_UPTIME_S, secs, True)


def lock_check(held_by_run: bool, try_lock: Callable[[], str]) -> dict:
    """`try_lock()`: "" when the lock is free, else why it cannot be taken (held by a job, or missing since a reboot)."""
    if held_by_run:
        return check("gpu_lock", True, "held by this run", True)
    why = try_lock()
    return check("gpu_lock", not why, why or "free", True)


def web_checks(run: Callable[[List[str]], str], searcher, reserve_key_set: bool, this_machine: bool = True) -> List[dict]:
    out = []
    if this_machine:        # only the first word of the VPN client's status (Connected or not): a run folder never holds an address or a place
        try:
            out.append(check("vpn_status", True, (run(["mullvad", "status"]).split() or [""])[0][:40], False))
        except (OSError, subprocess.SubprocessError) as e:
            out.append(check("vpn_status", False, type(e).__name__, False))
    if searcher is not None:
        try:
            hits = searcher.search(PROBE_QUERY, 10)
            engines: Dict[str, int] = {}
            for h in hits:
                for e in h.engines or ("?",):
                    engines[e] = engines.get(e, 0) + 1
            out.append(check("search_probe", bool(hits), {"query": PROBE_QUERY, "hits": len(hits), "engines": engines,
                                                          "counts_as_a_search": True}, False))
        except Exception as e:                        # a broken search is the gather's floor to judge; recorded here
            out.append(check("search_probe", False, f"{type(e).__name__}: {e}"[:200], False))
    out.append(check("reserve_key_set", reserve_key_set, reserve_key_set, False))
    return out


def server_props(endpoint: str, model: str = "", http: Optional[httpx.Client] = None) -> dict:
    """The server's /props for the record (build, model, context), or the error."""
    try:
        r = (http or httpx.Client(trust_env=False)).get(_base(endpoint) + "/props" + (f"?model={model}" if model else ""),
                                                       timeout=10)
        d = r.json() if r.status_code == 200 else {}
        return {"build_info": d.get("build_info"), "model_path": os.path.basename(d.get("model_path") or ""),
                "n_ctx": (d.get("default_generation_settings") or {}).get("n_ctx")} if d else {"error": f"HTTP {r.status_code}"}
    except (httpx.HTTPError, ValueError) as e:
        return {"error": f"{type(e).__name__}"}


def run_checks(endpoint: str, *, model: str = "", held_by_run: bool, try_lock: Callable[[], str], web: bool, searcher=None,
               reserve_key_set: bool = False, allow_long_uptime: bool = False, this_machine: bool = True,
               http: Optional[httpx.Client] = None, run: Callable[[List[str]], str] = _run, tried: Optional[dict] = None) -> dict:
    """{ok, checks}: ok when every hard check passed. `this_machine` False: the model server may be on another machine or
    another kind of GPU, so the checks that read this one (GPU memory, the server's uptime, the GPU lock) only warn."""
    http = http or httpx.Client(trust_env=False)
    port = model_port(endpoint, model, http) if model else (urlparse(endpoint).port or 80)
    local = [vram_check(run), uptime_check(port, run, allow_long_uptime), lock_check(held_by_run, try_lock)]
    served_by = model_checks(endpoint, http, model, tried)
    if any(c["name"] == "model_health" and isinstance(c["value"], dict) and c["value"].get("server") for c in served_by):
        local = [{**c, "hard": c["hard"] and c["name"] != "model_uptime_s"} for c in local]
    checks = served_by + (local if this_machine else [{**c, "hard": False} for c in local])
    if web:
        checks += web_checks(run, searcher, reserve_key_set, this_machine)
    return {"ok": all(c["ok"] for c in checks if c["hard"]), "checks": checks}


def advice(result: dict, endpoint: str, model: str = "", searx: str = "") -> List[str]:
    """One line for each failed check that stops a run: what is wrong and what to do about it."""
    by = {c["name"]: c for c in result.get("checks") or []}
    failed = lambda n: n in by and not by[n]["ok"]
    out = []
    if failed("model_health"):
        v = by["model_health"]["value"]
        if isinstance(v, dict) and "answered" not in v:
            out.append(f"the model server at {endpoint} is not ready (it may still be loading its model): wait and try again.")
        elif isinstance(v, dict):
            out.append(f"{endpoint} answers, but not as a model server this program knows (llama.cpp, Ollama, or one with the same /v1 address such as LM Studio): "
                       "give the server's address with --model.")
        else:
            out.append(f"the model server does not answer at {endpoint}: start llama-server, or give its address with --model.")
    if failed("model_props") and isinstance(by["model_props"]["value"], dict) and "slow" in by["model_props"]["value"]:
        out.append(f"the model server at {endpoint} took over {by['model_props']['value']['slow'] // 60} minutes for one request: too slow for this program, "
                   "which makes about a hundred requests in an investigation. See that the model is on the graphics card, or use a smaller model.")
    elif failed("model_props") and isinstance(by["model_props"]["value"], dict) and "error" in by["model_props"]["value"]:
        out.append(f"the model server at {endpoint} did not answer a request ({by['model_props']['value']['error']}): see that the model loads and try again.")
    elif failed("model_props"):
        v = by["model_props"]["value"]
        names = ", ".join(str(m) for m in v.get("models") or []) if isinstance(v, dict) else ""
        out.append(f"the server has no model named {model!r}" + (f"; it has: {names}. Give one of them with --model-name." if names else
                   ": give the name it serves with --model-name."))
    if failed("model_recall"):
        v = by["model_recall"]["value"]
        out.append("the model did not give back the code word of a short request: it does not follow this program's requests." if not v.get("long") else
                   f"the model gave back {v.get('given')} for the {v.get('asked')} code words placed through a long request: either the server drops part of a long "
                   "request (load the model with a context of 24576 tokens or more) or the model is too small for this program.")
    if failed("model_form"):
        out.append("the model server did not answer in the JSON form asked for (response_format with a JSON schema): this program needs a server and a model that keep to it.")
    if failed("model_room") and isinstance(by["model_room"]["value"], dict):
        v = by["model_room"]["value"]
        if v.get("server") == "ollama" and v.get("n_ctx"):
            out.append(f"Ollama has the model loaded with {v['n_ctx']} tokens for a request and this program needs {MIN_ROOM}; Ollama cuts a longer request "
                       "without saying so. To fix it, start Ollama with a larger context, for example OLLAMA_CONTEXT_LENGTH=24576 ollama serve, and try again.")
        elif v.get("n_ctx"):
            out.append(f"the server has the model loaded with {v['n_ctx']} tokens for a request and this program needs {MIN_ROOM}. To fix it in LM Studio, "
                       f"unload it and load it with a larger context (lms unload --all, then lms load {model} --context-length 24576 --parallel 1 --gpu max; "
                       "in its window, the context length in the model's load settings) and try again.")
        else:
            out.append(f"the model server cuts long requests: it read {v.get('read')} tokens of a request of {v.get('sent')}, and this program needs {MIN_ROOM}. "
                       "To fix it, load the model with a context of 24576 tokens or more (in LM Studio that is the context length in the model's load settings) and try again.")
    elif failed("model_room"):
        out.append(f"the server gives a request {by['model_room']['value']} tokens and this program needs {MIN_ROOM}: start llama-server with a larger "
                   "--ctx-size (tested: --ctx-size 49152 --parallel 3 --kv-unified, three requests sharing 49152).")
    if failed("search_probe") and by["search_probe"]["hard"]:
        out.append(f"the SearXNG instance at {searx} gives no results and there is no Exa key: the instance must be running with the JSON format "
                   "on in its settings (search: formats: [html, json]), or give an Exa key with --exa-key-file FILE.")
    for name, line in (("gpu_free_mib", f"the GPU has less than {MIN_FREE_MIB} MiB free"), ("model_uptime_s", "the model server has run for over 6 hours, or its uptime cannot be read (--allow-long-uptime lets the run go on)"),
                       ("gpu_lock", "another run holds the GPU lock"), ("model_slots_idle", "the model server is busy with another request")):
        if failed(name) and by[name]["hard"]:
            out.append(line + ".")
    return out

"""Reading JSON out of a model reply.

Behaviour, in order:
- fences: a reply that starts with a code fence loses its opening fence (with an optional "json" tag) and its closing
  fence; surrounding blanks go too;
- an array reply: the whole text when it parses as a list; else, when the last "[" has no "]" after it (a reply cut
  short), every complete "quoted" string after that last "["; else the span from the first "[" to the last "]" when it
  parses as a list; else the last of the shortest "[...]" spans that parses as a list (a reply that first echoes an
  example array); else every complete quoted string after the first "["; else nothing. Items become strings;
- an object reply: the whole text when it parses (whatever JSON it is); else the span from the first "{" to the last
  "}" when it parses; else None."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

_FENCE_OPEN = re.compile(r"^```(?:json)?\s*")
_FENCE_CLOSE = re.compile(r"\s*```$")
_QUOTED = re.compile(r'"([^"]*)"')
_SHORT_ARRAY = re.compile(r"\[[\s\S]*?\]")
_LONG_ARRAY = re.compile(r"\[[\s\S]*\]")
_LONG_OBJECT = re.compile(r"\{[\s\S]*\}")
_NOTHING = object()

# Thinking text a model or server can leave in a reply.
_TAG = r"(?:think(?:ing)?|thought)"
_THOUGHT_OPEN = re.compile(r"<thought(\s[^<>]*)?>", re.I)
_THOUGHT_CLOSE = re.compile(r"</thought>", re.I)
_CHANNEL_THOUGHT = re.compile(r"<\|channel>thought\s*\n?", re.I)
_CHANNEL_END_TRIM = re.compile(r"<channel\|>\s*", re.I)
_CHANNEL_ANSWER = re.compile(r"<\|channel>response\s*\n?", re.I)
_CHANNEL_END = re.compile(r"<channel\|>", re.I)
_CHANNEL_THOUGHT_TAIL = re.compile(r"<\|channel>thought\s*\n?[\s\S]*$", re.I)
_OPEN_WITH_ATTRS = re.compile(rf"<{_TAG}\s[^<>]*>", re.I)
_CLOSE_WITH_ATTRS = re.compile(rf"</{_TAG}\s[^<>]*>", re.I)
_OPEN = re.compile(rf"<{_TAG}(?:\s[^<>]*)?>", re.I)
_CLOSE = re.compile(rf"</{_TAG}>\s*", re.I)
_OPEN_TAIL = re.compile(rf"<{_TAG}(?:\s[^<>]*)?>[\s\S]*$", re.I)
_STRAY = re.compile(rf"</?{_TAG}[^<>]*>\s*", re.I)
_LEAD_INS = (re.compile(r"^Thinking Process:.*?(?=\n\n#|\n\n\*\*|\Z)", re.I | re.S),
             re.compile(r"^The user asks:.*?(?=\n\n#|\n\n\*\*[A-Z]|\Z)", re.S),
             re.compile(r"^We need to.*?(?=\n\n#|\n\n\*\*[A-Z]|\Z)", re.S))


def _pairs(text: str, opener, closer, keep) -> str:
    """Replace each opener ... first closer after it by keep(inner), scanning forward only (no quadratic rescans on
    a reply full of openers); an opener with no closer after it ends the scan."""
    parts, at = [], 0
    while True:
        o = opener.search(text, at)
        c = closer.search(text, o.end()) if o else None
        if not c:
            parts.append(text[at:])
            return "".join(parts)
        parts += [text[at:o.start()], keep(text[o.end():c.start()])]
        at = c.end()


def unthink(reply: str) -> str:
    """The answer without thinking text: <think>/<thinking>/<thought> blocks (closed, nested, with attributes, or
    left open to the end), thought channels (`<|channel>thought ... <channel|>`, kept answer channels unwrapped), a
    leading "Thinking Process:" block and a replayed request ("The user asks:", "We need to") up to the first heading
    or bold line."""
    if not reply:
        return ""
    t = _THOUGHT_CLOSE.sub("</think>", _THOUGHT_OPEN.sub(lambda m: "<think" + (m.group(1) or "") + ">", reply))
    t = _pairs(t, _CHANNEL_THOUGHT, _CHANNEL_END_TRIM,
               lambda inner: f"<think>{inner.strip()}</think>\n" if inner.strip() else "")
    t = _pairs(t, _CHANNEL_ANSWER, _CHANNEL_END, lambda inner: inner)
    t = _CHANNEL_END.sub("", _CHANNEL_ANSWER.sub("", t))
    t = _CHANNEL_THOUGHT_TAIL.sub("", t)
    t = _CLOSE_WITH_ATTRS.sub("</think>", _OPEN_WITH_ATTRS.sub("<think>", t))
    t = _STRAY.sub("", _OPEN_TAIL.sub("", _pairs(t, _OPEN, _CLOSE, lambda inner: "")))
    for rx in _LEAD_INS:
        t = rx.sub("", t)
    return t.strip()


def unfence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = _FENCE_CLOSE.sub("", _FENCE_OPEN.sub("", t))
    return t.strip()


def _loads(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return _NOTHING


def _as_list(value) -> Optional[List[str]]:
    return [str(x) for x in value] if isinstance(value, list) else None


def json_array(reply: str) -> List[str]:
    t = unfence(reply)
    whole = _as_list(_loads(t))
    if whole is not None:
        return whole
    last_open = t.rfind("[")
    if last_open != -1 and "]" not in t[last_open:]:          # cut short: what was complete
        items = _QUOTED.findall(t[last_open:])
        if items:
            return items
    span = _LONG_ARRAY.search(t)
    if span:
        got = _as_list(_loads(span.group()))
        if got is not None:
            return got
    last = None
    for m in _SHORT_ARRAY.finditer(t):                         # an echoed example array first: the last one counts
        value = _loads(m.group())
        if isinstance(value, list):
            last = value
    if last is not None:
        return [str(x) for x in last]
    first_open = t.find("[")
    if first_open != -1:
        items = _QUOTED.findall(t[first_open:])
        if items:
            return items
    return []


_MISSING_BRACE = re.compile(r'\}\s*,(\s*)("[A-Za-z_]+"\s*:)')


def json_object(reply: str, repair: bool = False):
    """The reply's JSON object; None when nothing parses. `repair` (extract replies only, through read_claims): a reply that does not parse is tried once more
    with the "{" put back where a list item starts with a key right after "},"; never applied to a reply that parses."""
    t = unfence(reply)
    value = _loads(t)
    if value is not _NOTHING:
        return value
    span = _LONG_OBJECT.search(t)
    if span:
        value = _loads(span.group())
        if value is not _NOTHING:
            return value
    if repair:
        fixed = _MISSING_BRACE.sub(r"},\1{\2", t)
        if fixed != t:
            value = _loads(fixed)
            if value is not _NOTHING:
                return value
    return None


def salvage_claims(text: str) -> List[dict]:
    """The complete objects at the head of a reply's "claims" array, read one by one (json raw_decode) until one
    does not parse: what a reply cut at its token cap, or broken further on, still holds whole."""
    t = unfence(text)
    m = re.search(r'"claims"\s*:\s*\[', t)
    if not m:
        return []
    dec, i, out = json.JSONDecoder(), m.end(), []
    while True:
        while i < len(t) and t[i] in " \t\r\n,":
            i += 1
        if i >= len(t) or t[i] != "{":
            return out
        try:
            obj, i = dec.raw_decode(t, i)
        except json.JSONDecodeError:
            return out
        if isinstance(obj, dict):
            out.append(obj)


def read_claims(text: str, repair: bool = False):
    """An extract reply as (data, info). data."""
    info: Dict[str, int] = {}
    t = unfence(text)
    data = json_object(t)
    if data is not None:
        return data, info
    info["replies_unparsed"] = 1
    if not t.rstrip().endswith("}"):
        info["replies_cut"] = 1
    if repair:
        data = json_object(t, repair=True)
        if data is not None:
            info["replies_repaired"] = 1
            return data, info
        rows = salvage_claims(t)
        if rows:
            info["claims_salvaged"] = len(rows)
            return {"claims": rows}, info
    info["replies_lost"] = 1
    return None, info


QUERY_TIMEOUT = 90.0


def json_call(model, kind: str, prompt: str, *, array: bool = False, timeout: Optional[float] = None,
              max_tokens: int = 2048, temperature: float = 0.2):
    """One model call read as JSON: an array reply as a list of strings, an object reply as a dict, None when nothing parses."""
    fields = {"temperature": temperature, "max_tokens": max_tokens, "timeout": timeout or QUERY_TIMEOUT}
    text = unthink(model.chat(kind, [{"role": "user", "content": prompt}], None, **fields))
    if array:
        return json_array(text)
    data = json_object(text)
    return data if data is None or isinstance(data, dict) else {}

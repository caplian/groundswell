"""The one model seam. Planner, extractor and writer all call `Model.chat(kind, messages, schema=None, **fields)` and
get the reply text; `last_finish` is the server's finish reason of the last reply ("length": cut off). `StubModel` is
a deterministic stand-in (no network, no GPU) for skeleton runs and tests; the real client (`llm.LLMClient`) has the same
shape."""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional, Protocol

_ROW = re.compile(r"^(C\d+) \| (\w+)[^|]*\| T(\d)[^|]*\| (.*?)(?: \| date [^|]*)? \| [^|]*$", re.M)


class Model(Protocol):
    last_finish: str

    def chat(self, kind: str, messages: List[dict], schema: Optional[dict] = None, **fields) -> str: ...


def _section(prompt: str) -> dict:
    """One sentence per claim row (its own text, cited, kind from status and tier), then one gap sentence."""
    sentences = []
    for cid, status, tier, text in _ROW.findall(prompt):
        kind = "fact" if status == "documented" and tier == "1" else ("alleged" if status == "alleged" else "reported")
        sentences.append({"text": text.strip().rstrip("."), "claims": [cid], "kind": kind})
    sentences.append({"text": "The claims found for this question do not answer every part of it", "claims": [],
                      "kind": "gap"})
    return {"sentences": sentences}


_BORROWED_ROW = re.compile(r"^(C\d+) \| [^|]* \| (\w+)[^|]* \| [^|]* \| (.*)$", re.M)


def _borrowed(prompt: str) -> dict:
    """The first borrowed row stated as reported, then one gap sentence."""
    rows = _BORROWED_ROW.findall(prompt)[:1]
    return {"sentences": [{"text": text.strip().rstrip("."), "claims": [cid], "kind": "reported"}
                          for cid, _, text in rows] +
            [{"text": "The claims established elsewhere do not answer every part of this question", "claims": [],
              "kind": "gap"}]}


class Routed:
    """The writer's kinds to one model (the real writer), every other kind to another (a replay's recorded answers):
    a replay that changes only the writer. `routing()` counts the calls each side got, by kind."""

    def __init__(self, writer, rest, writer_kinds):
        self.writer, self.rest, self.kinds = writer, rest, tuple(writer_kinds)
        self.counts: Dict[str, Dict[str, int]] = {"writer": {}, "recorded": {}}
        self.last_finish = ""

    def chat(self, kind: str, messages: List[dict], schema: Optional[dict] = None, **fields) -> str:
        side, m = ("writer", self.writer) if kind in self.kinds else ("recorded", self.rest)
        self.counts[side][kind] = self.counts[side].get(kind, 0) + 1
        out = m.chat(kind, messages, schema, **fields)
        self.last_finish = getattr(m, "last_finish", "")
        return out

    def routing(self) -> dict:
        return {"writer_kinds": list(self.kinds), "calls": {k: dict(v) for k, v in self.counts.items()}}


class StubModel:
    """Answers each kind deterministically from the prompt alone. Unknown kinds raise: a skeleton stage that needs the
    model for something new must say so here."""

    def __init__(self, answers: Optional[Dict[str, Callable[[List[dict], Optional[dict]], dict]]] = None):
        self.answers = {"section": lambda m, s: _section(m[0]["content"]),
                        "borrowed": lambda m, s: _borrowed(m[0]["content"]),
                        "proceedings": lambda m, s: {"proceedings": []},
                        "relevance": lambda m, s: {i: p["enum"][0] for i, p in (s or {}).get("properties", {}).items()},
                        "cross": lambda m, s: {p: [] for p in (s or {}).get("required", [])},
                        "other_matters": lambda m, s: {"other": {}}, "route": lambda m, s: {"routes": {}},
                        "network": lambda m, s: {"edges": [], "same": []}}
        self.answers.update(answers or {})
        self.last_finish = "stop"
        self.calls: List[str] = []

    def chat(self, kind: str, messages: List[dict], schema: Optional[dict] = None, **fields) -> str:
        if kind not in self.answers:
            raise NotImplementedError(f"the stub model has no answer for {kind!r}")
        self.calls.append(kind)
        return json.dumps(self.answers[kind](messages, schema), ensure_ascii=False)

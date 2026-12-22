"""Typed values passed between stages. Plain dataclasses: every stage checkpoint is these, turned into JSON."""
from __future__ import annotations

import dataclasses
from typing import Any, Tuple


@dataclasses.dataclass(frozen=True)
class SearchHit:
    url: str
    title: str = ""
    snippet: str = ""
    engines: Tuple[str, ...] = ()
    published_date: str = ""


@dataclasses.dataclass(frozen=True)
class Page:
    url: str
    success: bool
    content: str = ""
    title: str = ""
    retrieval: str = "fetch"            # "fetch" | "browser"
    error: str = ""
    alt_pages: Tuple[Tuple[int, str], ...] = ()   # plain-mode PDF text per page number
    published: str = ""                 # the day the search gives for the page (outcomes): told beside the text, never in it


def to_json(value: Any) -> Any:
    """Dataclasses, tuples and lists into plain JSON values."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_json(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple)):
        return [to_json(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    return value

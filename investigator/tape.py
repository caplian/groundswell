"""Recording what a live run saw, so every later reading of it is a replay: `RecordingTransport` wraps a live
`Transport` and writes each answer to a web tape; `FillTransport` answers from a saved tape and goes live only for
what the tape lacks, recording those answers to its own fill tape."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from investigator.transport import TapeTransport, Transport, TransportError, official_key, search_key
from investigator.types import Page, SearchHit


class TapeWriter:
    """Appends entries to <folder>/index.jsonl; blobs written once each, before their index line."""

    def __init__(self, folder: str, clock: Callable[[], float] = time.time):
        self.folder, self.clock = folder, clock
        self.index_path = os.path.join(folder, "index.jsonl")
        self.blob_dir = os.path.join(folder, "blobs")
        os.makedirs(self.blob_dir, exist_ok=True)
        self._lock = threading.Lock()
        self.saved = 0

    def _blob(self, data: bytes) -> str:
        h = hashlib.sha256(data).hexdigest()
        p = os.path.join(self.blob_dir, h)
        if not os.path.exists(p):
            tmp = f"{p}.tmp{threading.get_ident()}"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, p)
        return h

    def save(self, kind: str, key: str, meta: dict, body: bytes = b"") -> None:
        with self._lock:
            line = {"kind": kind, "key": key, "t": self.clock(), "meta": meta, "blob": self._blob(body) if body else ""}
            with open(self.index_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(line, ensure_ascii=False) + "\n")
                fh.flush()
            self.saved += 1


def hits_body(hits: List[SearchHit]) -> bytes:
    return json.dumps([{"url": h.url, "title": h.title, "snippet": h.snippet, "engines": list(h.engines),
                        "published_date": h.published_date} for h in hits], ensure_ascii=False).encode("utf-8")


def official_body(pages: List[Page]) -> bytes:
    return json.dumps([{"url": p.url, "title": p.title, "content": p.content, **({"published": p.published} if p.published else {})} for p in pages],
                      ensure_ascii=False).encode("utf-8")


def page_meta(p: Page) -> dict:
    return {"url": p.url, "title": p.title, "og_image": "", "success": p.success, "retrieval": p.retrieval,
            "error": p.error, "alt_pages": [list(a) for a in p.alt_pages]}


def error_meta(e: Exception) -> dict:
    status = getattr(e, "status", None)
    if status:
        return {"error": f"HTTPError: HTTP Error {status}: {getattr(e, 'reason', e)}"}
    return {"error": f"{type(e).__name__}: {e}"}


def search_meta(live) -> dict:
    """What the live searcher says about its last answer (search.py sets `last_search`); empty when it says nothing."""
    last = getattr(live, "last_search", None) or {}
    return {"providers": list(last.get("providers", [])), "error": str(last.get("error", ""))}


class RecordingTransport:
    """A live transport whose every answer is written to a tape, failures included."""

    def __init__(self, live: Transport, writer: TapeWriter):
        self.live, self.writer = live, writer

    def health(self):
        h = getattr(self.live, "health", None)
        return h() if callable(h) else None

    def search_health(self):
        h = getattr(self.live, "search_health", None)
        return h() if callable(h) else None

    def search(self, query: str, count: int = 10) -> List[SearchHit]:
        hits = self.live.search(query, count)
        self.writer.save("search", search_key(query, count), search_meta(self.live), hits_body(hits))
        return hits

    @property
    def has_official(self) -> bool:
        return bool(getattr(self.live, "has_official", False))

    def official(self, query: str, hosts, count: int = 8) -> List[Page]:
        pages = self.live.official(query, hosts, count)
        self.writer.save("official", official_key(query, hosts, count), {}, official_body(pages))
        return pages

    @property
    def has_copy(self) -> bool:
        return bool(getattr(self.live, "has_copy", False))

    def copy(self, url: str) -> Page:
        page = self.live.copy(url)
        self.writer.save("copy", url, {}, official_body([page] if page.success else []))
        return page

    def fetch(self, url: str) -> Page:
        page = self.live.fetch(url)
        self.writer.save("fetch", url, page_meta(page), page.content.encode("utf-8"))
        return page

    def get(self, url: str, timeout: float = 25, max_bytes: int = 8_000_000) -> bytes:
        try:
            body = self.live.get(url, timeout, max_bytes)
        except Exception as e:
            self.writer.save("get", url, error_meta(e))
            raise
        self.writer.save("get", url, {}, body)
        return body

    def summary(self) -> dict:
        return {"mode": "record", "folder": self.writer.folder, "saved": self.writer.saved}


class FillTransport:
    """The saved tape first; what it lacks goes live and is recorded to the fill tape. A live answer that worked
    answers the same key again later in the run; a failed one is asked again."""

    def __init__(self, tape: TapeTransport, live: Transport, writer: TapeWriter):
        self.tape, self.live, self.writer = tape, live, writer
        self._kept: Dict[Tuple[str, str], object] = {}
        self._lock = threading.Lock()
        self.filled = 0
        self.repeat_served = 0

    def _kept_answer(self, kind: str, key: str):
        with self._lock:
            got = self._kept.get((kind, key))
            if got is not None:
                self.repeat_served += 1
            return got

    def _keep(self, kind: str, key: str, value) -> None:
        with self._lock:
            self._kept[(kind, key)] = value
            self.filled += 1

    def search(self, query: str, count: int = 10) -> List[SearchHit]:
        key = search_key(query, count)
        if self.tape.holds("search", key):
            return self.tape.search(query, count)
        got = self._kept_answer("search", key)
        if got is not None:
            return list(got)
        hits = self.live.search(query, count)
        meta = search_meta(self.live)
        self.writer.save("search", key, meta, hits_body(hits))
        if not meta["error"]:
            self._keep("search", key, tuple(hits))
        return hits

    def fetch(self, url: str) -> Page:
        if self.tape.holds("fetch", url):
            return self.tape.fetch(url)
        got = self._kept_answer("fetch", url)
        if got is not None:
            return got
        page = self.live.fetch(url)
        self.writer.save("fetch", url, page_meta(page), page.content.encode("utf-8"))
        if page.success:
            self._keep("fetch", url, page)
        return page

    @property
    def has_official(self) -> bool:
        return self.tape.has_official or bool(getattr(self.live, "has_official", False))

    def official(self, query: str, hosts, count: int = 8) -> List[Page]:
        key = official_key(query, hosts, count)
        if self.tape.holds("official", key):
            return self.tape.official(query, hosts, count)
        got = self._kept_answer("official", key)
        if got is not None or not getattr(self.live, "has_official", False):
            return list(got or ())
        pages = self.live.official(query, hosts, count)
        self.writer.save("official", key, {}, official_body(pages))
        self._keep("official", key, tuple(pages))
        return pages

    @property
    def has_copy(self) -> bool:
        return self.tape.has_copy or bool(getattr(self.live, "has_copy", False))

    def copy(self, url: str) -> Page:
        if self.tape.holds("copy", url) or not getattr(self.live, "has_copy", False):
            return self.tape.copy(url)
        got = self._kept_answer("copy", url)
        if got is not None:
            return got
        page = self.live.copy(url)
        self.writer.save("copy", url, {}, official_body([page] if page.success else []))
        self._keep("copy", url, page)
        return page

    def get(self, url: str, timeout: float = 25, max_bytes: int = 8_000_000) -> bytes:
        if self.tape.holds("get", url):
            return self.tape.get(url, timeout, max_bytes)
        got = self._kept_answer("get", url)
        if got is not None:
            return got
        try:
            body = self.live.get(url, timeout, max_bytes)
        except Exception as e:
            self.writer.save("get", url, error_meta(e))
            raise
        self.writer.save("get", url, {}, body)
        self._keep("get", url, body)
        return body

    def summary(self) -> dict:
        return {"mode": "fill", "tape": self.tape.summary(), "fill_folder": self.writer.folder,
                "filled_live": self.writer.saved, "repeat_served": self.repeat_served}

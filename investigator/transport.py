"""The program's only doors to the outside: `search`, `fetch`, `get`. Stage code receives a `Transport`; nothing else
in the program opens a connection."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import Counter
from typing import Dict, List, Optional, Protocol, Tuple

from investigator import io014
from investigator.types import Page, SearchHit


class TransportError(OSError):
    """A `get` that failed: `status` is the HTTP status when there was one (403, 429, ...), else None."""

    def __init__(self, url: str, status: Optional[int], reason: str):
        super().__init__(f"{reason}: {url}")
        self.url, self.status, self.reason = url, status, reason


class NotOnTape(TransportError):
    """`get` of a URL the tape does not hold."""

    def __init__(self, url: str):
        super().__init__(url, None, "not on the web tape")


_STATUS = re.compile(r"HTTP Error (\d{3})")


class Transport(Protocol):
    def search(self, query: str, count: int = 10) -> List[SearchHit]: ...
    def fetch(self, url: str) -> Page: ...
    def get(self, url: str, timeout: float = 25, max_bytes: int = 8_000_000) -> bytes: ...


def search_key(query: str, count: int) -> str:
    return json.dumps([query, count], ensure_ascii=False)


def official_key(query: str, hosts, count: int) -> str:
    return json.dumps([query, count, list(hosts)], ensure_ascii=False)


def official_pages(body: Optional[bytes]) -> List[Page]:
    return [Page(url=r["url"], success=True, content=r["content"], title=r["title"], retrieval="search copy", published=r.get("published", ""))
            for r in (json.loads(body) if body else [])]


class TapeTransport:
    """Replay of a tape. Several entries under one key are served in recorded order; after the last, the last one again."""

    def __init__(self, index_path: str, logs: str):
        self.index_path = index_path
        with open(index_path, "rb") as fh:
            self.index_sha256 = hashlib.sha256(fh.read()).hexdigest()
        self._entries: Dict[Tuple[str, str], List[io014.TapeEntry]] = {}
        for e in io014.load_tape(index_path, logs):
            self._entries.setdefault((e.kind, e.key), []).append(e)
        self._served: Counter = Counter()
        self._lock = threading.Lock()
        self.calls: Counter = Counter()
        self.misses: Counter = Counter()
        self.missed: List[Tuple[str, str]] = []
        self.keys = Counter(kind for kind, _ in self._entries)

    def _take(self, kind: str, key: str) -> Optional[io014.TapeEntry]:
        with self._lock:
            self.calls[kind] += 1
            found = self._entries.get((kind, key))
            if not found:
                self.misses[kind] += 1
                self.missed.append((kind, key))
                return None
            i = self._served[(kind, key)]
            self._served[(kind, key)] = i + 1
            return found[min(i, len(found) - 1)]

    def search(self, query: str, count: int = 10) -> List[SearchHit]:
        e = self._take("search", search_key(query, count))
        body = e.content() if e else None
        if not body:
            return []
        hits = []
        for r in json.loads(body):
            if not isinstance(r, dict) or not r.get("url"):
                continue
            hits.append(SearchHit(url=str(r["url"]), title=str(r.get("title") or ""),
                                  snippet=str(r.get("snippet") or ""), engines=tuple(r.get("engines") or ()),
                                  published_date=str(r.get("published_date") or "")))
        return hits

    @property
    def has_official(self) -> bool:
        """False for the tapes recorded before official searches existed: their replays do not ask."""
        return bool(self.keys.get("official"))

    def official(self, query: str, hosts, count: int = 8) -> List[Page]:
        e = self._take("official", official_key(query, hosts, count))
        return official_pages(e.content() if e else None)

    @property
    def has_copy(self) -> bool:
        """False for the tapes recorded before copies were asked for: their replays do not ask."""
        return bool(self.keys.get("copy"))

    def copy(self, url: str) -> Page:
        e = self._take("copy", url)
        pages = official_pages(e.content() if e else None)
        return pages[0] if pages else Page(url=url, success=False, retrieval="search copy", error="no copy")

    def fetch(self, url: str) -> Page:
        e = self._take("fetch", url)
        if e is None:
            return Page(url=url, success=False, error="not on the web tape")
        m = e.meta
        body = e.content() or b""
        return Page(url=url, success=bool(m.get("success")) and bool(body), content=body.decode("utf-8"),
                    title=str(m.get("title") or ""), retrieval=str(m.get("retrieval") or "fetch"),
                    error=str(m.get("error") or ""),
                    alt_pages=tuple((int(p), str(t)) for p, t in (m.get("alt_pages") or ())))

    def get(self, url: str, timeout: float = 25, max_bytes: int = 8_000_000) -> bytes:
        e = self._take("get", url)
        if e is None:
            raise NotOnTape(url)
        err = e.meta.get("error")
        if err:
            m = _STATUS.search(str(err))
            raise TransportError(url, int(m.group(1)) if m else None, f"recorded error: {err}")
        return (e.content() or b"")[:max_bytes]

    def recorded_search_urls(self) -> set:
        """Every URL any recorded search returned (read without counting: for replay-only helpers)."""
        out = set()
        for (kind, _), entries in self._entries.items():
            if kind != "search":
                continue
            for e in entries:
                body = e.content()
                for r in (json.loads(body) if body else []):
                    if isinstance(r, dict) and r.get("url"):
                        out.add(str(r["url"]))
        return out

    def recorded_keys(self) -> List[Tuple[str, str]]:
        """Every (kind, key) on the tape, in recorded order of first appearance (replay-only helpers)."""
        return list(self._entries)

    def fetch_times(self) -> Dict[str, List[float]]:
        """When the run fetched each page (tape clock, seconds since the epoch), read without counting."""
        out: Dict[str, List[float]] = {}
        for (kind, key), entries in self._entries.items():
            if kind == "fetch":
                out[key] = [float(e.t) for e in entries if e.t is not None]
        return out

    def holds(self, kind: str, key: str) -> bool:
        return (kind, key) in self._entries

    def summary(self) -> dict:
        return {"mode": "replay", "index_sha256": self.index_sha256, "keys": dict(self.keys),
                "calls": dict(self.calls), "misses": dict(self.misses),
                "miss_share": {k: round(self.misses[k] / self.calls[k], 4) for k in self.calls if self.calls[k]},
                "missed": [list(x) for x in self.missed[:200]]}

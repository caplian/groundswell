"""Readers for saved runs (query, report, ledger, stats) and web tapes (index.jsonl and blobs). Read-only."""
from __future__ import annotations

import dataclasses
import glob
import json
import os
import re
from typing import Iterator, List, Optional

RUN_NAME = re.compile(r"^investigation-run(\d+)-(\d{8})\.json$")
# Case of a run, from its query; every run must match exactly one entry (fail loud otherwise).
CASES = {"danske": re.compile(r"\bDanske\b"), "nvidia": re.compile(r"\bNVIDIA\b"), "boeing": re.compile(r"\bBoeing\b"),
         "trafigura": re.compile(r"\bTrafigura\b"), "influencer": re.compile(r"\bInfluencer\b")}


@dataclasses.dataclass
class Claim:
    id: str
    subq: int
    claim: str
    subject: str
    quote: str
    url: str
    title: str
    tier: int
    status: str
    attribution: str
    date: str
    originator: str
    origins: list
    repeats: int
    corroborated_by: int
    also: list
    found_at: float
    date_note: Optional[str] = None
    extra: dict = dataclasses.field(default_factory=dict)


CLAIM_FIELDS = {f.name for f in dataclasses.fields(Claim)} - {"extra"}


@dataclasses.dataclass
class Run:
    number: int
    path: str
    query: str
    report: str
    ledger: List[Claim]
    stats: dict
    pages: List[str]
    screening: dict
    extra: dict


@dataclasses.dataclass
class TapeEntry:
    tape: str          # tape folder relative to the logs folder, e.g.
    kind: str          # "search" | "fetch" | "get"
    key: str           # URL for fetch/get, query key for search
    t: Optional[float]
    meta: dict
    blob: Optional[str]
    blob_path: Optional[str]

    def content(self) -> Optional[bytes]:
        if not self.blob_path:
            return None
        with open(self.blob_path, "rb") as fh:
            return fh.read()


def case_of(query: str) -> str:
    hits = [c for c, rx in CASES.items() if rx.search(query)]
    if len(hits) != 1:
        raise ValueError(f"query matches {len(hits)} cases: {query!r}")
    return hits[0]


def claim_from(d: dict) -> Claim:
    known = {k: d[k] for k in CLAIM_FIELDS if k in d}
    missing = CLAIM_FIELDS - {"date_note"} - set(known)
    if missing:
        raise ValueError(f"claim {d.get('id')!r} lacks {sorted(missing)}")
    return Claim(**known, extra={k: v for k, v in d.items() if k not in CLAIM_FIELDS})


def load_run(path: str) -> Run:
    m = RUN_NAME.match(os.path.basename(path))
    if not m:
        raise ValueError(f"not a run file name: {path}")
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    named = {"query", "result", "ledger", "stats", "pages", "screening"}
    return Run(number=int(m.group(1)), path=path, query=d["query"], report=d.get("result", ""),
               ledger=[claim_from(c) for c in d.get("ledger", [])], stats=d.get("stats", {}),
               pages=list(d.get("pages", [])), screening=d.get("screening", {}),
               extra={k: v for k, v in d.items() if k not in named})


def run_files(logs: str, lo: int, hi: int) -> List[str]:
    out = []
    for p in glob.glob(os.path.join(logs, "investigation-run*.json")):
        m = RUN_NAME.match(os.path.basename(p))
        if m and lo <= int(m.group(1)) <= hi:
            out.append(p)
    return sorted(out, key=lambda p: int(RUN_NAME.match(os.path.basename(p)).group(1)))


def tape_indexes(logs: str) -> List[str]:
    """index.jsonl of every tape folder, also when it sits one folder down."""
    return sorted(glob.glob(os.path.join(logs, "tape-run*/index.jsonl"))
                  + glob.glob(os.path.join(logs, "tape-run*/*/index.jsonl")))


def load_tape(index_path: str, logs: str) -> Iterator[TapeEntry]:
    folder = os.path.dirname(index_path)
    rel = os.path.relpath(folder, logs).replace(os.sep, "/")         # a tape's name is the same on every system
    with open(index_path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            r = json.loads(line)          # a broken line is an error, not skipped
            blob = r.get("blob") or None            # "" or null: an entry with no saved content
            if blob is not None and not (isinstance(blob, str) and re.fullmatch(r"[0-9a-f]{16,128}", blob)):
                raise ValueError(f"{index_path}:{n}: blob name {blob!r} is not a content hash")   # no paths, no ..
            bp = os.path.join(folder, "blobs", blob) if blob else None
            if bp and not os.path.exists(bp):
                raise FileNotFoundError(f"{index_path}:{n}: blob {blob} missing")
            yield TapeEntry(tape=rel, kind=r["kind"], key=r["key"], t=r.get("t"), meta=r.get("meta") or {},
                            blob=blob, blob_path=bp)


def run_day(run: Run):
    """The day the saved run started."""
    import datetime
    if run.extra.get("run_date"):
        return datetime.date.fromisoformat(run.extra["run_date"])
    t = run.extra.get("started_at")
    if not t:
        raise ValueError(f"{run.path}: no started_at, so no run day for the date-window checks")
    return datetime.date.fromtimestamp(t)


def load_rewrite(path: str, source: Run) -> Run:
    """A rewrite of a saved run, checked against its source run: same query, same claim ids."""
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    if d.get("query") != source.query:
        raise ValueError(f"{path}: query differs from the source run {source.path}")
    ids = [c.get("id") for c in d.get("ledger", [])]
    if sorted(ids) != sorted(c.id for c in source.ledger):
        raise ValueError(f"{path}: claim ids differ from the source run {source.path}")
    if not d.get("run_date"):
        raise ValueError(f"{path}: no run_date (a rewrite must carry the source run's day)")
    named = {"query", "result", "ledger", "stats", "pages", "screening"}
    return Run(number=source.number, path=path, query=d["query"], report=d.get("result", ""),
               ledger=[claim_from(c) for c in d.get("ledger", [])], stats=d.get("stats", {}),
               pages=list(d.get("pages", [])), screening=d.get("screening") or {},
               extra={k: v for k, v in d.items() if k not in named})

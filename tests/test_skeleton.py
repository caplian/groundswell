"""The run's invariants on a synthetic saved run and tape, replayed through our own gathering (no network, no GPU):
same inputs give the same files, a run resumes from any stage, thread timing never changes a file, a replay never
opens a socket, progress follows the replayed run, the record says what ran and holds no secret."""
import glob
import hashlib
import json
import os
import random
import socket
import time

import pytest

from groundswell import io014, pipeline, replay, runfmt, watch
from groundswell.context import Clock, Config, Progress, RunContext
from groundswell.model import StubModel
from groundswell.records import Records
from groundswell.transport import TapeTransport, search_key

Q = "Investigate the Acme Widget export case"


def _blob(folder, data: bytes) -> str:
    h = hashlib.sha256(data).hexdigest()
    with open(os.path.join(folder, "blobs", h), "wb") as fh:
        fh.write(data)
    return h


def make_case(tmp, missing=False):
    """A two-item run: premise + one sub-question, 3 searched pages, 1 record page, 4 claims (one not on its page)."""
    tape = os.path.join(tmp, "tape-run1")
    os.makedirs(os.path.join(tape, "blobs"))
    pages = {
        "https://news.example/a": "Acme Widget Ltd shipped 40 units to Ruritania in March 2024, the ministry said.",
        "https://gov.example/b": "The ministry fined Acme Widget Ltd 2 million euros on 3 May 2024.",
        "https://blog.example/c": "Nothing about the case here.",
    }
    record = "https://www.federalregister.gov/documents/2024/05/03/2024-0001/order-acme/"
    rec_text = b"<html><body><pre>Order denying export privileges of Acme Widget Ltd.</pre></body></html>"
    idx = []
    hits_premise = [{"url": "https://news.example/a", "title": "A", "snippet": "", "engines": ["bing"]},
                    {"url": "https://blog.example/c", "title": "C", "snippet": "", "engines": ["bing"]}]
    hits_sub = [{"url": "https://gov.example/b", "title": "B", "snippet": "", "engines": ["bing"]},
                {"url": "https://news.example/a", "title": "A", "snippet": "", "engines": ["bing"]}]
    if missing:                         # a recorded page whose fetch is not on the tape
        hits_sub.append({"url": "https://missing.example/d", "title": "D", "snippet": "", "engines": ["bing"]})
    for q, hits in (("acme widget export", hits_premise), ("acme fine ministry", hits_sub)):
        idx.append({"kind": "search", "key": search_key(q, 10), "t": 1.0, "meta": {"providers": ["searxng"]},
                    "blob": _blob(tape, json.dumps(hits).encode())})
    for u, text in pages.items():
        idx.append({"kind": "fetch", "key": u, "t": 2.0, "meta": {"url": u, "title": u, "success": True,
                                                               "retrieval": "fetch", "error": "", "alt_pages": []},
                    "blob": _blob(tape, text.encode())})
    raw_url = "https://www.federalregister.gov/documents/full_text/text/2024/05/03/2024-0001.txt"
    trade = {"results": [{"html_url": record, "raw_text_url": raw_url, "type": "Notice", "publication_date": "2024-05-03",
                          "title": "Order", "agencies": [{"slug": "industry-and-security-bureau"}]}]}
    trade_key = ("https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D=%22Acme%20Widget%20Ltd%22"
                 "&conditions%5Bagencies%5D%5B%5D=industry-and-security-bureau&conditions%5Bagencies%5D%5B%5D="
                 "foreign-assets-control-office&per_page=3&order=newest&fields%5B%5D=html_url&fields%5B%5D=raw_text_url"
                 "&fields%5B%5D=type&fields%5B%5D=publication_date&fields%5B%5D=title&fields%5B%5D=agencies")
    idx.append({"kind": "get", "key": trade_key, "t": 2.5, "meta": {}, "blob": _blob(tape, json.dumps(trade).encode())})
    idx.append({"kind": "get", "key": raw_url, "t": 3.0, "meta": {}, "blob": _blob(tape, rec_text)})
    with open(os.path.join(tape, "index.jsonl"), "w") as fh:
        fh.write("\n".join(json.dumps(e) for e in idx) + "\n")

    def claim(cid, subq, url, text, quote, status="reported", tier=2):
        return {"id": cid, "subq": subq, "claim": text, "subject": "Acme Widget Ltd", "quote": quote, "url": url,
                "title": "", "tier": tier, "status": status, "attribution": "", "date": "", "originator": "",
                "origins": [], "repeats": 1, "corroborated_by": 1, "also": [], "found_at": 0.0}
    ledger = [claim("C1", 0, "https://news.example/a", "Acme Widget Ltd shipped 40 units to Ruritania.",
                    "Acme Widget Ltd shipped 40 units to Ruritania"),
              claim("C2", 0, record, "Acme Widget Ltd was denied export privileges.",
                    "Order denying export privileges of Acme Widget Ltd.", "documented", 1),
              claim("C3", 1, "https://gov.example/b", "The ministry fined Acme Widget Ltd 2 million euros.",
                    "The ministry fined Acme Widget Ltd 2 million euros", "documented", 1),
              claim("C4", 1, "https://gov.example/b", "A quote that is not on the page.", "not on the page at all")]
    for c in ledger:
        c["origins"] = [c["url"].split("/")[2].split(".")[0]]
    run = {"query": Q, "started_at": 1714000000.0, "ledger": ledger,
           "pages": ["https://news.example/a", "https://blog.example/c", "https://gov.example/b", record]
                    + (["https://missing.example/d"] if missing else []),
           "step_log": [{"item": 0, "start": 5.0, "secs": 100.0}, {"item": 1, "start": 105.0, "secs": 80.0}],
           "stats": {"Spare reads": 0}, "pages_not_started": 0,
           "plan_log": {"scope": [{"n": 1, "premise": "Acme Widget exported to Ruritania.",
                                   "subquestions": ["Was Acme fined?"], "parties": ["Acme Widget Ltd"]}],
                        "queries": [{"subq": "Acme Widget exported to Ruritania.", "n": 1,
                                     "out": ["acme widget export"]},
                                    {"subq": "Was Acme fined?", "n": 1, "out": ["acme fine ministry"]}],
                        "leads": []},
           "lead_rounds": []}
    run_path = os.path.join(tmp, "investigation-run1-20240425.json")
    with open(run_path, "w") as fh:
        json.dump(run, fh)
    return run_path, tape


def do_run(tmp, out, from_stage="gather", extractor=None, concurrency=3, missing=False, cfg=None, **run_kw):
    run_path, tape_dir = make_case(tmp, missing) if not os.path.exists(os.path.join(tmp, "tape-run1")) else (
        os.path.join(tmp, "investigation-run1-20240425.json"), os.path.join(tmp, "tape-run1"))
    src = json.load(open(run_path))
    tape = TapeTransport(os.path.join(tape_dir, "index.jsonl"), tmp)
    clock = Clock(virtual=True)
    ctx = RunContext(config=Config(extraction_concurrency=concurrency, **(cfg or {})), clock=clock,
                     progress=Progress(os.path.join(out, "progress.jsonl"), clock))
    import datetime
    day = datetime.date(2024, 4, 25)
    ledger = io014.load_run(run_path).ledger
    g = replay.gatherer(src, ledger, ctx, tape, Records(tape, "", day, clock), day=day)   # no SEC contact: no EDGAR
    if extractor is not None:
        g.extractor = extractor(ledger)
    return pipeline.run(Q, out, ctx, transport=tape, gatherer=g, model=StubModel(), day=day, from_stage=from_stage,
                        sources={"run_json_sha256": "x", "tape_index_sha256": tape.index_sha256}, **run_kw)


def checkpoints(out):
    return {n: open(runfmt.path(out, n), "rb").read() for n in ("gather", "claims", "analysis", "report", "report.md")}


def test_end_to_end_replay(tmp_path):
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out)
    assert rec["tape"]["misses"] == {}
    led = runfmt.read_json(out, "claims")
    assert [(c["id"], c["url"]) for c in led["ledger"]] == [
        ("C1", "https://news.example/a"), ("C2", "https://www.federalregister.gov/documents/2024/05/03/2024-0001/"
                                                 "order-acme/"), ("C3", "https://gov.example/b")]   # the run's order
    assert led["counters"]["dropped_quotes"] == 1                                   # C4: its quote is not on the page
    g = runfmt.read_json(out, "gather")
    assert set(g["pages"]) == set(json.load(open(tmp_path / "investigation-run1-20240425.json"))["pages"])
    md = open(runfmt.path(out, "report.md")).read()
    assert md.startswith(f"# Investigation: {Q}\n") and "## Sources" in md and "[C3]" in md
    assert "## Premise check\n*Acme Widget exported to Ruritania.*\n" in md and "## 1. Was Acme fined?" in md


def test_same_inputs_same_files_and_resume(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    do_run(str(tmp_path), a)
    do_run(str(tmp_path), b)
    assert checkpoints(a) == checkpoints(b)
    first = checkpoints(a)
    for stage in ("claims", "report"):
        do_run(str(tmp_path), a, from_stage=stage)
        assert checkpoints(a) == first


def test_resume_needs_earlier_checkpoints(tmp_path):
    with pytest.raises(FileNotFoundError):
        do_run(str(tmp_path), str(tmp_path / "empty"), from_stage="claims")


class SlowShuffled(replay.LedgerReplay):
    def extract(self, *a, **k):
        time.sleep(random.random() / 50)
        return super().extract(*a, **k)


def test_order_survives_concurrency(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    do_run(str(tmp_path), a, concurrency=1)
    for _ in range(3):
        do_run(str(tmp_path), b, extractor=SlowShuffled, concurrency=3)
        assert checkpoints(a) == checkpoints(b)


def test_replay_never_opens_a_socket(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used during a replay")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out, missing=True)          # one page the tape does not hold
    assert rec["tape"]["misses"] == {"fetch": 1}
    assert rec["tape"]["missed"] == [["fetch", "https://missing.example/d"]]
    assert rec["status"] == "stopped" and rec["stopped_because"][0].startswith("tape misses")
    assert not runfmt.has(out, "gather") and not runfmt.has(out, "report")     # nothing a resume would trust
    g = runfmt.read_json(out, "gather.partial")
    assert "https://missing.example/d" in g["fetch_failed"]
    assert any(e["event"] == "page" and e["url"] == "https://missing.example/d" and e["error"] == "not on the web tape"
               for e in watch.events(out))
    assert any("tape misses" in t for t in watch.tripwires(watch.events(out), Config()))


def test_progress_time_follows_the_replayed_run(tmp_path):
    out = str(tmp_path / "run")
    do_run(str(tmp_path), out)
    ends = [e for e in watch.events(out) if e["event"] == "item_end"]
    assert [e["t"] for e in ends] == [105.0, 185.0]
    starts = [e["t"] for e in watch.events(out) if e["event"] == "item_start"]
    assert starts == [5.0, 105.0]


def test_newer_format_refused_and_atomic_write(tmp_path, monkeypatch):
    d = str(tmp_path)
    runfmt.write_json(d, "x", {"a": 1})
    with open(runfmt.path(d, "x")) as fh:
        assert json.load(fh)["format_version"] == runfmt.FORMAT_VERSION
    with open(runfmt.path(d, "y"), "w") as fh:
        json.dump({"format_version": runfmt.FORMAT_VERSION + 1}, fh)
    with pytest.raises(runfmt.FormatError):
        runfmt.read_json(d, "y")

    def boom(*a):
        raise OSError("disk full")
    monkeypatch.setattr(runfmt.os, "replace", boom)
    with pytest.raises(OSError):
        runfmt.write_json(d, "x", {"a": 2})
    assert json.load(open(runfmt.path(d, "x")))["a"] == 1
    assert not glob.glob(os.path.join(d, ".*.tmp"))                # no half-written file left


def test_record_says_what_ran_and_holds_no_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "marker" + "-4242-" + "value")
    out = str(tmp_path / "run")
    do_run(str(tmp_path), out)
    rec = runfmt.read_json(out, "record")
    assert set(rec["code"]) - {"version"} == {"commit", "clean"} and rec["model"] == "stub"      # the package's version where there is no git
    assert rec["sources"]["tape_index_sha256"] and rec["prompts"]["section"]
    assert set(rec["stage_seconds"]) == {"gather", "claims", "analysis", "report"} and rec["status"] == "done"
    for name in os.listdir(out):
        assert "marker-4242-value" not in open(os.path.join(out, name), errors="replace").read()


def test_progress_and_tripwires(tmp_path):
    out = str(tmp_path / "run")
    do_run(str(tmp_path), out)
    ev = watch.events(out)
    kinds = {e["event"] for e in ev}
    assert {"stage_start", "item_start", "search", "page", "extracted", "item_end", "stage_end"} <= kinds
    assert watch.tripwires(ev, Config()) == []
    assert "tripwires: none" in watch.report(out, Config())
    bad = [{"t": 0, "event": "search", "item": 1, "hits": 0}] + [
        {"t": 0, "event": "page", "item": 1, "url": f"u{r}", "ok": True, "error": ""} for r in range(6)] + [
        {"t": 0, "event": "extracted", "item": 1, "url": f"u{r}", "claims": 0} for r in range(6)] + [
        {"t": 0, "event": "model", "error": "HTTP 503"}] * 3 + [
        {"t": 0, "event": "page", "item": 2, "url": "x", "ok": False, "error": "not on the web tape"}]
    trips = watch.tripwires(bad, Config())
    assert any("no search hits" in t for t in trips) and any("first 6 pages" in t for t in trips)
    assert any("3 model errors" in t for t in trips) and any("tape misses" in t for t in trips)


def test_no_earlier_program_code_imported():
    here = os.path.join(os.path.dirname(__file__), "..", "groundswell")
    for p in glob.glob(os.path.join(here, "*.py")):
        src = open(p, encoding="utf-8").read()
        assert "from src" not in src and "import src" not in src and "services.search" not in src, p


STAGES = ("context", "transport", "model", "plan", "gatherer", "replay", "claims", "pipeline", "runfmt", "types",
          "watch")


def test_stage_code_reads_no_environment_or_flags():
    here = os.path.join(os.path.dirname(__file__), "..", "groundswell")
    for name in STAGES:
        src = open(os.path.join(here, name + ".py")).read()
        assert "os.environ.get" not in src and "os.environ[" not in src and "getenv(" not in src, name
        assert "ODB" + "_" not in src and "ODYSSEUS" + "_" not in src, name
        assert "time.time()" not in src, name

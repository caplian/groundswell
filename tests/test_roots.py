"""The roots: tripwires stop a run with their reason, the search floor refuses a gather, nothing a resume
would trust is left behind, the record says what ran (model server, keys present/absent, tables) and refuses
uncommitted code when asked, and the report says when searching was degraded."""
import os

import pytest

from investigator import analysis, pipeline, runfmt, watch
from investigator.context import Clock, Config, Progress, RunContext
from investigator.search import QueryTrace, SearchHealth
from tests.test_skeleton import do_run


def test_a_dead_search_stops_the_run_with_its_reason(tmp_path, monkeypatch):
    from investigator.transport import TapeTransport
    monkeypatch.setattr(TapeTransport, "search", lambda self, q, count=10: [])
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out)
    assert rec["status"] == "stopped" and "no search hits on the first item" in rec["stopped_because"][0]
    assert not runfmt.has(out, "gather") and runfmt.has(out, "gather.partial") and not runfmt.has(out, "report")
    assert any(e["event"] == "stopped" for e in watch.events(out))


def test_the_floor_refuses_a_thin_gather(tmp_path):
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out, cfg={"search_floor": 1.01})          # every search had hits: share 1.0
    assert rec["status"] == "refused" and rec["stopped_because"][0].startswith("search below the floor: 100%")
    assert rec["search_share"] == 1.0 and not runfmt.has(out, "claims")


def test_tripwires_stop_in_process():
    ctx = RunContext(config=Config(), clock=Clock(virtual=True), progress=Progress(None, Clock(virtual=True)))
    watch.attach(ctx)
    for _ in range(2):
        ctx.progress.emit("model", error="HTTP 503", chars=0)
    assert not ctx.cancelled
    ctx.progress.emit("model", error="", chars=0)
    assert ctx.cancelled and ctx.stopped == ["3 model errors or empty replies in a row"]


def test_dead_search_needs_ten_searches_and_half_or_less():
    cfg = Config()
    ev = [{"event": "search", "item": 1, "hits": 10 if i % 2 else 0} for i in range(10)]
    assert any(t.startswith("dead search: 5 of the first 10") for t in watch.tripwires(ev, cfg))
    ev = [{"event": "search", "item": 1, "hits": 0 if i < 4 else 10} for i in range(10)]
    assert not any(t.startswith("dead search") for t in watch.tripwires(ev, cfg))


def test_record_says_what_ran(tmp_path, monkeypatch):
    monkeypatch.setenv("EXA_API_KEY", "exa-secret-value-123")
    from investigator.__main__ import keys_present
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out, keys=keys_present(), model_info={"build": "b7000", "context": 65536})
    on_disk = open(runfmt.path(out, "record")).read()
    assert rec["keys"]["EXA_API_KEY"] is True and "exa-secret-value-123" not in on_disk
    assert rec["model_info"] == {"build": "b7000", "context": 65536} and len(rec["tables"]["countries"]) == 16
    assert rec["status"] == "done" and rec["stopped_because"] == [] and rec["tape_mode"] == "replay"


def test_uncommitted_code_is_refused_when_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_git", lambda: {"commit": "abc", "clean": False})
    with pytest.raises(pipeline.DirtyTree):
        do_run(str(tmp_path), str(tmp_path / "run"), require_clean=True)
    assert do_run(str(tmp_path), str(tmp_path / "run2"))["code"]["clean"] is False   # recorded when allowed


def test_report_note_says_search_was_degraded():
    h = SearchHealth(expected=("braveapi",))
    for _ in range(10):
        t = QueryTrace("q", engines={"bing": 10}, unresponsive=["braveapi"], why={"braveapi": "Suspended: access denied"})
        t.hits = 10
        h.add(t)
    note = analysis.search_note(h.note_health())
    assert "results came from: bing 100" in note and "braveapi: Suspended: access denied x10" in note
    assert "Searching was degraded: braveapi silent in 10/10 searches (Suspended: access denied)." in note


def test_live_tripwires_agree_with_the_log_reader():
    """After any sequence of events, the in-process check names exactly what the log reader names."""
    import random
    rnd = random.Random(7)
    for _ in range(200):
        cfg, ev, live = Config(), [], watch.Live(Config())
        for i in range(rnd.randint(5, 60)):
            k = rnd.choice(["search", "page", "extracted", "model"])
            item = rnd.randint(0, 3)
            e = {"event": k, "item": item, "url": f"u{rnd.randint(0, 9)}"}
            if k == "search":
                e["hits"] = rnd.choice([0, 0, 10])
            elif k == "page":
                e.update(ok=rnd.random() > .2, error=rnd.choice(["", "", "not on the web tape"]))
            elif k == "extracted":
                e["claims"] = rnd.choice([0, 0, 2])
            else:
                e.update(error=rnd.choice(["", "HTTP 503"]), chars=rnd.choice([0, 50]))
            ev.append(e)
            live.add(e)
        assert set(live.current()) == set(watch.tripwires(ev, cfg)), ev


def test_failing_model_server_trips_the_run_through_the_client():
    import httpx
    from investigator import llm
    ctx = RunContext(config=Config(), clock=Clock(virtual=True), progress=Progress(None, Clock(virtual=True)))
    watch.attach(ctx)
    c = llm.LLMClient("http://m:1", "m", context=65536, sleep=lambda s: None, progress=ctx.progress,
                      transport=httpx.MockTransport(lambda r: httpx.Response(500, text="down")))
    for _ in range(3):
        with pytest.raises(llm.ModelError):
            c.chat("extract", [{"role": "user", "content": "q"}])
    assert ctx.stopped == ["3 model errors or empty replies in a row"]
    assert [e["error"] for e in ctx.progress.log] == ["HTTP 500"] * 3


def test_concurrent_events_keep_the_tripwires_exact():
    import random
    import threading
    for seed in range(20):
        ctx = RunContext(config=Config(), clock=Clock(virtual=True), progress=Progress(None, Clock(virtual=True)))
        live = watch.Live(ctx.config)
        ctx.progress.listeners.append(live.add)

        def worker(k):
            rnd = random.Random(seed * 100 + k)
            for i in range(60):
                kind = rnd.choice(["search", "page", "extracted", "model"])
                f = {"item": rnd.randint(0, 3), "url": f"u{rnd.randint(0, 9)}"}
                if kind == "search":
                    f["hits"] = rnd.choice([0, 10])
                elif kind == "page":
                    f.update(ok=True, error=rnd.choice(["", "not on the web tape"]))
                elif kind == "extracted":
                    f["claims"] = rnd.choice([0, 2])
                else:
                    f.update(error=rnd.choice(["", "HTTP 503"]), chars=rnd.choice([0, 50]))
                ctx.progress.emit(kind, **f)
        ts = [threading.Thread(target=worker, args=(k,)) for k in range(3)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(ctx.progress.log) == 180
        assert set(live.current()) == set(watch.tripwires(ctx.progress.log, ctx.config))


def test_a_stop_during_analysis_ends_the_run_without_a_report(tmp_path, monkeypatch):
    real = pipeline.stage_analysis

    def failing_analysis(g, model, **kw):
        out = real(g, model, **kw)
        for _ in range(3):
            CTX[0].progress.emit("model", error="HTTP 500", chars=0)
        return out
    CTX = []
    orig_attach = watch.attach
    monkeypatch.setattr(watch, "attach", lambda ctx: (CTX.append(ctx), orig_attach(ctx)))
    monkeypatch.setattr(pipeline, "stage_analysis", failing_analysis)
    out = str(tmp_path / "run")
    rec = do_run(str(tmp_path), out)
    assert rec["status"] == "stopped" and rec["stopped_because"] == ["3 model errors or empty replies in a row"]
    assert runfmt.has(out, "analysis.partial") and not runfmt.has(out, "analysis")
    assert not runfmt.has(out, "report") and not os.path.exists(runfmt.path(out, "report.md"))


def test_zero_claims_waits_until_the_six_pages_are_read():
    """Pages are fetched first and read later: six fetched pages with no extraction yet are not "zero claims"
    (this fired on every real replay before)."""
    live, ev = watch.Live(Config()), []
    for i in range(6):
        e = {"event": "page", "item": 0, "url": f"u{i}", "ok": True, "error": ""}
        ev.append(e)
        assert live.add(e) == []
    assert watch.tripwires(ev, Config()) == []
    for i in range(6):
        e = {"event": "extracted", "item": 0, "url": f"u{i}", "claims": 2 if i == 5 else 0}
        ev.append(e)
        assert live.add(e) == []
    assert watch.tripwires(ev, Config()) == []
    live, ev = watch.Live(Config()), []
    for i in range(6):
        for e in ({"event": "page", "item": 0, "url": f"u{i}", "ok": True, "error": ""},
                  {"event": "extracted", "item": 0, "url": f"u{i}", "claims": 0}):
            ev.append(e)
            fired = live.add(e)
    assert fired == ["zero claims kept from the first 6 pages read"] == watch.tripwires(ev, Config())


def test_pages_not_read_do_not_count_among_the_six():
    """Six pages fetched but skipped (date window, namesake, failed reading), then six read with claims: no stop."""
    live, ev = watch.Live(Config()), []
    for i in range(6):
        ev.append({"event": "extracted", "item": 0, "url": f"old{i}", "claims": 0, "read": False})
    for i in range(6):
        ev.append({"event": "extracted", "item": 0, "url": f"u{i}", "claims": 1})
    assert all(live.add(e) == [] for e in ev) and watch.tripwires(ev, Config()) == []

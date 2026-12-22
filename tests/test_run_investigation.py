"""The public entry point on a scripted model and a fake web (zero GPU): every stage runs on our own planning,
extraction, analysis and writing; a run is recorded to a tape and replayed from it with the saved plan (a decision
run); cancel, the caller's progress callback, the GPU lock and the preflight."""
from __future__ import annotations

import datetime
import json
import threading

import pytest

from groundswell import gpulock, pipeline
from groundswell.context import Config
from groundswell.model import StubModel
from groundswell.tape import RecordingTransport, TapeWriter
from groundswell.transport import TapeTransport, TransportError
from groundswell.types import Page, SearchHit

DAY = datetime.date(2026, 3, 10)
SUBQ = "Did Acme pay a fine?"
QUOTE = "Acme paid a fine of $5 million to the regulator on 2 March 2026."


class FakeWeb:
    def __init__(self):
        self.last_search = {"providers": ["searxng"], "error": ""}

    def search(self, query, count=10):
        return [SearchHit(url=f"https://news{i}.example/acme-fine", title=f"Acme fine {i}", snippet="Acme fine",
                          engines=("bing",), published_date="2026-03-03") for i in range(3)]

    def fetch(self, url):
        return Page(url=url, success=True, title="Acme fine", content=f"Report. {QUOTE} The regulator confirmed it.")

    def get(self, url, timeout=25, max_bytes=8_000_000):
        raise TransportError(url, 404, "HTTP 404")


def scripted():
    """A model for every kind the run asks: the planner, the page reader, the analysis and the writer."""
    def extract(m, s):
        return {"claims": [{"claim": "Acme paid a fine of $5 million on 2 March 2026.", "quote": QUOTE,
                            "subject": "Acme", "date": "2026-03-02", "attribution": "", "status": "reported",
                            "originator": "the regulator"}]}
    model = StubModel({"scope": lambda m, s: {"premise": "", "subquestions": [SUBQ], "parties": ["Acme"]},
                       "queries": lambda m, s: ["Acme fine regulator"],
                       "leads": lambda m, s: {"leads": [], "records_for": [], "people_for": []},
                       "extract": extract})
    return model


def go(tmp_path, name, web, tape_mode, **kw):
    kw.setdefault("gpu_lock", False)
    return pipeline.run_investigation("Did Acme pay a fine?", kw.pop("cfg", None) or Config(max_time=600), out=str(tmp_path / name),
                                      model=kw.pop("model", None) or scripted(), web=web, tape_mode=tape_mode,
                                      day=DAY, live_records=False, require_clean=False, **kw)


def test_live_run_writes_a_report_from_its_own_reading(tmp_path):
    model, events = scripted(), []
    r = go(tmp_path, "o", FakeWeb(), "live", model=model, on_progress=events.append)
    assert r.status == "done", r.stopped_because
    assert "Acme paid a fine" in open(r.report_path).read()
    assert {"scope", "queries", "extract", "section", "cross"} <= set(model.calls)
    assert r.record["plan"] == {"source": "model"} and r.record["tape_mode"] == "live"
    assert {"stage_start", "stage_end"} <= {e["event"] for e in events}


def test_a_run_can_end_at_the_gathering(tmp_path):
    model = scripted()
    r = go(tmp_path, "o", FakeWeb(), "live", model=model, to_stage="gather")
    assert r.status == "done" and r.record["to_stage"] == "gather" and not r.report_path
    assert (tmp_path / "o" / "gather.json").exists() and not (tmp_path / "o" / "report.md").exists()
    assert not {"section", "cross"} & set(model.calls)


def test_recorded_run_replays_as_a_decision_run_with_its_plan(tmp_path):
    rec = RecordingTransport(FakeWeb(), TapeWriter(str(tmp_path / "tape")))
    first = go(tmp_path, "rec", rec, "record")
    assert first.status == "done"
    plan_log = {"scope": [{"premise": "", "subquestions": [SUBQ], "parties": ["Acme"]}],
                "queries": [{"subq": SUBQ, "n": 1, "out": ["Acme fine regulator"]}, {"subq": SUBQ, "n": 2, "out": []}],
                "leads": []}
    tape = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
    started = ["https://news0.example/acme-fine"]           # the saved run started one of the three pages it found
    schedule = {"pages": started, "step_log": [{"item": 0, "start": 0.0, "secs": 60.0, "claims": 1, "pages": 1}],
                "plan_log": plan_log, "lead_rounds": [], "ledger": [], "stats": {"Spare reads": 0}}
    again = go(tmp_path, "dec", tape, "replay", plan_log=plan_log, schedule=schedule)
    assert again.status == "done", again.stopped_because
    read = [json.loads(l)["url"] for l in open(tmp_path / "dec" / "progress.jsonl") if '"page_start"' in l]
    assert read == started                                  # the same evidence as the saved run, nothing more
    plan = again.record["plan"]
    assert plan["source"] == "plan_log" and plan["asked"] >= 1, plan
    assert plan["missing"] == [], plan
    assert "timing" in again.record and again.record["void"] == [] and again.record["tape"]["misses"] == {}
    assert json.load(open(tmp_path / "dec" / "record.json"))["void"] == again.record["void"]


def test_void_when_a_kind_misses_too_often():
    rec = {"tape": {"calls": {"search": 10, "fetch": 100}, "misses": {"fetch": 6}}, "plan": {"asked": 18, "missing": [["queries", "Q", 2]]}}
    out = pipeline.void_reasons(rec, 0.05)
    assert out == ["tape misses 6/100 on fetch (limit 5%)"]           # a second round is reported, never void
    assert pipeline.void_reasons({"plan": {"asked": 18, "missing": [["queries", "Q", 1], ["leads", 1]]}}, 0.05) == [
        "planning calls that shape the run not in the plan log: 2 (queries, leads)"]
    assert pipeline.void_reasons({"tape": {"calls": {"get": 40}, "misses": {"get": 2}}}, 0.05) == []


def test_cancel_stops_the_run_and_says_why(tmp_path):
    cancel = threading.Event()
    cancel.set()
    r = go(tmp_path, "o", FakeWeb(), "live", cancel=cancel)
    assert r.status == "stopped" and "cancelled" in r.stopped_because and r.report_path == ""


def test_stop_during_the_report_stage_writes_no_more_sections(tmp_path):
    model = scripted()
    base = model.chat
    stop = threading.Event()

    def chat(kind, messages, schema=None, **fields):
        if kind == "section":
            stop.set()                        # the caller cancels while the first section is being written
            import time
            time.sleep(0.6)                   # past the cancel bridge's poll
        return base(kind, messages, schema, **fields)
    model.chat = chat
    r = go(tmp_path, "o", FakeWeb(), "live", model=model, cancel=stop)
    assert r.status == "stopped" and "cancelled" in r.stopped_because
    assert model.calls.count("section") == 1 and "cross" not in model.calls
    assert (tmp_path / "o" / "report.partial.md").exists()


def test_a_failing_progress_callback_never_breaks_the_run(tmp_path):
    def bad(event):
        raise ValueError("boom")
    r = go(tmp_path, "o", FakeWeb(), "live", on_progress=bad)
    assert r.status == "done" and r.record["on_progress_errors"][0] == "ValueError: boom"


def test_lock_is_released_and_preflight_runs_under_it(tmp_path):
    path = str(tmp_path / "gpu.lock")
    seen = []

    def preflight():
        with pytest.raises(gpulock.LockUnavailable):      # held by this run while the checks run
            _try(path)
        seen.append(1)
        return {"ok": True, "checks": []}
    r = go(tmp_path, "o", FakeWeb(), "live", gpu_lock=True, preflight=preflight, lock_path=path)
    assert r.status == "done" and seen == [1] and r.record["preflight"]["ok"] is True
    with gpulock.held(path):                             # free again after the run
        pass


def _try(path):
    with gpulock.held(path):
        pass


def test_a_failed_preflight_refuses_the_run(tmp_path):
    r = go(tmp_path, "o", FakeWeb(), "live", preflight=lambda: {"ok": False, "checks": [{"name": "vram", "ok": False}]})
    assert r.status == "refused" and r.stopped_because == ["preflight failed"]
    rec = json.load(open(tmp_path / "o" / "record.json"))
    assert rec["preflight"]["ok"] is False and (rec["code"]["commit"] or rec["code"]["version"]) and rec["config"]["max_time"] == 600


def test_a_saved_plan_needs_a_replay_tape(tmp_path):
    with pytest.raises(ValueError):
        go(tmp_path, "o", FakeWeb(), "fill", plan_log={"scope": [{"premise": "", "subquestions": [SUBQ], "parties": []}]})
    with pytest.raises(ValueError):                         # a saved plan without the saved run's schedule
        go(tmp_path, "p", FakeWeb(), "replay", plan_log={"scope": [{"premise": "", "subquestions": [SUBQ], "parties": []}]})


def test_command_refusals(tmp_path, monkeypatch, capsys):
    from groundswell.__main__ import main
    base = ["investigate", "--out", str(tmp_path / "o"), "--model", "http://127.0.0.1:9", "--model-name", "m"]
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    assert main(base + ["q", "--plan-from", "x.json"]) == 1                       # a saved plan needs a replay tape
    assert main(base + ["q", "--tape-mode", "fill", "--tape", "t", "--plan-from", "x.json"]) == 1
    assert main(base + ["q", "--search-reserve", "reserve", "--tape-mode", "replay", "--tape", "t"]) == 1
    assert main(base + ["q", "--search-reserve", "reserve", "--searx", "http://127.0.0.1:9"]) == 1   # no key
    assert main(base + ["q", "--search-reserve", "first", "--tape-mode", "replay", "--tape", "t"]) == 1
    assert main(base + ["q", "--search-reserve", "first", "--searx", "http://127.0.0.1:9"]) == 1     # no key
    assert main(base + ["q"]) == 1                                                 # live web needs --searx
    err = capsys.readouterr().err
    assert "needs --tape-mode replay" in err and "replays never reach it" in err and "needs its key" in err


def test_reserve_key_from_file_never_printed(tmp_path, monkeypatch):
    from groundswell.__main__ import _reserve_key
    import types
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    f = tmp_path / "k.env"
    f.write_text("# keys\nOTHER=1\nEXA_API_KEY='abc123'\n")
    assert _reserve_key(types.SimpleNamespace(reserve_key_file=str(f))) == "abc123"


def test_command_runs_a_decision_run_end_to_end(tmp_path, monkeypatch, capsys):
    """The whole `investigate --plan-from` command, with only the model client scripted."""
    from groundswell import __main__ as cli
    first = go(tmp_path, "rec", RecordingTransport(FakeWeb(), TapeWriter(str(tmp_path / "tape"))), "record",
               sec_contact=cli.REPLAY_CONTACT)
    assert first.status == "done"
    plan_log = {"scope": [{"premise": "", "subquestions": [SUBQ], "parties": ["Acme"]}],
                "queries": [{"subq": SUBQ, "n": 1, "out": ["Acme fine regulator"]}, {"subq": SUBQ, "n": 2, "out": []}],
                "leads": []}
    saved = tmp_path / "investigation-run99-20260310.json"
    saved.write_text(json.dumps({
        "query": "Did Acme pay a fine?", "run_date": "2026-03-10", "result": "", "ledger": [], "plan_log": plan_log,
        "pages": ["https://news0.example/acme-fine"], "lead_rounds": [], "stats": {"Spare reads": 0},
        "screening": {"list_version": "x:1"}, "step_log": [{"item": 0, "start": 0.0, "secs": 60.0, "claims": 1, "pages": 1}]}))
    made = {}

    def client(url, name, **kw):
        made.update(kw)
        model = scripted()
        model.context, model.progress = 65536, None
        return model
    monkeypatch.setattr(cli, "LLMClient", client)
    monkeypatch.setattr(gpulock, "PATH", str(tmp_path / "gpu.lock"))
    monkeypatch.setattr(gpulock, "user_path", lambda: str(tmp_path / "user.lock"))
    out = tmp_path / "dec"
    args = ["investigate", "--plan-from", str(saved), "--tape-mode", "replay", "--tape", str(tmp_path / "tape"),
            "--out", str(out), "--model", "http://127.0.0.1:9", "--model-name", "m", "--lists", str(tmp_path / "none"),
            "--skip-preflight", "--allow-dirty"]
    seen = []
    real = pipeline.run_investigation

    def spy(*x, **kw):
        seen.append(kw)
        return real(*x, **kw)
    monkeypatch.setattr(pipeline, "run_investigation", spy)
    monkeypatch.setattr(cli.ListStore, "load_pinned", lambda self, rec: None if seen.append("pinned") else None)
    assert cli.main(args) == 0, capsys.readouterr().err
    assert seen[0] == "pinned" and seen[1]["sec_contact"] == cli.REPLAY_CONTACT and "purpose" not in seen[1]["sources"]
    rec = json.load(open(out / "record.json"))
    assert rec["status"] == "done" and rec["day"] == "2026-03-10" and rec["void"] == []
    assert rec["coverage"] == {"saved_pages": 1, "not_started": [], "lead_rounds_equal": True,
                               "refused": rec["coverage"]["refused"]} and rec["coverage"]["refused"]
    assert rec["sources"]["gpu_lock_files"] == f"{tmp_path / 'user.lock'}, {tmp_path / 'gpu.lock'}"
    assert {"run_json_sha256", "tape_index_sha256"} <= set(rec["sources"]) and rec["preflight"]["skipped"] is True
    assert made["concurrency"] == 1 and made["store"].path == str(out / "calls.jsonl")
    assert "Acme paid a fine" in (out / "report.md").read_text()
    assert cli.main(args + ["--max-time", "600"]) == 1                       # its schedule is the saved run's
    assert cli.main(args[:1] + ["Another question?"] + args[1:]) == 1        # not the saved run's question


def test_a_purpose_changes_nothing_but_the_record(tmp_path, monkeypatch, capsys):
    """A live run with --purpose still needs a question and still gets its SEC contact and newest lists."""
    from groundswell import __main__ as cli
    got = {}

    def stop(query, cfg, **kw):
        got.update(kw, max_time=cfg.max_time)
        return pipeline.RunResult(kw["out"], "done", [], "", {})
    monkeypatch.setattr(pipeline, "run_investigation", stop)
    monkeypatch.setattr(cli, "LLMClient", lambda url, name, **kw: type("M", (), {"context": 1})())
    monkeypatch.setattr(cli.ListStore, "latest", lambda self: ["newest"])
    monkeypatch.setattr(cli, "screening_load", lambda paths: paths)
    monkeypatch.setenv("SEC_CONTACT", "a declared contact")
    args = ["--out", str(tmp_path / "o"), "--model", "http://127.0.0.1:9", "--model-name", "m", "--searx",
            "http://127.0.0.1:9", "--purpose", "live", "--max-time", "600"]
    assert cli.main(["investigate"] + args) == 1 and "no question" in capsys.readouterr().err
    assert cli.main(["investigate", "Q?"] + args) == 0
    assert got["sec_contact"] == "a declared contact" and got["screen_list"] == ["newest"]
    assert got["sources"]["purpose"] == "live" and got["max_time"] == 600
    assert cli.main(["investigate", "Q?"] + args[:-4] + ["--purpose", "decision"]) == 1
    assert cli.main(["investigate", "Q?"] + args[:-1] + ["-5"]) == 1


def test_two_runs_on_one_tape_write_the_same_files(tmp_path):
    """With several readers: pages merge in the order they were picked (test_gatherer shuffles how they finish)."""
    readers = Config(max_time=600)
    assert go(tmp_path, "rec", RecordingTransport(FakeWeb(), TapeWriter(str(tmp_path / "tape"))), "record").status == "done"
    for name in ("one", "two"):
        tape = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
        assert go(tmp_path, name, tape, "replay", cfg=readers).status == "done"
    def untimed(x):          # found_at is the second of the run a claim was found at: the clock's, not the tape's
        return {k: untimed(v) for k, v in x.items() if k != "found_at"} if isinstance(x, dict) else [untimed(v) for v in x] if isinstance(x, list) else x
    assert (tmp_path / "one" / "report.md").read_bytes() == (tmp_path / "two" / "report.md").read_bytes()
    for f in ("claims.json", "analysis.json"):
        one, two = (json.loads((tmp_path / name / f).read_text(encoding="utf-8")) for name in ("one", "two"))
        assert untimed(one) == untimed(two), f


def test_one_of_our_runs_is_replayed_from_its_own_folder(tmp_path, monkeypatch, capsys):
    """A recorded run keeps its plan log; `--plan-from <its folder>` reads the same pages and reaches the same claims."""
    from groundswell import __main__ as cli
    first = go(tmp_path, "rec", RecordingTransport(FakeWeb(), TapeWriter(str(tmp_path / "tape"))), "record")
    log = first.record["plan_log"]
    assert log["scope"][0]["subquestions"][0] == SUBQ and "what has happened since" in log["scope"][0]["subquestions"][1] and log["queries"][0] == {"subq": SUBQ, "n": 1, "out": ["Acme fine regulator"]}

    def client(url, name, **kw):
        model = scripted()
        model.context, model.progress = 65536, None
        return model
    monkeypatch.setattr(cli, "LLMClient", client)
    monkeypatch.setattr(gpulock, "PATH", str(tmp_path / "gpu.lock"))
    monkeypatch.setattr(gpulock, "user_path", lambda: str(tmp_path / "user.lock"))
    out = tmp_path / "dec"
    args = ["investigate", "--plan-from", str(tmp_path / "rec"), "--tape-mode", "replay", "--tape", str(tmp_path / "tape"),
            "--out", str(out), "--model", "http://127.0.0.1:9", "--model-name", "m", "--lists", str(tmp_path / "none"),
            "--skip-preflight", "--allow-dirty"]
    assert cli.main(args) == 0, capsys.readouterr().err
    a, b = (json.load(open(d / "gather.json")) for d in (tmp_path / "rec", out))
    rec = json.load(open(out / "record.json"))
    assert rec["void"] == [] and rec["day"] == "2026-03-10" and rec["coverage"]["not_started"] == []
    assert a["pages"] == b["pages"] and [c["claim"] for c in a["ledger"]] == [c["claim"] for c in b["ledger"]]
    args[2] = str(out)                                                     # a replay keeps no plan log of its own
    assert cli.main(args) == 1 and "no plan log" in capsys.readouterr().err


def test_our_runs_ask_a_court_case_its_own_questions(tmp_path):
    from groundswell import plan, plan_rules
    asked = []
    model = scripted()
    scope = model.answers["scope"]
    model.answers["scope"] = lambda m, s: asked.append(m[0]["content"]) or scope(m, s)
    go(tmp_path, "r", FakeWeb(), "live", model=model)
    assert "where each proceeding stands today" in asked[0] and "Did Acme pay a fine?" in asked[0]
    assert plan.scope_prompt().replace(plan.CASE_ANGLES, "") == plan_rules.SCOPE_PROMPT

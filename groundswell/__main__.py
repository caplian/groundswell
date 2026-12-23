"""Command line.

  groundswell check --model URL --model-name NAME [--exa-key-file FILE] [--searx URL]
  groundswell ui
  groundswell report "QUESTION" --out NEW_FOLDER
  groundswell write GATHERED_FOLDER OUT_FOLDER
  groundswell investigate | preflight | run | watch

`check` tests the model server and the search and saves the settings the others read. `report` goes from a question to a
report: the gathering, then the story writer; `ui` is a local page that starts it; `write` writes the report again from a
saved gathering. `investigate` runs the gathering and a longer writer with its own analysis; `preflight` runs the checks
before a run; `run --replay` replays a saved run with its web tape answering every outside call (never the network);
`watch` reads a run's progress log while it runs (or after) and prints the pace and any tripwire that applies so far."""
from __future__ import annotations

import sys

if sys.platform == "win32":             # output that goes to a file or to another program is UTF-8 there as it is on Linux
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None and not _stream.isatty():
            _stream.reconfigure(encoding="utf-8")

import argparse
import dataclasses
import shutil
import signal
import hashlib
import json
import os
import re
import time

import httpx

from groundswell import gpulock, io014, pipeline, replay, runfmt, settings
from groundswell.llm import NO_THINKING, WRITER_KINDS, CallStore, LLMClient, StoreReplay, call_timeout, server_kind
from groundswell.context import Clock, Config, Progress, RunContext
from groundswell.lists import ListMissing, ListStore
from groundswell.screening import load as screening_load
from groundswell.model import Routed, StubModel
from groundswell.records import Records
from groundswell.transport import TapeTransport
from groundswell.watch import report as watch_report


REPLAY_CONTACT = "replay-of-a-run-with-a-declared-contact"
# A replay's model replies are the claims the run kept: its drop counts start from those, not from the run's own replies
REPLAY_CLAIMS_BASIS = "the replayed run's kept claims (claims it dropped earlier are not replayed)"


KEY_NAMES = ("BRAVE_API_KEY", "EXA_API_KEY", "SEC_CONTACT")   # recorded as present/absent, never their values


def _left(out: str) -> int:
    """Lines of report.md that still read as process data (runfmt.process_lines): shown at the end of every run."""
    try:
        return len(runfmt.read_json(out, "report").get("process_lines_left") or [])
    except (OSError, ValueError, runfmt.FormatError):
        return 0


def keys_present(names=KEY_NAMES) -> dict:
    """Whether each named secret is set, never its value (run folders are read and shared outside git)."""
    return {n: bool(os.environ.get(n)) for n in sorted(names)}


def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def cmd_run(a) -> int:
    with open(a.replay, encoding="utf-8") as fh:
        src = json.load(fh)
    index = os.path.join(a.tape, "index.jsonl")
    tape = TapeTransport(index, os.path.dirname(os.path.abspath(a.tape)))
    clock = Clock(virtual=True)            # driven by the replayed run's item times (step_log)
    log = os.path.join(a.out, "progress.jsonl")
    if a.from_stage == "gather" and os.path.exists(log):
        os.replace(log, log + time.strftime(".%Y%m%d-%H%M%S.earlier"))
    ctx = RunContext(config=Config(stance_status=False, aside_first=False), clock=clock, progress=Progress(log, clock))
    run = io014.load_run(a.replay)
    day = io014.run_day(run)
    try:                                   # the lists the run screened against, as imported (scripts/import_lists.py)
        lst = ListStore(a.lists).load_pinned(src.get("screening") or {}) if src.get("screening") else None
    except ListMissing as e:
        print(f"screening off for this replay: {e}", file=sys.stderr)
        lst = None
    g = replay.gatherer(src, run.ledger, ctx, tape, Records(tape, REPLAY_CONTACT, day, clock), screen_list=lst,
                        day=day)
    mapping: dict = {}

    def ids():                             # the run's claim ids -> ours, once our claims are in (claims.json)
        if not mapping:
            mapping.update(replay.id_map(run.ledger, pipeline.load_ledger(a.out)))
        return mapping
    model, model_name, model_info = StubModel(replay.recorded_analysis(src, ids)), "stub", {}
    store_replay = None
    if a.writer_calls:                     # the writer's saved replies answer it (zero GPU): a call-store replay
        if a.writer or not a.writer_model or not a.writer_context:
            print("not starting: --writer-calls needs --writer-model and --writer-context, and no --writer",
                  file=sys.stderr)
            return 1
        store_replay = StoreReplay(a.writer_calls, a.writer_model, context=a.writer_context, progress=ctx.progress)
        model = Routed(store_replay, model, WRITER_KINDS)
        model_name = a.writer_model
        model_info = {"writer": {"model": a.writer_model, "context": a.writer_context, "call_store_replay": {
            "calls": a.writer_calls, "calls_sha256": _sha(a.writer_calls)}}}
    elif a.writer:
        if not a.writer_model:
            print("not starting: --writer needs --writer-model", file=sys.stderr)
            return 1
        try:
            gpulock.hold()                  # the whole run: no other GPU job beside it
        except gpulock.LockUnavailable as e:
            print(f"not starting: {e}", file=sys.stderr)
            return 1
        os.makedirs(a.out, exist_ok=True)
        client = LLMClient(a.writer, a.writer_model, store=CallStore(os.path.join(a.out, "calls.jsonl")),
                           progress=ctx.progress, kind=server_kind(a.writer))
        model = Routed(client, model, WRITER_KINDS)
        model_name = a.writer_model
        model_info = {"writer": {"model": a.writer_model, "context": client.context, "concurrency": 1,
                                 "timeouts": {k: call_timeout(k, t) for k, t in
                                              (("section", pipeline.SECTION_MAX_TOKENS),
                                                                ("borrowed", pipeline.BORROWED_MAX_TOKENS),
                                                                ("cross", pipeline.CROSS_MAX_TOKENS))}}}
    rec = pipeline.run(
        src["query"], a.out, ctx, transport=tape, gatherer=g, model=model,
        day=day, from_stage=a.from_stage, model_name=model_name, model_info=model_info,
        sources={"run_json_sha256": _sha(a.replay), "tape_index_sha256": _sha(index),
                 "claims_basis": REPLAY_CLAIMS_BASIS},
        sources_after=lambda: {"claims_mapped": len(mapping),
                               "claims_unmapped": sorted((c.id for c in run.ledger if c.id not in mapping),
                                                         key=lambda i: int(i[1:]))} if mapping else {},
        keys=keys_present(), require_clean=not a.allow_dirty)
    if rec["status"] != "done":
        print(f"run {rec['status']}: " + "; ".join(rec["stopped_because"]), file=sys.stderr)
    if store_replay is not None and store_replay.unused():
        print("call-store replay: saved calls never asked for: " + "; ".join(store_replay.unused()), file=sys.stderr)
        return 3
    print(json.dumps({"out": a.out, "status": rec["status"], "process_lines_left": _left(a.out),
                      "tape": {k: rec["tape"][k] for k in ("calls", "misses", "miss_share")},
                      "stage_seconds": rec["stage_seconds"]}, indent=1))
    return 0 if rec["status"] == "done" else 2


TRIED: dict = {}        # the model servers this process has tried with a request (preflight.compatible_checks): a report runs its checks twice
PAID_STORE = os.path.expanduser("~/.local/share/groundswell/paid-search.jsonl")


class NoKeyFile(Exception):
    """The key file named on the command line, or saved by `check`, cannot be read."""


def _reserve_key(a) -> str:
    """The reserve search's key: the environment, else the key file named on the command line (KEY=value lines or the
    bare key). Read only when the reserve is asked for; never printed or recorded."""
    key = os.environ.get("EXA_API_KEY", "").strip()
    if key or not a.reserve_key_file:
        return key
    try:
        fh = open(os.path.expanduser(a.reserve_key_file), encoding="utf-8")
    except OSError as e:
        raise NoKeyFile(f"the key file {a.reserve_key_file} cannot be read ({e.strerror}): give the file that holds the Exa key with --exa-key-file FILE") from None
    with fh:
        for line in fh:
            line = line.strip()
            if line.startswith("EXA_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line and "=" not in line and not line.startswith("#"):
                return line
    return ""


def probe_searcher(a):
    """The preflight's own searcher: the reserve off whatever the run asks (a probe never spends money) and its own
    health, so the probe search is not counted in the run's search figures."""
    from groundswell import search
    return search.build(Config(), a.searx, a.engines)


def run_config(a) -> Config:
    """The run's settings from the command line of `investigate`."""
    return Config(search_reserve=a.search_reserve, **({"results_used": 2 * Config.results_used} if a.search_reserve == "both" else {}),      # as many of each engine's
                  search_reserve_max_month_usd=a.search_month_usd,
                  **({"max_time": a.max_time} if a.max_time else {}),
                  **({"continuation_windows": a.continuation_windows} if a.continuation_windows is not None else {}),
                  **({"model_reads": True} if a.model_reads else {"model_reads": False} if a.short_reads else {}),
                  **({"outcomes": True} if getattr(a, "outcomes", False) else {}),
                  **({"line_quotes": True} if getattr(a, "line_quotes", False) else {}),
                  **({"outcome_rules": True} if getattr(a, "outcome_rules", False) else {}),
                  **({"provider_copies": False} if getattr(a, "no_copies", False) else {}))


def cmd_investigate(a) -> int:
    """A run on our own planning and reading. Decision runs (--plan-from): the saved run's question, day, screening
    lists, plan and declared-contact placeholder, over its tape only (replay), so both sides read the same web."""
    from groundswell import preflight as pf
    from groundswell import search
    from groundswell.fetch import LiveWeb
    from groundswell.paid_store import PaidStore
    from groundswell.tape import FillTransport, RecordingTransport, TapeWriter
    import datetime
    import threading
    cfg = run_config(a)
    if a.max_time < 0 or (a.max_time and a.plan_from):
        print("not starting: --max-time is a positive number of seconds, and not for --plan-from (a decision run "
              "follows the saved run's schedule, not a clock)", file=sys.stderr)
        return 1
    if a.from_stage != "gather":
        if not (a.plan_from and os.path.isdir(a.plan_from)):
            print("not starting: --from-stage needs --plan-from one of our run folders", file=sys.stderr)
            return 1
        if os.path.exists(a.out):
            print("not starting: --out exists (a later start copies the saved stages into a fresh folder)", file=sys.stderr)
            return 1
        os.makedirs(a.out)
        for stage in pipeline.ORDER[:pipeline.ORDER.index(a.from_stage)]:
            shutil.copyfile(os.path.join(a.plan_from, stage + ".json"), os.path.join(a.out, stage + ".json"))
    if a.purpose == "decision" and not a.plan_from:
        print("not starting: a decision run needs --plan-from", file=sys.stderr)
        return 1
    if a.plan_from and a.tape_mode != "replay":
        print("not starting: --plan-from replays a saved run over its tape: it needs --tape-mode replay", file=sys.stderr)
        return 1
    if a.tape_mode in ("replay", "fill") and not a.tape:
        print(f"not starting: --tape-mode {a.tape_mode} needs --tape", file=sys.stderr)
        return 1
    if a.search_reserve != "off" and a.tape_mode not in ("live", "record"):
        print("not starting: the reserve search is for live runs only (replays never reach it)", file=sys.stderr)
        return 1
    if getattr(a, "outcomes", False) and (a.plan_from or a.search_reserve == "off"):
        print("not starting: --outcomes is for a fresh run with the paid search (--search-reserve); a replay follows the saved run",
              file=sys.stderr)
        return 1
    key = _reserve_key(a) if a.search_reserve != "off" else ""
    if a.search_reserve != "off" and not key:
        print("not starting: the reserve search needs its key (EXA_API_KEY or --reserve-key-file)", file=sys.stderr)
        return 1
    web_live = a.tape_mode in ("live", "record", "fill")
    if web_live and not a.searx and a.search_reserve == "off":
        print("not starting: a run on the live web needs a search: --searx URL, or the paid search with its key", file=sys.stderr)
        return 1
    query, day, lst, plan_log, contact, sources, src = a.query, datetime.date.today(), None, None, "", {}, None
    store = ListStore(a.lists)
    if a.plan_from:
        own = os.path.isdir(a.plan_from)
        if own:
            try:
                src = pipeline.saved_run(a.plan_from, need_plan=a.from_stage == "gather")
            except (ValueError, OSError) as e:
                print(f"not starting: {e}", file=sys.stderr)
                return 1
        else:
            with open(a.plan_from, encoding="utf-8") as fh:
                src = json.load(fh)
        if query and query != src["query"]:
            print("not starting: the question differs from the saved run's (leave it out to use the saved one)",
                  file=sys.stderr)
            return 1
        query, plan_log, contact = src["query"], src["plan_log"], REPLAY_CONTACT if src.get("sec_contact", True) else ""
        # the support check as the saved run had it: a replay asks the model only what the saved run asked
        cfg = dataclasses.replace(cfg, foreign_check=bool(src.get("foreign_check", False)),
                                  stance_status=bool(src.get("stance_status", False)) or a.stance_status,
                                  aside_first=bool(src.get("aside_first", False)) or a.aside_first,
                                  model_reads=bool(src.get("model_reads", False)) or a.model_reads,
                                  line_quotes=bool(src.get("line_quotes", False)) or a.line_quotes,
                                  outcome_rules=bool(src.get("outcome_rules", False)) or a.outcome_rules,
                                  outcomes=bool(src.get("outcomes", False)),       # its searches are on the tape, or there are none
                                  results_used=int(src.get("results_used") or cfg.results_used))
        day = datetime.date.fromisoformat(src["run_date"]) if own else io014.run_day(io014.load_run(a.plan_from))
        try:
            lst = store.load_pinned(src["screening"]) if src.get("screening") else None
        except ListMissing as e:
            print(f"not starting: the saved run's screening lists are not here: {e}", file=sys.stderr)
            return 1
        sources["run_json_sha256"] = _sha(os.path.join(a.plan_from, "gather.json") if own else a.plan_from)
    else:
        if not query:
            print("not starting: no question (give one, or --plan-from a saved run)", file=sys.stderr)
            return 1
        contact = os.environ.get("SEC_CONTACT", "")
        paths = store.latest()
        lst = screening_load(paths) if paths else None
    if a.purpose:
        sources["purpose"] = a.purpose
    os.makedirs(a.out, exist_ok=True)
    searcher = search.build(cfg, a.searx, a.engines, reserve_key=key,
                            store=PaidStore(a.paid_store) if key else None) if web_live else None
    live = LiveWeb(sec_contact=contact, searcher=searcher) if web_live else None
    if a.tape_mode == "live":
        web = live
    elif a.tape_mode == "record":
        web = RecordingTransport(live, TapeWriter(a.tape))
    else:
        tape = TapeTransport(os.path.join(a.tape, "index.jsonl"), os.path.dirname(os.path.abspath(a.tape)))
        sources["tape_index_sha256"] = _sha(os.path.join(a.tape, "index.jsonl"))
        web = tape if a.tape_mode == "replay" else FillTransport(
            tape, live, TapeWriter(a.fill_tape or a.tape.rstrip("/") + "-fill"))
    kind = server_kind(a.model)
    loaded = pf.loaded_context(pf._base(a.model), httpx.Client(trust_env=False), a.model_name, kind)       # Ollama and LM Studio say it; None elsewhere: the client asks the server
    client = LLMClient(a.model, a.model_name, concurrency=cfg.model_concurrency, context=loaded,
                       store=CallStore(os.path.join(a.out, "calls.jsonl")), kind=kind)
    model_info = {"server": pf.server_props(a.model, a.model_name) if kind == "llama.cpp" else {"kind": kind}, "context": client.context, "concurrency": cfg.model_concurrency,
                  "calls": "calls.jsonl"}

    def checks():
        if a.skip_preflight:
            return {"ok": True, "skipped": True, "checks": []}
        probe, soft = probe_searcher(a) if web_live and a.searx else None, getattr(a, "soft_checks", False)
        res = pf.run_checks(a.model, model=a.model_name, held_by_run=True, try_lock=lambda: "", tried=TRIED, web=web_live, searcher=probe,
                            reserve_key_set=bool(key), allow_long_uptime=a.allow_long_uptime, this_machine=not soft)
        for c in res["checks"]:             # `report` with SearXNG as its only search: a probe with no result stops the run
            if soft and not key and c["name"] == "search_probe" and not c["ok"]:
                c["hard"], res["ok"] = True, False
        return res
    cancel = threading.Event()
    stop_on_interrupt = signal.signal(signal.SIGINT, lambda *_: cancel.set())   # Ctrl-C: the run stops and records why
    if hasattr(signal, "SIGBREAK"):          # Windows: how the local page asks a run to stop
        signal.signal(signal.SIGBREAK, lambda *_: cancel.set())
    try:
        r = pipeline.run_investigation(query, cfg, out=a.out, model=client, web=web, tape_mode=a.tape_mode, day=day,
                                       plan_log=plan_log, schedule=src if a.plan_from and plan_log else None, screen_list=lst, sec_contact=contact,
                                       live_records=web_live, model_name=a.model_name, model_info=model_info,
                                       sources=sources, keys=keys_present(), require_clean=not a.allow_dirty,
                                       preflight=checks, cancel=cancel, from_stage=a.from_stage, to_stage=getattr(a, "to_stage", "report"),
                                       gpu_lock=getattr(a, "gpu_lock", True))
    except gpulock.LockUnavailable as e:
        print(f"not starting: {e}", file=sys.stderr)
        return 1
    finally:
        signal.signal(signal.SIGINT, stop_on_interrupt)
    if r.status != "done":
        print(f"run {r.status}: " + "; ".join(r.stopped_because), file=sys.stderr)
        for line in pf.advice(r.record.get("preflight") or {}, a.model, a.model_name, a.searx):
            print(line, file=sys.stderr)
    if not getattr(a, "soft_checks", False):        # `report` says what it did in its own lines
        print(json.dumps({"out": r.out, "status": r.status, "report": r.report_path, "process_lines_left": _left(r.out), "void": r.record.get("void"),
                          "stage_seconds": r.record.get("stage_seconds")}, indent=1))
    return 0 if r.status == "done" else 2


def cmd_preflight(a) -> int:
    from groundswell import preflight as pf
    from groundswell import search

    locks = []

    def try_lock() -> str:
        try:
            with gpulock.held() as files:
                locks.extend(files)
                return ""
        except gpulock.LockUnavailable as e:
            return str(e)
    searcher = probe_searcher(a) if (not a.no_web and a.searx) else None
    out = pf.run_checks(a.model, model=a.model_name, held_by_run=False, try_lock=try_lock, web=not a.no_web, searcher=searcher,
                        reserve_key_set=bool(os.environ.get("EXA_API_KEY")), allow_long_uptime=a.allow_long_uptime)
    out["lock_files"] = locks
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_report(a, parse) -> int:
    """The stable way from a question to a report."""
    import threading
    from groundswell import story_context
    from groundswell.watch import line as progress_line
    tape, paid = os.path.join(a.out, "tape"), bool(a.exa_key_file or os.environ.get("EXA_API_KEY", "").strip())
    if not paid and not a.searx:
        print("not starting: no search. Give an Exa key (--exa-key-file FILE, or EXA_API_KEY in the environment) or the address of a "
              "SearXNG instance (--searx URL).", file=sys.stderr)
        return 1
    if not os.path.exists(a.out):            # the model server is asked before the folder is made: a refusal leaves nothing behind
        from groundswell import preflight as pf
        from groundswell.paid_store import PaidStore
        spent = PaidStore(PAID_STORE).month_spent() if paid else 0.0
        if paid and spent + 0.25 > a.search_month_usd:         # an investigation cost up to 0.20 USD
            print(f"not starting: the paid search cost {spent:.2f} USD this month and the limit is {a.search_month_usd:.2f}. "
                  "Raise it with --search-month-usd N.", file=sys.stderr)
            return 1
        first = pf.run_checks(a.model, model=a.model_name, held_by_run=True, try_lock=lambda: "", web=False, allow_long_uptime=True, this_machine=False, tried=TRIED)
        for c in first["checks"]:
            c["hard"] = c["hard"] and c["name"] != "model_slots_idle"
        lines = pf.advice(first, a.model, a.model_name)
        if lines:
            print("not starting:\n" + "\n".join(lines), file=sys.stderr)
            return 1
    if os.path.exists(a.out):
        why = _cannot_resume(a)
        if why:
            print("not starting: " + why, file=sys.stderr)
            return 1
        print(f"{a.out}: its gathering is finished; the writing goes on from the replies saved there", flush=True)
    else:
        g = parse(["investigate", "--out", a.out, "--model", a.model, "--model-name", a.model_name, "--searx", a.searx, "--engines", a.engines,
                   "--tape-mode", "record", "--tape", tape, "--short-reads", "--line-quotes", "--outcome-rules", "--max-time", str(a.max_time),
                   "--allow-dirty", "--purpose", "live", *(["--allow-long-uptime"] if not a.strict else []), *(["--no-copies"] if a.no_copies else []),
                   *(["--search-reserve", "both" if a.searx else "first", "--outcomes", "--search-month-usd", str(a.search_month_usd)] if paid else []), *(["--reserve-key-file", a.exa_key_file] if a.exa_key_file else []), "--", a.query])
        g.to_stage, g.soft_checks = "gather", not a.strict
        # the lock keeps two runs of this program apart; without --strict it is used only where it can be taken
        g.gpu_lock = a.strict or os.path.isdir(os.path.dirname(gpulock.PATH)) and (bool(gpulock.user_path()) or os.path.exists(gpulock.PATH))
        done = threading.Event()

        def tell():                         # one line a minute while the gathering works
            while not done.wait(60):
                print(progress_line(a.out), flush=True)
        threading.Thread(target=tell, daemon=True).start()
        try:
            code = cmd_investigate(g)
        finally:
            done.set()
        if code:
            return code
    n, found, dated = story_context.save(a.out, [tape])
    print(f"{a.out}: {n} claims, {found} with their page's words, {dated} pages with dates", flush=True)
    code = _story(a.out, os.path.join(a.out, "story"), a.model, a.model_name)
    for name in ("report.html", "report.md"):
        if os.path.exists(os.path.join(a.out, "story", name)):
            shutil.copyfile(os.path.join(a.out, "story", name), os.path.join(a.out, name))
            print(os.path.join(a.out, name))
    return code


def _cannot_resume(a) -> str:
    """Why `report` cannot go on in the folder --out, or "" when its writing can go on."""
    try:
        with open(os.path.join(a.out, "record.json"), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        rec = {}
    if rec.get("status") == "refused":
        return ("--out holds a run that was refused before it searched anything: give a new folder, or move that one away.")
    if rec.get("status") != "done" or not os.path.exists(os.path.join(a.out, "gather.json")):
        return ("--out exists and holds no finished gathering. A gathering that stopped is not resumed: give a new folder "
                "(its searches are asked, and paid, again).")
    if rec.get("question") and rec["question"] != a.query:
        return "--out holds the gathering of another question: give a new folder."
    if rec.get("model") and rec["model"] != a.model_name:
        return (f"the gathering in --out was made with the model {rec['model']!r}, and its writing goes on only with that model "
                "(the saved replies do not say which model gave them).")
    return ""


def cmd_check(a) -> int:
    """The model server and the search, tested: one line for each thing to fix. With nothing to fix, the settings are saved."""
    from groundswell import preflight as pf
    from groundswell import search
    if not a.model or not a.model_name:
        print("give the address of the llama.cpp server and the name of its model: groundswell check --model URL --model-name NAME "
              "[--exa-key-file FILE] [--searx URL]", file=sys.stderr)
        return 1
    for k in ("exa_key_file",):             # saved whole: the other commands may be started from another folder
        if getattr(a, k):
            setattr(a, k, os.path.abspath(os.path.expanduser(getattr(a, k))))
    a.reserve_key_file = a.exa_key_file
    key, fix, notes = "", [], []
    try:
        key = _reserve_key(a)
    except NoKeyFile as e:
        fix.append(str(e))
    res = pf.run_checks(a.model, model=a.model_name, held_by_run=True, try_lock=lambda: "", web=False, allow_long_uptime=True, this_machine=False, tried=TRIED)
    for c in res["checks"]:                 # a server busy with another request is nothing to fix in the set-up
        c["hard"] = c["hard"] and c["name"] != "model_slots_idle"
    fix += pf.advice(res, a.model, a.model_name)
    by = {c["name"]: c for c in res["checks"]}
    if not fix:
        v = by["model_props"]["value"]
        notes.append(f"model server: {a.model_name} answers ({v.get('n_ctx')} tokens, llama.cpp {v.get('build') or 'build not given'})" if "server" not in v else
                     f"model server: {a.model_name} answers through {'Ollama' if v['server'] == 'ollama' else 'a server that is not llama.cpp'} in the form asked" +
                     (f", loaded with {v['n_ctx']} tokens for a request" if v.get("n_ctx") else f"; a request of {v['tried']} tokens came back whole") + f" ({v['secs']} s)")
    if a.exa_key_file and settings.read_by_others(a.exa_key_file):
        fix.append(f"the key file {a.exa_key_file} can be read by other users of this machine: chmod 600 {a.exa_key_file}")
    if a.exa_key_file and not key and not fix:
        fix.append(f"no key found in {a.exa_key_file}: the file holds the bare key, or a line EXA_API_KEY=...")
    if key:
        hits, status, cost = search.Exa(key).search(pf.PROBE_QUERY, 3)      # asked anew each time: a saved answer would not test the key
        if hits:
            from groundswell.paid_store import PaidStore
            notes.append(f"search: Exa answers (this check cost {cost:.3f} USD; investigations cost {PaidStore(PAID_STORE).month_spent():.2f} USD this month, "
                         f"and stop paying at {Config.search_reserve_max_month_usd:.0f}: report --search-month-usd N changes it)")
        else:
            fix.append(f"Exa does not answer with this key ({status}): check the key and its credit.")
    if a.searx:
        try:
            hits = search.build(Config(), a.searx, a.engines).search(pf.PROBE_QUERY, 10)
        except Exception as e:
            hits = []
            notes.append(f"SearXNG: {type(e).__name__}")
        if hits:
            notes.append(f"search: SearXNG answers ({len(hits)} results)")
        elif not key:
            fix.append(f"the SearXNG instance at {a.searx} gives no results: it must be running, with the JSON format on in its settings (search: formats: [html, json]).")
        else:
            notes.append(f"search: the SearXNG instance at {a.searx} gives no results (the run goes on with Exa alone)")
    if not key and not a.searx:
        fix.append("no search: give an Exa key (--exa-key-file FILE, or EXA_API_KEY in the environment) or the address of a SearXNG instance (--searx URL).")
    for line in notes:
        print("ok   " + line)
    for line in fix:
        print("FIX  " + line)
    if fix:
        return 1
    if not a.no_save:
        print("saved " + settings.save({k: getattr(a, k, "") for k in settings.NAMES}) + ": report, write and ui now need no options")
    return 0


def cmd_write(a) -> int:
    from groundswell import story_context
    if a.tape:
        n, found, dated = story_context.save(a.run_dir, a.tape)
        print(f"{a.run_dir}: {n} claims, {found} with their page's words, {dated} pages with dates", flush=True)
    return _story(a.run_dir, a.out_dir, a.model, a.model_name, a.date)


def _story(run: str, out: str, model: str, model_name: str, day: str = "") -> int:
    """The story writer over a gathering, on the gathering's own day unless another is given."""
    from groundswell import story, story_fields
    if not day and os.path.exists(os.path.join(run, "record.json")):
        with open(os.path.join(run, "record.json"), encoding="utf-8") as fh:
            day = json.load(fh).get("day") or ""
    code = 0
    try:
        kind = server_kind(model)
        story.main(run, out, model, model_name, day or None, **({} if kind == "llama.cpp" else {"more": NO_THINKING}))
    except story_fields.Stopped as e:
        print(f"{e}\nThe model server did not give a usable reply to these requests, so the report may lack parts. "
              "The same command on the same folder asks them again.", file=sys.stderr)
        code = 1
    if os.path.exists(os.path.join(out, "report.md")):     # also the report of a writing that stopped at its last steps
        from groundswell import quotes
        quotes.add(os.path.join(out, "report.md"), os.path.join(run, "gather.json"))  # the quote of every cited fact, and report.html
    return code


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("groundswell")
    except Exception:
        return "(not installed as a package)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="groundswell")
    ap.add_argument("--version", action="version", version="groundswell " + _version())
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--replay", required=True, help="a saved run JSON")
    r.add_argument("--tape", required=True, help="its web tape folder (index.jsonl + blobs)")
    r.add_argument("--out", required=True)
    r.add_argument("--from-stage", default="gather", choices=pipeline.ORDER)
    r.add_argument("--allow-dirty", action="store_true", help="run uncommitted code (the record says so)")
    r.add_argument("--writer", default="", help="a model server URL: the writer's calls go to it (the real model); "
                   "every other model call keeps the replayed run's recorded answers")
    r.add_argument("--writer-model", default="", help="the model name on that server")
    r.add_argument("--writer-calls", default="", help="a saved calls.jsonl: the writer answers from it (zero GPU); "
                   "every request must match a saved one by its whole-request key, and every saved call must be used")
    r.add_argument("--writer-context", type=int, default=0, help="the context the saved run's writer used "
                   "(its record's model_info.writer.context): the reply limit is fitted to it, as in the run")
    r.add_argument("--lists", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                   "data", "opensanctions"), help="the imported screening lists")
    v = sub.add_parser("investigate", help="a run on our own planning and reading")
    v.add_argument("query", nargs="?", default="", help="the question (left out with --plan-from: the saved run's)")
    v.add_argument("--out", required=True)
    v.add_argument("--model", required=True, help="the model server URL")
    v.add_argument("--model-name", required=True)
    v.add_argument("--tape-mode", default="live", choices=("live", "record", "replay", "fill"))
    v.add_argument("--aside-first", action="store_true",
                   help="a replay sets claims about something else aside before writing")
    v.add_argument("--model-reads", action="store_true",
                   help="long filings are offered to the other questions, the model picks the passages read (on by default in a fresh run; a replay keeps the saved run's setting)")
    v.add_argument("--outcomes", action="store_true",
                   help="after the leads, one item asks how each legal case ended or where it stands (a fresh run only; needs the paid search)")
    v.add_argument("--outcome-rules", action="store_true",
                   help="extraction states the outcome of each decision as a claim of its own, and a primary record's dated milestones")
    v.add_argument("--line-quotes", action="store_true",
                   help="the model cites the page's numbered lines instead of copying each quote: a shorter reply (a replay keeps the saved run's setting unless this asks for it)")
    v.add_argument("--no-copies", action="store_true",
                   help="a page its site refuses is left unread: the paid search's own copy of it is not used")
    v.add_argument("--short-reads", action="store_true",
                   help="read every page the short way: no long filings offered to the other questions (a fresh run only)")
    v.add_argument("--continuation-windows", type=int, default=None,
                   help="read up to this many later windows of each long page (default: Config's, 0 = off)")
    v.add_argument("--tape", default="", help="the tape folder: written (record), read (replay, fill)")
    v.add_argument("--fill-tape", default="", help="fill: where live answers are recorded (default TAPE-fill)")
    v.add_argument("--plan-from", default="", help="a saved run JSON, or the folder of one of our runs: its question, day, lists and plan (a decision "
                   "run, over its tape with --tape-mode replay)")
    v.add_argument("--search-reserve", default="off", choices=("off", "reserve", "first", "both"),
                   help="Exa: first (asked before SearXNG), both (first, with the news engine beside it) or reserve (only when SearXNG gives nothing)")
    v.add_argument("--reserve-key-file", default="")
    v.add_argument("--search-month-usd", type=float, default=Config.search_reserve_max_month_usd,
                   help="the most the paid search may cost in a calendar month, over all runs")
    v.add_argument("--paid-store", default=PAID_STORE, help="what the paid search cost and answered (kept outside git)")
    v.add_argument("--searx", default="", help="the SearXNG URL (live web)")
    v.add_argument("--engines", default="braveapi")
    v.add_argument("--lists", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                   "data", "opensanctions"))
    v.add_argument("--skip-preflight", action="store_true")
    v.add_argument("--allow-long-uptime", action="store_true")
    v.add_argument("--allow-dirty", action="store_true")
    v.add_argument("--max-time", type=int, default=0, help="seconds the gathering budgets are set from "
                   "(default 1800); the report is still written in full after them")
    v.add_argument("--from-stage", default="gather", choices=pipeline.ORDER,
                   help="with --plan-from one of our run folders: copy its earlier stages' files and start here (a "
                        "writer change tried without gathering again)")
    v.add_argument("--stance-status", action="store_true",
                   help="a replay of an older run reads each claim's stance too (new runs always do)")
    v.add_argument("--purpose", default="", choices=("", "smoke", "decision", "live"),
                   help="what the run is for, in its record (a smoke is never scored)")
    f = sub.add_parser("preflight", help="the checks before a run (read only)")
    f.add_argument("--model", required=True)
    f.add_argument("--model-name", default="", help="on a router server: the model to check")
    f.add_argument("--no-web", action="store_true")
    f.add_argument("--searx", default="")
    f.add_argument("--engines", default="braveapi")
    f.add_argument("--allow-long-uptime", action="store_true")
    w = sub.add_parser("watch")
    w.add_argument("run_dir")
    rp = sub.add_parser("report", help="a question to a report: the gathering, then the story writer (story.py)")
    rp.add_argument("query", help="the question")
    rp.add_argument("--out", required=True, help="a new folder: the gathering, its saved pages (tape/) and report.md")
    rp.add_argument("--model", default="", help="the address of the llama.cpp server (default: the one `check` saved)")
    rp.add_argument("--model-name", default="")
    rp.add_argument("--searx", default="", help="the address of a SearXNG instance (not needed with an Exa key)")
    rp.add_argument("--exa-key-file", default="", help="a file with the Exa key (or EXA_API_KEY in the environment): Exa is asked first, "
                    "and one more search asks how each legal case ended; without a key, SearXNG alone")
    rp.add_argument("--engines", default="", help="SearXNG engines for the general search (default: the ones the instance has on)")
    rp.add_argument("--search-month-usd", type=float, default=Config.search_reserve_max_month_usd,
                    help="the most the paid search may cost in a calendar month, over all investigations (default 5)")
    rp.add_argument("--no-copies", action="store_true", help="a page its site refuses is left unread: Exa's own copy of it is not used")
    rp.add_argument("--max-time", type=int, default=2100, help="seconds the gathering budgets are set from")
    rp.add_argument("--strict", action="store_true",
                    help="refuse to start unless this machine's GPU memory, model server uptime (under 6 hours) and GPU lock pass (else they only warn)")
    wr = sub.add_parser("write", help="the report from a saved gathering (story.py)")
    wr.add_argument("run_dir", help="the folder with gather.json")
    wr.add_argument("out_dir", help="where report.md goes; a run that stopped goes on from the replies saved there")
    wr.add_argument("--model", default="", help="the address of the llama.cpp server (default: the one `check` saved)")
    wr.add_argument("--model-name", default="")
    wr.add_argument("--tape", action="append", default=[], help="a tape folder of the gathering, for the words around each quote (repeatable)")
    wr.add_argument("--date", default="", help="the day of the gathering, YYYY-MM-DD (default: the day in its record, else today)")
    ck = sub.add_parser("check", help="tests the model server and the search, says what to fix, and saves the settings for report, write and ui")
    ck.add_argument("--model", default="", help="the address of the llama.cpp server")
    ck.add_argument("--model-name", default="")
    ck.add_argument("--searx", default="", help="the address of a SearXNG instance (not needed with an Exa key)")
    ck.add_argument("--exa-key-file", default="", help="a file with the Exa key (or EXA_API_KEY in the environment)")
    ck.add_argument("--engines", default="")
    ck.add_argument("--no-save", action="store_true", help="test only: the settings file is left as it is")
    ui = sub.add_parser("ui", help="a local page: ask a question, watch the investigation, read the report")
    ui.add_argument("--runs", default="investigations", help="the folder the investigations are kept in (default: ./investigations)")
    ui.add_argument("--port", type=int, default=8600)
    ui.add_argument("--model", default="", help="the address of the llama.cpp server (default: the one `check` saved)")
    ui.add_argument("--model-name", default="")
    ui.add_argument("--searx", default="")
    ui.add_argument("--exa-key-file", default="")
    ui.add_argument("--engines", default="")
    ui.add_argument("--search-month-usd", type=float, default=None, help="passed to every investigation the page starts")
    a = ap.parse_args(argv)
    if a.cmd in ("report", "write", "check", "ui"):
        lacking = settings.fill(a)
        if lacking and a.cmd != "check":
            print(settings.missing_line(lacking), file=sys.stderr)
            return 1
    if getattr(a, "model", ""):         # the server's address, however it was given: with /v1 or the whole path, or without
        a.model = re.sub(r"(/v1)?(/chat/completions)?/*$", "", a.model)
    if a.cmd == "run":
        try:
            return cmd_run(a)
        except pipeline.DirtyTree as e:
            print(f"not starting: {e}", file=sys.stderr)
            return 1
    if a.cmd == "investigate":
        try:
            return cmd_investigate(a)
        except pipeline.DirtyTree as e:
            print(f"not starting: {e}", file=sys.stderr)
            return 1
    if a.cmd == "preflight":
        return cmd_preflight(a)
    if a.cmd == "write":
        return cmd_write(a)
    if a.cmd == "check":
        return cmd_check(a)
    if a.cmd == "ui":
        from groundswell import ui as page
        if not (a.exa_key_file or os.environ.get("EXA_API_KEY", "").strip() or a.searx):
            print("not starting: no search. Give an Exa key (--exa-key-file FILE, or EXA_API_KEY in the environment) or the address of a "
                  "SearXNG instance (--searx URL).", file=sys.stderr)
            return 1
        given = [x for k in settings.NAMES if getattr(a, k) for x in ("--" + k.replace("_", "-"), getattr(a, k))]
        given += ["--search-month-usd", str(a.search_month_usd)] if a.search_month_usd is not None else []
        return page.main(a.runs, given, a.port)
    if a.cmd == "report":
        try:
            return cmd_report(a, ap.parse_args)
        except NoKeyFile as e:
            print(f"not starting: {e}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:           # stopped during the writing: what was written is saved
            print("stopped. The same command on the same folder goes on with the writing.", file=sys.stderr)
            return 130
    print(watch_report(a.run_dir, Config()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

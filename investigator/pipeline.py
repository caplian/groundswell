"""The run: stages `gather -> claims -> analysis -> report`, each written as a checkpoint in the run folder before the
next starts. The run record (`record.json`) says what ran, on what, with what."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import time
from typing import Callable, Dict, List, Optional

from investigator import claim_rules
from investigator import claims as claims_mod
from investigator import evidence as evidence_mod
from investigator import analysis as analysis_mod
from investigator import cross, runfmt, structured, watch
from investigator import render as rd
from investigator.context import RunContext
from investigator.gatherer import Gathered
from investigator import io014
from investigator.io014 import Claim
from investigator.model import Model
from investigator import empty_sections as empty
from investigator import proceedings as proceedings_mod
from investigator import relevance as relevance_mod
from investigator import tidy as tidy_mod
from investigator.section_writer import Budget, write_borrowed, write_section
from investigator import courts
from investigator.ledger_view import _claim_text as claim_text
from investigator.types import to_json

ORDER = ("gather", "claims", "analysis", "report")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ---- checkpoint (de)serialisation -------------------------------------------------------------------------------

def load_gathered(run_dir: str) -> Gathered:
    """The gather checkpoint, typed again (JSON keeps dict keys as strings and tuples as lists)."""
    d = runfmt.read_json(run_dir, "gather")
    d = {f.name: d[f.name] for f in dataclasses.fields(Gathered) if f.name in d or f.name not in ("unlinked", "official", "page_dates", "read_spans", "more_spans", "not_started", "copied")}    # older runs
    d["ledger"] = [Claim(**c) for c in d["ledger"]]
    d["lead_rounds"] = [(int(a), list(q)) for a, q in d["lead_rounds"]]
    d["seeds"] = {int(k): [tuple(x) for x in v] for k, v in d["seeds"].items()}
    d["anchor"] = {k: tuple(v) for k, v in d["anchor"].items()}
    d["screened"] = {k: (v[0], v[1]) for k, v in d["screened"].items()}
    return Gathered(**d)


def saved_run(run_dir: str, need_plan: bool = True) -> dict:
    """One of our own finished runs, in the shape a decision run reads: question, day, plan log, schedule, ledger and screening lists. need_plan=False: a run that starts after gathering (its saved stages are copied) needs no plan log."""
    rec, g = runfmt.read_json(run_dir, "record"), runfmt.read_json(run_dir, "gather")
    if rec.get("status") != "done" or (need_plan and not rec.get("plan_log")):
        raise ValueError(f"{run_dir}: " + ("the run did not finish" if rec.get("status") != "done" else "it kept no plan log"))
    version = (rec.get("tables") or {}).get("screening_list") or ""
    return {"query": rec["question"], "run_date": rec["day"], "plan_log": rec.get("plan_log"), "pages": g["pages"],
            "step_log": g["step_log"], "lead_rounds": g["lead_rounds"], "official": g.get("official") or [], "ledger": g["ledger"],
            "stats": {"Spare reads": (g.get("counters") or {}).get("spare_reads", 0)},
            "screening": {"list_version": version} if version else {},
            "sec_contact": bool((rec.get("keys") or {}).get("SEC_CONTACT")),        # without one the run asked EDGAR nothing
            "foreign_check": bool((rec.get("config") or {}).get("foreign_check", False)),
            "stance_status": bool((rec.get("config") or {}).get("stance_status", False)),   # nor read the stance
            "aside_first": bool((rec.get("config") or {}).get("aside_first", False)),
            "model_reads": bool((rec.get("config") or {}).get("model_reads", False)),
            "line_quotes": bool((rec.get("config") or {}).get("line_quotes", False)),
            "outcome_rules": bool((rec.get("config") or {}).get("outcome_rules", False)),
            "outcomes": bool((rec.get("config") or {}).get("outcomes", False)),
            "results_used": int((rec.get("config") or {}).get("results_used") or 8)}       # "both" runs used 16 of the merged answers


def load_ledger(run_dir: str) -> List[Claim]:
    d = runfmt.read_json(run_dir, "claims")
    return [Claim(**c) for c in d["ledger"]]


# ---- stages -----------------------------------------------------------------------------------------------------

def stage_claims(g: Gathered) -> dict:
    """The ledger as gathering built it (claims are merged page by page while gathering, since what a page yields
    decides what is read next), with the extraction counters and the dropped-claim samples kept for the audit."""
    return {"ledger": to_json(g.ledger), "counters": dict(g.counters),
            "dropped_unsupported": to_json(g.samples.get("unsupported", []))}


def stage_analysis(g: Gathered, model: Model, *, screen_list=None, day=None, health=None, sec_refused: int = 0,
                   stop=None, own: bool = False) -> dict:
    """Other matters, routes, network, screening with all the evidence in, and the code-built notes (analysis.py)."""
    return to_json(analysis_mod.analyse(model, g, screen_list=screen_list, day=day, health=health,
                                        sec_refused=sec_refused, stop=stop, own=own))


def load_analysis(run_dir: str) -> analysis_mod.Analysis:
    d = runfmt.read_json(run_dir, "analysis")
    if d.get("format_version", 1) < 2:
        raise runfmt.FormatError(f"{run_dir}: analysis.json is format {d.get('format_version')} (network as drawn "
                                 "text); run again from the analysis stage")
    d = {f.name: d[f.name] for f in dataclasses.fields(analysis_mod.Analysis) if f.name in d or f.name != "unrouted"}    # older runs
    d["screened"] = {k: (v[0], v[1]) for k, v in d["screened"].items()}
    return analysis_mod.Analysis(**d)


def items(g: Gathered):
    """(index, question, kind) of every item: the premise (when there is one), the request's sub-questions, then
    each lead round's items."""
    out = []
    for idx, q in enumerate(g.scope):
        kind = "premise" if g.premise and idx == 0 else ("subquestion" if idx < g.n_base else "lead")
        out.append((idx, q, kind))
    return out


def own_claims(ledger: list, idx: int, premise: bool, off: set) -> list:
    """A section's own claims: subq == idx, or for the premise check also claims routed to it; claims of other matters are left out."""
    case = [c for c in ledger if c.id not in off]
    return [c for c in case if c.subq == idx or (idx == 0 and premise and (0 in (c.also or []) or c.extra.get("read_for") == 0))]


OFFICIAL_MAX = 8          # official claims a section takes from elsewhere, the newest


def with_official(own: list, case: list, idx: int) -> list:
    """A section whose own claims are all press starts from the official claims that answer it (analysis.route_each)."""
    if not own or any(c.tier == 1 for c in own):
        return own
    found = [c for c in case if c.tier == 1 and c.subq != idx and idx in (c.also or [])]
    return sorted(found, key=proceedings_mod.day_of)[-OFFICIAL_MAX:] + own


def _heading(kind: str, question: str, n: int) -> str:
    if kind == "premise":
        return "## Premise check"
    if question == courts.QUESTION:
        return f"## {n}. {question}"
    return f"### Lead: {question}" if kind == "lead" else f"## {n}. {question}"


SECTION_MAX_TOKENS = 8192
BORROWED_MAX_TOKENS = 1536
CROSS_MAX_TOKENS = 8192


def _network_without(rows: List[dict], aside: set, byid) -> List[dict]:
    """Network rows without the claims set aside; a row is dropped when what is left does not name both its parties."""
    out = []
    for r in rows:
        ids = [i for i in r["ids"] if i not in aside]
        text = " ".join(f"{byid[i].claim} {byid[i].quote}" for i in ids if i in byid).lower()
        if ids and all(str(r[k]).split()[0].lower().strip(",.") in text for k in ("a", "b") if str(r[k]).split()):
            out.append({**r, "ids": ids})
    return out


def stage_report(question: str, g: Gathered, ledger: List[Claim], an: analysis_mod.Analysis, model: Model, day,
                 stop=None, proceedings: bool = False, basis: Optional[Dict[str, str]] = None,
                 aside_first: bool = False) -> dict:
    """Writes each item that has claims of its own (claims about other matters set apart; the premise check also
    gets the claims routed to it), then the cross part from the case claims; the report is rendered by `render`. Each section says which case it is. `stop`: asked before each
    model write; `proceedings`: the report opens with where each legal proceeding stands (proceedings.py), and the courts
    item is told there, not apart; once `stop` is true, no more sections or cross part are written (a call in flight ends at its own timeout)
    and the report is partial."""
    stopping = stop or (lambda: False)
    ledger = [dataclasses.replace(c, also=list(an.also.get(c.id, []))) for c in ledger]
    byid = claims_mod.by_id(ledger)
    case = [c for c in ledger if c.id not in an.off]
    early, unjudged = set(), ""
    beyond, beyond_why = {}, ""
    if proceedings and aside_first and not stopping():
        early, unjudged = relevance_mod.set_aside(model, question, case, stopping)
        case = [c for c in case if c.id not in early]
        an = dataclasses.replace(an, off=sorted(set(an.off) | early), network_top=[],
                                 network=_network_without(an.network, early, byid))
        if early:                                          # what answers the run's own questions is told apart, never lost
            beyond, beyond_why = relevance_mod.background(model, question, list(g.scope), [c for c in ledger if c.id in early], g.parties,
                                                          [0, *(i for i, q in enumerate(g.scope) if q == courts.QUESTION)], stopping)
    budget = Budget()
    sections, open_lines = [], []
    cases: Dict[str, int] = {}
    n = 0
    courts_item = [i for i, q in enumerate(g.scope) if q == courts.QUESTION]
    given = proceedings_mod.steps(case, courts_item, day) if proceedings and not stopping() else []
    opening = proceedings_mod.write(model, question, given, byid, day=day, budget=budget) if given else None
    if opening:
        cases["proceedings"] = 1
        sections.append({"item": -1, "heading": proceedings_mod.HEADING, "case": "proceedings", "text": opening.text,
                         "withdrawn": opening.withdrawn, "attempts": len(opening.attempts),
                         "finish": [a["finish"] for a in opening.attempts]})
    if proceedings and not stopping():
        told = proceedings_mod.write_matter(model, question, case, byid, day=day, budget=budget, page_dates=g.page_dates)
        if told:
            cases["matter"] = 1
            left = proceedings_mod.matter_claims(case, proceedings_mod.paged_days(case, g.page_dates))[1]
            sections.insert(0, {"item": -2, "heading": proceedings_mod.MATTER, "case": "matter", "text": told.text, "withdrawn": told.withdrawn, "left_out": left,
                                "attempts": len(told.attempts), "finish": [a["finish"] for a in told.attempts]})
    for idx, item_q, kind in items(g):
        if stopping():
            break
        if opening and idx in courts_item:
            continue
        own = own_claims(ledger, idx, bool(g.premise), set(an.off))
        if kind != "premise":
            n += 1
        head = _heading(kind, item_q, n)
        if kind == "subquestion":
            own = with_official(own, case, idx)
        if own:
            res = write_section(model, head, item_q, own, byid, day=day, budget=budget, max_tokens=SECTION_MAX_TOKENS)
            what = "own"
        else:
            e = empty.decide(idx, item_q, case, set(g.reached), g.n_base, g.parties,
                             aside=any(c.subq == idx for c in ledger if c.id in early), beyond=idx in beyond)
            what = e.kind
            cases[what] = cases.get(what, 0) + 1
            if e.kind == "records_open":
                open_lines.append(e.open_line)
                continue
            if e.kind != "borrowed":
                sections.append({"item": idx, "heading": head, "case": what, "text": f"{head}\n{e.text}\n",
                                 "withdrawn": [], "attempts": 0})
                continue
            res = write_borrowed(model, head, item_q, empty.borrowed_rows(e.borrowed, bool(g.premise), g.n_base,
                                                                         claim_text),
                                 e.borrowed, empty.heading_line(e.why), byid, day=day, budget=budget)
        if what == "own":
            cases["own"] = cases.get("own", 0) + 1
        sections.append({"item": idx, "heading": head, "case": what, "text": res.text, "withdrawn": res.withdrawn,
                         "attempts": len(res.attempts), "finish": [a.get("finish", "") for a in res.attempts]})
    for sec in sections:
        if g.premise and sec["item"] == 0:
            first, _, rest = sec["text"].partition("\n")
            sec["text"] = f"{first}\n*{g.scope[0]}*\n{rest}"
    cr = cross.write_cross(model, question, case, byid, day=day) if case and not stopping() else None
    cross_text = empty.open_leads_with(cr.text if cr else "", open_lines)
    markdown, found = rd.render_report(question, ledger, an, sections, cross_text,
                                       {s: k + 1 for k, (s, _) in enumerate(g.lead_rounds)}, day, basis=basis)
    tidied = {}
    if proceedings:                            # our own runs: each claim told once, what is not about the matter in an annex
        if aside_first and not unjudged:
            aside = early
        else:
            aside, unjudged = relevance_mod.set_aside(model, question, case, stopping)
        full, (markdown, tidied) = markdown, tidy_mod.tidy(markdown, byid, aside, {c.id for c in case} | aside, g.page_dates,
                                                             [(g.scope[i], cs) for i, cs in beyond.items()])
        if not stopping():
            markdown, answered, why = relevance_mod.drop_answered(model, markdown, byid)
            tidied.update(gaps_answered=answered, gaps_not_judged=why)
        tidied.update(set_aside=sorted(aside), background={str(i): [c.id for c in cs] for i, cs in beyond.items()}, background_missing=beyond_why,
                      background_skipped=[i for i, q in enumerate(g.scope) if early and relevance_mod.weighs(q)], not_judged=unjudged, words=[len(full.split()), len(markdown.split())], before=full)
    return {**({"tidy": tidied} if tidied else {}), **({"aside_failed": True} if aside_first and unjudged else {}), "sections": sections, "cases": cases, "open_lines": open_lines, "cross": cross_text,
            "cross_dropped": cr.dropped_parts if cr else [],
            "markdown": markdown, "final_pass": {k: len(v) for k, v in found.items()}}


# ---- the run ----------------------------------------------------------------------------------------------------

def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _git() -> dict:
    try:
        commit = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", REPO, "status", "--porcelain"], capture_output=True, text=True,
                                    check=True).stdout.strip())
        return {"commit": commit, "clean": not dirty}
    except (OSError, subprocess.CalledProcessError):        # installed from a copy with no git: the package's version
        try:
            from importlib.metadata import version
            return {"commit": "", "clean": False, "version": version("investigator")}
        except Exception:
            return {"commit": "", "clean": False}


def prompt_hashes() -> Dict[str, str]:
    return {name: hashlib.sha256(text.encode()).hexdigest()[:16] for name, text in
            (("section", structured.SECTION_PROMPT_JSON), ("borrowed", structured.BORROWED_PROMPT_JSON),
             ("cross", cross.CROSS_PROMPT_JSON), ("proceedings", proceedings_mod.PROMPT),
             ("matter", proceedings_mod.MATTER_PROMPT), ("relevance", relevance_mod.FIRST + relevance_mod.SECOND), ("official", claim_rules.official_prompt("", [])), ("claim_lines", claim_rules.line_prompt(claim_rules.claim_prompt(""))),
             ("claim_outcomes", claim_rules.official_prompt("", [], True)),
             ("gaps", relevance_mod.ANSWERED + relevance_mod.CONFIRM))}


class DirtyTree(RuntimeError):
    """The code has changes that are not committed: the record could not say what ran."""


def _file_sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:16]


def base_record(question: str, day, ctx: RunContext, *, code: Optional[dict] = None, model_name: str = "stub",
                model_info: Optional[dict] = None, keys: Optional[Dict[str, bool]] = None,
                sources: Optional[Dict[str, str]] = None, tape_mode: str = "replay", screen=None) -> dict:
    """What every run record states about what was attempted, whatever became of the run."""
    return {"question": question, "day": str(day) if day is not None else "", "code": code or _git(),
            "config": ctx.config.as_dict(), "model": model_name, "model_info": model_info or {}, "keys": keys or {},
            "prompts": prompt_hashes(), "sources": sources or {}, "tape_mode": tape_mode,
            "tables": {"countries": _file_sha(os.path.join(REPO, "investigator", "countries.py")),
                       "screening_list": getattr(screen, "version", "") if screen is not None else ""}}


def run(question: str, run_dir: str, ctx: RunContext, *, transport, gatherer, model: Model, day=None,
        from_stage: str = "gather", sources: Optional[Dict[str, str]] = None, model_name: str = "stub",
        tape_mode: str = "replay", model_info: Optional[dict] = None, keys: Dict[str, bool] = None,
        require_clean: bool = False, sources_after: Optional[Callable[[], dict]] = None,
        record_after: Optional[Callable[[], dict]] = None, proceedings: bool = False, to_stage: str = "report") -> dict:
    """`gatherer`: the run's Gatherer (made for this run: it holds the run's state); `transport`: the one it uses.
    `model_info`: what the model server said about itself (build, context used for the clamp); `keys`: secrets as
    present/absent (built by the command line, never values). `require_clean`: refuse to run uncommitted code (the command line asks it unless
    told otherwise). `sources_after`: more inputs for the record's `sources`, known only once stages ran (a
    replay's claim id mapping). `record_after`: more record fields known only at the end (a run's planning misses,
    its void check). Tripwires (watch.attach) stop the run with their reasons; a gather below the search floor is
    refused; either way the later stages do not run and the record says why."""
    if from_stage not in ORDER:
        raise ValueError(f"from_stage must be one of {ORDER}")
    code = _git()
    if require_clean and not code["clean"]:
        raise DirtyTree("uncommitted changes in the investigator code: commit them, or run with --allow-dirty")
    start = ORDER.index(from_stage)
    for earlier in ORDER[:start]:
        if not runfmt.has(run_dir, earlier):
            raise FileNotFoundError(f"cannot start at {from_stage}: {earlier}.json is missing in {run_dir}")
    timings: Dict[str, float] = {}
    report_cases: Dict[str, int] = {}
    screen = getattr(gatherer, "screen_list", None)
    base = {**base_record(question, day, ctx, code=code, model_name=model_name, model_info=model_info, keys=keys,
                          sources=sources, tape_mode=tape_mode, screen=screen), "from_stage": from_stage}
    runfmt.write_json(run_dir, "record", {**base, "status": "running"})    # a crashed run still says what it was

    def timed(name, fn):
        t0 = time.monotonic()
        ctx.progress.emit("stage_start", stage=name)
        out = fn()
        timings[name] = round(time.monotonic() - t0, 3)
        ctx.progress.emit("stage_end", stage=name)
        return out

    evidence_counts: Dict[str, int] = {}

    def search_health():
        h = getattr(transport, "search_health", None)
        return h() if callable(h) else None

    def ended(status: str, reasons: List[str], extra: Optional[dict] = None) -> dict:
        routing = getattr(model, "routing", None)
        more = sources_after() if sources_after is not None else {}
        rec = {**base, **({"sources": {**base["sources"], **more}} if more else {}), **(extra or {}),
               **(record_after() if record_after is not None else {}),
               **({"routing": routing()} if callable(routing) else {}),
               **({"cases": report_cases} if report_cases else {}),
               **({"evidence": dict(evidence_counts)} if evidence_counts else {}), "status": status, "stopped_because": reasons,
               "tape": transport.summary() if hasattr(transport, "summary") else {"mode": tape_mode},
               "search": search_health(), "stage_seconds": timings, "progress_events": ctx.progress.events}
        runfmt.write_json(run_dir, "record", rec)
        return rec

    def stop_now() -> dict:
        ctx.progress.emit("stopped", reasons=list(ctx.stopped))
        return ended("stopped", list(ctx.stopped))

    watch.attach(ctx)                   # every stage: a model tripwire can fire while analysing or writing
    if start <= 0:
        g = timed("gather", lambda: gatherer.run(question))
        share, floor_ok = watch.search_floor(ctx.progress.log, ctx.config)
        if ctx.stopped or not floor_ok:      # kept to look at, never as a checkpoint a resumed run would trust
            runfmt.write_json(run_dir, "gather.partial", to_json(g))
        if ctx.stopped:
            ctx.progress.emit("stopped", reasons=list(ctx.stopped))
            return ended("stopped", list(ctx.stopped), {"search_share": share})
        if not floor_ok:
            reason = f"search below the floor: {share:.0%} of searches had hits (floor {ctx.config.search_floor:.0%})"
            ctx.progress.emit("stopped", reasons=[reason])
            return ended("refused", [reason], {"search_share": share})
        runfmt.write_json(run_dir, "gather", to_json(g))
        if to_stage == "gather":            # the story writer goes on from gather.json (python -m investigator report)
            return ended("done", [], {"to_stage": "gather", "search_share": share})
    g = load_gathered(run_dir)
    if proceedings:                     # our own runs: a date its quote does not give is a bound ("by DAY"), not the event's day
        ledger_fixed, undated = claims_mod.R.bound_dates(g.ledger, g.page_dates)
        g = dataclasses.replace(g, ledger=ledger_fixed, counters={**g.counters, "dates_as_bounds": undated})
    if start <= 1:
        out = timed("claims", lambda: stage_claims(g))
        runfmt.write_json(run_dir, "claims.partial" if ctx.stopped else "claims", out)
    if ctx.stopped:
        return stop_now()
    ledger = load_ledger(run_dir)
    if proceedings:                     # a resumed run reads an older claims checkpoint: the same rule, it changes nothing twice
        ledger = claims_mod.R.bound_dates(ledger, g.page_dates)[0]
    ev = {c.id: evidence_mod.record(c, g.page_dates, list(g.parties)) for c in ledger}
    runfmt.write_json(run_dir, "evidence", {"records": ev})
    evidence_counts.update(evidence_mod.unknown_counts(list(ev.values())), ev_records=len(ev))
    if getattr(ctx.config, "stance_status", False):
        ledger = evidence_mod.with_party_names(evidence_mod.with_stance(ledger, ev), list(g.parties))
        g = dataclasses.replace(g, ledger=evidence_mod.with_party_names(evidence_mod.with_stance(g.ledger, ev), list(g.parties)))
        evidence_counts["stance_lowered"] = sum(1 for c in ledger if c.id in ev and ev[c.id]["status"] != c.status)
    basis = (evidence_mod.basis(ev, {c.id: c for c in ledger}, list(g.parties))
             if getattr(ctx.config, "stance_status", False) else None)
    if start <= 2:
        health = transport.health() if hasattr(transport, "health") else None
        records = getattr(gatherer, "records", None)
        out = timed("analysis", lambda: stage_analysis(
            g, model, screen_list=getattr(gatherer, "screen_list", None), day=day, health=health,
            sec_refused=getattr(records, "sec_blocked", 0) or 0, stop=lambda: bool(ctx.stopped), own=proceedings))
        runfmt.write_json(run_dir, "analysis.partial" if ctx.stopped else "analysis", out)   # a tripped stage is
                                                                                             # never a checkpoint
    if ctx.stopped:                     # e.g. model errors while analysing: no report from a broken stage
        return stop_now()
    analysis = load_analysis(run_dir)
    if start <= 3:
        rep = timed("report", lambda: stage_report(question, g, ledger, analysis, model, day,
                                                   stop=lambda: bool(ctx.stopped), proceedings=proceedings,
                                                   basis=basis, aside_first=getattr(ctx.config, "aside_first", False)))
        report_cases.update(rep["cases"])
        tail = ".partial" if ctx.stopped else ""
        findings, notes = runfmt.split_notes(rep["markdown"])      # report.md: the findings only
        left = runfmt.process_lines(findings)
        runfmt.write_json(run_dir, "report" + tail, {**{k: v for k, v in rep.items() if k != "markdown"},
                                                    "process_notes": notes, "process_lines_left": left,
                                                    # the whole rendering before the split (the replay anchors)
                                                    "markdown_sha256": hashlib.sha256(rep["markdown"].encode("utf-8")).hexdigest()})
        runfmt.write_text(run_dir, "report" + tail + ".md", findings)
        runfmt.write_text(run_dir, "run_notes" + tail + ".md", "\n\n".join(notes) + ("\n" if notes else ""))
    if ctx.stopped:
        return stop_now()
    return ended("done", [])


# ---- the public entry point -------------------------------------------------------------------------------------

@dataclasses.dataclass
class RunResult:
    out: str
    status: str                      # done | stopped | refused
    stopped_because: List[str]
    report_path: str                 # "" when no report was written
    record: dict


TAPE_KINDS = ("search", "fetch", "get", "official")


def void_reasons(record: dict, limit: float) -> List[str]:
    """Why a decision run (a tape replay of a saved run's plan) cannot be scored: more than `limit` of one kind of tape
    key (search, fetch, get, official) was not on the tape, or a planning call that shapes the run was not in the plan log (an
    item's first queries, a lead round): its items are then not the saved run's. A second search round the saved run
    never planned is only reported (`plan.missing`): it answers nothing and sends no search, so it cannot favour us."""
    out = []
    tape = record.get("tape") or {}
    for k in TAPE_KINDS:
        calls, misses = (tape.get("calls") or {}).get(k, 0), (tape.get("misses") or {}).get(k, 0)
        if calls and misses / calls > limit:
            out.append(f"tape misses {misses}/{calls} on {k} (limit {limit:.0%})")
    plan = record.get("plan") or {}
    shaping = [m for m in plan.get("missing") or [] if m[0] == "leads" or m[-1] == 1]
    if shaping:
        out.append(f"planning calls that shape the run not in the plan log: {len(shaping)} "
                   f"({', '.join(str(m[0]) for m in shaping[:5])})")
    return out


def run_investigation(query: str, config, *, out: str, model, web, tape_mode: str, day=None, plan_log=None,
                      schedule: Optional[dict] = None,
                      screen_list=None, sec_contact: str = "", live_records: bool = True, model_name: str = "",
                      model_info: Optional[dict] = None, sources: Optional[Dict[str, str]] = None,
                      keys: Optional[Dict[str, bool]] = None, require_clean: bool = True, gpu_lock: bool = True,
                      preflight: Optional[Callable[[], dict]] = None, on_progress: Optional[Callable] = None,
                      cancel=None, lock_path: Optional[str] = None, from_stage: str = "gather", to_stage: str = "report") -> RunResult:
    """One investigation with our own planning, extraction, analysis and writing; synchronous (an async caller wraps
    it in a thread). `model`: the model for every kind (an LLMClient made with the run's call store and
    `config.model_concurrency`); `web`: the run's transport, built by the caller (live, recording, or a tape);
    `tape_mode`: what `web` is (live | record | replay | fill), for the record. `plan_log`: a saved run's plan log:
    its planning answers are replayed (decision runs: the queries are the saved run's) and the planning calls it
    does not hold are counted; None: the model plans. `schedule`: with `plan_log`, the saved run's record: its items
    are reached as it reached them and only the pages it started are read (gatherer.ScheduleTiming). `day`: the
    run's day (today when None). `gpu_lock`: hold the GPU lock for the run, then `preflight()` (its report goes
    in the record; a report with `ok` false refuses the run). `on_progress(event)`: called for each progress event, in order, under the log's lock: it must be fast and
    must not emit; an exception in it is counted in the record, never raised into the run. `cancel`: a
    threading.Event; once set, the run stops at its next check (between pages, model calls and sections; a call in
    flight ends at its own timeout)."""
    import contextlib
    import datetime
    import threading

    from investigator import gpulock
    from investigator.context import Clock, Progress
    from investigator.gatherer import Gatherer, LiveTiming, ModelExtractor, ScheduleTiming
    from investigator.plan import LoggedPlanner, ModelPlanner, RecordedPlanner
    from investigator.records import Records

    day = day or datetime.date.today()
    clock = Clock()
    log = os.path.join(out, "progress.jsonl")
    if os.path.exists(log):
        os.replace(log, log + time.strftime(".%Y%m%d-%H%M%S.earlier"))
    progress = Progress(log, clock)
    listener_errors: List[str] = []
    if on_progress is not None:
        def listen(event):
            try:
                on_progress(event)
            except Exception as e:          # the caller's callback never breaks a page or a stage
                if len(listener_errors) < 20:
                    listener_errors.append(f"{type(e).__name__}: {e}"[:200])
        progress.listeners.append(listen)
    ctx = RunContext(config=config, clock=clock, progress=progress)
    if getattr(model, "progress", "absent") is None:     # a live client reports its calls to the run's tripwires
        model.progress = progress
    if plan_log and tape_mode != "replay":
        raise ValueError("a saved plan is replayed only over a tape (tape mode replay): the void check needs it")
    if bool(plan_log) != bool(schedule):
        raise ValueError("a decision run needs both the saved run's plan log and its record (schedule)")
    planner = RecordedPlanner(plan_log) if plan_log else LoggedPlanner(ModelPlanner(
        model, planning_timeout=config.planning_timeout, query_timeout=config.query_timeout, case_angles=True, day=day))
    records = Records(web, sec_contact, day, clock, live=live_records, sleep=time.sleep if live_records else None)
    timing = (ScheduleTiming(schedule, [io014.claim_from(c) for c in schedule.get("ledger") or []], clock)
              if schedule else LiveTiming(clock))
    g = Gatherer(ctx, web, records, planner, ModelExtractor(model, config.extraction_timeout, cognates=config.cognates, repair=config.repair_replies,
                                foreign_check=config.foreign_check, line_quotes=config.line_quotes,
                                outcome_rules=config.outcome_rules), timing,
                 screen_list=screen_list, day=day, up_to_date=not schedule)
    checked: Dict[str, object] = {}

    def after() -> dict:
        add: Dict[str, object] = {"tape_mode": tape_mode,
                                  "plan": {"source": "plan_log" if plan_log else "model",
                                           **({"asked": planner.asked, "missing": [list(m) for m in planner.missing]}
                                              if plan_log else {})}}
        if not plan_log:
            add["plan_log"] = planner.log
        if checked:
            add["preflight"] = checked
        if listener_errors:
            add["on_progress_errors"] = list(listener_errors)
        if plan_log and tape_mode == "replay":
            add["coverage"] = timing.coverage(g.pages, getattr(g, "lead_rounds", []))
            add["timing"] = ("the saved run's schedule of items (which, in what order, carried, lead rounds, each item's "
                             "seconds) and its started pages; spares and passage ranking on our own claims")
        return add

    lock = gpulock.held(lock_path or gpulock.PATH) if gpu_lock else contextlib.nullcontext()
    done = threading.Event()

    def bridge():                           # the caller's cancel becomes the run's stop
        while True:
            if cancel.is_set():
                ctx.stop("cancelled")
                return
            if done.wait(0.1):
                return
    with lock as lock_files:
        sources = {**(sources or {}), **({"gpu_lock_files": ", ".join(lock_files)} if lock_files else {})}
        if preflight is not None:
            checked.update(preflight())
            if not checked.get("ok", False):
                os.makedirs(out, exist_ok=True)
                rec = {**base_record(query, day, ctx, model_name=model_name, model_info=model_info, keys=keys,
                                     sources=sources, tape_mode=tape_mode, screen=screen_list),
                       "status": "refused", "stopped_because": ["preflight failed"], "preflight": checked}
                runfmt.write_json(out, "record", rec)
                return RunResult(out, "refused", ["preflight failed"], "", rec)
        if cancel is not None:
            if cancel.is_set():
                ctx.stop("cancelled")
            threading.Thread(target=bridge, daemon=True).start()
        try:
            rec = run(query, out, ctx, transport=web, gatherer=g, model=model, day=day, sources=sources,
                      model_name=model_name, tape_mode=tape_mode, model_info=model_info, keys=keys,
                      require_clean=require_clean, record_after=after, proceedings=True, from_stage=from_stage, to_stage=to_stage)
        finally:
            done.set()
    if plan_log and tape_mode == "replay":
        rec["void"] = void_reasons(rec, config.tape_miss_limit)
        runfmt.write_json(out, "record", rec)
    path = os.path.join(out, "report.md")
    return RunResult(out, rec["status"], list(rec.get("stopped_because") or []),
                     path if rec["status"] == "done" and os.path.exists(path) else "", rec)

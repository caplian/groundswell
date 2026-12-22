"""The cross-cutting part of the report by the structured writer: explanations, contradictions as claim pairs, timeline, gaps and leads come back as data."""
from __future__ import annotations

import dataclasses
import json
import re
from typing import Dict, List, Optional, Tuple

from investigator import render as rd, sentences as sx
from investigator import structured as st
from investigator.io014 import Claim
from investigator.sentences import claim_date
from investigator.ledger_view import _EXPLAIN_REQUEST, influence_claims, ledger_text

PARTS = ("explanations", "contradictions", "timeline", "gaps", "leads")
MAX_EVIDENCE = 6        # items per For/Against list
_ITEM = {"type": "object", "properties": {"text": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}}},
         "required": ["text", "claims"], "additionalProperties": False}
PART_SCHEMAS = {
    "explanations": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "for": {"type": "array", "items": _ITEM, "maxItems": MAX_EVIDENCE},
        "against": {"type": "array", "items": _ITEM, "maxItems": MAX_EVIDENCE},
        "confirm": {"type": "string"}, "refute": {"type": "string"}, "missing": {"type": "string"}},
        "required": ["title", "for", "against", "confirm", "refute", "missing"], "additionalProperties": False}},
    "contradictions": {"type": "array", "items": {"type": "object", "properties": {
        "a": {"type": "string"}, "b": {"type": "string"}, "what": {"type": "string"}, "measure": {"type": "string"}},
        "required": ["a", "b", "what", "measure"], "additionalProperties": False}},
    "timeline": {"type": "array", "items": {"type": "object", "properties": {
        "date": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}}, "event": {"type": "string"}},
        "required": ["date", "claims", "event"], "additionalProperties": False}},
    "gaps": {"type": "array", "items": _ITEM},
    "leads": {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}},
                                         "required": ["text"], "additionalProperties": False}},
}


def schema(parts=PARTS) -> dict:
    return {"type": "object", "properties": {p: PART_SCHEMAS[p] for p in parts}, "required": list(parts),
            "additionalProperties": False}


CROSS_PROMPT_JSON = """From the claims below, write the cross-cutting part of an investigative report, as JSON
and nothing else.

Request: {question}

Claims (id | status | tier | claim | source):
{ledger}

Return an object with these keys; every "text", "event", "title" and line is in {language}, without claim ids,
brackets, bold labels, notes or comments of your own (code adds citations):
- "explanations": at least two explanations of the main event when the claims allow, else one. Each: "title" (the
  factor the explanation puts forward, in a few words, with no cause verb: "Personal conduct of the CEO", not
  "Resignation driven by personal conduct"), "for" (at most 6 items, the strongest first: each one short sentence in
  your own words with the claims that support it; an explanation no claim supports is not listed), "against" (at most 6
  items with the claims that speak against it, or an empty list), "confirm"
  (what would confirm it), "refute" (what would refute it), "missing" (what is missing).{influence}
- "contradictions": pairs of claims that disagree about the same thing: {{"a": id, "b": id, "what": the disagreement
  in a few words, "measure": the one thing both give a value for}}. Only real conflicts: two sources that cannot both be
  right about the same thing. Different steps of one process (decided, announced, filed, effective) have their own
  dates and do not conflict; a party that later says or does something else has changed its position, which is not a
  conflict. Differences of wording, detail or scope are not conflicts. An empty list when there are none.
- "timeline": events of this case only (the conduct, how it came to light, investigations, charges, penalties, and
  changes the case itself caused): {{"date": the date as the cited claims give it (YYYY-MM-DD, YYYY-MM or YYYY),
  "claims": ids, "event": one line}}. Leave out a party's history that no claim ties to the case.
- "gaps": the central facts of the request these claims leave unproven, one per item ({{"text", "claims"}}); cite a
  claim when the claim itself states the limit.
- "leads": specific records, documents or parties to request or check next ({{"text"}}), based only on gaps.
Use only these claims. Never write "the ledger" or "the evidence". Never present an allegation as established fact. Sequence is not cause: do not say one event
caused another unless a claim states it, and then say who states it. Every number and date must appear in the claims
you cite (or, in a line that cites nothing, in these claims). Keep each part short."""


@dataclasses.dataclass
class Cross:
    explanations: list
    contradictions: list
    timeline: list
    gaps: list
    leads: list


def _ok_items(x, keys) -> bool:
    return isinstance(x, list) and all(isinstance(i, dict) and all(k in i for k in keys) for i in x)


def parse(data, parts=PARTS) -> Tuple[Dict[str, list], List[st.Problem]]:
    out, probs = {}, []
    if not isinstance(data, dict):
        return {}, [st.Problem(-1, "schema:" + p, "the reply must be a JSON object") for p in parts]
    need = {"explanations": ("title", "for", "against", "confirm", "refute", "missing"), "contradictions": ("a", "b", "what", "measure"),
            "timeline": ("date", "claims", "event"), "gaps": ("text", "claims"), "leads": ("text",)}
    for p in parts:
        if _ok_items(data.get(p), need[p]):
            out[p] = data[p]
        else:
            probs.append(st.Problem(-1, "schema:" + p, f'"{p}" must be a list of objects with {", ".join(need[p])}'))
    return out, probs


def _texts(ids, claims) -> List[str]:
    return [f"{claims[i].claim} {claims[i].quote} {claims[i].date}" for i in ids if i in claims]


def _factor_of(title: str, m) -> str:
    """A title rewritten as the factor it puts forward: "Resignation driven by personal conduct" -> "Personal conduct";
    "MCAS caused the crashes" -> "MCAS"."""
    after = re.sub(r"^(?:by|of|from)\s+", "", title[m.end():].strip(" .,;:"), flags=re.I)
    before = title[:m.start()].strip(" .,;:")
    passive = re.search(r"\b(?:by|of|from)$", m.group(0), re.I) or re.match(r"^(?:by|of|from)\b", title[m.end():].strip(), re.I)
    pick = after if passive or not before else before
    pick = pick or title
    return pick[0].upper() + pick[1:]


def _line_problems(part: str, text: str, ids: List[str], claims: Dict[str, Claim], case_nums: set,
                   idx: int = -1, title: bool = False) -> List[st.Problem]:
    """The rules every writer line meets: no ids/labels/notes, no ledger words, numbers and dates from its claims (or
    from the case ledger when it cites none), cause words supported."""
    probs = []

    def bad(check, reason):
        probs.append(st.Problem(idx, f"{check}:{part}", reason, text))
    if not text.strip():
        return probs
    if re.search(r"\[C\d+|\*\*", text) or sx.LEAK_NOTE.search(" " + text) or re.match(r"\s*\*?(?:Note|Correction)\s*:", text, re.I):
        bad("writer_notes", "no claim ids, bold labels or notes of your own in the text")
    if re.search(r"\bledger\b", text, re.I) or sx.LEDGER_STATEMENT.search(text):
        bad("ledger_statements", "do not speak of the ledger or of all the evidence")
    cited = _texts(ids, claims)
    pool = set().union(*(sx.numbers_in(t) for t in cited)) if cited else case_nums
    missing = sorted(sx.numbers_in(text) - pool)
    if missing:
        bad("numbers_not_in_cited_claims", f"the numbers or dates {', '.join(missing)} are not in "
                                           + ("its cited claims" if cited else "the ledger"))
    if sx.CAUSE_ANY.search(text) and not sx.whether_cause(text) and not (cited and sx.cause_supported(text, cited)):
        m = sx.CAUSE_ANY.search(text)
        bad("cause_wording_without_support",
            f'the title uses the cause word "{m.group(0)}": name the factor with no cause verb, for example '
            f'"{_factor_of(text, m)}"' if title else "no cited claim states this cause; say what happened in order")
    return probs


def undated(entry: dict, claims: Dict[str, Claim]) -> bool:
    """Code's split: an entry is undated when none of its cited claims gives a year (empty or year unstated)."""
    days = [claim_date(claims[i]) for i in entry.get("claims", []) if i in claims]
    return not any(re.search(r"\d{4}", d or "") for d in days)


_BOUND = re.compile(r"^\s*(by|before|after|since|as of)\s+(\d{4}(?:-\d{2}){0,2})\b")
_DAY = re.compile(r"^\s*(\d{4}(?:-\d{2}){0,2})\b")        # a day, a month or a year, as the ledger writes them


def _day_and_bound(c: Claim) -> Tuple[str, str]:
    """(day, bound word or "") of a claim's date."""
    d = c.date or ""
    m = _BOUND.match(d)
    if m:
        return m[2], m[1]
    m = _DAY.search(d)
    return (m[1], "") if m else ("", "")


def _is_record(c: Claim) -> bool:
    from investigator import evidence as E
    return E.source_kind(c.url, c.title, c.quote, c.tier) == "record"


def date_pair_problem(a: Claim, b: Claim) -> str:
    """Why two claims' dates are no conflict ("" when they may be one): a bound the other date fits, or a record's date and a press date a day apart."""
    import datetime as _dt
    (da, ka), (db, kb) = _day_and_bound(a), _day_and_bound(b)
    if not da or not db or da == db and not (ka or kb):
        return ""
    for (d1, k1), (d2, _) in (((da, ka), (db, kb)), ((db, kb), (da, ka))):
        if k1 in ("by", "before", "as of") and d2[:len(d1)] <= d1 or k1 in ("after", "since") and d2[:len(d1)] >= d1:
            return f"one date is a bound ({k1} {d1}) that the other date ({d2}) fits: no conflict; give both as the sources do"
    if not (ka or kb) and len(da) == len(db) == 10 and _is_record(a) != _is_record(b):
        gap = abs((_dt.date.fromisoformat(da) - _dt.date.fromisoformat(db)).days)
        if gap == 1:
            return ("a record's date and a press date one day apart: the press often gives the day it was announced or "
                    "reported, not a conflict; say which date each source gives")
    return ""


def validate(parts: Dict[str, list], case_ids: List[str], claims: Dict[str, Claim]) -> List[st.Problem]:
    """Problem.index is the item's index within its part (check "rule:part"), so a failing item can be withdrawn alone."""
    probs: List[st.Problem] = []
    allowed = set(case_ids)
    case_nums = set().union(*(sx.numbers_in(t) for t in _texts(case_ids, claims))) if case_ids else set()

    def add(part, n, check, reason, text=""):
        probs.append(st.Problem(n, f"{check}:{part}", reason, text))

    def ids_ok(part, n, ids):
        stray = [i for i in ids if i not in allowed]
        if stray:
            add(part, n, "claim_ids", f"cites {', '.join(stray)}, which are not in the ledger")
    for n, e in enumerate(parts.get("explanations", [])):
        if not e["for"]:
            add("explanations", n, "claim_ids", "an explanation needs claims that support it", e["title"])
        if len(e["for"]) > MAX_EVIDENCE or len(e["against"]) > MAX_EVIDENCE:
            add("explanations", n, "too_many", f"at most {MAX_EVIDENCE} items for and {MAX_EVIDENCE} against: "
                                               "keep the strongest", e["title"])
        own = [i for x in e["for"] + e["against"] for i in x["claims"]]
        for x in e["for"] + e["against"]:
            ids_ok("explanations", n, x["claims"])
            probs += _line_problems("explanations", x["text"], x["claims"], claims, case_nums, n)
        for line in (e["title"], e["confirm"], e["refute"], e["missing"]):    # the writer's inference: cites nothing
            probs += _line_problems("explanations", line, [], claims, case_nums, n, title=line is e["title"])
            if sx.influence_in(line) and not any(sx.influence_in(claims[i].claim) for i in own if i in claims):
                add("explanations", n, "influence", "no cited claim states this influence", line)
    seen = set()
    for n, c in enumerate(parts.get("contradictions", [])):
        ids_ok("contradictions", n, [c["a"], c["b"]])
        pair = frozenset((c["a"], c["b"]))
        if c["a"] == c["b"]:
            add("contradictions", n, "pair", "a contradiction needs two different claims", c["what"])
        elif pair in seen:
            add("contradictions", n, "pair", "this pair is listed twice", c["what"])
        seen.add(pair)
        if c["a"] in claims and c["b"] in claims and c["a"] != c["b"]:
            why = date_pair_problem(claims[c["a"]], claims[c["b"]])
            if why:
                add("contradictions", n, "pair", why, c["what"])
        for line in (c["what"], c["measure"]):
            probs += _line_problems("contradictions", line, [c["a"], c["b"]], claims, case_nums, n)
    for n, t in enumerate(parts.get("timeline", [])):
        ids_ok("timeline", n, t["claims"])
        if not t["claims"]:
            add("timeline", n, "claim_ids", "a timeline entry must cite its claims", t["event"])
        probs += _line_problems("timeline", t["event"], t["claims"], claims, case_nums, n)
        if t["claims"] and not undated(t, claims):
            days = sorted({claim_date(claims[i]) for i in t["claims"] if i in claims} - {""})
            # the entry's date is the claims' date, or less precise (a year of a full date); never more precise
            if not t["date"].strip() or not any(d.startswith(t["date"].strip()) for d in days):
                add("timeline", n, "date", f'the date {t["date"]} is not the date its claims give ({", ".join(days)})',
                    t["event"])
    for n, g in enumerate(parts.get("gaps", [])):
        ids_ok("gaps", n, g["claims"])
        probs += _line_problems("gaps", g["text"], g["claims"], claims, case_nums, n)
    for n, l in enumerate(parts.get("leads", [])):
        probs += _line_problems("leads", l["text"], [], claims, case_nums, n)
    return probs


def _cite(ids: List[str]) -> str:
    return f" [{', '.join(ids)}]" if ids else ""


def _sent(text: str, ids: List[str]) -> str:
    t = text.strip()
    end = t[-1] if t and t[-1] in ".!?" else "."
    return (t[:-1] if t and t[-1] in ".!?" else t) + _cite(ids) + end


def _said(text: str, ids: List[str], claims: Dict[str, Claim]) -> str:
    """A writer line that cites claims, rendered as a section sentence whose label code set from the claims' rows:
    a line resting on a claim that is not a documented T1 record names who says it, in the sentence or as
    "(according to ...)". A line that cites nothing is the writer's own inference."""
    cited = [claims[i] for i in ids if i in claims]
    if not cited:
        return _sent(text, ids)
    if all(c.status == "documented" and c.tier == 1 for c in cited):
        return st.render_sentence(st.Sentence(text, ids, "fact"), claims)
    kind = "alleged" if any(c.status == "alleged" for c in cited) else "reported"
    return st.render_sentence(st.Sentence(text, ids, kind, settled=True), claims)


def render(parts: Dict[str, list], claims: Dict[str, Claim]) -> str:
    out = ["## Competing explanations", ""]
    for n, e in enumerate(parts.get("explanations", []), 1):
        out += [f"**Explanation {n}: {e['title'].strip().rstrip('.')}.**",
                "*   **For:** " + " ".join(_said(x["text"], x["claims"], claims) for x in e["for"][:MAX_EVIDENCE]),
                "*   **Against:** " + (" ".join(_said(x["text"], x["claims"], claims)
                                                for x in e["against"][:MAX_EVIDENCE]) or "None."),
                "*   **What would confirm it:** " + _sent(e["confirm"], []),
                "*   **What would refute it:** " + _sent(e["refute"], []),
                "*   **Missing:** " + _sent(e["missing"], []), ""]
    out += ["## Contradictions", ""]
    pairs = parts.get("contradictions", [])
    if not pairs:
        out.append("None found.")
    for c in pairs:
        a, b = claims.get(c["a"]), claims.get(c["b"])
        if a and b:
            out.append(f"*   **{c['what'].strip().rstrip('.')}:** {a.claim.rstrip('.')} [{a.id}] against "
                       f"{b.claim.rstrip('.')} [{b.id}].")
    out += ["", "## Timeline", ""]
    dated = [t for t in parts.get("timeline", []) if not undated(t, claims)]
    later = [t for t in parts.get("timeline", []) if undated(t, claims)]
    for t in sorted(dated, key=lambda t: t["date"]):
        out.append(f"*   **{t['date']}:** {_said(t['event'], t['claims'], claims)}")
    if not dated and not later:                     # never an empty heading
        out.append("None found.")
    if later:
        out += ["", "**Undated**"] + [f"*   {_said(t['event'], t['claims'], claims)}" for t in later]
    out += ["", "## What the evidence does not establish", ""]
    out += [f"*   {_said(g['text'], g['claims'], claims)}" for g in parts.get("gaps", [])] or ["None found."]
    out += ["", "## Open leads for a human reporter", ""]
    out += [f"*   {_sent(l['text'], [])}" for l in parts.get("leads", [])] or ["None found."]
    return "\n".join(out).rstrip() + "\n"


# which part a detector's finding belongs to (writer_map keys)
DETECTOR_PART = {"date_steps_moved_from_contradictions": "contradictions", "figures_of_different_measures_moved": "contradictions",
                 "scope_notes_moved_from_contradictions": "contradictions", "contradiction_backrefs_dropped": "contradictions",
                 "contradictions_withdrawn_by_writer_note": "contradictions", "timeline_dates_relabelled": "timeline",
                 "timeline_years_flagged": "timeline", "explanations_influence_unsupported": "explanations"}


@dataclasses.dataclass
class CrossResult:
    text: str
    attempts: List[dict]
    dropped_parts: List[str]
    fallback_edits: Dict[str, list]
    pre_text: str = ""          # the rendering before failing items were withdrawn


def write_cross(client, question: str, case: List[Claim], claims: Dict[str, Claim], day=None,
                language: str = "the language of the request", max_retries: int = 2, max_tokens: int = 8192,
                limit: int = 500) -> CrossResult:
    """case: the claims the report is written from; claims: the whole ledger by id. Retries ask again only for the failing parts; a part still failing after the last retry is dropped from the
    rendering with a visible note."""
    from investigator.section_writer import RETRY_KEYS, _feedback, _item_text
    ids = [c.id for c in case[:limit]]
    inf = influence_claims(case[:limit])
    influence = ("\n" + _EXPLAIN_REQUEST.format(ids=", ".join(inf[:12]))) if inf else ""
    prompt = CROSS_PROMPT_JSON.format(question=question, ledger=ledger_text(case, limit), language=language,
                                      influence=influence.replace("\n", "\n  "))
    messages = [{"role": "user", "content": prompt}]
    got: Dict[str, list] = {}
    todo = list(PARTS)
    attempts: List[dict] = []
    problems: List[st.Problem] = []
    for attempt in range(max_retries + 1):
        reply = client.chat("cross", messages, schema=schema(todo), max_tokens=max_tokens)
        try:
            data = json.loads(reply)
        except ValueError:
            data = None
        new, problems = parse(data, todo)
        for part in todo:                           # a part asked for again and not returned well is not kept stale
            if part not in new:
                got.pop(part, None)
        cut = getattr(client, "last_finish", "") == "length"
        if data is None and cut:
            problems = [st.Problem(-1, "schema:" + p, "reply cut off at the length limit: shorter parts") for p in todo]
        got.update(new)
        problems += validate({p: got[p] for p in todo if p in got}, ids, claims)
        if not problems:
            worded, _ = st.render_rules(render(got, claims), claims, day)
            out, ch = rd.final_pass(worded, claims, day)
            problems = [st.Problem(-1, f"{k}:{DETECTOR_PART.get(k, 'explanations')}",
                                   f"the report check {k} would change this", _item_text(v[0]))
                        for k, v in ch.items() if v and k in RETRY_KEYS]
        attempts.append({"parts": list(todo), "reply": reply, "problems": [dataclasses.asdict(p) for p in problems]})
        if not problems or attempt == max_retries:
            break
        todo = [p for p in PARTS if any(x.check.endswith(":" + p) for x in problems)]
        messages = messages + [{"role": "assistant", "content": reply}, {"role": "user", "content": _feedback(problems)
                               + f"\nReturn only these keys: {', '.join(todo)}."}]
    pre_text = st.render_rules(render(got, claims), claims, day)[0]
    dropped: List[str] = []
    for p in problems:                              # data-validator failures left after the last retry
        rule, part = p.check.split(":", 1) if ":" in p.check else (p.check, "")
        if rule in RETRY_KEYS or part not in PARTS or rule == "too_many":     # the renderer keeps the first six
            continue
        if rule == "schema" or p.index < 0:
            got[part] = []
            dropped.append(f"{part} (all)")
        elif p.index < len(got.get(part, [])) and got[part][p.index] is not None:
            got[part][p.index] = None
            dropped.append(f"{part} item {p.index + 1}")
    got = {k: [x for x in v if x is not None] for k, v in got.items()}
    failing = sorted(set(dropped))
    raw = render(got, claims)
    text, _ = st.render_rules(raw, claims, day)
    out, ch = rd.final_pass(text, claims, day)
    fallback = {k: v for k, v in ch.items() if v and k in RETRY_KEYS}
    if fallback:
        text, _ = rd.final_pass(raw, claims, day)
    if failing:
        text = text.rstrip("\n") + "\n\n" + f"*Withdrawn by the checks: {'; '.join(failing)}.*\n"
    return CrossResult(text=text, attempts=attempts, dropped_parts=failing, fallback_edits=fallback, pre_text=pre_text)

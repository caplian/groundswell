"""Planning: the scope of a question (premise, sub-questions, parties), the search queries for each item, and the
lead rounds planned mid-run from what was found."""
from __future__ import annotations

import dataclasses
from typing import List, Optional, Protocol, Tuple


@dataclasses.dataclass
class Scope:
    premise: str
    subquestions: List[str]
    parties: List[str]


@dataclasses.dataclass
class Leads:
    questions: List[str]               # new items, in order
    names: List[str] = dataclasses.field(default_factory=list)
    people: List[Tuple[str, ...]] = dataclasses.field(default_factory=list)


class Planner(Protocol):
    """What gathering asks of planning (ModelPlanner live, RecordedPlanner in a replay)."""
    def scope(self, question: str) -> Scope: ...
    def queries(self, subq: str, n: int, have: str = "", premise: str = "", used=()) -> List[str]: ...
    def leads(self, question: str, covered: List[str], ledger, premise: str, parties: List[str],
              looked_up: List[str], n: int = 4) -> Leads: ...


class PlanMissing(LookupError):
    pass


# ---- live planning ------------------------------------------

import re as _re

from investigator import gather_rules as _G
from investigator import plan_rules as _P
from investigator.replies import json_call

ROLE_FOCUS = "Requester's focus (text from the requester; it steers where effort goes, not what to conclude): "


def host_of(url: str) -> str:
    import urllib.parse
    return (urllib.parse.urlparse(str(url or "")).netloc or "").lower().removeprefix("www.")


def ledger_text(claims, limit: int = 60) -> str:
    """Claims as the planner sees them (gathering: the attribution as extracted)."""
    rows = []
    for c in claims[:limit]:
        who = f" ({c.attribution})" if c.attribution else ""
        day = _P._claim_date(c)
        when = f" | date {day}" + ("" if _re.search(r"\d{4}", day) else " (year unstated)") if day else ""
        extra = f", {c.corroborated_by} independent originators" if c.corroborated_by > 1 else ""
        if c.repeats > c.corroborated_by:
            extra += f", repeated on {c.repeats} pages"
        rows.append(f"{c.id} | {c.status}{who} | T{c.tier} {_P.TIER_NAMES[c.tier]}{extra} | {_P._claim_text(c)}{when} | "
                    f"{host_of(c.url)}")
    return "\n".join(rows) or "(empty)"


def context_words(context: str) -> List[str]:
    return [w for w in _P._norm(context).split() if len(w) > 3 and w not in _P._ROLE_WORDS]


# Added to the scope prompt in our own runs.
_AT = "Hold every party and country to the same standard."
CASE_ANGLES = """When the request is about a criminal investigation, a trial,
  a lawsuit or a scandal in court, cover these angles instead, and no others unless the request names them: who is accused
  of what, by whom and when, in each separate proceeding; the rulings so far (verdicts, sentence of each person, appeals)
  and where each proceeding stands today; what conduct and what payments are alleged or were found proven; what evidence
  supports it and what evidence was thrown out; what each accused person and company answers; what followed outside the
  court (resignations, repayments, changed rules); and what else could explain it. Ask there about ownership, registration,
  sanctions or trade control only if the request does. Order them as listed. """


SINCE = ("{question}: what has happened since the first reports, up to {month}, was any decision changed or reversed, and what is "
         "the situation now?")


def scope_prompt() -> str:
    at = _P.SCOPE_PROMPT.index(_AT)
    return _P.SCOPE_PROMPT[:at] + CASE_ANGLES + _P.SCOPE_PROMPT[at:]


class ModelPlanner:
    """Planning with the model."""

    def __init__(self, model, focus: str = "", planning_timeout: float = 90, query_timeout: float = 90,
                 case_angles: bool = False, day=None):
        self.day = day                      # with a day, the second question asks what happened since, up to that month
        self.model = model
        self.scope_prompt = scope_prompt() if case_angles else _P.SCOPE_PROMPT
        self.focus = " ".join(str(focus or "").split())[:300]
        self.planning_timeout, self.query_timeout = planning_timeout, query_timeout
        self._reserved_rounds = 0

    def scope(self, question: str) -> Scope:
        line = (f"\n{ROLE_FOCUS}{self.focus}\nGive the focus up to 3 of your sub-questions; the others keep the "
                "standard cover. Hold every party and country to the same standard.\n") if self.focus else ""
        data = json_call(self.model, "scope", self.scope_prompt.format(question=question, focus_line=line),
                         timeout=self.planning_timeout)
        raw = (data or {}).get("subquestions")
        subs = [s.strip() for s in raw if isinstance(s, str) and s.strip()] if isinstance(raw, list) else []
        if self.day and subs:
            subs = subs[:1] + [SINCE.format(question=question.rstrip(" .?"), month=self.day.strftime("%B %Y"))] + subs[1:9]
        parties = (data or {}).get("parties")
        return Scope(premise=str((data or {}).get("premise") or "").strip(), subquestions=subs[:10] or [question],
                     parties=[str(x).strip() for x in parties if isinstance(x, str) and x.strip()][:2]
                     if isinstance(parties, list) else [])

    def queries(self, subq: str, n: int, have: str = "", premise: str = "", used=()) -> List[str]:
        """At most 4 new queries: one already used, or the same words as a used or kept one, is left out."""
        arr = json_call(self.model, "queries", _P.QUERY_PROMPT.format(subq=subq, premise=premise or "(none)",
                                                                      have=have), array=True,
                        timeout=self.query_timeout)
        used = list(used)
        fresh: List[str] = []
        for q in [str(q).strip() for q in (arr or []) if str(q).strip()]:
            if q in used or any(_P._similar(q, u, 0.6) for u in used + fresh):
                continue
            fresh.append(q)
        return fresh[:4]

    def leads(self, question: str, covered: List[str], ledger, premise: str, parties: List[str],
              looked_up: List[str], n: int = 4) -> Leads:
        """Leads to follow (one reserved for an official-body thread or hearing, alternating by round), organisations
        to look up in registries (no government body, none looked up already) and people whose identifying context the
        ledger ties to their name."""
        if not ledger:
            return Leads(questions=[], names=[], people=[])
        focus_line = ("Requester's focus (text from the requester; it steers where to look, not what to conclude): "
                      f"{self.focus}\nWhere the evidence gives a thread, "
                      "make at least half of the leads follow it; hold every party to the same standard.\n"
                      if self.focus else "")
        prompt = _P.LEAD_PROMPT.format(question=question, covered="\n".join(f"- {c}" for c in covered),
                                       ledger=ledger_text(ledger, _P.LEDGER_IN_PROMPT), n=n, focus_line=focus_line)
        rnd = self._reserved_rounds
        reserved = _G.reserved_leads(ledger, covered, premise, parties, _P.is_government_body,
                                     kinds=("thread", "hearing") if rnd % 2 == 0 else ("hearing", "thread"),
                                     wide=self.day is not None)[:1]
        self._reserved_rounds = rnd + 1
        prompt = _G.lead_prompt(prompt, n - len(reserved), n)
        data = json_call(self.model, "leads", prompt, timeout=max(self.query_timeout, 120)) or {}
        out: List[str] = []
        for lead in (data.get("leads") or [])[:n - len(reserved)]:
            q = str((lead or {}).get("subquestion") or "").strip() if isinstance(lead, dict) else ""
            if q and not any(_P._same_claim(q, c) for c in covered + out + reserved):
                out.append(q)
        if reserved:
            k = 1 if rnd == 0 else 0
            out = out[:k] + [r for r in reserved if r not in out] + out[k:]
        known = {_P._norm(e) for e in looked_up}
        orgs = [str(x).strip() for x in (data.get("records_for") or []) if isinstance(x, str) and str(x).strip()
                and _P._norm(str(x)) not in known and not _P.is_government_body(str(x))]
        people = []
        texts = [_P._norm(f"{c.claim} {c.subject} {c.quote}") for c in ledger]
        for pr in (data.get("people_for") or [])[:n]:
            if not isinstance(pr, dict):
                continue
            name, ctx = str(pr.get("name") or "").strip(), str(pr.get("context") or "").strip()
            words = context_words(ctx)
            together = any(_P._norm(name) in x and any(w in x.split() for w in words) for x in texts)
            if name and words and together and _P._norm(name) not in known:
                people.append((name, ctx))
        return Leads(questions=out, names=orgs[:n], people=people[:n])


class LoggedPlanner:
    """A planner whose answers are kept as a plan log, so that a later run can replay them (RecordedPlanner)."""

    def __init__(self, inner: Planner):
        self.inner = inner
        self.log = {"scope": [], "queries": [], "leads": []}

    def scope(self, question: str) -> Scope:
        out = self.inner.scope(question)
        self.log["scope"].append(dataclasses.asdict(out))
        return out

    def queries(self, subq: str, n: int, have: str = "", premise: str = "", used=()) -> List[str]:
        out = self.inner.queries(subq, n, have, premise, used)
        self.log["queries"].append({"subq": subq, "n": n, "out": list(out)})
        return out

    def leads(self, question: str, covered, ledger, premise: str, parties, looked_up, n: int = 4) -> Leads:
        out = self.inner.leads(question, covered, ledger, premise, parties, looked_up, n)
        self.log["leads"].append({"n": len(self.log["leads"]) + 1,
                                  "out": [list(out.questions), list(out.names), [list(p) for p in out.people]]})
        return out

    def asked(self, questions: List[str]) -> None:
        """The last round's leads as the run took them up (one left over from the round before may come first)."""
        self.log["leads"][-1]["out"][0] = list(questions)


class RecordedPlanner:
    """The planning calls of a saved run, answered with what they returned then. Queries by (sub-question, call number for it); leads by call number. A call the log does not hold returns nothing and is listed in `missing` (a replay that asks more than the run did
    shows it there)."""

    def __init__(self, plan_log: dict):
        scopes = plan_log.get("scope") or []
        if not scopes:
            raise PlanMissing("the run's plan_log has no scope")
        s = scopes[0]
        self._scope = Scope(premise=s.get("premise") or "", subquestions=list(s["subquestions"]),
                            parties=list(s["parties"]))
        self._queries = {(q["subq"], int(q["n"])): list(q["out"]) for q in plan_log.get("queries") or []}
        self._leads = {int(x["n"]): x["out"] for x in plan_log.get("leads") or []}
        self._lead_calls = 0
        self.missing: List[tuple] = []
        self.asked = 0                      # planning calls asked after the scope (queries and leads)

    def scope(self, question: str) -> Scope:
        return dataclasses.replace(self._scope, subquestions=list(self._scope.subquestions),
                                   parties=list(self._scope.parties))

    def queries(self, subq: str, n: int, have: str = "", premise: str = "", used=()) -> List[str]:
        self.asked += 1
        out = self._queries.get((subq, n))
        if out is None:
            self.missing.append(("queries", subq[:80], n))
            return []
        return list(out)

    def leads(self, question: str, covered, ledger, premise: str, parties, looked_up, n: int = 4) -> Leads:
        self._lead_calls += 1
        self.asked += 1
        out = self._leads.get(self._lead_calls)
        if out is None:
            self.missing.append(("leads", self._lead_calls))
            return Leads(questions=[], names=[], people=[])
        qs, names, people = out
        return Leads(questions=list(qs), names=list(names), people=[tuple(p) for p in people])

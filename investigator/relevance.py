"""Which claims are about the matter of the request: the model gives every claim one word (it may leave none out), then
looks again at those it set aside. Only the place of a whole section rests on this (tidy.py): no claim is dropped for it."""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from investigator.analysis_rules import _norm, is_country_key
from investigator.empty_sections import ASIDE, BEYOND, names_target
from investigator.io014 import Claim

BATCH, AGAIN = 45, 20        # claims per call
MAX_TOKENS = 3072
BACKGROUND_MAX = 12          # claims printed per question

FIRST = """Judge every claim below for an investigative report. Answer in JSON only: each id with one word.

Request: {question}

Claims (id | date | status | claim):
{rows}

"need": the report would be wrong or incomplete without this fact. That is: what happened, when and where, who was harmed and the cause
 found; who is accused, charged, convicted, fined or cleared, of what and by whom; a penalty or its amount, and whether it is
 final; what was paid, to whom, what for; how it was done; what a court or an inquiry found; evidence thrown out; an appeal, a
 complaint to another court, the newest state of a matter; a request to seize assets; what an accused or responsible party
 answers; a direct consequence (a resignation, a removal, a repayment, a ban, a changed rule).
"detail": about the matter, but a reader could do without it (an address, a date of a minor step, how a company was set up).
"no": about something else: company background, shareholders, general rules, or a dispute about a different kind of conduct
 than the request asks about, even when the same company or person is in it.
A separate trial or charge over the same conduct, or against the same accused person for it, belongs to the request.
Judge each claim by itself, even when another says the same."""

SECOND = """An editor set these claims aside as not belonging to the matter of the request below. Check each one. Answer in JSON only: each id with one word.

Request: {question}

Facts of the matter:
{have}

Claims set aside (id | date | status | claim):
{rows}

"same": the claim is about the very conduct the request and the facts are about, or a ruling, payment, reason, answer or
 consequence of that conduct.
"other": another dispute, offence, deal or victim, even when the same company or person is in it; or a company, a person, a rule
 or an institution described in general."""


ANSWERS = """A report on the request below also asks a wider question. Judge every claim. Answer in JSON only: each id with one word.

Request: {request}
Wider question: {question}

Claims (id | date | status | claim):
{rows}

"yes": the claim gives a fact a reader asking the wider question wants: a name, a share, an amount, a place, a date, a rule or a
 decision that answers it or a part of it.
"other_case": it tells of another dispute, trial, offence, fraud or victim than the request is about, even when the same company
 or person is in it, as a party, a victim or a winner.
"no": it does not answer the wider question: a formality of a document or a web page, an officer's signature, a general remark,
 or a fact about something else."""


def _row(c: Claim) -> str:
    return f"{c.id} | {c.date or '-'} | {c.status} | {c.claim[:260]}"


def _ask(client, claims: List[Claim], words: List[str], prompt: str) -> Dict[str, str]:
    ids = [c.id for c in claims]
    schema = {"type": "object", "properties": {i: {"type": "string", "enum": words} for i in ids}, "required": ids,
              "additionalProperties": False}
    reply = json.loads(client.chat("relevance", [{"role": "user", "content": prompt}], schema=schema, max_tokens=MAX_TOKENS))
    return {i: reply.get(i, words[0]) for i in ids}          # an id the reply lacks is kept


def set_aside(client, question: str, claims: List[Claim], stop: Optional[Callable[[], bool]] = None) -> Tuple[Set[str], str]:
    """(ids of the claims about something else than the request, why there is no answer). When a call fails or the run is
    stopping the set is empty, every claim counts as being about the matter, and the reason goes in the record."""
    got: Dict[str, str] = {}
    try:
        for k in range(0, len(claims), BATCH):
            if stop and stop():
                return set(), "stopping"
            part = claims[k:k + BATCH]
            got.update(_ask(client, part, ["need", "detail", "no"], FIRST.format(question=question, rows="\n".join(map(_row, part)))))
        have = "\n".join(f"- {c.claim[:170]}" for c in claims if got[c.id] == "need")
        out = [c for c in claims if got[c.id] == "no"]
        aside: Set[str] = set()
        for k in range(0, len(out), AGAIN):
            if stop and stop():
                return set(), "stopping"
            part = out[k:k + AGAIN]
            again = _ask(client, part, ["same", "other"], SECOND.format(question=question, have=have, rows="\n".join(map(_row, part))))
            aside |= {i for i, v in again.items() if v == "other"}
        return aside, ""
    except Exception as e:     # the report never fails for this step: without it no section moves
        return set(), f"{type(e).__name__}: {e}"[:200]


def names_a_party(c: Claim, parties: Iterable[str]) -> bool:
    """The claim or its subject names a party of the case; a country alone is no party (half the news names it)."""
    return any(names_target(c, p, unnamed=False) for p in parties if not is_country_key(_norm(p)))


# questions about the matter itself (its course, its reasons): a fact beside the matter answers none of them, and other
# cases came in here
_WEIGHS = re.compile(r"\b(?:since the first reports|alternative (?:explanations?|factors?)|explanations? (?:for|could)|who gains|who loses|(?:official )?(?:reasons?|explanations?) (?:were |are )?(?:officially )?(?:given|provided|cited|or))\b", re.I)
_LITTLE = {"a", "an", "the", "of", "in", "on", "at", "to", "by", "for", "and", "or", "is", "are", "was", "were", "as", "its", "with", "from", "that", "has", "have"}


def _repeats(a: str, b: str) -> bool:
    """`a`, the shorter, gives the same long figure as `b` and half its words: the same holding told twice. Likeness of
    words alone is not enough: "was fined" and "was not fined" differ by one."""
    long_figures = lambda t: {n for n in re.findall(r"\d[\d,.]*\d", t) if len(re.sub(r"\D", "", n)) >= 6}
    words = lambda t: {w for w in re.findall(r"[\w%-]+", t.lower()) if w not in _LITTLE}
    figures, wa = long_figures(a), words(a)
    denied = lambda t: bool(re.search(r"\b(?:not|never|no|without|den(?:y|ied|ies))\b|n['’]t\b", t, re.I))
    return bool(figures) and figures <= long_figures(b) and denied(a) == denied(b) and len(wa & words(b)) >= 0.5 * len(wa)


def _once(claims: List[Claim]) -> List[Claim]:
    """The claims without those a longer one repeats, in their order."""
    out: List[Claim] = []
    for c in sorted(claims, key=lambda c: -len(c.claim)):
        if not any(_repeats(c.claim, k.claim) for k in out):
            out.append(c)
    return [c for c in claims if c in out]


def weighs(question: str) -> bool:
    return bool(_WEIGHS.search(question))


def background(client, request: str, scope: List[str], claims: List[Claim], parties: Iterable[str], skip: Iterable[int] = (),
               stop: Optional[Callable[[], bool]] = None) -> Tuple[Dict[int, List[Claim]], str]:
    """({question's index: the claims set aside that answer it}, why a part is missing). `claims`: those set aside. The model
    says which answer the question that found them and are no other case's, code keeps those that name a party: alone, the
    model let in other companies' fines. Each fact once, in the ledger's order, at most BACKGROUND_MAX a question."""
    out: Dict[int, List[Claim]] = {}
    skip = set(skip)
    try:
        for idx, question in enumerate(scope):
            if idx in skip or weighs(question):
                continue
            own = [c for c in claims if c.subq == idx and names_a_party(c, parties)]
            got: Dict[str, str] = {}
            for k in range(0, len(own), AGAIN):
                if stop and stop():
                    return out, "stopping"
                part = own[k:k + AGAIN]
                got.update(_ask(client, part, ["no", "other_case", "yes"], ANSWERS.format(request=request, question=question, rows="\n".join(map(_row, part)))))
            kept = _once([c for c in own if got[c.id] == "yes"])[:BACKGROUND_MAX]
            if kept:
                out[idx] = kept
    except Exception as e:     # the report never fails for this step
        return out, f"{type(e).__name__}: {e}"[:200]
    return out, ""


GAPS_HEADING = "## Annex: what each question's own claims did not answer"
ANSWERED = """Below are an investigative report and some sentences that say what stayed unknown, each written by somebody who saw only one
question's claims. For each sentence, does the report itself answer it? Answer in JSON only.

Report:
{report}

Sentences (the question, then what is called unknown):
{lines}

For each sentence give "answered" and "claims":
- "yes": the report states everything the sentence calls unknown; "claims" lists the ids, as printed in brackets, that state it;
- "part": it states some of it; list the ids;
- "no": it does not; an empty list.
Go by what the report says, not by what you know."""
CONFIRM = """Each sentence below says that something is unknown. Under it are facts. Do the facts, as they are written, state ALL of what
the sentence calls unknown? A fact about the same matter that leaves any of it open is "no": that somebody was charged does not say
whether they were convicted. Answer in JSON only: each number with "yes" or "no".

{pairs}"""


def drop_answered(client, markdown: str, claims) -> Tuple[str, List[dict], str]:
    """The report without the sentences that call unknown what it tells itself, the sentences dropped, and why nothing was
    judged. The model says which and names the claims; code keeps only claims printed in the report's own sections; a
    second look sees nothing but the sentence and those claims, and a sentence goes only when it says yes too."""
    head, heading, annex = markdown.partition(GAPS_HEADING)
    body = re.split(r"\n## (?:Network of relationships|Annex)", head)[0]
    rows = []                                              # [line, its title, its sentences]
    for line in re.findall(r"(?m)^\*   \*\*.+$", annex):
        m = re.match(r"\*   \*\*(.+?)\*\* (.+)$", line)
        if m:
            rows.append((line, m[1], re.split(r"(?<=[.?!]) +(?=[A-Z*])", m[2])))
    asked = [(r, n) for r, (_, _, parts) in enumerate(rows) for n, x in enumerate(parts) if x not in (ASIDE, BEYOND)]
    if not asked:
        return markdown, [], ""
    each = {"type": "object", "properties": {"answered": {"type": "string", "enum": ["yes", "part", "no"]}, "claims": {"type": "array", "items": {"type": "string"}}},
            "required": ["answered", "claims"], "additionalProperties": False}
    closed = lambda keys, kind: {"type": "object", "properties": {k: kind for k in keys}, "required": keys, "additionalProperties": False}
    keys = [f"S{k}" for k in range(1, len(asked) + 1)]
    ask = lambda prompt, schema: json.loads(client.chat("relevance", [{"role": "user", "content": prompt}], schema=schema, max_tokens=MAX_TOKENS))
    try:
        lines = "\n".join(f"{k}: [{rows[r][1]}] {rows[r][2][n]}" for k, (r, n) in zip(keys, asked))
        reply = ask(ANSWERED.format(report=body, lines=lines), closed(keys, each))
        yes = {}
        for k, at in zip(keys, asked):
            ids = [i.strip("[] ") for i in reply[k]["claims"]]
            if reply[k]["answered"] == "yes" and ids and all(i in claims and f"[{i}]" in body for i in ids):
                yes[k] = (at, ids)
        if not yes:
            return markdown, [], ""
        pairs = "\n\n".join(f"{k}: {rows[r][2][n]}\n" + "\n".join(f"- {claims[i].claim}" for i in ids[:8]) for k, ((r, n), ids) in yes.items())
        sure = ask(CONFIRM.format(pairs=pairs), closed(list(yes), {"type": "string", "enum": ["yes", "no"]}))
        gone = {at: ids for k, (at, ids) in yes.items() if sure[k] == "yes"}
    except Exception as e:                                 # the sentences stay: a gap told twice misleads less than one lost
        return markdown, [], f"{type(e).__name__}"
    for r, (line, title, parts) in enumerate(rows):
        left = [x for n, x in enumerate(parts) if (r, n) not in gone]
        if not left:
            annex = annex.replace(line + "\n", "", 1) if line + "\n" in annex else annex.replace(line, "", 1)
        elif len(left) < len(parts):
            annex = annex.replace(line, f"*   **{title}** {' '.join(left)}", 1)
    dropped = [{"question": rows[r][1], "line": rows[r][2][n], "claims": ids} for (r, n), ids in gone.items()]
    if not re.search(r"(?m)^\*   \*\*", annex):
        return head.rstrip() + "\n", dropped, ""
    return head + heading + annex, dropped, ""

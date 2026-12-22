"""Structured section writing: the model returns sentences as data (text, cited claim ids, kind)."""
from __future__ import annotations

import dataclasses
import datetime
import re
from typing import Dict, List, Optional, Tuple

from investigator import render as rd, sentences as sx
from investigator.io014 import Claim
from investigator.sentences import host_of

KINDS = ("fact", "reported", "alleged", "gap")
LABELS = ("**Documented**", "**Reported or alleged**", "**Not found**")

SECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "sentences": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "claims": {"type": "array", "items": {"type": "string"}},
                    "kind": {"type": "string", "enum": list(KINDS)},
                },
                "required": ["text", "claims", "kind"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["sentences"],
    "additionalProperties": False,
}

SECTION_PROMPT_JSON = """Write one section of an investigative report from the claims below, as JSON, and nothing else.
They are the claims found for this sub-question only; other sections of the report hold other claims.

Sub-question: {subq}

Claims found for this question (id | status | tier | claim | source):
{ledger}

Return {{"sentences": [{{"text": ..., "claims": [ids], "kind": ...}}, ...]}} where:
- "text" is one sentence in {language}, without any claim id, bracket, bold label, note or comment of your own;
- "claims" lists the ids of the claims the sentence states (at least one, except for a gap);
- "kind" is "fact" only when the claim's row says documented AND T1 (a primary record, stated as such); a documented
  claim on any other tier is "reported" (say who reports it); "reported" (anything a source reports: say who reports it), "alleged" (an allegation: say who alleges it) or "gap" (what this
  sub-question asks that these claims do not answer; say "the claims found for this question", never "the ledger").
Use only these claims: no outside knowledge, no guesses. Every number and date in a sentence must appear in the claims
it cites. A relationship between people or companies is not evidence of wrongdoing; do not imply it. Sequence is not
cause: do not say one event caused another unless a cited claim says so, and then say who says so. Never join figures
from different claims into one statement. End with at least one gap sentence: what this sub-question asks that these
claims do not answer. If there are no claims, write one gap sentence."""


BORROWED_PROMPT_JSON = """This question of an investigation has no claim of its own. The claims below were established in
other parts of the report. Summarise what they show for this question, as JSON, and nothing else.

Question: {subq}

Claims (id | subject | status | where established | claim):
{rows}

Return {{"sentences": [{{"text": ..., "claims": [ids], "kind": ...}}, ...]}} with at most three sentences, the last one
a gap, where:
- "text" is one sentence in {language}, without any claim id, bracket, bold label, note or comment of your own;
- "claims" lists the ids of the claims the sentence states (at least one, except for a gap);
- "kind" is "reported" (say who reports it), "alleged" (an allegation: say who alleges it), "fact" only for a
  documented T1 claim, or "gap" (what stays unknown for this question).
Each claim is about its own subject: never apply it to another person or party. Say only what the claims say for this
question; leave out details that do not answer it. Never present an allegation as fact. Every number and date in a
sentence must appear in the claims it cites. End with one gap sentence: what stays unknown for this question."""


@dataclasses.dataclass
class Sentence:
    text: str
    claims: List[str]
    kind: str
    settled: bool = False   # the label was set by code (settle_kinds): the sentence always names its source itself


@dataclasses.dataclass
class Problem:
    index: int          # index in the parsed sentences; -1 for the whole section or a malformed raw item
    check: str          # the check's name (verify.CHECK_ROLES)
    reason: str         # sent back to the writer
    sentence: str = ""


def parse(data) -> Tuple[List[Sentence], List[Problem]]:
    """The writer's JSON as sentences; shape errors are problems, never exceptions."""
    if not isinstance(data, dict) or not isinstance(data.get("sentences"), list):
        return [], [Problem(-1, "schema", 'the reply must be an object with a "sentences" list')]
    out, probs = [], []
    for i, s in enumerate(data["sentences"]):
        if not (isinstance(s, dict) and isinstance(s.get("text"), str) and isinstance(s.get("claims"), list)
                and all(isinstance(x, str) for x in s["claims"]) and s.get("kind") in KINDS):
            probs.append(Problem(-1, "schema", f"sentence {i + 1} needs text, a list of claim ids and a valid kind"))
            continue
        out.append(Sentence(s["text"].strip(), [x.strip() for x in s["claims"]], s["kind"]))
    return out, probs


def _cited_text(s: Sentence, claims: Dict[str, Claim]) -> List[str]:
    return [f"{claims[i].claim} {claims[i].quote} {claims[i].date}" for i in s.claims if i in claims]


def settle_kinds(sentences: List[Sentence], claims: Dict[str, Claim]) -> Tuple[List[Sentence], int]:
    """The claims' rows decide a sentence's label, not the writer: a "fact" whose cited claims are not all documented
    T1 becomes "alleged" (a cited claim is alleged) or "reported", and the renderer names who says it. Not when a cited
    claim is hedged in its own words: the wording must then keep the hedge, so the writer is asked again. A sentence labelled here names its source in the sentence, whatever the paragraph named before: the
    writer wrote it as a fact. Returns the sentences and how many labels code set."""
    out, n = [], 0
    for s in sentences:
        cited = [claims[i] for i in s.claims if i in claims]
        if (s.kind == "fact" and cited and not all(c.status == "documented" and c.tier == 1 for c in cited)
                and not any(sx.hedge_of(c.claim) for c in cited)):
            s = dataclasses.replace(s, kind="alleged" if any(c.status == "alleged" for c in cited) else "reported", settled=True)
            n += 1
        out.append(s)
    return out, n


def _source_names(c: Claim) -> List[str]:
    """The names the writer is given for a claim's source: the site in its ledger row and who it rests on."""
    return [n for n in {host_of(c.url), (c.attribution or "").strip(), sx.alleged_source(c), (c.originator or "").strip()} if n]


def _without_source_names(text: str, cited: List[Claim]) -> str:
    """The sentence with its cited claims' own source names taken out, so the digits of a name ("s2.q4cdn.com") are not
    read as numbers of the sentence. Only those claims' names, and only where the whole name stands: a digit elsewhere
    in the sentence is still checked."""
    for n in sorted({n for c in cited for n in _source_names(c)}, key=len, reverse=True):
        if re.search(r"\d", n):
            text = re.sub(r"(?<![\w.])" + re.escape(n) + r"(?![\w])", " ", text, flags=re.I)
    return text


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_DAYNAME = r"\b((?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day),? (?:the )?"
_WEEKDAY = re.compile(_DAYNAME + "(" + "|".join(_MONTHS) + r") (\d{1,2}),? (\d{4})\b")
_WEEKDAY_DM = re.compile(_DAYNAME + r"(\d{1,2}) (" + "|".join(_MONTHS) + r"),? (\d{4})\b")
_ORDER = re.compile(r"\b(?:following|after)\b", re.I)
_UNIT = r"(?:days?|weeks?|months?|years?|hours?|minutes?)\b"
_SPAN = re.compile(r"\b" + _UNIT + r"(?: \w+)? (?:after|following)\b|\b(?:after|following) (?:(?:about|nearly|more than|almost|over) )?"
                   r"(?:\d[\d,.]*|an?|several|few|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[ -](?:\w+ )?" + _UNIT, re.I)


def wrong_weekdays(text: str, sources: List[str]) -> List[Tuple[str, str]]:
    """(the words, the true day of the week) of each full date given with a day of the week the calendar denies, unless a
    source writes it so itself: the writer joined a source's "Sunday" to a claim's date."""
    out = []
    for m, month, day in [(m, m[2], m[3]) for m in _WEEKDAY.finditer(text)] + [(m, m[3], m[2]) for m in _WEEKDAY_DM.finditer(text)]:
        try:
            true = datetime.date(int(m[4]), _MONTHS.index(month) + 1, int(day)).strftime("%A")
        except ValueError:
            continue
        if true != m[1] and not any(m[0] in t for t in sources):
            out.append((m[0], true))
    return out


def weekday_reason(said: str, true: str, sources: List[str]) -> str:
    """The source's own word is the day of the week: the date beside it came from elsewhere, and is what must go."""
    day, date = said.split(" ", 1)[0].rstrip(","), said.split(" ", 1)[1]
    if any(day in t for t in sources):
        return (f"{date} was a {true}, and the source says only \"{day}\": the date is not the day it means. Leave out both "
                f"\"{day}\" and \"{date}\" in this sentence")
    return f"{said} is wrong, that day was a {true}: give the date as the claims give it, without the day of the week"


def order_problems(sentences: List[Sentence], claims: Dict[str, Claim]) -> List[Problem]:
    """A sentence that puts two claims in an order ("following", "after") none of them states: a charge of April was told
    as "following" words of July. Asked once and never grounds to withdraw: the order is often right. A span of time
    ("11 days after") is the number checks' matter."""
    out = []
    for i, s in enumerate(sentences):
        cited = _cited_text(s, claims)
        if s.kind == "gap" or len(set(s.claims)) < 2 or sx.whether_cause(s.text) or re.match(r"\s*whether\b", s.text, re.I):
            continue
        words = {m.group().lower() for m in _ORDER.finditer(_SPAN.sub(" ", s.text))}
        if words and not any(_ORDER.search(t) for t in cited):
            out.append(Problem(i, "order_not_in_claims", f"\"{sorted(words)[0]}\" puts these claims in an order none of them states. Keep it only "
                               "if their dates show that order; otherwise tell them as separate facts, each with its date", s.text))
    return out


def validate(sentences: List[Sentence], section_ids: List[str], claims: Dict[str, Claim]) -> List[Problem]:
    """Data validators. section_ids: the claims given to this section; claims: the whole ledger by id."""
    probs = []
    allowed = set(section_ids)
    for i, s in enumerate(sentences):
        def bad(check, reason):
            probs.append(Problem(i, check, reason, s.text))
        if not s.text:
            bad("schema", "empty sentence")
            continue
        stray = [x for x in s.claims if x not in allowed]
        if stray:
            bad("claim_ids", f"cites {', '.join(stray)}, which are not claims of this section")
        if s.kind != "gap" and not s.claims:
            bad("claim_ids", "a sentence that is not a gap must cite at least one claim")
        if re.search(r"\[C\d+|\*\*", s.text):
            bad("writer_notes", "write no claim ids, brackets or bold labels in the text; code adds them")
        if sx.LEAK_NOTE.search(" " + s.text) or re.match(r"\s*\*?(?:Note|Correction|Clarification)\s*:", s.text, re.I):
            bad("writer_notes", "no notes or corrections of your own in the text")
        if sx.LEDGER_SUBJECT.search(s.text) or sx.LEDGER_STATEMENT.search(s.text) or re.search(r"\bledger\b", s.text, re.I):
            bad("ledger_statements", 'speak of "the claims found for this question", never of the ledger or all evidence')
        # a gap cites nothing: its numbers and dates must still come from the section's own claims
        cited = _cited_text(s, claims) if s.claims else \
            [f"{claims[i].claim} {claims[i].quote} {claims[i].date}" for i in section_ids if i in claims]
        if cited:
            src = [claims[i] for i in (s.claims or section_ids) if i in claims]
            missing = sorted(sx.numbers_in(_without_source_names(s.text, src)) - set().union(*(sx.numbers_in(t) for t in cited)))
            if missing:
                bad("numbers_not_in_cited_claims", f"the numbers or dates {', '.join(missing)} are not in the cited claims")
            if sx.CAUSE_ANY.search(s.text) and not sx.whether_cause(s.text) and not sx.cause_supported(s.text, cited):
                bad("cause_wording_without_support", "no cited claim states this cause; say what happened in order")
            for said, true in wrong_weekdays(s.text, cited):
                bad("weekday", weekday_reason(said, true, cited))
        if s.kind == "fact":
            weak = [x for x in s.claims if x in claims and not (claims[x].status == "documented" and claims[x].tier == 1)]
            if weak:
                bad("kind", f"{', '.join(weak)} are not documented T1 records: use reported or alleged and say who")
            hedged = [x for x in s.claims if x in claims and sx.hedge_of(claims[x].claim)]
            if hedged:
                bad("hedge", f"{', '.join(hedged)} are hedged in their own words: label the sentence reported and keep the "
                              "hedge word (may, reportedly, allegedly, ...), or leave the claim out")
    if not sentences:
        probs.append(Problem(-1, "not_found", "the section has no sentences: write at least one gap sentence"))
    elif not any(s.kind == "gap" for s in sentences):
        probs.append(Problem(-1, "not_found", "end with at least one gap sentence: what this sub-question asks that the "
                                              "claims found for this question do not answer"))
    return probs


def _who(claims: List[Claim]) -> str:
    """Who a reported or alleged sentence rests on: the claim's attribution, its alleged source, else its originator,
    else the site it was read on (a reported sentence never goes out with no source)."""
    for c in claims:
        who = (c.attribution or "").strip() or sx.alleged_source(c) or (c.originator or "").strip()
        if who:
            return re.sub(r"^\s*(according to|per)\s+", "", who, flags=re.I).strip(" .,;")
    return host_of(claims[0].url) if claims else ""


def _who_words(who: str) -> List[str]:
    """The source's significant words."""
    return [w for w in re.findall(r"[a-z0-9]+", who.lower()) if len(w) > 2 and w not in sx.WHO_STOP]


def _attributed(who: str, body: str) -> bool:
    """The sentence names its source and says so (a reporting cue, or the source as the subject of a record verb:
    "NTSB investigators documented that ..."): the same definition as the report checks (sentences.source_attributed)."""
    return sx.source_attributed(_who_words(who), body)


def _source_says(who: str, body: str) -> bool:
    """Stricter than _attributed, for a sentence whose label code set: the source is the subject of a reporting or
    record verb ("NVIDIA announced", "The NTSB stated that"), or named after "according to". A cue word elsewhere
    ("Boeing was reluctant to admit") does not count."""
    gap = "(?:\\s+(?!(?:is|are|was|were|be|been|being)\\b)(?![\\w.&-]*[’']s\\b)[\\w.&-]+){0,2}"   # no passive
    for w in _who_words(who):
        if re.search(f"\\b{re.escape(w)}{gap}\\s+{sx.CUE.pattern}", body, re.I) or \
                re.search(f"\\baccording to\\b[^.;]*\\b{re.escape(w)}\\b", body, re.I):
            return True
    if re.search(re.escape(who.strip()) + f",?\\s+{sx.CUE.pattern}", body, re.I):   # "Young Liu, chairman of Foxconn, reported"
        return True
    return sx.record_subject(_who_words(who), body)


def _citation(ids: List[str]) -> str:
    return " ".join(f"[{i}]" for i in ids)


# a sentence ending in an abbreviation keeps its dot before the citation: "outside the U.S. [C47]."
_ABBR_END = re.compile(r"(?:\b(?:[A-Za-z]\.){2,}|(?:^|(?<=\s))[A-Z]\.|\b(?:Inc|Ltd|Corp|Co|Jr|Sr|St|etc|No|Bros|plc|S\.A|N\.V)\.)$")


def render_sentence(s: Sentence, claims: Dict[str, Claim], named: Optional[set] = None) -> str:
    """One sentence with its citations before the final stop; a reported or alleged sentence that names no source
    gets "(according to <who>)", unless the same paragraph already named that source (named: sources named so far in
    the paragraph, updated here)."""
    text = s.text.rstrip()
    end = text[-1] if text and text[-1] in ".!?" else "."
    body = text[:-1].rstrip() if text and text[-1] in ".!?" and not _ABBR_END.search(text) else text
    cited = [claims[i] for i in s.claims if i in claims]
    if s.kind in ("reported", "alleged") and cited:
        who = _who(cited)
        if who and (_source_says(who, body) if s.settled else _attributed(who, body)):
            if named is not None:
                named.add(who)
        elif who and (named is None or who not in named or s.settled):      # a cue word alone names nobody
            body += f" (according to {who})"
            if named is not None:
                named.add(who)
    return (f"{body} {_citation(s.claims)}" if s.claims else body) + end


def _source_key(s: Sentence, claims: Dict[str, Claim]) -> str:
    cited = [claims[i] for i in s.claims if i in claims]
    return _who(cited) if cited else ""


def label_of(s: Sentence, claims: Dict[str, Claim]) -> int:
    if s.kind == "gap":
        return 2
    if s.kind == "fact" and s.claims and all(i in claims and claims[i].status == "documented" and claims[i].tier == 1
                                             for i in s.claims):
        return 0
    return 1


PARA_MAX = 3        # sentences per paragraph; 2 when the next sentence rests on another source


def render_section(sentences: List[Sentence], claims: Dict[str, Claim], labels: bool = True) -> str:
    """The section body: the three labels in order, an empty label left out; a paragraph ends after PARA_MAX sentences."""
    groups: List[List[Sentence]] = [[], [], []]
    for s in sentences:
        groups[label_of(s, claims) if labels else 0].append(s)
    parts = []
    for label, sents in zip(LABELS if labels else ("", "", ""), groups):
        if not sents:
            continue
        paras, cur, named = [], [], set()
        for i, s in enumerate(sents):
            cur.append(render_sentence(s, claims, named))
            nxt = sents[i + 1] if i + 1 < len(sents) else None
            if nxt is None or len(cur) >= PARA_MAX or (
                    len(cur) >= 2 and _source_key(nxt, claims) != _source_key(s, claims)):
                paras.append(" ".join(cur))
                cur, named = [], set()
        parts += ([label] if label else []) + ["\n\n".join(paras), ""]
    return "\n".join(parts).rstrip() + "\n"


def render_rules(text: str, claims: Dict[str, Claim], run_date=None) -> Tuple[str, Dict[str, list]]:
    """The code-owned wording applied to rendered text: attribution, uncited T1 claims of a section's question, verb strength."""
    claims = sx.with_alleged_sources(claims)
    applied: Dict[str, list] = {}
    hedges: List[str] = []
    text, applied["attributions_added"], _ = rd.check_sentences(text, claims, hedges)
    applied["hedge_attributions_added"] = hedges
    text, applied["t1_claims_appended"] = rd.check_t1_cover(text, claims, run_date)
    text, applied["doc_verbs_rewritten"] = rd.check_doc_verbs(text, claims)
    text, applied["superseded"] = rd.check_superseded(text, claims)
    text, applied["gap_allegations_hedged"] = rd.check_gap_alleged(text, claims)
    return text, applied


def subject_problems(sentences: List[Sentence], claims: Dict[str, Claim], given: List[str]) -> List[Problem]:
    """A borrowed summary moving a claim to another subject: a sentence that names the subject of another given claim
    and none of the subjects of the claims it cites, where the cited claims' own text does not name it either. A retry reason only, never grounds to withdraw."""
    from investigator.empty_sections import subject_words
    out = []
    for i, s in enumerate(sentences):
        cited = [claims[x] for x in s.claims if x in claims]
        mine = set().union(*[subject_words(c.subject) for c in cited]) if cited else set()
        words = set(_norm_words(s.text))
        if not mine or mine & words:
            continue
        foreign = set().union(*[subject_words(claims[x].subject) for x in given if x in claims and x not in s.claims]) - mine
        foreign -= set().union(*[set(_norm_words(c.claim)) for c in cited])   # named by the cited claim itself
        if foreign & words:
            out.append(Problem(i, "subject_swap", "this sentence names another claim's subject but none of the "
                               "subjects of the claims it cites: state each claim about its own subject", s.text))
    return out


def _norm_words(text: str) -> List[str]:
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).split()

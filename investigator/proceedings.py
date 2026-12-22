"""The report's first section in a legal case: each proceeding on its own (who is accused of what, its steps from the
oldest to the newest, and where it stands now), written by the model from the claims that state a legal step, whatever
item found them. Code decides which claims it gets, checks every sentence as the other sections are checked, and holds
"now" to the newest dated step: an older state is never given as the current one."""
from __future__ import annotations

import dataclasses
import datetime
import json
import re
from typing import Dict, List, Optional, Tuple

from investigator import section_writer as sw, structured as st
from investigator.claim_rules import _fold
from investigator.io014 import Claim

HEADING = "## Where each proceeding stands"
MIN_STEPS = 3          # fewer claims of a legal step: no section
MAX_CLAIMS = 90        # rows given to the model; the undated go first, then the oldest
MAX_TOKENS = 6144
NOW_MAX = 3            # claims "now" may cite: the newest step and what bears on it
STEP = re.compile(r"\b(?:sentenc\w+|convict\w+|acquit\w+|charged|charges|accusation|accused|indict\w+|appeal\w*|upheld|upholds|"
                  r"archived|dismiss\w+|trial|tried|plead\w*|pled|fined|settle[ds]?|settlement|house arrest|home detention|"
                  r"detained|arrest\w*|released|annul\w+|nullity|verdict|prison|lawsuit|prosecut\w+|plea|court|judge|tribunal|"
                  r"supreme)\b", re.I)
# what tells how the case itself stands without being a court step: "segmented into four investigations", "nine defendants"
CASE = re.compile(r"\b(?:investigat\w+|inquir(?:y|ies)|enquir(?:y|ies)|probes?|proceedings?|defendants?|suspects?|the case)\b", re.I)
CASE_MAX = 10          # such claims given to the model, the newest
# who the parties are is not how the case stands
PARTIES = re.compile(r"^(?:the )?(?:lead |named )?(?:plaintiffs?|defendants?)\b[^.;]*?\b(?:is|are|include)\b", re.I)
STALE_DAYS = 365       # a "now" this much older than the run's day is told as the last step found, not as the present
_STEP_SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}, "claims": {"type": "array", "items": {"type": "string"}},
                                                 "kind": {"type": "string", "enum": ["fact", "reported", "alleged"]}},
                "required": ["text", "claims", "kind"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {"proceedings": {"type": "array", "items": {
    "type": "object", "properties": {"name": {"type": "string"}, "steps": {"type": "array", "items": _STEP_SCHEMA}, "now": _STEP_SCHEMA},
    "required": ["name", "steps", "now"], "additionalProperties": False}}}, "required": ["proceedings"], "additionalProperties": False}

PROMPT = """Write the opening section of an investigative report, as JSON, and nothing else: where each legal proceeding stands.

Request: {question}
Today: {day}

Claims that state a legal step, or how a case stands (id | date | status | claim | words of the page | page title), oldest first, undated first:
{rows}

A proceeding is one case with its own accused, its own conduct and its own court steps. Two accusations brought at
different times, against different people or for different payments, are two proceedings, even when the press calls both
by one name or one grew out of the other's investigation. Page words such as "another case", "a separate case" or "the
first accusation" show this. So does who brings it: an investigation by one state or authority, another state's, a company's own inquiry and
each lawsuit by private plaintiffs are separate proceedings, even on the same conduct; give each its own entry, however few its steps. An
appeal, a trial and a ruling on the same accusation stay together. The accused decide where an accusation belongs: it goes with the ruling on the same people for the same
conduct, never with another accusation because both carry the same press name. Put each step under the proceeding it belongs
to; leave out a claim you cannot place, and an investigation of something else.

Return {{"proceedings": [{{"name": ..., "steps": [{{"text": ..., "claims": [ids], "kind": ...}}], "now": {{...}}}}]}} where:
- "name" says in a few words who is accused of what, so that no reader can confuse two proceedings;
- "steps" are at most six sentences, oldest first: the accusation, the rulings with each person's sentence, what the court found
  proven, the appeals. Give each person's outcome once;
- "now" is one sentence: the newest step, what it changed, and whether it is final or still under appeal, if a claim
  says so. It rests on the newest dated claims, at most three, never on an undated one. When no claim tells a verdict, say
  only the last step known and its date;
- "kind" is "fact" for a documented T1 claim, "alleged" for an accusation (say who accuses), else "reported".
Put first the proceeding the request is mostly about, then the others; leave out matters that are not about the request. Use only these claims: no
outside knowledge, no guesses. Every number and date in a sentence must be in the claims it cites. Accused is not
convicted: never move an outcome from one person or proceeding to another. When two claims disagree on a figure, use the one
from the court or prosecutor, or the more exact one. Write in {language}, without claim ids in the text."""


MATTER = "## What happened and where it stands now"
MATTER_PROMPT = """Write the opening of an investigative report, as JSON, and nothing else: what happened in the matter of the request, and how
things stand today. A reader who stops after it must not be misled about the present state.

Request: {question}
Today: {day}

Claims (id | date | status | claim | words of the page | page title), oldest first, undated first:
{rows}

Return {{"proceedings": [{{"name": ..., "steps": [{{"text": ..., "claims": [ids], "kind": ...}}], "now": {{...}}}}]}} with exactly one entry:
- "name" is the matter in a few words;
- "steps" are four to nine sentences, oldest first: the main event with its date, the official reason and who gave it (or that the
  first statement gave none), every later decision that changed or reversed it, what the authorities did, what the people concerned
  answer. A decision that was reversed is told together with its reversal: never leave a reader with the earlier state;
- "now" is one or two facts in one sentence: the state today of the main subject of the request, from the newest dated claims, at most three;
- "kind" is "fact" for a documented T1 claim, "alleged" for an accusation (say who accuses), else "reported".
Share prices, analysts' opinions and side matters stay out. Use only these claims: no outside knowledge, no guesses. Every number and date in
a sentence must be in the claims it cites. An allegation is never told as fact, and accused is not convicted. Write in {language},
without claim ids in the text."""


# an undated page's "is in the trial phase", "verdict pending": nobody can say when that was true
_STATE = re.compile(r"\b(?:is|are|remains?)\b[^.;]*\b(?:phase|pending|ongoing|under way|underway|currently|awaiting|being tried)\b|\bcurrently\b", re.I)
# words that say how far a case got (English, Portuguese, Spanish; accents off) -> what a cited claim must say for them
_PHASES = [(re.compile(rf"\b(?:{w})\b", re.I), re.compile(seen, re.I), outcome) for w, seen, outcome in (
    ("convicted|guilty|convictions?|condenad[oa]s?|condenacao|culpad[oa]s?|culpables?", r"convict|guilt|condena|culpa|plead|pled|sentenc", True),
    ("sentenced|jailed|imprisoned|(?:prison|jail|suspended) (?:sentence|term)s?|in (?:prison|jail)|pres[oa]s?|encarcelad[oa]s?", r"sentenc|condena|prison|prisao|jail|imprison|\bpres[oa]s?\b|carcel", True),
    ("acquitted|cleared|exonerated|absolvid[oa]s?|absuelt[oa]s?", r"acquit|clear|exonerat|absolv|absuel", True),
    ("trial|julgamento|juicio", r"\btrial\b|\btried\b|julga|juicio", False), ("verdict|veredi[ct]t?o", r"verdict|veredi", False),
    ("final|definitiv[oa]s?|transitad[oa]s?", r"\bfinal\b|definitiv|transit", False))]
# a penalty somebody asked for is not one a court gave
_REQUEST = re.compile(r"\b(?:request|ask|sought|seek|demand|propos|recommend|call(?:ed|s) for|pede|pedi|requer|solicit|propoe|propost)", re.I)
_NAME = re.compile(r"[A-ZÀ-Ý][a-zà-ÿ]+(?:-[A-ZÀ-Ýa-zà-ÿ][a-zà-ÿ]+)*(?: (?:d[aeo]s? |e )?[A-ZÀ-Ý][a-zà-ÿ]+(?:-[A-ZÀ-Ýa-zà-ÿ][a-zà-ÿ]+)*)+")   # "Jen-Hsun Huang" whole
_NO_PERSON = set("court courts office prosecutor prosecutors attorney general tribunal supreme appeal appeals justice ministry minister "
                 "republic state department investigation constitutional union commission council police judge public criminal "
                 "group grupo campus geral portugal company corp corporation energy bank banco foundation fundacao university president chief executive officer chair "
                 "board director directors china states united technology security export control house senate secretary treasury commerce".split())


def full_names(claims: List[Claim]) -> Dict[str, set]:
    """Surname -> the full names that carry it in the claims (no institution or company word), accents off."""
    out: Dict[str, set] = {}
    for c in claims:
        for n in _NAME.findall(c.claim):
            n = _fold(n).lower()
            if not _NO_PERSON & set(n.split()):
                out.setdefault(n.split()[-1], set()).add(n)
    for last, names in out.items():              # "Manso Neto" and "João Manso Neto" are one person, not two
        out[last] = {n for n in names if not any(m != n and n.endswith(" " + m) for m in names)}
    return out


def _words(text: str) -> set:
    return set(re.findall(r"[a-z]+", _fold(text).lower()))


def _people(text: str, known: Dict[str, set]) -> List[Tuple[str, bool]]:
    """(name, shared) for each known person the text names: the full name when the surname is shared and the text gives it."""
    words, flat = _words(text), " ".join(re.findall(r"[a-z-]+", _fold(text).lower()))
    out = []
    for last in sorted(set(known) & words):
        full = [n for n in sorted(known[last]) if n in flat] if len({n.split()[0] for n in known[last]}) > 1 else []
        out += [(n, True) for n in full] or [(last, False)]
    return out


def _names(c: Claim, who: Tuple[str, bool]) -> bool:
    """The claim names the person; a surname two people share only counts with the full name in the claim's own words
    (a quote may list them all)."""
    name, shared = who
    return name in " ".join(re.findall(r"[a-z-]+", _fold(c.claim).lower())) if shared else name in _words(f"{c.claim} {c.quote}")


_NUM = {w: n for n, ws in enumerate(("", "one um uma", "two dois duas", "three tres", "four quatro", "five cinco", "six seis", "seven sete",
                                     "eight oito", "nine nove", "ten dez", "eleven onze", "twelve doze", "thirteen treze",
                                     "fourteen catorze", "fifteen quinze", "sixteen dezasseis", "seventeen dezassete",
                                     "eighteen dezoito", "nineteen dezanove", "twenty vinte")) for w in ws.split()}
_TENS = {w: n for n, ws in ((20, "twenty vinte"), (30, "thirty trinta"), (40, "forty quarenta"), (50, "fifty cinquenta")) for w in ws.split()}
_N = rf"((?:{'|'.join(_TENS)})(?:(?:-| e | )(?:{'|'.join(w for w, n in _NUM.items() if n < 10)})\b)?|(?<![\d.,])\d{{1,2}}(?:[.,]5)?|{'|'.join(_NUM)})"
_TERM = re.compile(rf"\b{_N}[ -](?:years?|anos?)\b(?:(?:,? (?:and|e)|,) {_N}[ -](?:months?|mes(?:es)?)\b)?|\b{_N}[ -](?:months?|mes(?:es)?)\b", re.I)


def _number(words: str) -> float:
    if words[0].isdigit():
        return float(words.replace(",", "."))
    return sum({**_NUM, **_TENS}.get(w, 0) for w in re.findall(r"[a-z]+", words.lower()))


def terms(text: str) -> set:
    """Lengths of time in months ("four years and eight months" -> 56), figures or words, English or Portuguese. Days are
    not read, and of a range only its end. A length is not tied to a person: two people's swapped lengths pass."""
    return {int(_number(m[1]) * 12 + (_number(m[2]) if m[2] else 0)) if m[1] else int(_number(m[3])) for m in _TERM.finditer(_fold(text))}


def spell_out(s: st.Sentence, known: Dict[str, set], claims: Dict[str, Claim]) -> st.Sentence:
    """A surname two people share, written alone, gets its full name when the cited claims name only one of them. Not in a
    sentence with an outcome (it is sent back for the full name), nor when a cited claim itself uses the surname alone
    (it may mean the other person), nor for a surname after another name or in the possessive."""
    text = s.text
    if any(outcome and word.search(_fold(text)) for word, _, outcome in _PHASES):
        return s
    cited = [claims[i].claim for i in s.claims if i in claims]
    for last, shared in _people(text, known):
        if shared or len(known.get(last, ())) < 2 or any((last, False) in _people(c, known) for c in cited):
            continue
        forms = {n for c in cited for n in _NAME.findall(c) if _fold(n).lower() in known[last]}
        if len({_fold(n).lower() for n in forms}) == 1:
            name = sorted(forms)[0]
            surname = re.escape(name.split()[-1])
            if any(re.search(rf"(?<![\w-]){surname}(?![\w-])", re.sub(re.escape(name), "", c)) for c in cited):
                continue
            text = re.sub(rf"(?<![\w-]){surname}(?![\w-]|['’]s| couple)",
                          lambda m: m[0] if re.search(r"[A-Z][\w.-]* $", text[:m.start()]) else name, text)
    return dataclasses.replace(s, text=text) if text != s.text else s


def _wrong_person(s: st.Sentence, known: Dict[str, set], claims: Dict[str, Claim]) -> Tuple[str, str]:
    """(check, why) a sentence credits someone with what its claims do not say of them: "wrong_person" for a name no
    cited claim has, or an outcome no cited claim gives that person; "not_in_cited_claims" for another phase word."""
    cited, named = [claims[i] for i in s.claims if i in claims], _people(s.text, known)
    text, soft = _fold(s.text), ("", "")
    lost = [who[0] for who in named if not any(_names(c, who) for c in cited)]
    if lost:
        return "wrong_person", f"no cited claim names {', '.join(lost)}"
    asked = re.search(rf"{_REQUEST.pattern}\w*\b(?! that the court)[^.;]{{0,80}}\b(?:be|to|of|for|que|seja|uma pena)\b", text, re.I)
    bare = [last for last, names in known.items() if len(names) > 1 and (last, False) in named]
    if bare and any(outcome and word.search(text) for word, _, outcome in _PHASES):
        return "wrong_person", f"more than one person is called {', '.join(bare)}: give the full name"
    if any(outcome and word.search(text) for word, _, outcome in _PHASES):
        given = set().union(*[terms(c.claim) | terms(c.quote) for c in cited]) if cited else set()
        if terms(text) - given:
            soft = ("not_in_cited_claims", "a length of time in it is not the one the cited claims give: copy years and months in full")
    for word, seen, outcome in _PHASES:
        said = word.search(text)
        if not said:
            continue
        having = [c for c in cited if seen.search(_fold(f"{c.claim} {c.quote}"))
                  and (not outcome or asked or not _REQUEST.search(_fold(c.claim)))]
        if not outcome:
            soft = soft if having or soft[0] else ("not_in_cited_claims", f"no cited claim says {said.group(0)}")
            continue
        if not having:
            return "wrong_person", f"no cited claim says {said.group(0)}" + (" (a request is not a ruling)" if any(_REQUEST.search(c.claim) for c in cited) else "")
        apart = [who[0] for who in named if not any(_names(c, who) for c in having)]
        if apart:
            return "wrong_person", f"the claims that say {said.group(0)} do not name {', '.join(apart)}: cite the claim that does, or say it apart"
    return soft


def day_of(c: Claim) -> str:
    """The claim's date when it is one point in time, else ""."""
    d = (c.date or "").strip()
    return d if re.fullmatch(r"\d{4}(?:-\d\d(?:-\d\d)?)?", d) else ""


def steps(case: List[Claim], also=(), day=None) -> List[Claim]:
    """The claims that state a legal step, plus those of the items in `also` and the newest that tell how the case itself
    stood in the year before `day`, the run's day, oldest first (undated first)."""
    got = [c for c in case if (STEP.search(c.claim) or c.subq in also) and (day_of(c) or not _STATE.search(c.claim))]
    if sum(bool(STEP.search(c.claim)) for c in got) < MIN_STEPS:
        return []
    state = [c for c in case if day and c not in got and CASE.search(c.claim) and not PARTIES.search(c.claim) and day_of(c) and not _too_long_ago([day_of(c)], day)]
    got += sorted(state, key=lambda c: (day_of(c), int(c.id[1:])))[-CASE_MAX:]
    return sorted(got, key=lambda c: (day_of(c), int(c.id[1:])))[-MAX_CLAIMS:]


def rows(claims: List[Claim], paged: Optional[Dict[str, str]] = None) -> str:
    cut = lambda s, n: " ".join(str(s or "").replace("|", "/").split())[:n]
    return "\n".join(f"{c.id} | {c.date or ('undated, page published ' + paged[c.id] if c.id in (paged or {}) else 'undated')} | {c.status}{f' ({cut(c.attribution, 60)})' if c.attribution else ''}, T{c.tier} | "
                     f"{cut(c.claim, 300)} | {cut(c.quote, 260)} | {cut(c.title, 90)}" for c in claims)


def _older(a: str, b: str) -> bool:
    """a is before b, at the precision both have."""
    n = min(len(a), len(b))
    return not a or a[:n] < b[:n]


def parse(data) -> Tuple[List[Tuple[str, List[st.Sentence]]], List[st.Problem]]:
    """[(name, steps with "now" last)]; shape errors are problems."""
    raw = data.get("proceedings") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        return [], [st.Problem(-1, "schema", 'the reply must be an object with a "proceedings" list that is not empty')]
    out, probs = [], []
    for p in raw:
        if not (isinstance(p, dict) and str(p.get("name") or "").strip() and isinstance(p.get("steps"), list) and isinstance(p.get("now"), dict)):
            probs.append(st.Problem(-1, "schema", "each proceeding needs a name, steps and now"))
            continue
        sents, bad = st.parse({"sentences": p["steps"] + [p["now"]]})
        probs += bad
        if not bad:
            out.append((" ".join(str(p["name"]).split()).strip(" .:*"), sents))
    return out, probs


def check(parts, ids: List[str], claims: Dict[str, Claim], paged: Optional[Dict[str, str]] = None) -> List[Tuple[int, st.Problem]]:
    """(proceeding, problem) over every proceeding: the section checks, the name's numbers, and "now" against the dates."""
    out = []
    known = full_names([claims[i] for i in ids if i in claims])
    for k, (name, sents) in enumerate(parts):
        for i, s in enumerate(sents):
            name_of, why = _wrong_person(s, known, claims)
            if why:
                out.append((k, st.Problem(i, name_of, why, s.text)))
        cited = list(dict.fromkeys(i for s in sents for i in s.claims))
        check_of, why = _wrong_person(st.Sentence(name, cited, "reported"), known, claims)
        if why:
            out.append((k, st.Problem(-1, check_of, f"in the name: {why}", name)))
        out += [(k, p) for p in st.validate(sents, ids, claims) if p.check != "not_found"]
        out += [(k, st.Problem(-1, p.check, f"in the name: {p.reason}", name))
                for p in st.validate([st.Sentence(name, cited, "reported")], ids, claims) if p.check not in ("not_found", "claim_ids")]
        dated = [(day_of(claims[i]), i) for i in cited if i in claims and day_of(claims[i])]
        last, which = max(dated, default=("", ""))
        used = [i for i in sents[-1].claims if i in claims]
        when = {i: day_of(claims[i]) or (paged or {}).get(i, "") for i in used}        # a page's day can carry "now", never oblige it
        back = max((i for i in cited if i in claims and undone(claims[i]) and day_of(claims[i])), key=lambda i: day_of(claims[i]), default="")
        if paged is not None and used and not all(when.values()):
            out.append((k, st.Problem(len(sents) - 1, "now_undated", "\"now\" rests on a claim nobody can date: use dated claims, or claims with a page date", sents[-1].text)))
        elif paged is not None and back and back not in used and not any(_tells_it(claims[i], paged.get(i, ""), day_of(claims[back])) for i in used) and _older(max((day_of(claims[i]) for i in used), default=""), day_of(claims[back])):
            out.append((k, st.Problem(len(sents) - 1, "now_is_old", f"{back} says a decision was undone: \"now\" cites it, or a claim of a later event", sents[-1].text)))
        elif last and (len(used) > NOW_MAX or not all(when.values()) or _older(max(when.values(), default=""), last)):
            out.append((k, st.Problem(len(sents) - 1, "now_is_old", f"write \"now\" again from {which} ({last}), the newest dated "
                                      f"step of this proceeding: cite at most {NOW_MAX} claims, none undated, and state only "
                                      "what they say", sents[-1].text)))
    return out


def unused_newest(parts, given: List[Claim], claims: Dict[str, Claim]) -> Optional[Claim]:
    """The newest dated step given, when nothing as new is cited: a reason to ask again and, in the end, a line of its own."""
    dated = [c for c in given if day_of(c) and (STEP.search(c.claim) or CASE.search(c.claim))]
    cited = {i for _, sents in parts for s in sents if s for i in s.claims}
    last = max(dated, key=day_of, default=None)
    if last is None or any(not _older(day_of(claims[i]), day_of(last)) for i in cited if i in claims and day_of(claims[i])):
        return None
    return last


def _as_stated(c: Claim, claims: Dict[str, Claim]) -> str:
    """A claim in its own words, with its source and its date (code's own lines)."""
    text = c.claim if day_of(c)[:4] in c.claim else f"{c.claim.rstrip('.')} ({day_of(c)})"
    return st.render_sentence(st.Sentence(text, [c.id], "alleged" if c.status == "alleged" else "reported"), claims, set())


def _too_long_ago(days: List[str], day) -> bool:
    """The newest of `days` is more than STALE_DAYS before the run's day; a year or a month counts to its end."""
    last = max((d + {4: "-12-31", 7: "-28"}.get(len(d), "") for d in days if d), default="")
    if not last or day is None:
        return False
    try:
        return (datetime.date.fromisoformat(str(day)[:10]) - datetime.date.fromisoformat(last)).days > STALE_DAYS
    except ValueError:
        return False


def _stale(now, claims: Dict[str, Claim], day) -> bool:
    ids = [now.id] if isinstance(now, Claim) else list(now.claims)
    return _too_long_ago([day_of(claims[i]) for i in ids if i in claims], day)


def render(parts, claims: Dict[str, Claim], newer: Optional[Claim] = None, heading: str = HEADING,
           paged: Optional[Dict[str, str]] = None, day=None) -> str:
    """`parts`: [(name, sentences with "now" last, or the claim that stands in for a "now" that failed)]. A proceeding's
    "now" that is more than a year old on `day` is headed as the last step found."""
    out = [heading]
    for name, sents in parts:
        named: set = set()
        body = " ".join(st.render_sentence(s, claims, named) for s in sents[:-1])
        last = sents[-1]
        if last is None:
            out += [body, ""]
            continue
        now = _as_stated(last, claims) if isinstance(last, Claim) else st.render_sentence(last, claims, set())
        days = sorted({paged[i] for i in getattr(last, "claims", ()) if i in (paged or {})})
        if days:
            now = f"{now.rstrip()} (page{'s' if len(days) > 1 else ''} published {' and '.join(days)})"
        out += [*([f"**{name}**", ""] if heading == HEADING else []), *([body, ""] if body else []),
                f"**{'Last step found' if heading == HEADING and not days and _stale(last, claims, day) else 'Now'}:** {now}", ""]
    if newer is not None:
        out += [f"**Newer, not placed above:** {_as_stated(newer, claims)}", ""]
    return "\n".join(out).rstrip() + "\n"


def _newer_than(kept, given: List[Claim], claims: Dict[str, Claim]) -> Optional[Claim]:
    told = [(name, [s if isinstance(s, st.Sentence) else st.Sentence("", [s.id], "reported") for s in sents]) for name, sents in kept]
    return unused_newest(told, given, claims)


_REVERSED = re.compile(r"\b(?:reinstat\w*|reversed|revers(?:al|es)|overturn\w*|rescind\w*|revok\w*|rehired?|annul\w*|brought [^.;]{0,40}\bback|return(?:s|ed) as|"
                       r"reconduzid\w*|readmitid\w*|revog\w*|anulad\w*)\b", re.I)
_NOT_DONE = re.compile(r"\b(?:not|never|no|against|declin\w+|refus\w+|urg\w+|ask\w*|want\w*|plan(?:s|ned)?|petition\w*|call(?:s|ed|ing)? for|open to|consider\w*|"
                       r"could|would|may|might|if|whether|seek\w*|sought|demand\w*|press\w*|propos\w+|request\w*(?= to\b| that\b)|possib\w+|hop\w+|"
                       r"fail\w*|expect\w*|will|reject\w*|threat\w*|\w+n['’]t)\b[^.;,]{0,70}$", re.I)
_FELL = re.compile(r"^[^.;,]{0,30}\b(?:was|were|is|has been) (?:rejected|denied|refused|ruled out|unlikely|blocked)\b", re.I)


def undone(c: Claim) -> bool:
    """The claim says a decision WAS undone."""
    return any(not _NOT_DONE.search(c.claim[:m.start()]) and not _FELL.search(c.claim[m.end():]) for m in _REVERSED.finditer(c.claim))


def _tells_it(c: Claim, page_day: str, since: str) -> bool:
    """An undated claim that itself tells the undoing, on a page no older than it ("goes on even after the board brought
    Roe back"): a "now" may rest on it. A dated one is an event of its own and has to be later, as any other."""
    return undone(c) and not day_of(c) and bool(page_day) and not _older(page_day, since)


def unused_reversal(parts, given: List[Claim]) -> List[Claim]:
    """Claims that a decision was undone, when no sentence cites any of them: an opening without it states the old state."""
    told = [c for c in given if undone(c)]
    cited = {i for _, sents in parts for s in sents for i in s.claims}
    return [] if any(c.id in cited for c in told) else told[-4:]


def bound_of(c: Claim) -> str:
    """The day of a date told as a bound, else ""."""
    m = re.fullmatch(r"(?:by|before) (\d{4}(?:-\d\d(?:-\d\d)?)?)", (c.date or "").strip())
    return m[1] if m else ""


def paged_days(case: List[Claim], page_dates: Optional[Dict[str, str]]) -> Dict[str, str]:
    """Claim id -> the day its page was published, for the claims with no date of their own, or the day of a date told
    as a bound: either places the claim and lets "now" rest on it, and is never the day of what the claim tells."""
    out = {c.id: str(page_dates[c.url])[:10] for c in case if not (c.date or "").strip() and (page_dates or {}).get(c.url)}
    return {**out, **{c.id: bound_of(c) for c in case if bound_of(c)}}


def matter_claims(case: List[Claim], paged: Dict[str, str]) -> Tuple[List[Claim], List[str]]:
    """(the rows the opening is written from, the ids of the premise and first two questions left out). Those claims
    and the reversals come first; past MAX_CLAIMS the reversals stay and then the newest; the rest of the room goes
    to the newest of the others. What is left out is recorded, never dropped unseen."""
    key = lambda c: (day_of(c) or paged.get(c.id, ""), int(c.id[1:]))
    core = [c for c in case if c.subq in (0, 1, 2) or c.extra.get("read_for") in (0, 1, 2) or undone(c)]
    left: List[str] = []
    if len(core) > MAX_CLAIMS:
        back = [c for c in core if undone(c)][-MAX_CLAIMS:]
        others = sorted((c for c in core if c not in back), key=key)
        kept = others[len(others) - (MAX_CLAIMS - len(back)):] if MAX_CLAIMS > len(back) else []
        left = [c.id for c in core if c not in back and c not in kept]
        core = [c for c in core if c in back or c in kept]
    rest = sorted((c for c in case if c not in core and c.id not in left), key=key)
    room = MAX_CLAIMS - len(core)
    return sorted(core + (rest[len(rest) - room:] if room > 0 else []), key=key), left


def write_matter(client, question: str, case: List[Claim], claims: Dict[str, Claim], day=None, budget: Optional[sw.Budget] = None,
                 page_dates: Optional[Dict[str, str]] = None):
    """The report's opening on any subject, held to the same checks as the proceedings: the claims of the premise and the
    first two questions (what happened, what happened since), those that say a decision was undone, then the newest of the
    others, up to MAX_CLAIMS. Of a claim with no date the model sees the day its page was published, as that: it
    places the claim and lets "now" rest on it, and is never the date of what the claim tells."""
    paged = paged_days(case, page_dates)
    given, _ = matter_claims(case, paged)
    if len(given) < MIN_STEPS:
        return None
    return write(client, question, given, claims, day=day, budget=budget, matter=True, paged=paged)


def write(client, question: str, given: List[Claim], claims: Dict[str, Claim], day=None, budget: Optional[sw.Budget] = None,
          language: str = "the language of the request", max_retries: int = 2,
          matter: bool = False, paged: Optional[Dict[str, str]] = None) -> Optional[sw.SectionResult]:
    """The section, or None when nothing usable came back: the report then goes without it (its claims stay in the
    sections that found them). After the last retry a sentence that fails a check is withdrawn; a "now" that fails gives
    way to the proceeding's newest dated claim in its own words, and a newer step nobody placed gets a line of its own."""
    budget = budget or sw.Budget()
    ids = [c.id for c in given]
    messages = [{"role": "user", "content": (MATTER_PROMPT if matter else PROMPT).format(question=question, day=day or "unknown", rows=rows(given, paged), language=language)}]
    attempts, parts, found, known = [], [], [], full_names(given)
    for attempt in range(max_retries + 1):
        reply = client.chat("proceedings", messages, schema=SCHEMA, max_tokens=MAX_TOKENS)
        try:
            parts, shape = parse(json.loads(reply))
        except ValueError:
            parts, shape = [], [st.Problem(-1, "schema", "not valid JSON, or cut off: write fewer, shorter sentences")]
        parts = [(name, st.settle_kinds([spell_out(s, known, claims) for s in sents], claims)[0]) for name, sents in parts]
        found = check(parts, ids, claims, paged)
        problems = shape + [p for _, p in found]
        last = None if matter else unused_newest(parts, given, claims)
        if parts and last is not None:
            problems.append(st.Problem(-1, "newest_unused", f"the newest step given is not used: {last.id} ({last.date}). Use it in "
                                       "\"now\" of its proceeding, beside the step before it when both matter", last.claim))
        hidden = unused_reversal(parts, given) if matter and parts and not attempt else []      # asked once: it may be a side matter
        if not attempt:
            problems += [p for _, sents in parts for p in st.order_problems(sents, claims)]
        if hidden:
            problems.append(st.Problem(-1, "reversal_unused", "these claims say a decision was undone. If that decision is about the main subject of the request, the text gives an old state as the "
                                       "present one: tell it in the steps and in \"now\", from " + "; ".join(f"{c.id} ({c.date or 'undated'}): {c.claim[:160]}" for c in hidden)))
        attempts.append({"reply": reply, "problems": [vars(p) for p in problems], "finish": getattr(client, "last_finish", "")})
        if not problems or attempt == max_retries or budget.run_retries <= 0:
            break
        budget.run_retries -= 1
        messages = messages + [{"role": "assistant", "content": reply}, {"role": "user", "content": sw._feedback(problems)}]
    bad = {(k, p.index) for k, p in found if p.index >= 0}
    bad_names = {k for k, p in found if p.index < 0}
    withdrawn, kept = [], []
    for k, (name, sents) in enumerate(parts):
        withdrawn += [{"sentence": s.text, "reasons": sorted({p.check for j, p in found if j == k and p.index == i})}
                      for i, s in enumerate(sents) if (k, i) in bad]
        good = [s for i, s in enumerate(sents[:-1]) if (k, i) not in bad]
        wrong = {p.index for j, p in found if j == k and p.check == "wrong_person"}       # their claims may be another proceeding's
        steps_told = [claims[c] for s in good for c in s.claims if c in claims]
        for i, s in enumerate(sents):                  # a withdrawn sentence's claims, when they name the people it names
            if (k, i) in bad and i not in wrong:
                who = _people(s.text, known)
                steps_told += [claims[c] for c in s.claims if c in claims and who and any(_names(claims[c], w) for w in who)]
        steps_told = [c for c in steps_told if day_of(c)]
        newest = max((c for c in steps_told if matter or STEP.search(c.claim) or CASE.search(c.claim)), key=day_of, default=None)
        now = sents[-1] if (k, len(sents) - 1) not in bad else newest
        if matter and (k, len(sents) - 1) in bad:      # no stand-in: the steps end with the latest, and a wrong "now" misleads
            now = None
        if k in bad_names or not good or (now is None and not matter):                     # no name to trust, or nothing left to tell
            withdrawn += [{"sentence": s.text, "reasons": ["proceeding_dropped"]} for s in good]
            continue
        kept.append((name, good + [now]))
    if not kept:
        return None
    text, edits = st.render_rules(render(kept, claims, None if matter else _newer_than(kept, given, claims), MATTER if matter else HEADING, paged, day), claims, day)
    if withdrawn:
        text = text.rstrip("\n") + f"\n\n*{len(withdrawn)} sentence(s) withdrawn by the checks: " + \
            "; ".join(sorted({r for w in withdrawn for r in w["reasons"]})) + ".*\n"
    return sw.SectionResult(text=text, attempts=attempts, withdrawn=withdrawn, fallback_edits={},
                            render_edits={k: v for k, v in edits.items() if v})

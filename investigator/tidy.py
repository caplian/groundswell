"""The report made readable by code alone, after it is written: each claim is told once, in the first section that states
it; what the sections say again is left out; a section whose claims are all about something else goes to an annex. Nothing
is dropped unseen: a claim the cuts leave without a sentence is printed in its own words, and the gap line each section
ends with stays, in its own words, in the annex. The model writes nothing here."""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from investigator import empty_sections as ES
from investigator import structured as st
from investigator.io014 import Claim
from investigator import proceedings as proceedings_mod
from investigator.proceedings import terms

_ID = re.compile(r"\[(C\d+)\]")
_END = re.compile(r"(?<=\])((?: \([^()]*(?:\([^()]*\))?[^()]*\))?[.!?])\s+(?=\S)")
_LABEL = re.compile(r"^\*\*(?:Documented|Reported or alleged|Not found)\*\*$")
_NOTE = re.compile(r"^\*[^*].*\*$")
_DENY = re.compile(r"\b(?:(?<!was )(?<!were )(?<!been )(?<!being )den(?:y|ied|ies)|rejects?|(?<!was )(?<!were )contest(?:s|ed)|vigorously contested|"
                   r"would be lying|never needed|w(?:as|ere) not its fault|will defend|allegations? (?:\w+ ){0,6}(?:false|unjust)|crusade|blamed)\b", re.I)
_SPEAKS_FOR = re.compile(r"\b(?:lawyers?|counsel|attorneys?|defen[cs]e|spokes\w+)\b", re.I)
_OTHER_SIDE = re.compile(r"\b(?:prosecut\w+|attorney[- ]general|minist[eé]rio p[uú]blico|department of justice|doj|courts?|tribunal|judges?|"
                         r"regulators?)\b", re.I)
_PRESENT = re.compile(r"\b(?:is|are|remains?|has been|currently)\b", re.I)
_REVISED = re.compile(r"\b(?:reduc|upheld|uphold|confirm|overturn|quash|increas|annul|revok)", re.I)
_COURT, _OUTCOME = re.compile(r"court|tribunal", re.I), re.compile(r"sentenc|convict|acquit", re.I)
_SPECIAL = ("## What happened and where", "## Where each", "## Premise", "## Leads followed", "## Other matters", "## Competing", "## Contradictions", "## Timeline",
            "## What the evidence", "## Open leads")
BACK = "## Network"
_NAMED_IN = re.compile(r"; named in ((?:\[C\d+\](?:, )?)+)")
_POINTER = re.compile(r"Claims about it established elsewhere in this report: ((?:\[C\d+\](?:, )?)+)\.")


def _pointers(section: str) -> str:
    """A records lead's bare list of ids tells nothing: it is said as what it is, without brackets, so that its claims
    count as told only where a sentence states them (and are printed as left out otherwise)."""
    name = ES.short_name(ES.record_target(re.sub(r"^#+ (?:\d+\. |Lead: )?", "", section.split("\n")[0]))) or "it"
    section = _NAMED_IN.sub(lambda m: "; named in " + ", ".join(_ID.findall(m[1])), section)
    return _POINTER.sub(lambda m: f"Claims that name {name}: " + ", ".join(_ID.findall(m[1])) + " (each told where it is stated).", section)


def sentences(paragraph: str) -> List[str]:
    return [s.strip() for s in _END.sub(lambda m: m[1] + "\n", paragraph).split("\n") if s.strip()]


def _spelled_out(short: str, text: str) -> List[str]:
    """Names in the text whose initials are `short`, small words counted or not ("U.S. Department of Justice" for DOJ)."""
    out = []
    for name in re.findall(r"(?:[A-Z][\w.]*(?: (?:of|the|and|for) | )?){2,}", text):
        name = re.sub(r"^(?:The |U\.S\. )+", "", name).strip()
        words = re.findall(r"[^\W\d_][\w.]*", name)
        if short.replace(".", "").upper() in ("".join(w[0] for w in words).upper(), "".join(w[0] for w in words if w[0].isupper())):
            out.append(name)
    return out


def one_source(s: str) -> str:
    """A source the sentence already gives as the one who says it is not named again in brackets (the strict test: the
    source is the subject of a reporting verb, or follows "according to"); "It is documented that" goes."""
    s = re.sub(r"^It (?:is|was) documented that (\w)", lambda m: m[1].upper(), s)
    for m in re.finditer(r" \(according to ([^()]*(?:\([^()]*\))?[^()]*)\)", s):
        rest, who = s[:m.start()] + s[m.end():], m[1]
        if st._source_says(who, rest) or any(st._source_says(n, rest) for n in _spelled_out(who, rest)):
            return rest
    return s


def _answers(c: Claim) -> bool:
    """The accused side denying or explaining: its own words (the speaker is the claim's subject, or its lawyer or
    spokesperson), or a report that opens with that side doing it. A third party judging the denial is not an answer."""
    m = _DENY.search(c.claim)
    if not m:
        return False
    about, speaker = set(st._who_words(c.subject)), c.attribution or ""
    opening = c.claim[:m.start()].split(" that ")[0]
    if _OTHER_SIDE.search(speaker) or _OTHER_SIDE.search(opening):
        return False
    return bool(_SPEAKS_FOR.search(speaker) or about & set(st._who_words(speaker)) or about & set(st._who_words(opening)))


def _unstopped(text: str) -> str:
    """The words without their full stop; one that ends an abbreviation stays ("Delaware, U.S.")."""
    text = text.rstrip()
    return text if re.search(r"(?:\b[A-Z]\.[A-Z]|\b(?:Inc|Corp|Ltd|Co|Jr|Sr))\.$", text) else text.rstrip(". ")


def _as_stated(c: Claim) -> str:
    who = st._who([c])
    return f"{_unstopped(c.claim)}{f' (according to {who})' if who else ''} [{c.id}]."


def _left_out(c: Claim, page_day: str) -> str:
    """A claim nobody put in a section, in its own words. When the named source is the one it is about, the words may be
    the page's, so the page is credited; its own site, or a denial, keeps the name. An undated claim gets its page's day."""
    who, host = set(st._who_words(c.attribution or "")), st.host_of(c.url)
    if c.status != "documented" and who and who <= set(st._who_words(c.subject)) and not any(w in host for w in who) and not _DENY.search(c.claim):
        text = f"{_unstopped(c.claim)} (according to {host}) [{c.id}]."
    else:
        text = _as_stated(c)
    return text[:-1] + f" (page published {page_day})." if page_day else text


def _explanations(section: str) -> str:
    """An explanation with no claim for it goes; one with nothing cited against it stays and says so (the
    facts against it may be told elsewhere, so it does not say there are none). The part goes when fewer
    than two are left: one alone competes with nothing."""
    parts = re.split(r"(?m)^(?=\*\*Explanation \d+)", section)[1:]
    said = lambda p, side: re.search(rf"\*\*{side}:\*\*([^\n]*)", p)
    kept = []
    for p in parts:
        if not (said(p, "For") and _ID.search(said(p, "For")[1])):
            continue
        against = said(p, "Against")
        if against and re.fullmatch(r"\s*(?:None|Nothing|N/A)?(?: found| stated| in the (?:claims|ledger))?\.?\s*", against[1], re.I):
            p = p[:against.start(1)] + " No claim against it is cited here." + p[against.end(1):]
        kept.append(re.sub(r"^\*\*Explanation \d+", f"**Explanation {len(kept) + 1}", p.strip()))
    return "## Competing explanations\n\n" + "\n\n".join(kept) if len(kept) > 1 else ""


_STANCE = re.compile(r"\b(?:not (?:currently |now |yet )?(?:consider\w*|plan\w*|going to|seeking|intend\w*)|(?:does|do|did) not (?:intend|plan|expect|want|wish)|"
                     r"no (?:plans?|intention)|has no intention|will not|won['’]t|ruled? out|rules? out|refus\w+ to)\b", re.I)


def _after(a: str, b: str) -> bool:
    """a is surely later than b: at the precision both have."""
    n = min(len(a), len(b))
    return bool(a and b) and a[:n] > b[:n]


def _changed(item: str, claims: Dict[str, Claim], when) -> int:
    """One side says what a party means or does not mean to do, and the other, later, says it did something else: the
    party changed its position, which is no conflict between sources."""
    sides = item.split(" against ", 1)
    if len(sides) != 2:
        return 0
    ids = [[i for i in _ID.findall(s) if i in claims] for s in sides]
    if not all(ids):
        return 0
    for a, b in ((0, 1), (1, 0)):
        stance = [i for i in ids[a] if _STANCE.search(claims[i].claim)]
        acts = [i for i in ids[b] if not _STANCE.search(claims[i].claim) and proceedings_mod._REVERSED.search(claims[i].claim) and when(claims[i])]
        if stance and acts and all(any(_after(when(claims[j]), when(claims[i])) for j in acts) for i in stance) and \
                all(_names_of(claims[i]) & set().union(*(_names_of(claims[j]) for j in acts)) for i in stance):
            return a + 1
    return 0


def _in_order(item: str, stance_side: int) -> str:
    """The pair told stance first, act second, whichever side the writer put first."""
    head = re.match(r"\*   (?:\*\*[^*]*\*\*\s*)?", item)
    lead, body = item[:head.end()], item[head.end():]
    a, b = re.split(r"\s+against\s+", body, maxsplit=1)
    first, second = (a, b) if stance_side == 1 else (b, a)
    return f"{lead}{first.rstrip(' .')}. Later: {second.rstrip(' .')}."


def _contradictions(section: str, claims: Optional[Dict[str, Claim]] = None, when=None) -> str:
    """A ruling and the later one that says it changes or confirms it are a case's history, not a contradiction. Two
    rulings that merely differ stay. A stated intention and a later act that departs from it are a change of position:
    printed as that, under the list, never dropped."""
    def rulings(item):
        sides = item.split(" against ", 1)
        return len(sides) == 2 and all(_COURT.search(s) and _OUTCOME.search(s) for s in sides) and \
            any(_REVISED.search(s) for s in sides) and not (all(re.search(r"\b(?:upheld|uphold|confirm)", s, re.I) for s in sides) and terms(sides[0]) != terms(sides[1]))
    items = [i.strip() for i in re.split(r"(?m)^(?=\*   )", section)[1:] if not rulings(i)]
    moved = [i for i in items if claims and when and _changed(i, claims, when)]
    kept = [i for i in items if i not in moved]
    out = "\n".join(kept) if kept else ("None found." if moved else "")
    if moved:
        out += "\n\n*Changes of position, not conflicts between sources (what a party said it meant to do, then what it did):*\n" + "\n".join(
            _in_order(i, _changed(i, claims, when)) for i in moved)
    return "## Contradictions\n\n" + out if out else ""


_ENDED = re.compile(r"\b(?:interim|acting)\b|\bsearch(?:es|ing)? for (?:a |an )?(?:permanent |new )?(?:successor|replacement|chief|ceo|chair|leader)|"
                    r"\bsuccessor\b|(?:" + _STANCE.pattern[2:-2] + r")[^.;]{0,40}\b(?:reinstat\w*|return\w*|rehir\w*|bring\w* [^.;]{0,30}back)", re.I)
_GENERIC = {"The", "Board", "Directors", "Director", "Company", "President", "Group", "Inc", "Corp", "And", "CEO", "CFO", "COO", "Chair", "Chairman",
            "Chairwoman", "Chief", "Executive", "Officer", "Vice", "Interim", "Acting", "Mr", "Mrs", "Ms", "Dr"}


def _names_of(c: Claim) -> Set[str]:
    """The capitalised words of a claim that are not titles or common words: the names in it."""
    first = re.match(r"\W*\w+", c.claim)
    text = c.claim[first.end():] if first and first.group(0).strip() in ("The", "A", "An") else c.claim
    return {w for w in re.findall(r"\b[A-Z][A-Za-z]{2,}\b", text) if w not in _GENERIC}


def _object(c: Claim) -> Set[str]:
    """The names a reversal is about: the capitalised words just after its verb ("reinstate Jensen Huang as CEO")."""
    m = proceedings_mod._REVERSED.search(c.claim)
    return {w for w in re.findall(r"\b[A-Z][A-Za-z]{2,}\b", c.claim[m.end():m.end() + 80] if m else "") if w not in _GENERIC}


_TITLE = re.compile(r"\b(?:CEO|Chief Executive(?: Officer)?|CFO|Chief Financial Officer|COO|Chair(?:man|woman)?)\b")
_ORG = re.compile(r"\b[A-Z]{3,}\b|\b[A-Z][A-Za-z]+(?= (?:Inc|Corp|Ltd|LLC|Group)\b)|(?<=\b(?:of|at) )[A-Z][A-Za-z]+")


def _role(text: str) -> Set[str]:
    return {"CEO" if t.startswith(("CEO", "Chief Exec")) else "CFO" if t.startswith(("CFO", "Chief Fin")) else t[:5] for t in _TITLE.findall(text)}


_NAMED = re.compile(r"\b[A-Z][A-Za-z]{2,}\b")


def _about(c: Claim, back: Claim) -> bool:
    """The reversal is about what the claim states: a name in common, or the same post (an interim CEO, a reinstated
    CEO) when the claim names no organisation the reversal does not ("Lee is interim CEO of AMD" is not NVIDIA's post)."""
    if _object(back) & _names_of(c):
        return True
    m = proceedings_mod._REVERSED.search(back.claim)
    post = _role(back.claim[m.end():m.end() + 80]) if m else set()
    orgs = {o.lower() for o in _ORG.findall(c.claim)} - {o.lower() for o in _ORG.findall(back.claim) + _NAMED.findall(back.claim)} - {"ceo", "cfo", "coo"}
    return bool(post & _role(c.claim) or (post and re.search(r"\bsearch", c.claim, re.I))) and not orgs


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_ON_DAY = re.compile(r"\b([Oo])n (" + "|".join(_MONTHS) + r") (\d{1,2}), (\d{4})")
_WITH_DATE = re.compile(r",? with a date (by|before) (\d{4}-\d\d(?:-\d\d)?)")
_TL_LINE = re.compile(r"^\*   \*\*(?:(?:by|before) )?(\d{4}(?:-\d\d(?:-\d\d)?)?)")


def bounds_told(text: str, claims: Dict[str, Claim]) -> Tuple[str, int]:
    """Dates told as bounds stay bounds in the text: "On November 23, 2026, the board voted [C30]" becomes "By ..." when every claim cited right after it that gives that day gives it as a bound and none states it."""
    changed = 0
    out, timeline, block = [], False, []

    def flush():
        key = lambda e: (_TL_LINE.match(e[0])[1], bool(re.match(r"\*   \*\*(?:by|before) ", e[0])))
        for entry in sorted(block, key=key):
            out.extend(entry)
        block.clear()
    for line in text.split("\n"):
        if line.startswith("## "):
            flush()
            timeline = line.startswith("## Timeline")
        if timeline and _TL_LINE.match(line):
            block.append([line])
            continue
        if timeline and block and line.startswith((" ", "\t")) and line.strip():
            block[-1].append(line)                     # a continuation stays with its entry
            continue
        flush()
        if "[C" in line and not line.lstrip().startswith("|"):
            new = _WITH_DATE.sub(lambda w: f" ({w[1]} {w[2]})", line)
            for m in reversed(list(_ON_DAY.finditer(new))):
                cites = re.match(r"(?:(?![.!?]\s+[A-Z])[^\[])*?((?:\s*\[C\d+\])+)", new[m.end():])      # within its sentence
                ids = [i for i in _ID.findall(cites[1]) if i in claims] if cites else []
                day = f"{m[4]}-{_MONTHS.index(m[2]) + 1:02d}-{int(m[3]):02d}"
                giving = [claims[i] for i in ids if day in (claims[i].date or "")]
                if giving and all(proceedings_mod.bound_of(c) for c in giving):
                    new = new[:m.start()] + ("B" if m[1] == "O" else "b") + "y" + new[m.start() + 2:]
            changed += new != line
            line = new
        out.append(line)
    flush()
    return "\n".join(out), changed


def mark_ended(text: str, claims: Dict[str, Claim], when) -> Tuple[str, List[str]]:
    """A sentence that gives as standing a state a later reversal ended ("Kress is serving as interim CEO", "the board
    is searching for a permanent CEO", "the board does not intend to reinstate him") gets "(as of DAY; later
    undone [C#])" before its citations. Not in tables, the timeline or the contradictions, where order already shows it."""
    backs = sorted(((when(c), c) for c in claims.values() if proceedings_mod.undone(c) and when(c)), key=lambda x: x[0])
    if not backs:
        return text, []
    marked, out, skip = [], [], False
    for line in text.split("\n"):
        if line.startswith("## "):
            skip = line.startswith(("## Timeline", "## Contradictions"))
        if skip or line.lstrip().startswith(("#", "|")) or "[C" not in line:
            out.append(line)
            continue
        for m in reversed(list(re.finditer(r"((?:\s*\[C\d+\])+)", line))):
            ids = [i for i in _ID.findall(m.group(1)) if i in claims]
            start = line.rfind(".", 0, m.start()) + 1
            if "later undone" in line[start:m.start()] or "superseded by" in line[start:m.start()]:
                continue
            for i in ids:
                c, day = claims[i], when(claims[i])
                if not (day and _ENDED.search(c.claim)) or proceedings_mod._REVERSED.search(c.claim):     # it tells its own end
                    continue
                later = [b for d, b in backs if _after(d, day) and b.id not in ids and _about(c, b)]
                if later:
                    note = f" (as of {day}; later undone [{later[0].id}])"        # the first reversal after it
                    line = line[:m.start()] + note + line[m.start():]
                    marked.append(f"{i} -> {later[0].id}")
                    break
        out.append(line)
    return "\n".join(out), marked


def tidy(markdown: str, claims: Dict[str, Claim], aside: Optional[Set[str]] = None, case: Optional[Set[str]] = None,
         page_dates: Optional[Dict[str, str]] = None, background: Sequence[Tuple[str, List[Claim]]] = ()) -> Tuple[str, dict]:
    """(the report, what was done). `aside`: claims about something else (relevance.set_aside). `case`: the claims from
    pages about the case; one of them the writer left out, and not about something else, is printed in its own words.
    `background`: (question, claims set aside that answer it), printed in their own words after the findings."""
    aside = aside or set()
    head, *secs = re.split(r"(?m)^(?=###? )", markdown)
    secs = [_pointers(s) for s in secs]
    markdown = head + "".join(secs)
    cut = next((i for i, s in enumerate(secs) if s.startswith(BACK)), len(secs))
    main, back = secs[:cut], secs[cut:]
    pick = lambda h: [s.strip() for s in main if s.startswith(h)]
    asked = [s.strip() for s in main if not s.startswith(_SPECIAL)]        # the questions, then the leads
    moved = [s for s in asked if _ID.search(s) and set(_ID.findall(s)) <= aside]
    told: Set[str] = set()
    gaps: List[Tuple[str, List[str]]] = []
    done = {"repeats": 0, "sections_to_annex": [s.split("\n")[0] for s in moved]}

    def paragraphs(section: str) -> List[str]:
        lines, body, gap = section.split("\n"), [], []
        for p in (x.strip() for x in lines[1:]):
            if not p or _LABEL.match(p) or _NOTE.match(p):
                continue
            keep = []
            for s in sentences(p):
                ids = set(_ID.findall(s))
                if not ids:
                    gap.append(s)
                elif ids <= told:
                    done["repeats"] += 1
                else:
                    told.update(ids)
                    keep.append(one_source(s))
            if keep:
                body.append(" ".join(keep))
        if gap:
            gaps.append((_title(lines[0]), gap))
        return body

    def _title(line: str) -> str:
        return re.sub(r"^#+ (?:\d+\. |Lead: )?", "", line)

    out, n = [], 0
    for s in pick("## What happened and where") + pick("## Where each"):
        out.append(s)
        told.update(_ID.findall(s))
    for s in asked:
        body = [] if s in moved else paragraphs(s)
        if body:
            n += 1
            out.append("\n\n".join([f"## {n}. {_title(s.split(chr(10))[0])}"] + body))
    paged = lambda c: proceedings_mod.bound_of(c) or ("" if (c.date or "").strip() else str((page_dates or {}).get(c.url) or "")[:10])
    premise, also = pick("## Premise"), []
    if premise:
        m = re.search(r"(?m)^\*([^*]+)\*$", premise[0])
        if m:
            out.insert(0, f"*Starting point of the request: {m[1]}*")
        also = paragraphs(premise[0])
    closing = [_explanations(s) for s in pick("## Competing")] + [_contradictions(s, claims, lambda c: proceedings_mod.day_of(c) or paged(c)) for s in pick("## Contradictions")] + pick("## Timeline")
    closing = [s for s in closing if s]
    rest = pick("## Other matters") + pick("## What the evidence") + pick("## Open leads")
    here = set(_ID.findall("\n".join(out + also + closing + rest)))
    before = [i for i in dict.fromkeys(_ID.findall("".join(main))) if i in claims]
    lost = [i for i in before if i not in here and not any(i in _ID.findall(s) for s in moved)]
    omitted = [i for i, c in claims.items() if f"[{i}]" not in markdown and i in (case or ()) and i not in aside and
               (c.date or paged(c) or not _PRESENT.search(c.claim))]          # a present state nobody can date is not printed
    if omitted:
        also.append("*Read and left out of the sections above:*\n\n" + "\n".join(f"*   {_left_out(claims[i], paged(claims[i]))}" for i in omitted))
    if lost:
        also.append(" ".join(_as_stated(claims[i]) for i in lost))
    if also:
        out.append("\n\n".join(["## Also reported"] + also))
    answers = [c for c in claims.values() if c.id in before and c.id not in aside and _answers(c)]
    if answers:
        out.append("## What the accused answer\n\n" + "\n".join(f"*   {_as_stated(c)}" for c in answers))
    out += pick("## Other matters") + closing + pick("## What the evidence") + pick("## Open leads")
    shown = set(_ID.findall("\n".join(out)))
    groups = [(q, [c for c in cs if c.id not in shown]) for q, cs in background]
    bare = {q for q, cs in groups if not cs}            # all of them printed elsewhere: no pointer to nothing
    gaps = [(t, [ES.ASIDE if g == ES.BEYOND and t in bare else g for g in gs]) for t, gs in gaps]
    if any(cs for _, cs in groups):
        out.append("## Background\n\n*What the sources say on these questions beyond the matter of the request.*\n\n" + "\n\n".join(
            f"**{q}**\n\n" + "\n".join(f"*   {_left_out(c, paged(c))}" for c in cs) for q, cs in groups if cs))
    annex = ["### " + _title(s.split("\n")[0]) + "\n\n" + "\n\n".join(p for p in (x.strip() for x in s.split("\n")[1:]) if _ID.search(p)) for s in moved]
    if annex:
        annex.insert(0, "## Annex: read, but not about the matter of the request")
    if gaps:
        annex.append("## Annex: what each question's own claims did not answer\n\n"
                     "*Written question by question: another part of the report may hold the answer.*\n\n" +
                     "\n".join(f"*   **{t}** {' '.join(g)}" for t, g in gaps))
    done["printed_as_stated"] = lost
    done["omitted_by_writer"] = omitted
    printed = {c.id for _, cs in background for c in cs}
    done["not_in_report"] = [i for i in claims if f"[{i}]" not in markdown and i not in omitted and i not in printed]      # off the case, or about something else
    count = lambda pattern, parts: len(re.findall(pattern, "\n".join(parts)))
    done["left_out"] = {h: count(p, pick(f"## {h}")) - count(p, [c for c in closing if c.startswith(f"## {h}")])
                        for h, p in (("Competing", r"\*\*Explanation \d+"), ("Contradictions", r"(?m)^\*   "))}
    text = "\n\n".join([head.strip()] + out + ["".join(back).strip()] + annex)
    text, done["ended_states_marked"] = mark_ended(text, claims, lambda c: proceedings_mod.day_of(c) or paged(c))
    text, done["bounds_told"] = bounds_told(text, claims)
    return re.sub(r"\n{3,}", "\n\n", text).rstrip() + "\n", done

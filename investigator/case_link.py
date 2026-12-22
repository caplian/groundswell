"""Pages that have nothing to do with the case. A weak search brings whole pages about something else (a hospital
charity for "Operação Influencer"), the model takes true claims from them, and they fill the report. A page is linked
when its text names the case (the proper names in the question) or a person or firm that the claims of linked pages
name in full; anything else is unlinked, and its claims are not findings of this case.

The test errs towards keeping: the whole page text is searched, links are followed until none is added, and without
enough pages naming the case nothing is called unlinked."""
from __future__ import annotations

import re
from typing import Dict, List, Sequence, Set

from investigator.claim_rules import _fold

MIN_CASE_PAGES = 3          # fewer pages naming the case: the evidence cannot say what belongs to it
_NAME = re.compile(r"[A-Z][\w'&-]*(?:\.[A-Z])*(?:[ ](?:(?:da|de|do|dos|das|del|van|von|di|la|le)[ ])?(?:[A-Z][\w'&-]*|\d{2,4}\b))*")
# words that name no one: institutions, places, offices, months, company forms
_PLAIN = set("""a an and the of for in on at to by from with as it its this that he she they his her their we our you
united states state america american kingdom britain british england uk us usa eu european europe union world global international
portugal portuguese lisbon spain spanish brazil brazilian france french germany german switzerland swiss italy italian china chinese russia
russian india indian iran iranian angola angolan africa african asia asian jamaica jamaican singapore london york washington new
north south east west northern southern eastern western central district city
department ministry office agency authority bureau division commission committee council board court courts supreme federal national
public general government parliament congress senate house assembly republic party socialist social democratic democrat justice treasury
securities exchange trade commerce customs foreign corrupt practices act section code law order executive criminal civil
prosecutor prosecutors prosecution attorney attorneys minister prime president vice chief officer director secretary mayor judge chairman
ceo cfo coo former deputy senior head mr mrs ms dr judicial police service services affairs investigation investigations
inc ltd llc corp co company plc sa ag group holdings holding limited pte bank fund
january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday
investigate case cases scandal crash crashes crisis report annual news press release what who how why when where did does is are was were""".split())


def _norm(text: str) -> str:
    """Lower case, accents and punctuation off; "Operação X" and "Operation X" are one name."""
    plain = re.sub(r"[^a-z0-9]+", " ", _fold(str(text or "")).lower()).strip()
    return re.sub(r"\b(?:operacao|operacion|operazione)\b", "operation", plain)


def _own(name: str) -> List[str]:
    """The words of a name that are its own (not an institution's, a place's or a legal form)."""
    return [w for w in _norm(name).split() if w not in _PLAIN and len(w) > 1]


def _trim(words: List[str]) -> List[str]:
    while words and words[0] in _PLAIN:
        words = words[1:]
    while words and words[-1] in _PLAIN:
        words = words[:-1]
    return words


def case_names(question: str, parties: Sequence[str]) -> Set[str]:
    """The case's names: each run of capitalised words in the question with a word of its own, as written there
    without its plain words at the ends, and the planner's parties that are not just a place or an institution.
    A party of two own words or more counts as the planner wrote it, capitals or not ("cartel da banca"; one common
    word, "regulators", names nothing). The word that opens the question is no name when the planner gave parties,
    none of them holds it and something else names the case: it is the verb of a request in a language whose plain
    words this module does not list ("Investiga o cartel da banca em Portugal"; "Siemens bribery in Greece" keeps
    Siemens, a party)."""
    named, first = set(), ""
    for party in parties:
        for m in _NAME.findall(_fold(party)) + [_fold(party)] * (len(_own(party)) > 1):
            words = _trim(_norm(m).split())
            if any(w not in _PLAIN and not w.isdigit() for w in words):
                named.add(" ".join(words))
    asked = _fold(re.sub(r"['\u2019]s\b", " ,", question))
    out = set()
    for n, m in enumerate(_NAME.findall(asked)):
        words = _trim(_norm(m).split())
        if not any(w not in _PLAIN and not w.isdigit() for w in words):
            continue
        if not n and len(words) == 1 and asked.lstrip().startswith(m) and parties and not any(words[0] in _norm(p).split() for p in parties):
            first = words[0]
            continue
        out.add(" ".join(words))
    return out | named or ({first} if first else set())


def people_and_firms(text: str) -> Set[str]:
    """Full names in a claim: two own words or more (a surname or one common word alone links nothing), and the last
    two of a longer one ("Lacerda Machado" for "Diogo Lacerda Machado")."""
    out = set()
    for m in _NAME.findall(_fold(text)):
        own = _own(m)
        if len(own) >= 2 and not any(w.isdigit() for w in own):
            out |= {" ".join(own), " ".join(own[-2:])}
    return out


def _has(text: str, names: Set[str]) -> bool:
    return any(f" {n} " in text for n in names)


def names_case(question: str, parties: Sequence[str], text: str) -> bool:
    """The text names the case itself (not only someone in it); False when the question holds no case name."""
    return _has(f" {_norm(text)} ", case_names(question, parties))


def unlinked(question: str, parties: Sequence[str], claims: Dict[str, List[str]], texts: Dict[str, str]) -> List[str]:
    """The pages (urls of `claims`) not linked to the case. `claims`: url -> its claims; `texts`: url -> title, address,
    page text as read, claims and quotes (a claim spells a foreign name in English); a page
    without it is not judged."""
    case = case_names(question, parties)
    plain = {u: f" {_norm(texts.get(u, ''))} " for u in claims}
    own = {u: " " + " ".join(w for w in t.split() if w not in _PLAIN and len(w) > 1) + " " for u, t in plain.items()}
    linked = {u for u in claims if _has(plain[u], case)}
    if len(linked) < MIN_CASE_PAGES:
        return []
    while True:
        known = set().union(*(people_and_firms(c) for u in linked for c in claims[u]))
        more = {u for u in claims if u not in linked and _has(own[u], known)}
        if not more:
            return [u for u in claims if u not in linked and u in texts]
        linked |= more

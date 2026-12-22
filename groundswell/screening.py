"""Screening of named parties against the US trade-restriction and sanctions lists (BIS Entity List and the other
Consolidated Screening List parts, OFAC SDN), and the evidence a run gives for each party (countries, identifiers,
birth years) that tells the party from a namesake. Pure: no network, no clock, no environment."""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Union

from groundswell.names import _norm, canonical, form_countries
from groundswell.places import COUNTRIES2, country_state

DATASETS = ('us_trade_csl', 'us_ofac_sdn')
COMMON_DF = 5
ATTRIBUTION = 'Source: OpenSanctions (opensanctions.org), CC BY-NC 4.0'
PROGRAMS = {'US-BIS-EL': ('export controls', 'BIS Entity List'), 'US-BIS-DPL': ('export controls', 'BIS Denied Persons List'), 'US-BIS-UVL': ('export controls', 'BIS Unverified List'), 'US-BIS-MEU': ('export controls', 'BIS Military End-User List'), 'US-DOS-ISN': ('other restrictions', 'State Department nonproliferation sanctions (ISN)'), 'US-AECA-DEBARRED': ('other restrictions', 'State Department AECA debarred parties (DDTC)')}
NO_PROGRAM = ('financial sanctions', 'Treasury (OFAC) list, programme not given')
GENERIC = {'international', 'group', 'holding', 'holdings', 'global', 'the', 'and', 'of', 'private'}
_BRACKETS = re.compile('\\([^)]*\\)')


def _build_names2() -> tuple:
    by: Dict[tuple, Set[str]] = {}
    for code, names in COUNTRIES2.items():
        for n in names:
            by.setdefault(tuple(_norm(n).split()), set()).add(code)
    return tuple((k, frozenset(v)) for k, v in sorted(by.items(), key=lambda kv: (-len(kv[0]), kv[0])))


_NAMES2 = _build_names2()      # (name tokens, codes), longest name first; immutable


def _names2() -> tuple:
    return _NAMES2

def _country_spans(text: str) -> List[tuple]:
    """(ISO code, token index in the normalised text) of every country the text names, longest name first: the words
    of a longer name are used up ("South Sudan" is not also Sudan, "British Virgin Islands" not also Britain, "North
    Korea" not also Korea). A country name right after a capitalised "New" names a place elsewhere ("New Jersey",
    "New Mexico") and gives no country; an upper-case "US" is the United States (a lower-case "us" is a pronoun)."""
    toks = _norm(text).split()
    cased = re.sub('[\\W_]+', ' ', str(text or '')).split()
    cased = cased if len(cased) == len(toks) else None
    used = [False] * len(toks)
    out = []
    for nt, codes in _names2():
        k = len(nt)
        for i in range(len(toks) - k + 1):
            if tuple(toks[i:i + k]) != nt or any(used[i:i + k]):
                continue
            used[i:i + k] = [True] * k
            if cased and nt[0] != 'new' and (i > 0) and (cased[i - 1] == 'New') and (not used[i - 1]):
                used[i - 1] = True
                continue
            out += [(c, i) for c in sorted(codes)]
    for i, w in enumerate(cased or ()):
        if w == 'US' and (not used[i]) and _us_place(toks, i):
            out.append(('us', i))
    return out
_US_AGENCY = {'prosecutor', 'prosecutors', 'authorities', 'authority', 'government', 'officials', 'official', 'commerce', 'law', 'laws', 'justice', 'regulators', 'regulator', 'department', 'attorney', 'attorneys', 'court', 'courts', 'agencies', 'agency', 'administration', 'congress', 'senate', 'lawmakers', 'treasury', 'trade', 'export', 'exports', 'sanctions', 'investigators', 'intelligence', 'military', 'army', 'navy'}
_US_PARTY = {'company', 'companies', 'firm', 'firms', 'corporation', 'based', 'headquartered', 'incorporated', 'registered', 'subsidiary', 'unit', 'entity', 'business', 'bank', 'startup', 'manufacturer', 'maker', 'chipmaker', 'supplier', 'distributor', 'provider', 'operator', 'listed', 'citizen', 'national', 'resident'}
_US_IN = {'based', 'headquartered', 'incorporated', 'registered', 'located', 'domiciled'}

def _us_place(toks: List[str], i: int) -> bool:
    nxt = toks[i + 1] if i + 1 < len(toks) else ''
    if nxt in _US_AGENCY:
        return False
    if nxt in _US_PARTY:
        return True
    before = toks[max(0, i - 3):i]
    return 'in' in before and any((t in _US_IN for t in before))

def is_country(name: str) -> bool:
    """Whether a name is only a country ("China", "the United States")."""
    t = _norm(name)
    t = t[4:] if t.startswith('the ') else t
    return t == 'us' or any((t == ' '.join(nt) for nt, _ in _names2()))

def countries_in(text: str) -> Set[str]:
    """ISO codes of the countries a text names ("Singaporean cloud company" -> {"sg"}), whole words only."""
    return {code for code, _ in _country_spans(text)}


def country_mentions(text: str) -> List[tuple]:
    """(ISO code, token index in the normalised text) of every country the text names."""
    return _country_spans(text)

def countries_near(party_words: Iterable[str], text: str, others: Iterable[Iterable[str]]=()) -> Set[str]:
    """Countries a text gives to one party. With no other party in the text, every country it names (as `countries_in`).
    With others, a country belongs to the party only when the party's name is nearer to it than any other party's
    ("Megaspeed, a Singapore firm, sold to Nvidia of the US" -> Megaspeed: sg only); a tie is nobody's."""
    toks = _norm(text).split()
    pw = set(party_words)
    others = [set(o) - pw for o in others if set(o) and (not (set(o) <= pw or pw <= set(o)))]
    others = [o for o in others if o and o <= set(toks)]
    if not others:
        return countries_in(text)
    ppos = [i for i, t in enumerate(toks) if t in pw]
    opos = [i for o in others for i, t in enumerate(toks) if t in o]
    if not ppos:
        return set()
    out = set()
    for code, i in country_mentions(text):
        if min((abs(i - j) for j in ppos)) < min((abs(i - j) for j in opos)):
            out.add(code)
    return out
_IMO = re.compile('\\bIMO\\s*(?:number|no\\.?)?\\s*[:#]?\\s*(\\d{7})\\b', re.I)
_ID_LABEL = re.compile('(?:\\b(?:company|registration|registry|registered|business|incorporation|commercial|tax|vat|corporate)\\s+(?:reg\\w*\\s+)?(?:number|no\\.?|id|#)|\\b(?:UEN|OGRN|INN|LEI|EIN|CRN|ABN|ACN|BRN)\\b)\\s*(?:is|of|:|#)?\\s*([A-Z0-9][A-Z0-9-]{5,24})\\b', re.I)

def norm_id(x: str) -> str:
    return re.sub('[^A-Za-z0-9]', '', str(x or '')).upper()

def identifiers_in(text: str) -> Set[str]:
    """Identifiers a text states, labelled only (registration number, UEN, OGRN, INN, LEI, IMO ...), normalised: a bare
    number is never taken as an identifier. Compared with an entry's identifiers when both sides have one."""
    out = {'IMO' + m for m in _IMO.findall(text or '')}
    for m in _ID_LABEL.findall(text or ''):
        n = norm_id(m)
        if sum((ch.isdigit() for ch in n)) >= 5:
            out.add(n)
    return out

def _words(name: str) -> FrozenSet[str]:
    return frozenset((w for w in canonical(_BRACKETS.sub(' ', name or ''), jurisdiction=False).split() if w not in GENERIC))

def _program(pid: str) -> tuple:
    if pid in PROGRAMS:
        return PROGRAMS[pid]
    if pid.startswith('US-'):
        return ('financial sanctions', f'OFAC sanctions programme {pid[3:]}')
    return (NO_PROGRAM[0], pid)

@dataclass
class Entry:
    id: str
    schema: str
    name: str
    aliases: List[str]
    countries: List[str]
    programs: List[str]
    first_seen: str
    birth_dates: List[str] = field(default_factory=list)
    identifiers: List[str] = field(default_factory=list)
    datasets: List[str] = field(default_factory=list)

    def instruments(self) -> List[tuple]:
        return [_program(p) for p in self.programs] or [NO_PROGRAM]

    def birth_years(self) -> Set[int]:
        return {int(d[:4]) for d in self.birth_dates if d[:4].isdigit()}

@dataclass
class Match:
    party: str
    status: str
    entry_id: str
    listed_name: str
    matched_on: str
    schema: str
    countries: List[str]
    instruments: List[tuple]
    list_version: str
    first_seen: str
    identified_by: str = ''
    source: str = ATTRIBUTION
    country_state: str = ''
    score: float = 0.0
    reason: str = ''

@dataclass
class ScreeningList:
    version: str
    provenance: Dict[str, dict]
    entries: Dict[str, Entry] = field(default_factory=dict)
    index: Dict[FrozenSet[str], List[tuple]] = field(default_factory=dict)
    df: Dict[str, int] = field(default_factory=dict)

    def screen(self, party: str, country: Union[str, Iterable[str]]='', person: Optional[bool]=None, birth_years: Iterable[int]=(), identifiers: Iterable[str]=()) -> List[Match]:
        """Every list entry that agrees with `party` on all distinctive words. `country`: ISO code(s) the evidence
        states for the party (the party's own legal form is added here, kept apart: it is weaker evidence);
        `person`: True / False when the evidence says which it is, None when unknown; `birth_years`: years the evidence
        gives for a person's birth; `identifiers`: identifiers the evidence states for the party (`identifiers_in`)."""
        stated = {country.lower()} if isinstance(country, str) else {c.lower() for c in country}
        stated.discard('')
        form = {c for c in form_countries(party) if c not in stated}
        years = set(birth_years)
        ids = {norm_id(i) for i in identifiers if norm_id(i)}
        key = _words(party)
        if not key or not any((len(w) >= 3 for w in key)):
            return []
        out, seen = ([], set())
        for entry, name in self.index.get(key, []):
            is_person = entry.schema == 'Person'
            if entry.id in seen or (person is True and (not is_person)) or (person is False and is_person):
                continue
            if is_person and len(key) < 2:
                continue
            seen.add(entry.id)
            st_stated = country_state(stated, entry.countries)
            st_form = country_state(form, entry.countries)
            state = 'match' if 'match' in (st_stated, st_form) else 'mismatch' if 'mismatch' in (st_stated, st_form) else 'unknown'
            form_only = state == 'match' and st_stated != 'match'
            id_ok = bool(ids & {norm_id(i) for i in entry.identifiers})
            score = 1.0
            if is_person:
                year_ok = any((abs(y - by) <= 1 for y in years for by in entry.birth_years()))
                ok = year_ok and (state == 'match' or not entry.countries)
                if ok:
                    status, why = ('listed', 'birth year' + (' + country' if state == 'match' else ''))
                elif id_ok:
                    status, why = ('listed', 'name + identifier')
                else:
                    status, why = ('unconfirmed person', '')
                reason = '' if status == 'listed' else 'name only: a name and a country do not identify a person'
            else:
                alias_only = len(key) < 2 and name != entry.name
                common = len(key) == 1 and self.df.get(next(iter(key)), 0) >= COMMON_DF
                if id_ok:
                    status, why, reason = ('listed', 'name + identifier', '')
                elif state != 'match':
                    status, why = ('possible namesake', '')
                    reason = 'country differs: the evidence places the party elsewhere' if state == 'mismatch' else 'country not established'
                elif alias_only:
                    status, why, reason = ('possible namesake', '', 'only a one-word alias of the entry agrees')
                elif form_only and common:
                    status, why = ('possible namesake', '')
                    reason = 'short common name; the country comes only from the legal form'
                else:
                    status, why, reason = ('listed', 'name + ' + ('legal-form country' if form_only else 'country'), '')
                if alias_only:
                    score *= 0.8
            if state == 'mismatch' and (not id_ok):
                score -= 0.2
            if id_ok:
                score = max(score, 0.95)
            out.append(Match(party=party, status=status, entry_id=entry.id, listed_name=entry.name, matched_on=name, schema=entry.schema, countries=entry.countries, instruments=entry.instruments(), list_version=self.version, first_seen=entry.first_seen, identified_by=why, country_state=state, score=round(score, 2), reason=reason))
        order = {'listed': 0, 'possible namesake': 1, 'unconfirmed person': 2}
        return sorted(out, key=lambda m: (order[m.status], -m.score, m.listed_name))

def _split(v) -> List[str]:
    return [x.strip() for x in (v or '').split(';') if x.strip()]

def load(paths: Union[str, Iterable[str]]) -> ScreeningList:
    """Version folders, one per dataset -> one indexed list; entries with the
    same id are merged (the SDN file adds programmes and identifiers to the CSL's Treasury entries)."""
    paths = [paths] if isinstance(paths, str) else list(paths)
    provs = {}
    entries: Dict[str, Entry] = {}
    csv.field_size_limit(1 << 26)
    for path in paths:
        prov = json.load(open(os.path.join(path, 'provenance.json'), encoding='utf-8'))
        ds = prov.get('dataset') or os.path.basename(os.path.dirname(path))
        provs[ds] = prov
        with open(os.path.join(path, 'targets.simple.csv'), newline='', encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                if row.get('schema') == 'Address':
                    continue
                e = entries.get(row['id'])
                if e is None:
                    e = entries[row['id']] = Entry(id=row['id'], schema=row.get('schema', ''), name=row.get('name', ''), aliases=[], countries=[], programs=[], first_seen=row.get('first_seen', ''))
                for attr, col, low in (('aliases', 'aliases', False), ('countries', 'countries', True), ('programs', 'program_ids', False), ('birth_dates', 'birth_date', False), ('identifiers', 'identifiers', False)):
                    have = getattr(e, attr)
                    have += [x for x in (v.lower() if low else v for v in _split(row.get(col))) if x not in have]
                e.first_seen = min(filter(None, [e.first_seen, row.get('first_seen', '')]), default='')
                if ds not in e.datasets:
                    e.datasets.append(ds)
    sl = ScreeningList(version='+'.join((f"{d}:{p.get('version', '?')}" for d, p in sorted(provs.items()))), provenance=provs, entries=entries)
    for e in entries.values():
        seen_words: Set[str] = set()
        for name in [e.name] + e.aliases:
            k = _words(name)
            if k:
                sl.index.setdefault(k, []).append((e, name))
                seen_words |= k
        for w in seen_words:
            sl.df[w] = sl.df.get(w, 0) + 1
    return sl


_AGE = re.compile('\\b(?:aged?\\s+(\\d{2})|(\\d{2})[- ]years?[- ]old)\\b', re.I)
_BORN = re.compile('\\bborn\\b[^.;]{0,30}?\\b(19\\d{2}|20[0-2]\\d)\\b', re.I)

def birth_years_in(text: str, name: str, year: int) -> Set[int]:
    """Birth years a text gives for a person: "born in 1963", "aged 61", "a 61-year-old", "Huang, 61," (the age right
    after the name). `year` is when the text was written (an age then means one of two birth years)."""
    out = {int(y) for y in _BORN.findall(text)}
    ages = [int(a or b) for a, b in _AGE.findall(text)]
    surname = name.split()[-1] if name.split() else ''
    if surname:
        ages += [int(a) for a in re.findall(f'\\b{re.escape(surname)},\\s+(\\d{{2}}),', text)]
    for a in ages:
        if 16 <= a <= 99:
            out |= {year - a, year - a - 1}
    return out

def as_dict(m: Match) -> dict:
    return asdict(m)


# ---- the evidence a run gives for a party ---------------------------

def about(name: str, ledger) -> list:
    """Claims whose text names this party (every word of its canonical name)."""
    words = set(canonical(name).split())
    if not words:
        return []
    return [c for c in ledger if words <= set(_norm(f"{c.claim} {c.subject} {c.quote}").split())]


def party_countries(name: str, ledger, others: Iterable[str]) -> set:
    """Countries the evidence states for this party; where a claim names another party too, only the countries nearer
    to this party's name than to the other's. `others`: the run's parties, looked-up names, screened names and claim
    subjects. The party's own legal form is added by the screening itself (weaker evidence, kept apart)."""
    words = set(canonical(name).split())
    other_words = [set(canonical(o).split()) for o in others]
    out: set = set()
    for c in about(name, ledger):
        for text in (c.claim, c.subject, c.quote):
            out |= countries_near(words, text, other_words)
    return out


def party_identifiers(name: str, ledger) -> set:
    """Identifiers (registration number, IMO ...) the claims about this party state."""
    out: set = set()
    for c in about(name, ledger):
        out |= identifiers_in(f"{c.claim} {c.quote}")
    return out


def birth_years(name: str, ledger, day) -> set:
    """Birth years the evidence gives for a person: any form in claims whose subject is the person, only "Name, 61,"
    in claims about something else. An undated claim counts ages from the run's day (never the wall clock)."""
    words = set(canonical(name).split())
    out: set = set()
    for c in about(name, ledger):
        m = re.match(r"(?:(?:by|before) )?(\d{4})", c.date or "")
        year = int(m.group(1)) if m else day.year
        text = f"{c.claim} {c.quote}"
        if words <= set(_norm(c.subject).split()):
            out |= birth_years_in(text, name, year)
        else:
            out |= {y for y in birth_years_in(re.sub(r"(?i)\b(born|aged?|years?[- ]old)\b", " ", text), name, year)}
    return out


# ---- official records that state a listing, and one party's screening --------

_LISTING = re.compile(r"designat|added to the entity list|entity list|specially designated|\bsdn\b|blocked|"
                      r"denied persons|debarred|sanctioned under|placed on the", re.I)
# the hosts whose records can state a listing under each instrument group
_INSTRUMENT_HOSTS = {"financial sanctions": ("treasury.gov", "federalregister.gov"),
                     "export controls": ("bis.gov", "bis.doc.gov", "commerce.gov", "federalregister.gov"),
                     "other restrictions": ("state.gov", "federalregister.gov")}


def _host(url: str) -> str:
    return (urllib.parse.urlparse(str(url or "")).netloc or "").lower().removeprefix("www.")


def _listing_record(c, words: Set[str], instruments) -> bool:
    """A tier-1 claim from a host of one of the entry's instrument groups that states this party's listing: the party
    (all of `words`) is the claim's subject, or the claim names it within 8 words of a listing word."""
    hosts = {h for g, *_ in instruments or () for h in _INSTRUMENT_HOSTS.get(g, ())}
    host = _host(c.url)
    if c.tier != 1 or not any(host == h or host.endswith("." + h) for h in hosts):
        return False
    if words <= set(_norm(c.subject).split()):
        return bool(_LISTING.search(f"{c.claim} {c.quote}"))
    text = _norm(c.claim)
    toks = text.split()
    if not words <= set(toks):
        return False
    at = [i for i, t in enumerate(toks) if t in words]
    lst = [text[:m.start()].count(" ") for m in _LISTING.finditer(text)]
    return any(abs(i - j) <= 8 for i in at for j in lst)


def record_claims(listed_name: str, ledger, instruments) -> List[str]:
    """Ledger claims from an official record of the entry's own instruments that state the listed party's listing (a
    BIS rule does not identify an OFAC entry; an official quoted in a release about someone else does not either)."""
    words = set(canonical(listed_name).split()) - GENERIC     # "(Thailand)" kept: the record must name this entry
    return [c.id for c in ledger if words and _listing_record(c, words, instruments)]


def screen_party(lst: ScreeningList, name: str, ledger, others: Iterable[str], kind: Optional[bool], day) -> List[Match]:
    """One party screened with the evidence the ledger gives for it: its countries (nearest to its name), identifiers
    and, unless it is known not to be a person, birth years. An unconfirmed person whose listing an official record in
    the ledger states is listed, identified by that record."""
    ms = lst.screen(name, party_countries(name, ledger, others), person=kind,
                    identifiers=party_identifiers(name, ledger),
                    birth_years=birth_years(name, ledger, day) if kind is not False else ())
    for m in ms:
        if m.status == "unconfirmed person":
            ids = record_claims(name, ledger, m.instruments)
            if ids:
                m.status, m.identified_by = "listed", f"official record [{'], ['.join(ids)}]"
    return ms

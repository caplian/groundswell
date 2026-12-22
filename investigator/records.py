"""Official records for a named party: Federal Register documents (and the BIS/OFAC trade actions among them), GLEIF
legal-entity records and their ownership links, SEC EDGAR full-text hits and the company's own recent filings; and
the text of record pages (SEC filings, Federal Register documents) when a run reads them.

Every outside call is `transport.get(url)`; the User-Agent and the SEC contact are the live
transport's business. The run's day replaces the wall clock. A replay never waits."""
from __future__ import annotations

import datetime
import json
import re
import threading
import unicodedata
import urllib.parse
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from investigator.fetch import pdf_text
from investigator.names import _LEGAL_FORMS, canonical
from investigator.places import PLACE_WORDS, country_state
from investigator.transport import TransportError, Transport
from investigator.types import Page

SEC_MIN_GAP = 0.15          # seconds between SEC requests
SEC_BACKOFF = 120.0         # seconds without SEC requests after a 403 or 429
SEC_TIMEOUT = 60            # a filing's text may be large
RECENT_FORMS = ('8-K', '8-K/A', 'NT 10-Q', 'NT 10-K', '10-Q', '10-K', '6-K', '20-F', 'NT 20-F')
TRADE_AGENCIES = {'industry-and-security-bureau': 'BIS', 'foreign-assets-control-office': 'OFAC'}
_LONG_FORMS = ('akciju sabiedriba', 'sabiedriba ar ierobezotu atbildibu', 'aktsiaselts', 'akcine bendrove',
               'aktiebolag', 'aktieselskab', 'aktiengesellschaft', 'societe anonyme', 'joint stock company',
               'public limited company', 'limited liability company', 'osauhing')
_GENERIC_ADDED = {'bank', 'commercial', 'group', 'holding', 'holdings'}


# ---- name rules (pure) ------------------------------------------------------------------------------------------

def _name_words(text: str) -> List[str]:
    return re.findall('[a-z0-9]+', text.lower())


def same_entity_name(asked: str, legal: str, extra: int = 2) -> bool:
    """A registry's name match is fuzzy: "Wachtell, Lipton, Rosen & Katz" returned LIPTON LIMITED (Unilever).
    Accept a record only when every word of the asked name is in its legal name and the legal name adds at most
    `extra` words (a legal form such as "Corporation" or "Ltd")."""
    a, l = _name_words(asked), _name_words(legal)
    return bool(a) and all(w in l for w in a) and len([w for w in l if w not in a]) <= extra


def _entity_words(text: str) -> List[str]:
    """A legal name's distinctive words: accents folded, a run of single letters joined ("L.L.C." -> "llc", "A/S" ->
    "as"), legal forms left out, so "Nvidia Corp" and "NVIDIA CORPORATION" have the same words."""
    t = ''.join(ch for ch in unicodedata.normalize('NFKD', str(text or '')) if not unicodedata.combining(ch)).lower()
    toks, run = [], ''
    for w in re.sub('[\\W_]+', ' ', t).split():
        if len(w) == 1 and w.isalpha():
            run += w
            continue
        if run:
            toks.append(run)
            run = ''
        toks.append(w)
    if run:
        toks.append(run)
    t = ' ' + ' '.join(toks) + ' '
    for f in _LONG_FORMS:
        t = t.replace(' ' + f + ' ', ' ')
    return [w for w in t.split() if w not in _LEGAL_FORMS]


def same_entity_name2(asked: str, legal: str, extra: int = 2) -> bool:
    """same_entity_name on _entity_words: every word of the asked name is in the legal name, which adds at most
    `extra` words, only generic ones and never a place name."""
    a, l = _entity_words(asked), _entity_words(legal)
    added = [w for w in l if w not in a]
    if any(w in PLACE_WORDS for w in added):
        return False
    if any(w not in _GENERIC_ADDED for w in added):
        return False
    return bool(a) and bool(l) and all(w in l for w in a) and len(added) <= extra


def _record_countries(ent: dict) -> List[str]:
    """ISO codes a GLEIF entity record gives: its jurisdiction ("US-DE" -> us), legal and head-office countries."""
    vals = [ent.get('jurisdiction'), (ent.get('legalAddress') or {}).get('country'),
            (ent.get('headquartersAddress') or {}).get('country')]
    return sorted({str(v)[:2].lower() for v in vals if v and len(str(v)) >= 2})


def _gleif_match(name: str, legal: str, ent: dict, countries=None) -> bool:
    """The record is the party by name (same_entity_name2) and not placed only elsewhere."""
    if not same_entity_name2(name, legal):
        return False
    if countries:
        return country_state(countries, _record_countries(ent)) != 'mismatch'
    return True


def _ambiguous(name: str, recs: list) -> bool:
    """Two or more records match the name by words and are placed in unrelated countries ("LUMINOR GmbH", Germany,
    and "LUMINOR S.R.L.", Italy): with no country in the evidence, neither can be told to be the party."""
    placed = []
    for rec in recs:
        ent = (rec.get('attributes') or {}).get('entity') or {} if isinstance(rec, dict) else {}
        if rec.get('id') and same_entity_name2(name, (ent.get('legalName') or {}).get('name') or ''):
            placed.append(_record_countries(ent))
    return len(placed) >= 2 and any(country_state(x, y) == 'mismatch'
                                    for i, x in enumerate(placed) for y in placed[i + 1:])


def filer_matches(hit: dict, names: List[str]) -> bool:
    """Whether an EDGAR full-text hit was filed by one of `names`: a filer of `_source.display_names` with "(TICKER)"
    and "(CIK ...)" stripped is the same entity (same_entity_name, or one canonical() key) as one of the names."""
    filers = [re.sub('\\s*\\((?:CIK\\s*\\d+|[A-Z0-9.\\-]{1,10}(?:,\\s*[A-Z0-9.\\-]{1,10})*)\\)', '', str(d)).strip()
              for d in ((hit or {}).get('_source') or {}).get('display_names') or []]
    keys = {canonical(x) for x in names if x}
    return any(f and (canonical(f) in keys or any(same_entity_name(x, f) for x in names if x)) for f in filers)


class _Text(HTMLParser):
    """Visible text of an HTML page: no script or style, no inline-XBRL header, no element styled display:none."""

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0
        self._hide_tag, self._hide_depth = '', 0

    def handle_starttag(self, tag, attrs):
        if self._hide_tag:
            self._hide_depth += tag == self._hide_tag
            return
        style = re.sub('\\s+', '', str(dict(attrs).get('style') or '')).lower()
        if tag == 'ix:header' or 'display:none' in style:
            self._hide_tag, self._hide_depth = tag, 1
            return
        self.skip += tag in ('script', 'style')

    def handle_endtag(self, tag):
        if self._hide_tag:
            if tag == self._hide_tag:
                self._hide_depth -= 1
                if self._hide_depth <= 0:
                    self._hide_tag = ''
            return
        self.skip -= tag in ('script', 'style') and self.skip > 0

    def handle_data(self, data):
        if not self.skip and not self._hide_tag and data.strip():
            self.parts.append(data.strip())


def html_to_text(html: str) -> str:
    """Visible text (see _Text): without this filter a quarterly filing gave the model 12,520 characters of XBRL header.
    It applies to every caller, Federal Register text included."""
    p = _Text()
    p.feed(html)
    return re.sub('\\s+', ' ', ' '.join(p.parts))


def windows(text: str, name: str, width: int = 2500, limit: int = 5) -> str:
    """The parts of a long filing that mention `name`; a 10-K's first 15,000 characters are cover pages."""
    low, key, spans = text.lower(), name.lower(), []
    pos = low.find(key)
    while pos != -1 and len(spans) < limit:
        spans.append((max(0, pos - width // 2), min(len(text), pos + width // 2)))
        pos = low.find(key, pos + width)
    return '\n...\n'.join(text[a:b] for a, b in spans)


def _sec_url(h: dict) -> str:
    adsh, fn = h['_id'].split(':')
    cik = int(h['_source']['ciks'][0])
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{fn}"


# ---- one run's records ------------------------------------------------------------------------------------------

class Records:
    """The records door of one run. `sec_contact`: the declared SEC contact (EDGAR is used only with one; a replay of
    a run that had one passes a placeholder, which a tape never sends). `day`: the run's day (date windows). `live`:
    whether waits between SEC requests are real (a replay never waits)."""

    def __init__(self, transport: Transport, sec_contact: str, day: datetime.date, clock, live: bool = False,
                 sleep=None):
        if live and sleep is None:
            raise ValueError("a live Records needs a sleep function: SEC requests must keep their gap")
        self.transport, self.sec_contact, self.day, self.clock, self.live = transport, sec_contact.strip(), day, clock, live
        self._sleep = sleep
        self.fr_raw: Dict[str, str] = {}      # Federal Register page -> its raw text URL (filled by trade_actions)
        self._sec_lock = threading.Lock()
        self._sec_last = float('-inf')
        self._sec_backoff_until = float('-inf')
        self.sec_blocked = 0                  # SEC requests refused with 403 or 429 in this run

    # -- the outside, through the transport
    def _json(self, url: str):
        try:
            return json.loads(self.transport.get(url))
        except Exception:
            return None

    # -- candidates for a named party
    def federal_register(self, name: str, n: int = 3) -> List[Tuple[str, str]]:
        q = urllib.parse.quote(f'"{name}"')
        data = self._json('https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D='
                          f'{q}&per_page={n}&order=relevance')
        return [(d['html_url'], f"Federal Register: {d.get('title', '')[:90]}")
                for d in (data or {}).get('results', []) if d.get('html_url')][:n]

    def gleif(self, name: str, n: int = 2, countries=None) -> List[Tuple[str, str]]:
        """Legal entity record plus its direct parent, ultimate parent and direct children (the ownership chain).
        Names are compared without legal forms (same_entity_name2), a record with no name is no match, a record whose
        countries all differ from the `countries` the evidence gives the party is a namesake ("LUMINOR GmbH",
        Germany, for the Baltic bank Luminor), and with no country in the evidence, matching records placed in
        different countries are all left out."""
        q = urllib.parse.quote(name)
        data = self._json(f'https://api.gleif.org/api/v1/lei-records?filter%5Bentity.legalName%5D={q}&page%5Bsize%5D={n}')
        out: List[Tuple[str, str]] = []
        recs = (data or {}).get('data') or []
        if not countries and _ambiguous(name, recs[:n]):
            return out
        for rec in recs[:n]:
            lei = rec.get('id')
            ent = (rec.get('attributes') or {}).get('entity') or {}
            legal = (ent.get('legalName') or {}).get('name') or ''
            if not lei or not _gleif_match(name, legal, ent, countries):
                continue
            base = f'https://api.gleif.org/api/v1/lei-records/{lei}'
            out += [(base, f'GLEIF record: {legal}'), (base + '/direct-parent', f'GLEIF direct parent of {legal}'),
                    (base + '/ultimate-parent', f'GLEIF ultimate parent of {legal}'),
                    (base + '/direct-children', f'GLEIF direct subsidiaries of {legal}')]
        return out

    def edgar(self, name: str, n: int = 3, parties: Optional[List[str]] = None) -> List[Tuple[str, str]]:
        """Filings whose full text names `name` (the first `n` hits), kept only when the filer is `name` or one of the
        run's `parties`, so the filings of companies that merely banked with or bought from the name drop out. Known limits: a renamed filer is
        dropped (7Road -> Metalpha); a right filer's old, unrelated filings stay; a name form that differs in words is
        no match ("Supermicro" vs "Super Micro Computer")."""
        if not self.sec_contact:
            return []
        q = urllib.parse.quote(f'"{name}"')
        data = self._json(f'https://efts.sec.gov/LATEST/search-index?q={q}&forms=10-K,20-F,8-K,DEF%2014A')
        out = []
        hits = ((data or {}).get('hits') or {}).get('hits', [])
        hits = [h for h in hits if filer_matches(h, [name] + list(parties or []))]
        for h in hits[:n]:
            try:
                out.append((_sec_url(h), f"SEC {h['_source'].get('form', '')} {h['_source'].get('file_date', '')}: {name}"))
            except Exception:
                continue
        return out

    def edgar_person(self, name: str, context: str, n: int = 3) -> List[Tuple[str, str]]:
        """SEC filings that mention a person AND the organisation or role that identifies them (a bare name finds
        namesakes)."""
        if not self.sec_contact:
            return []
        q = urllib.parse.quote(f'"{name}" "{context}"')
        data = self._json(f'https://efts.sec.gov/LATEST/search-index?q={q}&forms=10-K,8-K,DEF%2014A,3,4')
        out = []
        for h in ((data or {}).get('hits') or {}).get('hits', [])[:n]:
            try:
                out.append((_sec_url(h), f"SEC {h['_source'].get('form', '')} {h['_source'].get('file_date', '')}: "
                                         f"{name}, {context}"))
            except Exception:
                continue
        return out

    def edgar_recent(self, name: str, n: int = 4, days: int = 120, per_form: int = 2) -> List[Tuple[str, str]]:
        """The company's own most recent filings of RECENT_FORMS from its SEC filing list: newest first, filed in the
        `days` before the run's day, at most `per_form` of one form so a burst of 8-Ks cannot crowd out a late-filing
        notice. Full-text search finds filings that mention a name; this finds what the company itself just filed."""
        if not self.sec_contact:
            return []
        want = _name_words(name)
        if not want:
            return []
        tickers = self._json('https://www.sec.gov/files/company_tickers.json')
        cik, legal = None, ''
        for row in (tickers or {}).values() if isinstance(tickers, dict) else []:
            have = _name_words(str(row.get('title') or ''))
            short, long_ = sorted((want, have), key=len)
            if short and long_[:len(short)] == short and len(long_) - len(short) <= 1:
                cik, legal = int(row['cik_str']), str(row['title'])
                break
        if cik is None:
            return []
        sub = self._json(f'https://data.sec.gov/submissions/CIK{cik:010d}.json')
        rec = ((sub or {}).get('filings') or {}).get('recent') or {}
        since = (self.day - datetime.timedelta(days=days)).isoformat()
        out, per = [], {}
        for i, form in enumerate(rec.get('form') or []):
            if form not in RECENT_FORMS or per.get(form, 0) >= per_form:
                continue
            try:
                acc, doc, filed = rec['accessionNumber'][i], rec['primaryDocument'][i], rec['filingDate'][i]
                items = (rec.get('items') or [''] * (i + 1))[i]
            except (KeyError, IndexError):
                continue
            if not doc or str(filed) < since:
                continue
            per[form] = per.get(form, 0) + 1
            out.append((f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc}",
                        f"SEC {form} filed {filed}{f' (items {items})' if items else ''}: {legal}"))
            if len(out) >= n:
                break
        return out

    def trade_actions(self, name: str, n: int = 3) -> List[Tuple[str, str]]:
        """Export-control (BIS) and sanctions (OFAC) documents in the Federal Register that name the party, newest
        first. Straight from the official API, so this evidence does not depend on a search engine answering."""
        if not _name_words(name):
            return []
        q = urllib.parse.quote(f'"{name}"')
        agencies = ''.join(f'&conditions%5Bagencies%5D%5B%5D={a}' for a in TRADE_AGENCIES)
        data = self._json('https://www.federalregister.gov/api/v1/documents.json?conditions%5Bterm%5D='
                          f'{q}{agencies}&per_page={n}&order=newest&fields%5B%5D=html_url&fields%5B%5D=raw_text_url'
                          '&fields%5B%5D=type&fields%5B%5D=publication_date&fields%5B%5D=title&fields%5B%5D=agencies')
        out = []
        for d in (data or {}).get('results', [])[:n]:
            url = d.get('html_url')
            if not url:
                continue
            if d.get('raw_text_url'):
                self.fr_raw[url] = d['raw_text_url']
            who = '/'.join(TRADE_AGENCIES[a['slug']] for a in d.get('agencies') or []
                           if isinstance(a, dict) and a.get('slug') in TRADE_AGENCIES) or 'BIS/OFAC'
            out.append((url, f"Federal Register ({who}) {d.get('type', '')} {d.get('publication_date', '')}: "
                             f"{str(d.get('title', ''))[:90]}"))
        return out

    def lookup(self, name: str, parties: Optional[List[str]] = None, countries=None) -> List[Tuple[str, str]]:
        """Candidate record pages for one named party from every source, in this order: Federal Register, GLEIF,
        EDGAR. A source that fails is left out (the others stay)."""
        out: List[Tuple[str, str]] = []
        for source in (lambda: self.federal_register(name),
                       lambda: self.gleif(name, countries=countries) if countries else self.gleif(name),
                       lambda: self.edgar(name, parties=parties) if parties is not None else self.edgar(name)):
            try:
                got = source()
            except Exception:
                continue
            if isinstance(got, list):
                out += got
        return out

    # -- record pages, when a run reads them
    def fetch_fr_text(self, url: str, name: str = '') -> str:
        """A Federal Register document's full text, cut to the passages that name `name` (the start when none do)."""
        raw = self.fr_raw.get(url)
        if not raw:
            return ''
        try:
            text = html_to_text(self.transport.get(raw).decode('utf-8', 'replace'))
        except Exception:
            return ''
        return (windows(text, name) if name else '') or text[:15000]

    def fetch_sec_text(self, url: str, name: str = '') -> str:
        """An SEC document's visible text, requested politely; a 403 or 429 stops every SEC request for a while and is
        counted, never worked around. The whole text is returned."""
        if not self.sec_contact:
            return ''
        with self._sec_lock:
            now = self.clock.now()
            if now < self._sec_backoff_until:
                return ''
            wait = self._sec_last + SEC_MIN_GAP - now
            if self.live and wait > 0:
                self._sleep(wait)
            self._sec_last = self.clock.now()
            try:
                raw = self.transport.get(url, timeout=SEC_TIMEOUT)
            except TransportError as e:
                if e.status in (403, 429):
                    self.sec_blocked += 1
                    self._sec_backoff_until = self.clock.now() + SEC_BACKOFF
                return ''
            except Exception:
                return ''
        if raw[:5] == b'%PDF-':
            return pdf_text(raw, url)
        return html_to_text(raw.decode('utf-8', 'replace'))

    def read(self, url: str, focus: str = '') -> Optional[Page]:
        """A page the run reads, when it is a record page: SEC pages (with a contact) and Federal Register documents
        this run found through the API. None: not a record page, read it through `fetch`."""
        host = (urllib.parse.urlsplit(url).hostname or '').lower()
        if host.endswith('sec.gov') and self.sec_contact:
            text = self.fetch_sec_text(url, focus)
        elif url in self.fr_raw:
            text = self.fetch_fr_text(url, focus)
        else:
            return None
        return Page(url=url, success=bool(text), content=text, retrieval='record',
                    error='' if text else 'record text not available')

"""Gathering rules, pure: which pages to read and in what order (pick_pages, records first, spares, host back-off), the
passages of a long filing that answer an item (BM25 rank_passages), the date window for old filings, and the
official-body and hearing leads the evidence names (reserved_leads). No network, model, clock or environment: the
gathering loop in `investigator.gather` calls these."""
import datetime
import math
import re
import urllib.parse
from collections import Counter
from investigator.countries import COUNTRIES
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

def _host(url: str) -> str:
    return (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')
ABBREVIATIONS: Dict[str, str] = {'ceo': 'chief executive officer', 'cfo': 'chief financial officer', 'coo': 'chief operating officer', 'sec': 'securities and exchange commission', 'doj': 'department of justice', 'bis': 'bureau of industry and security', 'fbi': 'federal bureau of investigation', 'aml': 'anti-money laundering'}
PASSAGE_CHARS = 1000
PASSAGE_BUDGET = 12000
_STOP = set('a an the and or of in on for to its his her their as at by with from is was were are be been being it this that\nthese those has have had not no nor what who whom whose which when where why how did does do any all about into over\nafter before than then there here also such can could would should may might will shall our we you they them he she him\nyour us more most other some only own same so very just under between during each both few further once until while\nagainst above below up down out off again same per via upon within without whether'.split())
_SENT = re.compile('(?<=[.!?;:])\\s+')

def _words(text: str) -> List[str]:
    return re.findall('[a-z0-9]+', str(text or '').lower())

def _fold_plural(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith('s') and (not w.endswith('ss')) else w

def query_terms(*texts: str) -> Set[str]:
    """The scoring terms: content words of the texts (question, premise, claims found, names), with the abbreviation
    table applied both ways ("CEO" also scores "chief executive officer", and "chief executive officer" scores "CEO")."""
    words = _words(' '.join((t for t in texts if t)))
    joined = f" {' '.join(words)} "
    out = {w for w in words if len(w) >= 3 and w not in _STOP}
    for short, full in ABBREVIATIONS.items():
        long_words = _words(full)
        if short in words:
            out |= {w for w in long_words if len(w) >= 3 and w not in _STOP}
        if f" {' '.join(long_words)} " in joined:
            out.add(short)
    return {_fold_plural(w) for w in out}

def split_passages(text: str, size: int=PASSAGE_CHARS) -> List[Tuple[int, int]]:
    """(start, end) spans of about `size` characters, cut after a sentence end where there is one (a table with no
    full stop is cut at a space)."""
    spans: List[Tuple[int, int]] = []
    start, n = (0, len(text))
    while start < n:
        if n - start <= size:
            spans.append((start, n))
            break
        cut = None
        for m in _SENT.finditer(text, start + size // 2, start + size):
            cut = m.end()
        if cut is None:
            sp = text.rfind(' ', start + size // 2, start + size)
            cut = sp + 1 if sp > start else start + size
        spans.append((start, cut))
        start = cut
    return spans

def rank_passages(text: str, *query: str, budget: int=PASSAGE_BUDGET, size: int=PASSAGE_CHARS, k1: float=1.2, b: float=0.75) -> str:
    """The passages of a long text that answer the query, in document order, up to `budget` characters: BM25 over
    passages of about `size` characters, scored by query_terms(*query). The text's first passage is always kept: it
    says what the document is (form, filer, period; a filing's "we" is named there)."""
    text = str(text or '')
    if len(text) <= budget:
        return text
    spans = split_passages(text, size)
    terms = query_terms(*query)
    toks = [Counter((_fold_plural(w) for w in _words(text[a:z]))) for a, z in spans]
    n = len(spans)
    avg = sum((sum(c.values()) for c in toks)) / max(1, n)
    df = {t: sum((1 for c in toks if t in c)) for t in terms}
    scores = []
    for i, c in enumerate(toks):
        length = sum(c.values())
        s = 0.0
        for t in terms:
            tf = c.get(t, 0)
            if tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / max(1.0, avg)))
        scores.append(s)
    if not any(scores):
        return text[:budget]
    chosen, used = ({0}, spans[0][1] - spans[0][0])
    for i in sorted(range(n), key=lambda j: (-scores[j], j)):
        if scores[i] <= 0:
            break
        w = spans[i][1] - spans[i][0]
        if i in chosen or used + w > budget:
            continue
        chosen.add(i)
        used += w
    parts: List[str] = []
    prev = None
    for i in sorted(chosen):
        a, z = spans[i]
        if prev is not None and i == prev + 1:
            parts[-1] += text[a:z]
        else:
            parts.append(text[a:z])
        prev = i
    return '\n...\n'.join((p.strip() for p in parts))

class Cand(NamedTuple):
    """One search result that may be read: tier, the index of the search that found it, its position in that
    search's results, URL, title, the engines that returned it, and its snippet (G9 reads it for the issuer)."""
    tier: int
    rank: int
    pos: int
    url: str
    title: str
    engines: Tuple[str, ...] = ()
    snippet: str = ''
    date: str = ''

def bing_only(engines: Sequence[str]) -> bool:
    """A result only the general Bing engine returned (G5: all 20 junk picks of 6 runs; 0 claims). The news vertical
    is not included (rejected by the verifier: 70 % of its pages gave claims)."""
    return bool(engines) and set(engines) == {'bing'}
_ANNUAL = re.compile('(?<!\\d)(?:10-?k|20-?f)(?![a-z0-9])|annual[\\s_-]*report', re.I)
_GENERIC_FILES = {'index', 'default', 'download', 'main', 'document', 'report', 'file', 'view', 'print', 'home', 'page'}
_DOC_EXT = {'pdf', 'htm', 'html', 'txt', 'doc', 'docx'}
_LEGAL_WORDS = {'inc', 'incorporated', 'ltd', 'llc', 'corp', 'corporation', 'co', 'company', 'plc', 'gmbh', 'ag', 'sa', 'nv', 'pte', 'group', 'holdings', 'holding', 'limited', 'the'}

def is_annual_report(url: str, title: str='') -> bool:
    path = urllib.parse.unquote(urllib.parse.urlparse(str(url or '')).path)
    return bool(_ANNUAL.search(path) or _ANNUAL.search(str(title or '')))

def file_key(url: str) -> str:
    """A document's file name ("10K-ACME.pdf"), the same copy on another host (G9); empty for generic names."""
    seg = urllib.parse.unquote(urllib.parse.urlparse(str(url or '')).path).rstrip('/').rsplit('/', 1)[-1].lower()
    stem, dot, ext = seg.rpartition('.')
    if not dot or ext not in _DOC_EXT or len(stem) < 6 or (stem in _GENERIC_FILES):
        return ''
    return seg

def issuer_key(url: str, title: str, parties: Sequence[str]) -> str:
    """Whose annual report it is: the first run party whose name word is in the title, snippet or URL. A report that
    names no run party gets a key of its own host ("?" + host), so an unnamed third party's report never counts
    against a party's cap."""
    hay = ' '.join(_words(f"{title} {urllib.parse.unquote(str(url or ''))}"))
    for p in parties:
        key = next((w for w in _words(p) if len(w) >= 3 and w not in _LEGAL_WORDS), '')
        if key and re.search(f'(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])', hay):
            return key
    return '?' + _host(url)

def pick_key(refused: Set[str]):
    """The sort key of the candidates. G4: (tier, position, search
    index). G5: Bing-only results behind all others. G8: a host that refused a page (401/403/429) behind all others."""
    pos, bing, back = (True, True, True)

    def key(c: Cand):
        k = (c.tier, c.pos, c.rank) if pos else (c.tier, c.rank)
        if bing:
            k = (bing_only(c.engines),) + k
        if back:
            k = (_host(c.url) in refused,) + k
        return k
    return key

RECENT_DAYS = 60
NEWEST_SLOTS = 2
_REFUSE_US = ('reuters.com', 'bloomberg.com', 'wsj.com', 'politico.com', 'nytimes.com', 'ft.com', 'sec.gov')      # refused every read so far, or sell the text

def newest_weeks(cands: Sequence[Cand], day, read: Dict[int, int], parties: Sequence[str], seen: Set[str], refused: Set[str]=frozenset(), n: int=NEWEST_SLOTS, allow: Sequence[str]=()) -> List[Tuple[str, str]]:
    """Up to n results that bring the run up to date: dated within RECENT_DAYS of its day, naming a party, each from the
    week the run has read least about, the newest week first. `read`: pages taken per week (weeks before the day);
    updated here. Without this an event that many sites report on one day takes every slot. `allow`: hosts of _REFUSE_US
    that read this run (sec.gov with a declared contact)."""
    import datetime
    words = [w for p in parties for w in _words(p) if len(w) >= 3 and w not in _LEGAL_WORDS]
    rows = []
    for c in cands:
        try:
            age = (day - datetime.date.fromisoformat(str(c.date)[:10])).days
        except ValueError:
            continue
        hay = set(_words(f'{c.title} {c.snippet}'))
        if 0 <= age <= RECENT_DAYS and c.url not in seen and _host(c.url) not in refused and (_host(c.url).removeprefix('www.') not in _REFUSE_US or _host(c.url).removeprefix('www.') in allow) and (not words or hay & set(words)):
            rows.append((age // 7, c))
    out: List[Tuple[str, str]] = []
    while rows and len(out) < n:
        week, c = min(rows, key=lambda r: (read.get(r[0], 0), r[0], r[1].tier, r[1].pos, r[1].rank))
        rows = [r for r in rows if r[1].url != c.url and _host(r[1].url) != _host(c.url)]
        read[week] = read.get(week, 0) + 1
        out.append((c.url, c.title))
    return out

def pick_pages(cands: List[Cand], first: Sequence[Tuple[str, str]], seen: Set[str], max_n: int, spare_n: int, parties: Sequence[str]=(), refused: Optional[Set[str]]=None, per_host: int=2, skip: Optional[Callable[[str, str], bool]]=None) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """The pages one search item reads (`max_n`) and its spares (`spare_n`): record pages found for the item first,
    then search results in pick_key order, at most `per_host` pages per site. G9: at most 2 annual
    reports per issuer, and a file name already read or picked is the same document on another host."""
    cap = True
    ordered = sorted(cands, key=pick_key(set(refused or ())))
    picked: List[Tuple[str, str]] = []
    spare: List[Tuple[str, str]] = []
    seen_hosts: Dict[str, int] = {}
    picked_urls: Set[str] = set()
    files = {file_key(u) for u in seen} - {''} if cap else set()
    annual: Dict[str, int] = {}

    def count_doc(u: str, title: str, snippet: str='') -> None:
        if cap:
            files.add(file_key(u))
            if is_annual_report(u, title):
                k = issuer_key(u, f'{title} {snippet}', parties)
                annual[k] = annual.get(k, 0) + 1
    for u, title in first:
        if u not in seen and (not (skip and skip(u, title))):
            picked.append((u, title))
            picked_urls.add(u)
            count_doc(u, title)
    for c in ordered:
        u, title = (c.url, c.title)
        h = _host(u)
        if seen_hosts.get(h, 0) >= per_host or u in seen or u in picked_urls or (skip and skip(u, title)):
            continue
        if cap:
            fk = file_key(u)
            if fk and fk in files:
                continue
            if is_annual_report(u, title) and annual.get(issuer_key(u, f'{title} {c.snippet}', parties), 0) >= 2:
                continue
        seen_hosts[h] = seen_hosts.get(h, 0) + 1
        picked_urls.add(u)
        if len(picked) < max_n:
            picked.append((u, title))
            count_doc(u, title, c.snippet)
        elif len(spare) < spare_n:
            spare.append((u, title))
            count_doc(u, title, c.snippet)
        else:
            break
    return (picked, spare)
_REFUSAL = re.compile('\\bHTTP (?:401|403|429)\\b')

def is_refusal(error: str) -> bool:
    """A fetch the site refused (G8): HTTP 401, 403 or 429. Never worked around; the rest of the host waits."""
    return bool(_REFUSAL.search(str(error or '')))
RECORD_CAP_S = 45.0
MIN_ITEM_S = 45.0

def pass_order(items: List[Tuple[int, str]], records: Set[int]) -> List[Tuple[int, str]]:
    """Record items (seeded official records) first, in their order, then the others in theirs."""
    return [it for it in items if it[0] in records] + [it for it in items if it[0] not in records]

def record_cost(n_pages: int, concurrency: int, page_s: float) -> float:
    """What a record item may take: the cap only stops new pages from starting, and a page that started finishes. Every wave
    of pages that starts before the cap is counted at `page_s`, the run's longest page so far (60 s before any)."""
    mean = page_s if page_s > 0 else 60.0
    waves = max(1, math.ceil(max(1, n_pages) / max(1, concurrency)))
    started = min(waves, int(RECORD_CAP_S // mean) + 1)
    return max(RECORD_CAP_S, started * mean)

def record_fits(left_s: float, others_left: int, cost_s: float=RECORD_CAP_S) -> bool:
    """A record item starts only when, after its expected cost, every other item still to run keeps MIN_ITEM_S."""
    return left_s - cost_s >= MIN_ITEM_S * others_left

def person_party(context: str, parties: Sequence[str]) -> str:
    """The run party the person's context names ("former executive at X" names X), to quote with the name; empty
    when it names none, and then the lookup is skipped (a bare name finds namesakes; 24 of 24 lookups found 0)."""
    ctx = ' '.join(_words(context))
    for p in parties:
        words = [w for w in _words(p) if w not in _LEGAL_WORDS]
        if words and re.search(f"(?<![a-z0-9]){re.escape(' '.join(words))}(?![a-z0-9])", ctx):
            return p
    return ''
_THREAD_ACT = re.compile('\\b(?:investigat\\w*|prob(?:e|es|ed|ing)|review(?:s|ed|ing)?|inquir(?:y|ies|ed|ing)|examin(?:e|es|ed|ing|ation)|charg(?:e|es|ed|ing)|indict\\w*|subpoena\\w*|prosecut\\w*|inquest|audit(?:s|ed|ing)?)\\b', re.I)
_HEARING_ACT = re.compile('\\b(?:hearings?|testif(?:y|ies|ied|ying)|testimony|summon\\w*|appear\\w* before)\\b', re.I)
_HEARING_WIDE = re.compile('\\b(?:grill(?:s|ed|ing)?|fac(?:e|es|ed|ing) questions|questioned (?:by|before|in|at))\\b', re.I)
_LEGISLATURE = re.compile('\\b(?:Senate|House|Congress(?:ional)?|Parliament(?:ary)?|Committee|Subcommittee|Legislat\\w*|Assembly)\\b')
_CAPITOL = re.compile('\\b(?:Capitol Hill|Congress(?:ional)?|congressional)\\b')
_LAWMAKERS = re.compile('\\blawmakers\\b', re.I)

def same_body(a: frozenset, b: frozenset) -> bool:
    """One body under two spellings: "New York Attorney General" and the same with its holder's name. Two words prove nothing
    ("Attorney General" is every state's)."""
    return a == b or (min(len(a), len(b)) >= 3 and (a <= b or b <= a))
_PROSECUTORIAL = re.compile('\\b(?:Justice|Prosecut\\w*|Attorney|Court|Judge|Tribunal|Police|Federal Bureau of Investigation|Grand Jury|DOJ|FBI)\\b', re.I)
_BODY_RUN = re.compile("(?:[A-Z][\\w.&'’-]*|of|and|for|on|the)(?:\\s+(?:[A-Z][\\w.&'’-]*|of|and|for|on|the))*")
_KEY_SKIP = {'of', 'the', 'and', 'for', 'on', 'u', 's', 'us', 'united', 'states', 'america', 'american'}

def body_key(name: str) -> frozenset:
    """"U.S. Department of Justice" = "Justice Department" = "DOJ": the significant words, abbreviations spelled out."""
    words = _words(name)
    out: Set[str] = set()
    for w in words:
        out |= set(_words(ABBREVIATIONS[w])) if w in ABBREVIATIONS else {w}
    return frozenset(out - _KEY_SKIP)
_MONTH_WORDS = 'January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday'
_RUN_TAIL = re.compile('(?:\\s+(?:of|and|for|on|the|in))*\\s+(?:' + _MONTH_WORDS + ')\\b.*$|(?:\\s+(?:of|and|for|on|the))+$')
_RUN_HEAD = re.compile('^(?:(?:of|and|for|on|the|The|A|An)\\s+)+')
_PLURAL_BODY = re.compile('^(?:U\\.?S\\.?|US|Federal|State|EU|[A-Z][a-z]+(?:ian|ish|ese|ch|an))\\s+(?:federal\\s+|state\\s+)?(?:prosecutors|regulators|investigators|authorities)$', re.I)

def _is_body(name: str, is_body) -> bool:
    return bool(is_body(name) or _PLURAL_BODY.match(name.strip()))
_OFFICEHOLDER = '\\s+(?i:Vice[ -]Chair(?:man|woman|person)?|Chair(?:man|woman|person)?|Ranking Member|Director|Secretary|Commissioner|Administrator|Member|Senator|Sen\\.|Representative|Rep\\.)'

def _bodies_in(text: str, is_body) -> List[str]:
    """Government bodies named in a text: capitalised runs that is_body accepts, trimmed of edge connectives,
    leading articles and a trailing date ("... Committee on December 17" -> "... Committee")."""
    out = []
    for m in _BODY_RUN.finditer(text or ''):
        run = _RUN_HEAD.sub('', _RUN_TAIL.sub('', m.group(0))).strip(' .,')
        run = re.sub('\\s+(?:investigators|officials|agents|staff)$', '', run)
        run = re.sub(_OFFICEHOLDER + '\\s+[A-Z].*$', '', run)
        if run and run[0].isupper() and _is_body(run, is_body) and (run not in out):
            out.append(run)
    for m in re.finditer('\\b(?:U\\.?S\\.?|US|Federal|EU|[A-Z][a-z]+(?:ian|ish|ese|ch|an))\\s+(?:federal\\s+)?(?:prosecutors|regulators|investigators|authorities)\\b', text or ''):
        if m.group(0) not in out:
            out.append(m.group(0))
    return out

def _mentions(text: str, name: str) -> bool:
    words = [w for w in _words(name) if w not in _LEGAL_WORDS]
    return bool(words) and re.search(f"(?<![a-z0-9]){re.escape(' '.join(words))}(?![a-z0-9])", ' '.join(_words(text))) is not None

class BodyLead(NamedTuple):
    kind: str
    body: str
    subject: str
    rank: int
    claims: Tuple[str, ...]
    question: str

def lead_question(kind: str, body: str, subject: str, about: str='') -> str:
    """The reserved lead's question; with `about` it names what the thread is about, not only the
    party ("... about Acme in connection with Zeta Trading?")."""
    if about:
        own = about.split("'s ", 1)[0] if "'s " in about else ''
        subject = about if own and _mentions(own, subject) and _mentions(subject, own) else f'{subject} in connection with {about}'
    if kind == 'hearing':
        return f'What was said in testimony or at the hearing held by {body} about {subject}?'
    return f'What did {body} find or say about {subject}?'
_EVENT_DROP = re.compile('^(?:the|a|an)\\s+|\\s+(?:is|are|was|were|has|have|had|been|being|will|would)\\b', re.I)
EVENT_MAX_WORDS = 10
_NAME_RUN = re.compile("(?<![\\w.])[A-Z][\\w&'’.]*(?:\\s+(?:[A-Z][\\w&'’.]*|of|and|for|de))*")
_PLACE_ADJ = re.compile('\\b[\\w.]+-(?:based|made|manufactured|listed|registered|owned|headquartered|linked)\\b')
_COUNTRY_NAMES = {n for names in COUNTRIES.values() for n in names} | {'u s', 'us', 'eu', 'europe', 'asia'}
_MONTH_FULL = {'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'}
_TITLE_WORDS = {'assistant', 'director', 'attorney', 'general', 'secretary', 'chief', 'executive', 'officer', 'ceo', 'president', 'chair', 'chairman', 'judge', 'senator', 'rep', 'representative', 'minister', 'agent', 'special', 'deputy', 'first', 'second', 'federal', 'state', 'the', 'a', 'an', 'it', 'its', 'this', 'in', 'on', 'at', 'for', 'from', 'by', 'with', 'as', 'after', 'before', 'while', 'when', 'under', 'but', 'and', 'or', 'if', 'since', 'during', 'following', 'according'}
_MATTER = re.compile('((?:[a-z]+ ){1,3})(laws|law|controls|regulations|sanctions)\\b')
_MATTER_STOP = {'our', 'the', 'its', 'their', 'any', 'a', 'an', 'of', 'u', 's', 'us', 'federal', 'state', 'these', 'those', 'with', 'violating', 'violate', 'violated', 'violation', 'violations', 'under', 'in', 'clear', 'might', 'be', 'to', 'breaking', 'broke', 'broken', 'and', 'or', 'by', 'has', 'have', 'not', 'no', 'american', 'united', 'states'}

def _event_words(premise: str, parties: Sequence[str]) -> List[str]:
    party = {w for p in parties for w in _words(p)}
    return [w for w in _words(premise) if w not in party and w not in _MATTER_STOP and (len(w) > 2) and (w not in {'is', 'are', 'was', 'were', 'has', 'have', 'had', 'been', 'being', 'will', 'would'})]

def event_anchor(premise: str, parties: Sequence[str]) -> str:
    """"<party>'s <event words>" from the premise ("The CEO of Acme is stepping down." -> "Acme's CEO stepping down");
    "" when the premise is empty."""
    text = re.sub('\\s+', ' ', str(premise or '')).strip().rstrip('.!?;: ')
    if not text:
        return ''
    party = next((p for p in parties if p and _mentions(text, p)), '')
    rest = text
    if party:
        esc = re.escape(party)
        rest = re.sub(f"\\s+(?:of|at|from|in)\\s+(?:the\\s+)?{esc}\\b|\\b{esc}(?:'s|’s)?\\s*", ' ', rest, flags=re.I)
    prev = None
    while prev != rest:
        prev, rest = (rest, _EVENT_DROP.sub('', rest.strip()).strip(' ,'))
    words = rest.split()[:EVENT_MAX_WORDS]
    if words and (not words[0].isupper()) and words[0][:1].isupper() and (words[0].lower() not in {w.lower() for p in parties for w in str(p).split()}):
        words[0] = words[0].lower()
    return ((f"{party}'s " if party else '') + ' '.join(words) if words else party).strip()

def _same_person(a: str, b: str, ledger: Sequence) -> bool:
    """Two spellings with one surname are one person only when the ledger shows it: a nickname written inside the
    name (Jen-Hsun "Jensen" Huang), or a claim in one spelling whose own quote has the other and no single text names
    both (two people named side by side are two people)."""
    fa, fb = (a.split()[0].strip('.,').lower(), b.split()[0].strip('.,').lower())
    if fa == fb:
        return True
    for c in ledger:
        t = f"{getattr(c, 'claim', '')} {getattr(c, 'quote', '')}"
        if re.search(f'(?i)\\b{re.escape(fa)}\\W{{1,3}}{re.escape(fb)}\\b|\\b{re.escape(fb)}\\W{{1,3}}{re.escape(fa)}\\b', t):
            return True
    both = lambda t: _mentions(t, a) and _mentions(t, b)
    if any((both(str(getattr(c, 'claim', ''))) or both(str(getattr(c, 'quote', ''))) for c in ledger)):
        return False
    return any((_mentions(str(c.claim), a) and _mentions(str(c.quote), b) or (_mentions(str(c.claim), b) and _mentions(str(c.quote), a)) for c in ledger))
_SOURCE_AFTER = re.compile("^(?:'s|’s)?\\s+(?:(?:first|previously|earlier|exclusively)\\s+)?(?:reported|reports|said|says|told|wrote)\\b")
_SOURCE_BEFORE = re.compile('\\b(?:according to|reported by|told|citing)\\s+(?:the\\s+)?$', re.I)

# the investigator's outlet list
_OUTLET = (r"(?:[Tt]he\s+)?(?:Bloomberg(?:\s+News)?|Reuters|Associated\s+Press|AP|AFP|Agence\s+France-Presse|"
           r"New\s+York\s+Times|NYT|Wall\s+Street\s+Journal|WSJ|Financial\s+Times|FT|Washington\s+Post|"
           r"[Tt]he\s+Information|CNBC|CNN|BBC|NBC(?:\s+News)?|CBS(?:\s+News)?|ABC(?:\s+News)?|CBC|NPR|"
           r"Nikkei(?:\s+Asia)?|Channel\s+NewsAsia|Lianhe\s+Zaobao|Zaobao|South\s+China\s+Morning\s+Post|SCMP|Caixin|Axios|Politico|Semafor|Guardian|"
           r"Business\s+Insider|Fortune|Forbes|Yonhap|Xinhua|Kyodo|DigiTimes|Digitimes|TechCrunch|The\s+Verge|"
           r"Verge|Tom's\s+Hardware|Wccftech|Barron's|MarketWatch|Handelsblatt|Der\s+Spiegel|Le\s+Monde|"
           r"Berlingske|ERR|Postimees|Ekstra\s+Bladet|Politiken|Børsen|Jyllands-Posten|OCCRP|ICIJ|"
           r"[A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*){0,3}\s+(?:News|Times|Journal|Post|Herald|Tribune|Telegraph|Gazette|"
           r"Agency|Wire|Daily|Insider))(?![\w-])")


def _is_outlet(name: str) -> bool:
    """A known news outlet or agency."""
    return bool(re.fullmatch(_OUTLET, name.strip()))

def _thread_names(text: str, skip: Sequence[str], is_body, known: str='', ledger: Sequence=(), sources: Sequence[str]=(), hosts: Sequence[str]=()) -> List[str]:
    """Names in a claim that are no party, subject, body, place, month or title; no known outlet or page host in
    `hosts`; no speaker (an attribution or originator in `sources`, a name right before "reported/said/told" or after
    "according to") unless no other name is left; and no other spelling of a person in `skip` that the ledger shows is the same person. A
    lone capitalised word opening a sentence counts only when `known` (the ledger's text) has it capitalised inside a
    sentence ("Reporters say ..." is no name)."""
    text = _PLACE_ADJ.sub(' ', text or '')
    labels = {lab for h in hosts for lab in str(h).lower().split('.') if len(lab) > 2}
    out, speakers = ([], [])
    spans = []
    for m in _NAME_RUN.finditer(text):
        parts = list(re.finditer('[A-Z](?:(?! and ).)*', m.group(0)))
        if len(parts) > 1 and ' and '.join((x.group(0) for x in parts)) == m.group(0) and all((len(x.group(0).split()) >= 2 and x.group(0).split()[-1][:1].isupper() for x in parts)):
            spans += [(m.start() + x.start(), m.start() + x.end(), x.group(0)) for x in parts]
        else:
            spans.append((m.start(), m.end(), m.group(0)))
    for start, end, raw in spans:
        m = type('M', (), {'start': lambda self, s=start: s, 'end': lambda self, e=end: e})()
        run = re.sub("(?:'s|’s)$", '', raw).strip(' .,')
        run = re.sub('^(?:The|A|An)\\s+', '', run)
        run = re.sub('\\s+(?:of|and|for|de)$', '', run)
        ws = _words(run)
        while ws and ws[0] in _TITLE_WORDS | _MONTH_FULL and (len(ws) > 1):
            parts = run.split(None, 1)
            if len(parts) < 2:      # one token that counts as two words: the
                break
            run = parts[1]
            ws = ws[1:]
        if not ws or (run.isupper() and len(run) <= 3) or all((w in _TITLE_WORDS or w in _MONTH_FULL or w in _COUNTRY_NAMES for w in ws)):
            continue
        if ' '.join(ws) in _COUNTRY_NAMES:
            continue
        if len(ws) == 1 and re.match('\\s*$|.*[.!?]\\s*$', text[:m.start()], re.S) and (not re.search(f'(?<![.!?])\\s{re.escape(run)}\\b', known)):
            continue
        if _is_body(run, is_body) or any((p and (_mentions(run, p) or _mentions(p, run)) for p in skip)):
            continue
        prev = re.search("([A-Z][\\w&'’.]*(?:\\s+(?:[A-Z][\\w&'’.]*|of|and|for))*),\\s*$", text[:m.start()])
        if prev and _is_body(f'{prev.group(1)}, {run}', is_body):
            continue
        if _is_outlet(run) or ''.join(ws) in labels:
            continue
        soft = bool(_SOURCE_AFTER.match(text[m.end():]) or _SOURCE_BEFORE.search(text[:m.start()]) or any((x and (_mentions(run, x) or _mentions(x, run)) for x in sources)))
        if len(ws) > 1 and any((len(_words(p)) > 1 and _words(p)[-1] == ws[-1] and _same_person(run, p, ledger) for p in skip if p)):
            continue
        bucket = speakers if soft else out
        if run not in bucket:
            bucket.append(run)
    return out or speakers

def thread_anchor(opening: Sequence, ledger: Sequence, subject: str, premise: str, parties: Sequence[str], is_body, body: str='') -> str:
    """What a body's thread is about, from its opening claims (claim and quote): the name they cite most that is no
    party, subject, body, place or actor of the premise's own claims (more claims first, then more ledger claims); else
    the matter of law they name ("export laws"); else the premise's event when they use half its words; else ""."""
    actors = [c.subject for c in ledger if getattr(c, 'subq', None) == 0 and getattr(c, 'subject', '')]
    skip = list(parties) + [subject, body] + [a for x in actors for a in re.split('\\s*[,;/]\\s*', x)]
    count: Dict[str, int] = {}
    known = ' '.join((str(c.claim) for c in ledger))
    for c in opening:
        sources = [str(getattr(c, 'attribution', '') or ''), str(getattr(c, 'originator', '') or '')]
        hosts = [_host(getattr(c, 'url', ''))]
        for n in _thread_names(c.claim, skip, is_body, known, ledger, sources, hosts):
            count[n] = count.get(n, 0) + 1
    if count:
        seen = {n: sum((n in str(c.claim) for c in ledger)) for n in count}
        return max(count, key=lambda n: (count[n], seen[n], -list(count).index(n)))
    for c in opening:
        for m in _MATTER.finditer(' '.join(_words(f'{c.claim} {c.quote}'))):
            words = m.group(1).split()
            while words and words[0] in _MATTER_STOP:
                words = words[1:]
            if words:
                return ' '.join(words + [m.group(2)])
    ev = _event_words(premise, parties)
    have = set(_words(' '.join((f'{c.claim} {c.quote}' for c in opening))))
    if ev and sum((w in have for w in ev)) * 2 >= len(ev):
        return event_anchor(premise, parties)
    return ''

def body_candidates(ledger: Sequence, premise: str, parties: Sequence[str], is_body, anchor: bool=False, wide: bool=False) -> List[BodyLead]:
    """Every (body, subject) thread the ledger opens and no claim spoken by that body covers, best first.
    `wide` (our own runs): a hearing told in other words counts, and one body under two spellings is one thread.
    `ledger` items need .id, .claim, .subject, .attribution, .originator; `is_body` is the government-body test."""
    pool = [p for p in parties if p] + [p for p in re.findall('\\b[A-Z][a-z]+(?:\\s+[A-Z][a-z]+)+\\b', premise or '') if not is_body(p)]
    found: Dict[Tuple[str, frozenset, str], dict] = {}
    for c in ledger:
        text = f'{c.claim}'
        kinds = []
        if _THREAD_ACT.search(text):
            kinds.append('thread')
        if _HEARING_ACT.search(text) or (wide and _HEARING_WIDE.search(text)):
            kinds.append('hearing')
        if not kinds:
            continue
        bodies = _bodies_in(text, is_body)
        bodies += [b for p in re.split('\\s*[,;/]\\s*|\\s+and\\s+', c.subject or '') for b in [re.sub('\\s+(?:investigators|officials|agents|staff)$', '', _RUN_HEAD.sub('', p.strip()))] if b and _is_body(b, is_body) and (not any((body_key(b) == body_key(x) for x in bodies)))]
        if wide and 'hearing' in kinds and not any(_LEGISLATURE.search(b) for b in bodies):      # told without the body's own name
            bodies += ['Congress'] if _CAPITOL.search(text) else ['lawmakers'] if _LAWMAKERS.search(text) else []
        if not bodies:
            continue
        subj = next((p for p in pool if _mentions(text, p)), '')
        if not subj:
            holders = [set(_words(h)) for b in bodies for h in re.findall(re.escape(b) + _OFFICEHOLDER + "\\s+((?:[A-Z][\\w'’-]+\\s?){1,4})", text)]
            subj = next((p.strip() for p in re.split('\\s*[,;/]\\s*', c.subject or '') if p.strip() and (not _is_body(p.strip(), is_body)) and (not _bodies_in(p, is_body)) and (not any((set(_words(p)) and set(_words(p)) <= h for h in holders)))), '')
        if not subj:
            continue
        for body in bodies:
            leg = bool(_LEGISLATURE.search(body)) or body == 'lawmakers'
            for kind in kinds:
                if kind == 'hearing' and (not leg):
                    continue
                rank = 0 if _PROSECUTORIAL.search(body) and (not leg) else 1 if leg else 2
                bkey = body_key(body)
                key = next((k for k in found if wide and k[0] == kind and k[2] == subj.lower() and same_body(k[1], bkey)), (kind, bkey, subj.lower()))
                f = found.setdefault(key, {'body': body, 'subject': subj, 'rank': rank, 'claims': []})
                if len(body) > len(f['body']):
                    f['body'] = body
                if c.id not in f['claims']:
                    f['claims'].append(c.id)
    out = []
    by_id = {c.id: c for c in ledger}
    for (kind, bkey, subj), f in found.items():
        covered = any((any((body_key(b) == bkey or (wide and same_body(body_key(b), bkey)) for b in _bodies_in(f"{c.attribution or ''} ; {c.originator or ''}", is_body))) and _mentions(f'{c.claim} {c.subject}', f['subject']) for c in ledger))
        if covered or not bkey:
            continue
        out.append(BodyLead(kind, f['body'], f['subject'], f['rank'], tuple(f['claims']), lead_question(kind, f['body'], f['subject'], thread_anchor([by_id[i] for i in f['claims']], ledger, f['subject'], premise, parties, is_body, f['body']) if anchor else '')))
    pref = {p.lower(): i for i, p in enumerate(pool)}
    out.sort(key=lambda x: (x.rank, x.subject.lower() not in pref, -len(x.claims), x.claims[0]))
    return out

def reserved_leads(ledger: Sequence, covered: Sequence[str], premise: str, parties: Sequence[str], is_body, kinds: Sequence[str]=('thread', 'hearing'), wide: bool=False) -> List[str]:
    """The reserved lead slots (G2): the best open official-body thread, and the best open legislature hearing, in
    the order of `kinds`. A slot whose question was already asked (a covered sub-question) stays empty for the
    model's leads."""
    cands = body_candidates(ledger, premise, parties, is_body, anchor=True, wide=wide)
    asked = {' '.join(_words(q)) for q in covered}
    out: List[str] = []
    told = lambda x: wide and any(x.body == 'lawmakers' and 'held by lawmakers about' in q or q.startswith(x.question.split(x.body)[0]) and _mentions(q, x.subject) and any(same_body(body_key(b), body_key(x.body)) for b in _bodies_in(q, is_body)) for q in covered)
    for kind in kinds:
        best = next((x for x in cands if x.kind == kind and ' '.join(_words(x.question)) not in asked and (x.question not in out) and not told(x)), None)
        if best:
            out.append(best.question)
    return out
def left_for_next(dropped: Sequence[str], covered: Sequence[str], is_body) -> List[str]:
    """Leads there was no room for that name a body no question names yet: they go first in the next round."""
    have = [body_key(b) for q in covered for b in _bodies_in(q, is_body)]
    return [q for q in dropped if any(not any(same_body(body_key(b), h) for h in have) for b in _bodies_in(q, is_body) if body_key(b))]
LEAD_WHETHER = 'Word a lead about possible wrongdoing as an open question of whether it happened ("whether X broke Y"), never as if it did; the lead\'s question names what would show it either way.'

def lead_prompt(prompt: str, n_leads: int, n: int) -> str:
    """LEAD_PROMPT under the model fills the slots the reserved leads left (G2), and writes leads about
    possible wrongdoing as "whether" questions (G3)."""
    out = prompt.replace(f'Pick up to {n} leads', f'Pick up to {n_leads} leads', 1)
    mark = '\nReturn ONLY JSON'
    return out.replace(mark, f'\n{LEAD_WHETHER}{mark}', 1) if mark in out else f'{out}\n{LEAD_WHETHER}'
WINDOW_YEARS = 3
_SEC_ACCESSION = re.compile('sec\\.gov/Archives/edgar/data/\\d+/\\d{10}(\\d{2})\\d{6}(?:/|$)', re.I)
_FORM_HEADER = re.compile('\\bFORM\\s+(?:10-K|10-Q|8-K|20-F|6-K)\\b')
_FILING_PERIOD = re.compile('(?:fiscal year ended|year ended|quarterly period ended|period ended|date of report[^:\\n]{0,60}:|for the month of)\\s*([A-Za-z]{3,9})\\.?\\s+(?:(\\d{1,2}),?\\s+)?((?:19|20)\\d{2})', re.I)
_HISTORY_Q = re.compile('\\b(?:history|historical|founded|acquired|previously|origins?)\\b', re.I)
_PERIODIC_FORM = ('10-K', '10-Q', '20-F')
_QUARTERLY_NAME = re.compile('(?<!\\d)10-?q(?![a-z0-9])', re.I)
_MONTH_NO = {m: i + 1 for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'))}
FILING_HEAD_CHARS = 6000

def filing_date(url: str, text: str='') -> Optional[datetime.date]:
    """The date of a filing (None: not a filing, or no date found): the period its cover page states, else the year
    of the SEC accession number (taken as that year's last day, the latest it can be)."""
    head = str(text or '')[:FILING_HEAD_CHARS]
    acc = _SEC_ACCESSION.search(str(url or ''))
    if not (acc or _FORM_HEADER.search(head)):
        return None
    m = _FILING_PERIOD.search(head) if _FORM_HEADER.search(head) else None
    if m and m.group(1)[:3].lower() in _MONTH_NO:
        try:
            mon, year = (_MONTH_NO[m.group(1)[:3].lower()], int(m.group(3)))
            return datetime.date(year, mon, int(m.group(2))) if m.group(2) else datetime.date(year, mon, 28)
        except ValueError:
            pass
    if acc:
        yy = int(acc.group(1))
        return datetime.date(2000 + yy if yy < 70 else 1900 + yy, 12, 31)
    return None

def _claim_day(date: str) -> Optional[datetime.date]:
    """A claim's date as a day: a full date as it is; otherwise its last year (a range parses to its end year)."""
    s = re.sub('^(?:by|before) ', '', str(date or ''))     # a bound (our own runs) is read at its day
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        years = re.findall('(?:19|20)\\d{2}', s)
        return datetime.date(int(years[-1]), 12, 31) if years else None

def window_anchor(premise_dates: Iterable[str], request_day: datetime.date) -> datetime.date:
    """The latest dated premise claim (never after the request day), else the request day."""
    days = [d for d in (_claim_day(x) for x in premise_dates) if d]
    return min(max(days), request_day) if days else request_day

def is_periodic(url: str, text: str='', title: str='') -> bool:
    """An annual or quarterly report: by its cover page's form when the text has one ("FORM 8-K" is a current report),
    else by its file name or title (before the fetch, at the pick)."""
    m = _FORM_HEADER.search(str(text or '')[:FILING_HEAD_CHARS])
    if m:
        return m.group(0).split()[-1] in _PERIODIC_FORM
    path = urllib.parse.unquote(urllib.parse.urlparse(str(url or '')).path)
    return is_annual_report(url, title) or bool(_QUARTERLY_NAME.search(path) or _QUARTERLY_NAME.search(title or ''))

def too_old(url: str, text: str, anchor: datetime.date, question: str, title: str='') -> bool:
    """True when the page is an annual or quarterly report filed (a filing by the URL or the cover page) more than
    WINDOW_YEARS before the anchor, and the question does not ask about history."""
    if _HISTORY_Q.search(question or '') or not is_periodic(url, text, title):
        return False
    day = filing_date(url, text)
    if not day:
        return False
    try:
        cut = anchor.replace(year=anchor.year - WINDOW_YEARS)
    except ValueError:
        cut = anchor.replace(year=anchor.year - WINDOW_YEARS, day=28)
    return day < cut

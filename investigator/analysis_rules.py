"""Analysis rules, pure: the other-matters, routing and network prompts; which claims name the request; when two
names are one party; the network's edge filter helpers; claims as the writing-stage prompts show them.

One hand change, made by that script: the country table is this repository's
(investigator.countries), as in gather_rules."""
import re
import unicodedata
import urllib.parse
from typing import Dict, List, Optional, Set, Tuple
TIER_NAMES = {1: 'primary record', 2: 'reporting', 3: 'analysis or community', 4: 'social or unsourced'}
_SUFFIXES = {'inc', 'ltd', 'llc', 'corp', 'corporation', 'co', 'company', 'plc', 'gmbh', 'limited', 'holdings', 'group'}

def _norm(text: str) -> str:
    return re.sub('[\\W_]+', ' ', str(text or '').lower()).strip()

def _host(url: str) -> str:
    return (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')
_LEGAL_FORMS = {'inc', 'incorporated', 'ltd', 'llc', 'llp', 'lp', 'corp', 'corporation', 'co', 'company', 'plc', 'gmbh', 'limited', 'pte', 'pty', 'sdn', 'bhd', 'sa', 'ag', 'nv', 'bv', 'ab', 'asa', 'oyj', 'spa', 'srl', 'kk', 'as', 'aps', 'ou', 'oy', 'ooo', 'oao', 'zao', 'pao', 'jsc', 'pjsc', 'ojsc', 'cjsc', 'sarl', 'kft', 'doo', 'tov', 'pt', 'tbk'}
_NICKNAME = re.compile('\\b([A-Z][\\w-]+)\\s+[\\"“\'‘(]([A-Z][a-z][\\w-]*)[\\"”\'’)]\\s+([A-Z][\\w-]+)')
_ACRONYM_NOTE = re.compile('\\(\\s*[A-Z0-9][A-Z0-9 .:&/-]*\\)')
_JURISDICTION_FORMS = {'pte', 'sdn', 'bhd', 'pt', 'tbk', 'ou', 'oy', 'oyj', 'aps', 'asa', 'kk', 'tov'}
_COUNTRY_NOTE = re.compile('\\(\\s*([A-Za-z][A-Za-z .]*?)\\s*\\)')
_DESCRIPTORS = {'technologies', 'technology'}

def same_party(x: str, y: str) -> bool:
    """Whether two names the model says are one party may be merged: only a person's two first-name forms with the
    same surname and a common start ("Jen-Hsun Huang" / "Jensen Huang"), never two people who share a surname. HEURISTIC, not evidence: kept because most ledgers use both forms without stating the
    alias, and splitting one person is itself a report error; the merge also needs both forms in the ledger."""
    a, b = (canonical(x).split(), canonical(y).split())
    if len(a) < 2 or len(b) < 2 or a[-1] != b[-1] or (a == b):
        return False
    return a[0][:3] == b[0][:3]

def canonical(name: str, aliases: Optional[Dict[str, str]]=None, jurisdiction: bool=True) -> str:
    """One key per party: case, accents, punctuation, legal forms and initials ignored ("NVIDIA Corporation" = "Nvidia",
    "Colette M. Kress" = "Colette Kress"); a nickname the ledger itself states maps to the full name. Forms and notes
    that place a company in one country are kept (`jurisdiction`, see _JURISDICTION_FORMS). Heuristics, not evidence: middle
    initials and the descriptor "Technologies" are ignored."""
    from investigator.countries import COUNTRIES
    text = ''.join((ch for ch in unicodedata.normalize('NFKD', str(name or '')) if not unicodedata.combining(ch)))
    if jurisdiction:
        text = _COUNTRY_NOTE.sub(lambda m: f' {m.group(1)} ' if m.group(1).lower() in COUNTRIES or any((_norm(m.group(1)) in names for names in COUNTRIES.values())) else m.group(0), text)
    text = _ACRONYM_NOTE.sub(' ', text)
    toks = _norm(text).split()
    if len(toks) > 2 and toks[-2:] == ['of', 'directors']:
        toks = toks[:-2]
    keep = _JURISDICTION_FORMS if jurisdiction else set()
    forms = sorted({w for w in toks if w in keep})
    toks = ([w for w in toks if w not in _LEGAL_FORMS and w not in _DESCRIPTORS] or toks) + forms
    toks = [w for w in toks if len(w) > 1 or w.isdigit()] or toks
    if len(toks) > 1 and toks[0] == 'the':
        toks = toks[1:]
    key = ' '.join(toks)
    return (aliases or {}).get(key, key)
_NAME_RUN = "[A-Z][\\w&'’.-]*(?:\\s+(?:of|and|de|der|von|van|&|[A-Z][\\w&'’.-]*))*?"
_APPOSITION = re.compile("(?<![\\w&'’.-])(" + _NAME_RUN + '(?<=[\\w.]))\\s+\\((' + _NAME_RUN + ')\\)(?!\\s*[A-Z][\\w-]*\\b)')
_NOT_PARTY_END = {'act', 'acts', 'law', 'laws', 'directive', 'regulation', 'court', 'chamber', 'prosecutor', 'asia', 'europe', 'africa', 'america', 'americas'}

def _apposed_names(text: str) -> List[Tuple[str, str]]:
    from investigator.countries import COUNTRIES
    out = []
    for m in _APPOSITION.finditer(str(text or '')):
        x, y = (m.group(1), m.group(2))
        x = re.sub('^(?:The|A|An|In|On|At|By|From|For|With|After|Before|Under)\\s+', '', x)
        if not re.search('[a-z]', y) or not re.search('[A-Z]', x):
            continue
        if any((_norm(n) in COUNTRIES or any((_norm(n) in names for names in COUNTRIES.values())) for n in (x, y))):
            continue
        if any((len(_norm(n).replace(' ', '')) < 3 or set(_norm(n).split()) <= _ROLE | _NAME_STOP or _norm(n).split()[-1] in _NOT_PARTY_END or re.search('\\d', n) for n in (x, y))):
            continue
        last = x.split()[-1].rstrip('.')
        if ' ' not in y.strip() and (_norm(last) in _LEGAL_FORMS or re.fullmatch('[A-Z]{2,4}', last)):
            continue
        out.append((x, y))
    return out

def name_aliases(texts) -> Dict[str, str]:
    """Nicknames stated in the evidence, e.g. 'Jen-Hsun (Jensen) Huang': the short form maps to the full one. With
    also a name with another name in parentheses ("Huang Le (Alice Huang)"): the second maps to the
    first."""
    out: Dict[str, str] = {}
    appo = True
    for t in texts:
        for first, nick, last in _NICKNAME.findall(str(t or '')):
            full, short = (canonical(f'{first} {last}'), canonical(f'{nick} {last}'))
            if full != short:
                out[short] = full
        for x, y in _apposed_names(t) if appo else ():
            kx, ky = (canonical(x), canonical(y))
            if kx != ky and ky not in out and (kx not in out):
                out[ky] = kx
    return out
_ORG_PART = {'branch', 'subsidiary', 'unit', 'division', 'office', 'arm', 'affiliate'}
_INITIAL_SKIP = {'and', 'of', 'the', 'for'}
_NAME_TAIL = {'international', 'bank', 'global', 'worldwide'} | _JURISDICTION_FORMS
_PLACE_WORDS: Dict[str, str] = {}

def _place_words() -> Dict[str, str]:
    """One-word country names and demonyms -> country code ("estonian" and "estonia" -> "ee")."""
    if not _PLACE_WORDS:
        from investigator.countries import COUNTRIES
        _PLACE_WORDS.update({n: c for c, names in COUNTRIES.items() for n in names if ' ' not in n})
    return _PLACE_WORDS
_COUNTRY_NAMES: Set[str] = set()

def is_country_key(key: str) -> bool:
    """A party key (canonical()) that is only a country: every word a one-word country name or demonym ("china"), or
    the whole key one of its names ("united states", "u s", "hong kong", "south korea", "united arab emirates")."""
    if not _COUNTRY_NAMES:
        from investigator.countries import COUNTRIES
        _COUNTRY_NAMES.update((n for names in COUNTRIES.values() for n in names))
    toks = key.split()
    return bool(toks) and (key in _COUNTRY_NAMES or all((t in _place_words() for t in toks)))

def unnamed_party(name: str) -> bool:
    """A description, not a named party: its first word (after "the") is a lower-case common word ("the chipmaker",
    "plaintiffs", "regulator for Danske Bank Estonia"). The network prompt asks for named people and organisations."""
    words = re.findall('[^\\W_]+', str(name or ''))
    if words and words[0].lower() == 'the':
        words = words[1:]
    return not words or (words[0][0].islower() and (not any((ch.isupper() for ch in words[0][1:]))))

def _party_form(text: str, aliases: Optional[Dict[str, str]]=None) -> dict:
    """A name's key (canonical()), its matching tokens (country names and demonyms as one code, branch words left out),
    the same tokens as written, and the words written in capitals (acronyms)."""
    places = _place_words()
    key = canonical(text, aliases)
    toks = [t for t in key.split() if t not in _ORG_PART]
    acr = {w.lower() for w in re.findall('[A-Za-z]+', text) if len(w) >= 2 and w.isupper()}
    caps = {w.lower() for w in re.findall('[^\\W_]+', text) if w[0].isupper() or w[0].isdigit()}
    tail = text.rsplit(',', 1)[1] if ',' in text else ''
    return {'key': key, 'mt': tuple(('@' + places[t] if t in places else t for t in toks)), 'orig': tuple(toks), 'acr': acr, 'caps': caps, 'part': any((t in _ORG_PART for t in key.split())), 'after_comma': set(_norm(tail).split()) if len(_norm(tail).split()) == 1 else set()}

def _split_notes(name: str) -> Tuple[str, List[str]]:
    """"Estonian FSA (Finantsinspektsioon)" -> ("Estonian FSA ", ["Finantsinspektsioon"]): a note that is another name
    for the party. A note naming a country stays in the name (canonical() keeps it); "(NASDAQ: NVDA)" is dropped."""
    from investigator.countries import COUNTRIES
    notes: List[str] = []

    def cut(m):
        inner = m.group(1).strip()
        if inner.lower() in COUNTRIES or any((_norm(inner) in names for names in COUNTRIES.values())):
            return m.group(0)
        if inner and ':' not in inner:
            notes.append(inner)
        return ' '
    return (re.sub('\\(([^()]*)\\)', cut, str(name or '')), notes)

def _abbreviates(a: dict, b: dict) -> bool:
    """One capitalised word of a stands for a run of two or more words of b, the rest being equal: "SEC" = "Securities
    and Exchange Commission", "Estonian FSA" = "Estonian Financial Supervisory Authority", "EFSA" = "Estonian FSA"."""
    for i, t in enumerate(a['orig']):
        if t not in a['acr']:
            continue
        pre, post = (a['mt'][:i], a['mt'][i + 1:])
        if len(b['mt']) < len(pre) + len(post) + 2 or b['mt'][:len(pre)] != pre or (post and b['mt'][len(b['mt']) - len(post):] != post):
            continue
        run = b['orig'][len(pre):len(b['orig']) - len(post)]
        if ''.join((w if w in b['acr'] else w[0] for w in run if w not in _INITIAL_SKIP)) == t:
            return True
    return False

def _subsequence(a: tuple, b: tuple) -> bool:
    it = iter(b)
    return all((x in it for x in a))

def merge_parties(names, aliases: Optional[Dict[str, str]]=None) -> Dict[str, str]:
    """name -> the key of the node it belongs to. Merged: forms with the same words once country names, demonyms and
    branch words are read alike ("Danske Bank's Estonia branch" = "Danske Bank Estonia"); an acronym and its long form;
    a name and a note it carries ("(DFSA)", "(Finantsinspektsioon)"); a company's board into the company; a name into the
    one longer name that only completes it ("Megaspeed" -> "Megaspeed International Pte. Ltd.", "Danske" -> "Danske
    Bank", "Tan Yong Pong" -> "Tan Yong Pong, James"; not when two companies share it, not a unit or a parent); "Estonian branch" into the one "<party> Estonia" whose party is also a node.
    Kept apart: a party and its branch in another country ("Danske Bank" / "Danske Bank Estonia", the rubric's N7
    merge case), and "Danske Bank staff" (a lower-case word extends it)."""
    names = [n for n in dict.fromkeys((str(x or '').strip() for x in names)) if n]
    nodes: Dict[str, dict] = {}
    own: Dict[str, str] = {}
    for n in names:
        base, notes = _split_notes(n)
        f = _party_form(base, aliases)
        own[n] = f['key']
        e = nodes.setdefault(f['key'], dict(f, acr=set(), caps=set(), after_comma=set(), notes=[]))
        e['acr'] |= f['acr']
        e['caps'] |= f['caps']
        e['after_comma'] |= f['after_comma']
        e['notes'] += [_party_form(x, aliases) for x in notes]
    parent = {k: k for k in nodes}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def join(child, root):
        a, b = (find(child), find(root))
        if a != b:
            parent[a] = b
    keys = list(nodes)
    for k in keys:
        for note in nodes[k]['notes']:
            for j in keys:
                if j != k and (nodes[j]['mt'] == note['mt'] or _abbreviates(nodes[j], note) or _abbreviates(note, nodes[j])):
                    join(j, k)
    for k in keys:
        t = k.split()
        if len(t) > 1 and t[-1] == 'board' and (' '.join(t[:-1]) in nodes):
            join(k, ' '.join(t[:-1]))
    same: Dict[tuple, List[str]] = {}
    for k in keys:
        mt = nodes[k]['mt']
        same.setdefault((mt, nodes[k]['part'] if all((t.startswith('@') for t in mt)) else None), []).append(k)
    for group in same.values():
        lead = sorted(group, key=lambda k: (nodes[k]['part'], len(k)))[0]
        for k in group:
            join(k, lead)
    for a in keys:
        for b in keys:
            if a != b and _abbreviates(nodes[a], nodes[b]):
                join(a, b)
    changed = True
    while changed:
        changed = False
        for a in keys:
            ea = nodes[a]
            if any((not t.startswith('@') for t in ea['mt'])):
                if not any((len(t) >= 3 for t in ea['mt'] if not t.startswith('@'))):
                    continue
                cands = []
                for b in keys:
                    eb = nodes[b]
                    if b == a or len(eb['mt']) <= len(ea['mt']) or (not _subsequence(ea['mt'], eb['mt'])):
                        continue
                    extra = [w for w, m in zip(eb['orig'], eb['mt']) if m not in ea['mt']]
                    if any((m.startswith('@') and m not in ea['mt'] for m in eb['mt'])) or len(extra) > 2 or (not all((w in eb['caps'] and (w in _NAME_TAIL or w in eb['after_comma']) for w in extra))):
                        continue
                    cands.append(b)
            elif ea['part']:
                cands = [b for b in keys if b != a and len(nodes[b]['mt']) > len(ea['mt']) and (nodes[b]['mt'][-len(ea['mt']):] == ea['mt']) and (' '.join(nodes[b]['orig'][:-len(ea['mt'])]) in nodes)]
            else:
                continue
            roots = {find(b) for b in cands}
            if len(roots) == 1 and find(a) not in roots:
                join(a, roots.pop())
                changed = True
    return {n: find(own[n]) for n in names}

def party_key(name: str, aliases: Optional[Dict[str, str]]=None) -> str:
    """The key merge_parties() starts from for one name (notes cut, as there)."""
    return canonical(_split_notes(name)[0], aliases)
ROUTE_PROMPT = 'Below are the questions of an investigation and the evidence ledger. Each claim was found while\nsearching one question, but it may also answer others.\n\nQuestions (index: question):\n{questions}\n\nLedger (id | found under | claim):\n{ledger}\n\nReturn ONLY JSON: {{"routes": {{"C12": [3, 5]}}}}\nList a claim under another question only when the claim itself directly helps answer that question; leave a claim out\nwhen it only answers the question it was found under. Use the indices above. Do not judge whether claims are true.'
CASE_PROMPT = 'Below are an investigation request and claims its searches found. A page about one matter often also\ndiscusses others: another company\'s case, another person\'s prosecution, reforms prompted by something else. Such\nclaims can be true and still say nothing about this request.\n\nRequest: {question}\n\nClaims (id | subject | claim):\n{rows}\n\nList only the claims about a DIFFERENT matter: nothing in them ties them to this request\'s parties or to this case\'s\nevents, money, people, investigations, penalties or consequences. When unsure, leave the claim out of the list.\nReturn ONLY JSON: {{"other": {{"C12": "short name of the other matter"}}}}'
NETWORK_PROMPT = 'From the evidence ledger below, list the relationships between named people and organisations that\nthe ledger itself states.\n\nLedger (id | status | tier | claim | source):\n{ledger}\n\nReturn ONLY JSON: {{"edges": [{{"a": "name", "relation": "short phrase such as owns, funds, supplies, directs,\nsubsidiary of, investigated by", "b": "name", "claims": ["C1", "C4"]}}],\n"same": [["name", "other name the ledger uses for the same person"]]}}\nAt most 45 edges, the ones that matter most to the question first. Each edge must be stated by the claims it cites, using the names as the claims write them. An\nedge reads as a sentence "a relation b": "a" is the one who acts ("Acme" "suspended deliveries to" "Beta" when Acme\ndid it), so check the direction against the claim. A relationship is not wrongdoing.'
LEDGER_IN_PROMPT = 500
NETWORK_EDGES = 30
_KEY_RELATION = re.compile('investigat|subpoena|charg|indict|sanction|entity list|listed|fine|settle|plead|convict|sued|raid|inspect|export|owns|owned|subsidiar|parent|acquir|control|fund|financ|director|chief|chair|employ', re.I)
_MONTHS = {m: i + 1 for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'))}
_NAME_STOP = {'the', 'a', 'an', 'and', 'of', 'in', 'on', 'for', 'to', 'its', 'his', 'her', 'their', 'as', 'at', 'by', 'with', 'from', 'is', 'was', 'it', 'this', 'that', 'these', 'those', 'inc', 'corp', 'corporation', 'ltd', 'co', 'company', 'mr', 'mrs', 'ms', 'dr', 'holdings', 'group', 'plc', 'llc', 'limited', 'gmbh', 'ag', 'sa', 'nv', 'bv', 'se'} | set(_MONTHS) | {m[:3] for m in _MONTHS} | {'sept'}
_ROLE = {'ceo', 'cfo', 'coo', 'cto', 'chair', 'chairman', 'chairwoman', 'president', 'director', 'founder', 'chief', 'executive', 'officer', 'minister', 'secretary', 'senator', 'governor', 'commissioner', 'spokesperson'}

def _fold(text: str) -> str:
    """Accents off ("Générale" -> "Generale"), so a claim and its quote compare across spellings."""
    return ''.join((ch for ch in unicodedata.normalize('NFKD', str(text or '')) if not unicodedata.combining(ch)))

def _claim_date(c: 'Claim') -> str:
    """The claim's date as the checks and the writer read it (drops a year the source does not give)."""
    d = c.date or ''
    if c.date_note and re.match('(?:19|20)\\d{2}-\\d', d):
        return d[5:]
    return d
_BARE_WEEKDAY = re.compile('\\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\\b(?![^.\\n]{0,25}\\b(?:19|20)\\d{2}\\b)(?!,?\\s+(?:\\d{1,2}\\b|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\\.?\\s+\\d))(?!\\s*\\((?:claim dated|date unstated))')

def weekday_dated(text: str, day: str) -> str:
    """text with each bare weekday followed by "(claim dated YYYY-MM-DD)", or "(date unstated)" without a full date."""
    note = f' (claim dated {day[:10]})' if re.match('(?:19|20)\\d{2}-\\d\\d-\\d\\d', day or '') else ' (date unstated)'
    return _BARE_WEEKDAY.sub(lambda m: m.group(0) + note, text)

def _claim_text(c: 'Claim') -> str:
    """The claim as the writer's prompts show it."""
    return weekday_dated(c.claim, _claim_date(c))
_GENERIC_NAMES = _LEGAL_FORMS | {'investigate', 'investigation', 'the', 'bank', 'banks', 'group', 'holding', 'holdings', 'case', 'scandal', 'company', 'ceo', 'cfo', 'chief', 'board', 'who', 'what', 'why', 'how', 'when', 'where', 'report', 'affair'}
CASE_GATE_MAX_SHARE = 0.4
_TOPIC_LINK = re.compile('\\b(?:in connection with|linked to|connected (?:to|with)|related to|relating to|in relation to|regarding|concerning|concerns|involving|tied to)\\b')

def object_only_as_topic(b: str, texts: List[str], window: int=6) -> bool:
    """True when every mention of b in the texts comes within `window` words after a topic connective, so a claim
    naming b never says the edge's subject acted on b itself."""
    toks = [w for w in _norm(b).split() if len(w) > 2 and w not in _LEGAL_FORMS] or _norm(b).split()
    if not toks:
        return False
    seen = False
    for text in texts:
        words = _norm(text).split()
        for i in range(len(words) - len(toks) + 1):
            if words[i:i + len(toks)] == toks:
                seen = True
                if not _TOPIC_LINK.search(' '.join(words[max(0, i - window):i])):
                    return False
    return seen
_GROUP_NOUNS = 'employees|staff|staffers|workers|customers|clients|executives|managers|officials|shareholders|investors|bankers|traders|people'
_MEMBERS = re.compile('\\b(?:' + _GROUP_NOUNS + ')\\s+(?:at|of|in|from|with|within)\\s+(?:the\\s+)?$')

def named_only_as_employer(a: str, texts: List[str]) -> bool:
    """True when every mention of a in the texts follows "employees at", "customers of" and the like, so the claims
    speak of a's people, not of a."""
    toks = [w for w in _norm(a).split() if w not in _LEGAL_FORMS] or _norm(a).split()
    if not toks:
        return False
    seen = False
    for text in texts:
        low = ' '.join(_norm(text).split())
        words = low.split()
        for i in range(len(words) - len(toks) + 1):
            if words[i:i + len(toks)] == toks:
                seen = True
                if not _MEMBERS.search(' '.join(words[max(0, i - 4):i]) + ' '):
                    return False
    return seen

def request_names(question: str, parties: Optional[List[str]]=None) -> Set[str]:
    """Distinctive capitalised words of the request and of its parties ("Danske", "Estonia", "NVIDIA")."""
    words = re.findall("\\b[A-Z][\\w&'-]*", ' '.join([question] + list(parties or [])))
    return {w for w in (_norm(x) for x in words) if len(w) >= 4 and ' ' not in w and (w not in _GENERIC_NAMES)}
_INSTITUTION = re.compile('\\b(department|ministry|bureau|commission|justice|commerce|court|government|agency|authority|committee|congress|senate|house|office|regulators?|sec|doj|bis|fbi|cia|treasury|police|prosecutors?|investigators?|agents?|officials|law|laws|rules?|regulations?|brokers?|federal|state|central bank|clearing bank|register|registry|u\\.?s\\.?|us|eu|un)\\b', re.I)

def _subject_parts(subject: str) -> List[str]:
    return [p.strip() for p in re.split('\\s*/\\s*|,\\s*|\\s+and\\s+', subject or '') if p.strip()]

def _mentions(text: str, name: str) -> bool:
    return bool(re.search('(?<![a-z0-9])' + re.escape(name) + '(?![a-z0-9])', text))

def case_connected(ledger: List['Claim'], names: Set[str], hops: int=3) -> Set[str]:
    """Parties the evidence connects to the request: a claim subject (not an institution) that a claim about the
    request names, then parties named alongside those, up to `hops` steps."""
    out: Set[str] = set()
    for _ in range(hops):
        text = ' '.join((_norm(f'{c.claim} {c.subject}') for c in ledger if names_request(c, names) or any((_mentions(_norm(f'{c.claim} {c.subject}'), n) for n in out))))
        added = {n for c in ledger for p in _subject_parts(c.subject) for n in [_norm(p)] if len(n) >= 4 and (not _INSTITUTION.search(p)) and _mentions(text, n)} - out
        if not added:
            break
        out |= added
    return out

def removable_off(proposed: Dict[str, str], ledger: List['Claim'], question: str, parties: Optional[List[str]]=None) -> Dict[str, str]:
    """Of the claims the model calls another matter, only those positively about a named party the evidence does not
    connect to the case may leave the findings. In doubt a claim stays: a claim naming no party, or only an
    institution, is kept. also kept: a claim whose subject
    the claim text does not name as a capitalised name, and one whose subject's surname is that of a connected party."""
    names = request_names(question, parties)
    conn = case_connected(ledger, names)
    by_id = {c.id: c for c in ledger}
    out = {}
    offcase2 = True
    known = ({_surname(n) for n in conn} | set(names)) - {''}
    for cid, matter in proposed.items():
        c = by_id.get(cid)
        if c is None or names_request(c, names):
            continue
        t = _norm(f'{c.claim} {c.subject}')
        if any((_mentions(t, n) for n in conn)):
            continue
        parts = [p for p in _subject_parts(c.subject) if len(_norm(p)) >= 4 and (not _INSTITUTION.search(p))]
        if offcase2:
            parts = [p for p in parts if _named_in(p, c.claim)]
            if any((_surname(p) in known for p in parts)):
                continue
        if parts:
            out[cid] = matter
    return out

def _named_in(part: str, text: str) -> bool:
    """A capitalised subject the claim text names as a name: matched without regard to case ("Nvidia" for "NVIDIA"),
    but the words in the text must start with a capital ("Vizocom ICT" in "... against Vizocom ICT"); not "Co-defendant"
    in "A co-defendant ...", not "Investigation scope" absent from the text."""
    p, t = (_fold(part).strip(), _fold(text))
    if not re.search('[A-Z]', p):
        return False
    return any((m.group(0)[0].isupper() for m in re.finditer('(?<![\\w-])' + re.escape(p) + '(?![\\w-])', t, re.I)))

def _surname(part: str) -> str:
    """The last name word of a subject ("Harvey C. Jones" -> "jones"); "" when it is a generic or short word."""
    toks = [w for w in _norm(part).split() if w not in _LEGAL_FORMS]
    w = toks[-1] if toks else ''
    return w if len(w) >= 3 and w not in _GENERIC_NAMES else ''

def names_request(claim: 'Claim', names: Set[str]) -> bool:
    """True when the claim or its subject names the request ("Estonian" names "Estonia")."""
    words = _norm(f'{claim.claim} {claim.subject}').split()
    return any((w.startswith(n) for n in names for w in words))

def alleged_source(c: 'Claim') -> str:
    """who an alleged claim with no attribution is alleged by, for writing: the originator the page names,
    else the page's host. The claim's text is never changed."""
    if (c.status or '') != 'alleged' or (c.attribution or '').strip():
        return c.attribution or ''
    return (c.originator or '').strip() or _host(c.url)

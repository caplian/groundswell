"""Claim rules, pure: the extraction prompt, source tiers, whether and where a quote is on the page (quote_anchor, with
the plain and no-space PDF pages and the word-bag path), whether a claim says more than its quote (claim_gap, with the
number and name forms), the quote extended back to its referent, the but-clause and hedge given back to a claim, the
attribution cleaned, the page-year note, the originator named by the page, and when two claims are the same.

No hand changes."""
import dataclasses as _dc
import collections
import re
import unicodedata
import urllib.parse
from typing import Dict, List, Optional, Set, Tuple
TIER_NAMES = {1: 'primary record', 2: 'reporting', 3: 'analysis or community', 4: 'social or unsourced'}
_PRIMARY_HOSTS = ('opencorporates.com', 'courtlistener.com', 'law.cornell.edu', 'sec.gov', 'europa.eu', 'gleif.org')
_OWN_RECORD_PREFIXES = ('investor.', 'investors.', 'ir.', 'newsroom.', 's201.q4cdn.', 'q4cdn.')
_SOCIAL_HOSTS = ('x.com', 'twitter.com', 'facebook.com', 'instagram.com', 'tiktok.com', 't.me', 'telegram.org', 'threads.net', 'linkedin.com')
_ANALYSIS_HOSTS = ('medium.com', 'substack.com', 'wordpress.com', 'blogspot.com', 'reddit.com', 'quora.com', 'news.ycombinator.com', 'stackoverflow.com', 'wikipedia.org', 'wikidata.org', 'marketbeat.com', 'stocktitan.net', 'seekingalpha.com', 'simplywall.st', 'tipranks.com', 'investing.com', 'fool.com', 'benzinga.com')

def _is_own_newsroom(host: str) -> bool:
    """A company's own press site, written as <name>news.<name>.<tld> or <name>newsroom.<name>.<tld>."""
    parts = host.split('.')
    if len(parts) < 3:
        return False
    base = parts[-2] if parts[-2] not in ('co', 'com', 'org', 'net', 'gov') or len(parts) < 4 else parts[-3]
    return parts[0] in (base + 'news', base + 'newsroom', base + 'press', base + 'pressroom')
_STATUSES = ('documented', 'reported', 'alleged', 'disputed')

def source_tier(url: str) -> int:
    """1 primary record (government, court, registry, filing), 2 reporting, 3 analysis or community, 4 social."""
    return _source_tier2(url)
    host = (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')
    if not host:
        return 4
    dotted = '.' + host
    if host.endswith(('.gov', '.mil', '.int')) or '.gov.' in dotted or '.mil.' in dotted or any((host == h or host.endswith('.' + h) for h in _PRIMARY_HOSTS)) or host.startswith(_OWN_RECORD_PREFIXES) or _is_own_newsroom(host):
        return 1
    if any((host == h or host.endswith('.' + h) for h in _SOCIAL_HOSTS)):
        return 4
    if any((host == h or host.endswith('.' + h) for h in _ANALYSIS_HOSTS)) or host.startswith(('blog.', 'forum.')):
        return 3
    return 2

def _source_tier2(url: str) -> int:
    """source_tier with the host read without port or credentials
    ("sec.gov:443" is sec.gov); a blog or forum sub-host is analysis even on a primary host (blog.opencorporates.com);
    an investor-relations / newsroom prefix makes a company's own record only on a company's own domain: a sub-host
    of at least 3 labels (4 under a second-level suffix such as co.nz), not on a social or analysis platform
    (investors.com, newsroom.co.nz and ir.substack.com are not a company's own pages)."""
    try:
        host = (urllib.parse.urlparse(str(url or '')).hostname or '').lower().removeprefix('www.')
    except ValueError:
        host = ''
    if not host:
        return 4
    on = lambda hs: any((host == h or host.endswith('.' + h) for h in hs))
    parts = host.split('.')
    if host.startswith(('blog.', 'forum.')) and (not host.endswith(('.gov', '.mil', '.int'))) and ('.gov.' not in host):
        return 3
    dotted = '.' + host
    own = host.startswith(_OWN_RECORD_PREFIXES) and (not on(_SOCIAL_HOSTS)) and (not on(_ANALYSIS_HOSTS)) and (len(parts) >= (4 if len(parts[-1]) == 2 and parts[-2] in ('co', 'com', 'org', 'net', 'ac') else 3))
    if host.endswith(('.gov', '.mil', '.int')) or '.gov.' in dotted or '.mil.' in dotted or on(_PRIMARY_HOSTS) or own or _is_own_newsroom(host):
        return 1
    if on(_SOCIAL_HOSTS):
        return 4
    if on(_ANALYSIS_HOSTS):
        return 3
    return 2

def _origin_key(originator: str, url: str) -> str:
    """Who a claim ultimately comes from: the originator the page names, else the page's own site."""
    name = re.sub('[\\W_]+', '', str(originator or '').lower())
    if name:
        return name
    labels = [p for p in _host(url).split('.') if p]
    return ''.join(labels[-2:-1] or labels[:1])
_OUTLET = "(?:[Tt]he\\s+)?(?:Bloomberg(?:\\s+News)?|Reuters|Associated\\s+Press|AP|AFP|Agence\\s+France-Presse|New\\s+York\\s+Times|NYT|Wall\\s+Street\\s+Journal|WSJ|Financial\\s+Times|FT|Washington\\s+Post|[Tt]he\\s+Information|CNBC|CNN|BBC|NBC(?:\\s+News)?|CBS(?:\\s+News)?|ABC(?:\\s+News)?|CBC|NPR|Nikkei(?:\\s+Asia)?|Channel\\s+NewsAsia|Lianhe\\s+Zaobao|Zaobao|South\\s+China\\s+Morning\\s+Post|SCMP|Caixin|Axios|Politico|Semafor|Guardian|Business\\s+Insider|Fortune|Forbes|Yonhap|Xinhua|Kyodo|DigiTimes|Digitimes|TechCrunch|The\\s+Verge|Verge|Tom's\\s+Hardware|Wccftech|Barron's|MarketWatch|Handelsblatt|Der\\s+Spiegel|Le\\s+Monde|Berlingske|ERR|Postimees|Ekstra\\s+Bladet|Politiken|Børsen|Jyllands-Posten|OCCRP|ICIJ|[A-Z][\\w&'.-]*(?:\\s+[A-Z][\\w&'.-]*){0,3}\\s+(?:News|Times|Journal|Post|Herald|Tribune|Telegraph|Gazette|Agency|Wire|Daily|Insider))(?![\\w-])"
_ORIGIN_SAYS = re.compile('\\b(?i:according\\s+to\\s+(?:an?\\s+)?(?:(?:new\\s+|recent\\s+)?report\\s+(?:by|from|in)\\s+)?)(?P<a>' + _OUTLET + ')|\\b(?i:citing\\s+(?:an?\\s+)?(?:(?:new\\s+|recent\\s+)?report\\s+(?:by|from|in)\\s+)?)(?P<b>' + _OUTLET + ')|\\b(?i:(?:first\\s+)?reported\\s+by|told|(?:in\\s+)?an\\s+interview\\s+with)\\s+(?P<c>' + _OUTLET + ')|(?P<d>' + _OUTLET + ")(?:'s?)?\\s+(?:first\\s+|previously\\s+|earlier\\s+|exclusively\\s+)?(?:reported|reports|said|says|wrote|revealed|disclosed|found|broke\\s+the\\s+news)\\b")
_ORIGIN_TIME_REF = re.compile('\\b(?:after|before|since|until|when|following|weeks?|days?|months?)\\s+$', re.I)
ORIGIN_WINDOW = (400, 250)
_SENT_END = re.compile('[.!?][\\"”’)]*(?:\\s*\\[\\d+\\])*\\s+(?=[A-Z0-9\\"“‘(\\[])|\\s(?=(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\\.?\\s\\d{1,2}:)')

def _origin_window(page: str, span: Tuple[int, int]) -> Tuple[int, int]:
    """... and never past the sentences that hold the quote."""
    lo = max(0, span[0] - ORIGIN_WINDOW[0])
    ends = [m.end() for m in _SENT_END.finditer(page, lo, span[0] + 40) if m.end() <= span[0]]
    lo = ends[-1] if ends else lo
    hi = min(len(page), span[1] + ORIGIN_WINDOW[1])
    m = _SENT_END.search(page, max(span[0], span[1] - 1), hi)
    return (lo, m.start() + 1 if m else hi)

def _quote_span(quote: str, page: str) -> Optional[Tuple[int, int]]:
    """Where the quote sits in the raw page text (spacing and case ignored; its first 60 characters if the whole
    quote is not found verbatim)."""
    words = re.findall('\\w+', quote or '')
    for n in (len(words), min(len(words), 10)):
        if n < 4:
            return None
        m = re.search('\\W+'.join((re.escape(w) for w in words[:n])), page or '', re.I)
        if m:
            return (m.start(), m.end() if n == len(words) else m.start() + len(quote))
    return None

def originator_from_text(page: str, quote: str) -> str:
    """The outlet the page itself names as the source of the quoted passage, near it: "Bloomberg reported", "according
    to Bloomberg", "X, citing Bloomberg", "Bloomberg said". The mention
    nearest the quote wins; "" when the page names none there. Used only when extraction left `originator` empty, so a
    republication counts as its origin (`_origin_key`), not as a second confirmation."""
    span = _quote_span(quote, page)
    if not span:
        return ''
    lo, hi = _origin_window(page, span)
    best, best_d = ('', None)
    for m in _ORIGIN_SAYS.finditer(page, lo, hi):
        name = next((g for g in m.groups() if g))
        if _ORIGIN_TIME_REF.search(page[max(0, m.start() - 20):m.start()]):
            continue
        d = 0 if span[0] <= m.start() < span[1] else min(abs(m.start() - span[1]), abs(span[0] - m.end()))
        if best_d is None or d < best_d:
            best, best_d = (re.sub('^[Tt]he\\s+|\\s+', lambda x: '' if x.group(0).strip() else ' ', name).strip(), d)
    return best

def _same_origin(a: str, b: str) -> bool:
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)))

def _norm(text: str) -> str:
    return re.sub('[\\W_]+', ' ', str(text or '').lower()).strip()

def quote_in_page(quote: str, page: str) -> bool:
    """True when the quote appears in the page text (case, spacing and punctuation ignored)."""
    q, p = (_norm(quote), _norm(page))
    if len(q) < 20:
        return False
    if q[-1].isascii() and q[-1].isalnum():
        return re.search(re.escape(q) + '(?![a-z0-9])', p) is not None
    return q in p
_PAGE_MARK = re.compile('^\\[Page (\\d+)\\]$', re.M)

def _bag_missing(quote: str, seen: str) -> int:
    """Words of the quote (with repeats) not in the seen text (with repeats)."""
    need = collections.Counter(_norm(quote).split())
    have = collections.Counter(_norm(seen).split())
    return sum((need - have).values())

def _nospace_in(q_ns: str, page: str) -> bool:
    """The space-free quote is in the space-free page and ends where a word of the page ends (a quote cut mid-word,
    "reviews ov", does not match "reviews over", as in quote_in_page)."""
    p = _norm(page)
    keep = [i for i, ch in enumerate(p) if ch != ' ']
    p_ns = ''.join((p[i] for i in keep))
    at = p_ns.find(q_ns)
    while at >= 0:
        end = keep[at + len(q_ns) - 1] + 1
        if end == len(p) or p[end] == ' ' or (not q_ns[-1].isalnum()):
            return True
        at = p_ns.find(q_ns, at + 1)
    return False

def _page_spans(full: str) -> Dict[int, Tuple[int, int]]:
    """Page number -> (start, end) of its "[Page n]" section in the layout text."""
    marks = [(int(m.group(1)), m.start()) for m in _PAGE_MARK.finditer(full or '')]
    return {n: (start, marks[i + 1][1] if i + 1 < len(marks) else len(full)) for i, (n, start) in enumerate(marks)}

def quote_anchor(quote: str, window: str, full: str='', alt_pages=()) -> Tuple[str, str]:
    """Where the quote is anchored: ("exact", window) when quote_in_page(quote, window): and a
    PDF's plain-mode pages, ("plain", page), ("nospace", page) or ("bag", page); ("", "") when nowhere.

    window is what the model read (the layout text cut at max_content_chars), full the uncut layout text with its
    "[Page n]" markers. A plain page counts only if the model read it: wholly inside the window (match exact or
    with all spaces removed, >= 40 chars), or the one page the cut falls in, where the quote (>= 8 words) must match
    that page's plain text and its words (with repeats) be in the part of the page the model read, missing at most
    max(1, 5%). Known edge (test): a sentence from the unread part whose words all occur above the cut passes (1 of
    33 on the bench PDFs); a quote from another page or document does not (0 of 466, 0 of 215).
    """
    if quote_in_page(quote, window):
        return ('exact', window)
    if not (alt_pages and full):
        return ('', '')
    cut = len(window)
    spans = _page_spans(full)
    q_ns = _norm(quote).replace(' ', '')
    q_words = len(_norm(quote).split())
    for n, text in alt_pages:
        if n not in spans or spans[n][0] >= cut:
            continue
        start, end = spans[n]
        if end <= cut:
            if quote_in_page(quote, text):
                return ('plain', text)
            if len(q_ns) >= 40 and _nospace_in(q_ns, text):
                return ('nospace', text)
        elif q_words >= 8 and len(q_ns) >= 40:
            if quote_in_page(quote, text) or _nospace_in(q_ns, text):
                if _bag_missing(quote, full[start:cut]) <= max(1, int(0.05 * q_words)):
                    return ('bag', text)
    return ('', '')

def _tokens(text: str) -> set:
    return {t for t in _norm(text).split() if len(t) > 2}

def _same_claim(a: str, b: str) -> bool:
    ta, tb = (_tokens(a), _tokens(b))
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.7
_SC2_NUM = re.compile('\\d[\\d,]*(?:\\.\\d+)?')

def _claim_numbers(text: str) -> Set[str]:
    """Numbers a claim states (digits and number words; month names are not numbers here), normalised as _nums."""
    out = set()
    for m in _SC2_NUM.findall(_fold(text)):
        n = re.sub('\\.0+$', '', m.replace(',', '').rstrip('.'))
        out.add(n.lstrip('0') or '0')
    return out | {_NUM_WORDS[w] for w in re.findall('[a-z]+', str(text or '').lower()) if w in _NUM_WORDS}

def _same_ledger_claim(a: str, b: str) -> bool:
    """Ledger dedup."""
    if not _same_claim(a, b):
        return False
    na, nb = (_claim_numbers(a), _claim_numbers(b))
    return not (na and nb) or na <= nb or nb <= na

def _host(url: str) -> str:
    return (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')
CLAIM_PROMPT = 'You extract checkable claims from ONE web page for an investigation.\n\nSub-question: {subq}\n\nReturn ONLY JSON: {{"claims": [{{"claim": "one factual statement", "subject": "who or what it is about",\n"quote": "an exact sentence copied from the page", "date": "the date the claim refers to, as YYYY-MM-DD or YYYY-MM or YYYY",\n"status": "documented | reported | alleged | disputed", "attribution": "who says it, or empty",\n"originator": "the outlet, agency, filing or person the page says first reported it (for example \'citing X\', \'according to X\', \'X reported\'), or empty when this page is the original"}}]}}\nRules: dates: write a date only when the page gives it or it follows from a date stated on the page (the\narticle\'s own date plus "yesterday" or "on Thursday" gives a full date; write that date). If a day or period cannot\nbe resolved to a year from the page, leave the date empty and never guess a year. Copy the quote exactly from\nthe page, never rephrase it. Every name, number, date and ranking the claim states must be in its quote: for an\nitem of a list or a row of a table, state only what the item or row itself says. At most 8 claims, only those that bear on the\nsub-question. Use "alleged" when the page attributes the claim to an accuser, a lawsuit, a prosecutor or an\nanonymous source, "reported" when an outlet states it without showing a document, "documented" only when the page\nis itself the record or reproduces it, "disputed" when the page says it is contested. A stock-analysis, marketing\nor promotional page is never "documented" for what a third-party company sells or does: use "reported". No opinions\nof your own.'
_RULE_DISPOSITION = 'Rule for decisions: when the page reports a court, prosecutor, regulator or agency decision, state its outcome (granted, denied, rejected, dismissed, settled, fined or acquitted, with the deciding body and any amount) as a claim of its own, not only its reasoning.'
_RULE_MILESTONES = 'Rule for primary records: this page is a primary record. If it is a court, prosecutor, regulator or agency record of a case, also extract each distinct dated milestone of the case (a charge, plea, ruling, order, grounding or return to service, settlement or fine), each as its own claim with its date, even when it bears on a neighbouring question rather than this sub-question.'

def claim_prompt(subq: str, tier: int=2, outcomes: bool=False) -> str:
    """CLAIM_PROMPT for one page. `outcomes` (Config.outcome_rules) adds the rule for decisions, and on a primary record
    the one for dated milestones."""
    prompt = CLAIM_PROMPT.format(subq=subq)
    return prompt + '\n' + _RULE_DISPOSITION + ('\n' + _RULE_MILESTONES if tier == 1 else '') if outcomes else prompt


# The quote by line numbers. The date is asked as the day the event itself happened, empty when the lines give only the day it was announced or published.
_LINE_FORM = ('Return ONLY JSON on one line, without spaces or line breaks between entries: {"claims": [{"l": [the number of the line of the page that '
              'states it, or of two lines next to each other], "claim": "one factual statement", "subject": "who or what it is about", '
              '"date": "the day the event itself happened, as YYYY-MM-DD or YYYY-MM or YYYY; empty when the lines give only the day it was announced, '
              'filed, published or reported", '
              '"status": "documented | reported | alleged | disputed", "attribution": "who says it, or empty", '
              '"originator": "the outlet, agency, filing or person the page says first reported it (for example \'citing X\', \'according to X\', '
              '\'X reported\'), or empty when this page is the original"}]}\n'
              'The page is given as numbered lines: [n] text.\n')
LINE_CHARS = 200          # a line is at most this long, and a claim cites one or two: the quote fits what a claim stores


def page_lines(text: str) -> List[str]:
    """The page as the lines the model cites by number: paragraphs at blank lines, their spaces collapsed. One longer than
    LINE_CHARS is split at its own line breaks (the rows of a table), then after a full stop before a capital or a figure,
    and what is still longer is cut at a space: a quote of two lines never outgrows what a claim stores."""
    out: List[str] = []
    for para in re.split(r"\n\s*\n", text or ""):
        flat = " ".join(para.split())
        if len(flat) <= LINE_CHARS:
            out += [flat] * bool(flat)
            continue
        for row in para.split("\n"):
            for s in re.split(r"(?<=[.!?…»”\"])\s+(?=[A-ZÀ-Ý0-9\"“«(\[])", " ".join(row.split())):
                while len(s) > LINE_CHARS:
                    cut = s.rfind(" ", 0, LINE_CHARS + 1)
                    cut = cut if cut > 0 else LINE_CHARS
                    out.append(s[:cut])
                    s = s[cut:].lstrip()
                out += [s] * bool(s)
    return out


def line_prompt(prompt: str) -> str:
    """The same extraction rules, asking for the numbers of the lines that state a claim instead of a copied quote."""
    a, b = prompt.index("Return ONLY JSON:"), prompt.index("Rules: dates:")
    rest = prompt[b:]
    for old, new in (("Copy the quote exactly from\nthe page, never rephrase it. ", ""), ("must be in its quote", "must be in its lines")):
        assert old in rest, old               # the extraction prompt changed: this text must change with it
        rest = rest.replace(old, new)
    return prompt[:a] + _LINE_FORM + rest


def line_schema(most: int, wide: bool = False) -> dict:
    item = {"l": {"type": "array", "items": {"type": "integer"}, "minItems": 1, "maxItems": 2}, "claim": {"type": "string"},
            "subject": {"type": "string"}, "date": {"type": "string"},
            "status": {"type": "string", "enum": ["documented", "reported", "alleged", "disputed"]}, "attribution": {"type": "string"},
            "originator": {"type": "string"}, **({"question": {"type": "integer"}} if wide else {})}
    return {"type": "object", "additionalProperties": False, "required": ["claims"], "properties": {"claims": {
        "type": "array", "maxItems": most, "items": {"type": "object", "properties": item, "required": list(item), "additionalProperties": False}}}}


def quotes_from_lines(data, lines: List[str]) -> Dict[str, int]:
    """Gives each claim of a line reply its quote: the first line it names and the next one if it names that too (two lines
    apart on the page are no quote). Returns the counts: claims that named no line of the page (their quote stays empty, so
    the claim rules drop them), and claims whose second line was not next to the first."""
    off = apart = 0
    for c in (data.get("claims") or []) if isinstance(data, dict) else []:
        if isinstance(c, dict):
            numbers = c.pop("l", None)
            ls = sorted({k for k in (numbers if isinstance(numbers, list) else []) if isinstance(k, int) and not isinstance(k, bool) and 1 <= k <= len(lines)})
            off += not ls
            apart += len(ls) > 1 and ls[1] != ls[0] + 1
            c["quote"] = " ".join(lines[k - 1] for k in ls[:2] if k - ls[0] < 2)
    return {k: n for k, n in (("line_numbers_off_page", off), ("line_numbers_apart", apart)) if n}


OFFICIAL_CLAIMS = 12
OFFICIAL_TOKENS = 3072
OFFICIAL_TIMEOUT = 150.0         # seconds: half as many claims again, with other pages being read beside it
_EIGHT = "At most 8 claims, only those that bear on the\nsub-question."
_WIDER = ("At most {n} claims, only those that bear on the\nsub-question or on one of these questions of the same investigation:\n{questions}\n"
          "Give each claim one more field, \"question\": the number of the question it answers best, 0 for the sub-question.\n"
          "Tell first what was decided, ordered, paid, lost, granted or found, and by whom, with its figures; a claim states the main\n"
          "point of its quote, never only its opening clause.")


def official_prompt(subq: str, questions, outcomes: bool = False) -> str:
    """`questions`: the run's others, shown as 1, 2...; 0 is the question the page is read for. The prompt for an official record: it is read once, so it is read for all of the run's questions."""
    prompt = claim_prompt(subq, 1, outcomes)
    assert _EIGHT in prompt
    return prompt.replace(_EIGHT, _WIDER.format(n=OFFICIAL_CLAIMS, questions="\n".join(f"{n}. {q}" for n, q in enumerate(questions, 1))), 1)


SUPPORT_PROMPT = """A claim in English was written from a quote that may be in another language. Decide whether EVERYTHING the
claim states is stated in the quote: what happened; its stage (alleged, investigated, charged, convicted, acquitted,
final); who says it; any cause or motive; every name, organisation, office, place, number and date. A term translated
or spelled another way counts as stated. Anything the claim states that the quote does not state makes it unsupported,
even if it is true or likely.
Return ONLY JSON: {{"supported": true or false, "unsupported": ["each thing the quote does not state"]}}

QUOTE: {quote}
CLAIM: {claim}"""
_NUM = re.compile('\\d[\\d,]*(?:\\.\\d+)?')
_MONTHS = {m: i + 1 for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'))}
_MONTH_RE = re.compile('\\b(' + '|'.join(list(_MONTHS) + [m[:3] for m in _MONTHS if m != 'may']) + ')\\b\\.?', re.I)

def _nums(text: str) -> Set[str]:
    """Numbers in a text, normalised (no thousands commas, no leading zeros); month names count as their number."""
    out = {str(_MONTHS[next((k for k in _MONTHS if k.startswith(m.group(1).lower()[:3])))]) for m in _MONTH_RE.finditer(text)}
    for m in _NUM.findall(text):
        n = m.replace(',', '').rstrip('.')
        n = re.sub('\\.0+$', '', n)
        out.add(n.lstrip('0') or '0')
    return out
_NAME_STOP = {'the', 'a', 'an', 'and', 'of', 'in', 'on', 'for', 'to', 'its', 'his', 'her', 'their', 'as', 'at', 'by', 'with', 'from', 'is', 'was', 'it', 'this', 'that', 'these', 'those', 'inc', 'corp', 'corporation', 'ltd', 'co', 'company', 'mr', 'mrs', 'ms', 'dr', 'holdings', 'group', 'plc', 'llc', 'limited', 'gmbh', 'ag', 'sa', 'nv', 'bv', 'se'} | set(_MONTHS) | {m[:3] for m in _MONTHS} | {'sept'}
_ABBR = {'ceo': 'chief executive officer', 'cfo': 'chief financial officer', 'coo': 'chief operating officer', 'us': 'united states', 'u.s': 'united states', 'uk': 'united kingdom', 'eu': 'european union', 'sec': 'securities and exchange commission', 'doj': 'department of justice'}
_RANK = re.compile('(?:\\b(?:the|its|their|a|an)\\s+(top)\\b|\\b(top)(?=\\s+(?:\\d|(?:three|four|five|ten|twenty|fifty|hundred)\\b))|\\b(largest|biggest|first|second|third|fourth|fifth|leading|only|sole)\\b(?!\\s+(?:quarter|half|time|round|phase|stage|tranche|day|week|month|year)s?\\b))', re.I)
_QUALIFIER = {'north', 'south', 'east', 'west', 'northern', 'southern', 'eastern', 'western', 'central', 'upper', 'lower', 'new', 'greater'}
_INFLECT = ('s', 'es', 'n', 'an', 'ns', 'ian', 'ese', 'y', 'i', 'ic')
_ROLE = {'ceo', 'cfo', 'coo', 'cto', 'chair', 'chairman', 'chairwoman', 'president', 'director', 'founder', 'chief', 'executive', 'officer', 'minister', 'secretary', 'senator', 'governor', 'commissioner', 'spokesperson'}
_NUM_WORDS = {w: str(i) for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split())}

def _fold(text: str) -> str:
    """Accents off ("Générale" -> "Generale"), so a claim and its quote compare across spellings."""
    return ''.join((ch for ch in unicodedata.normalize('NFKD', str(text or '')) if not unicodedata.combining(ch)))
_THOUSANDS_DOT = re.compile('(?<!\\$)(?<!£)(?<!\\bUSD)(?<!\\bGBP)(?<!\\bUSD )(?<!\\bGBP )(?<!\\$ )(?<!£ )(?<![\\d.])(\\d{1,3}(?:\\.\\d{3})+)(?![\\d.])(?!\\s*(?:%|per\\s*cent\\b|percent\\b|(?:million|billion|trillion|thousand|bn|mn|m|k)\\b))', re.I)

def _num_forms(text: str) -> Set[str]:
    """Every way a number in the evidence may be written in a claim: as given, its digit runs ("19.09.2018" -> 19, 9,
    2018), a decimal comma ("1,5" -> 1.5), trailing zeros dropped ("8.50" -> 8.5), fiscal years ("FY25" -> 2025) and
    number words ("two" -> 2)."""
    t = _fold(text)
    out = _nums(t) | _nums(re.sub('(\\d),(\\d{1,2})\\b', '\\1.\\2', t))
    out |= {d.lstrip('0') or '0' for d in re.findall('\\d+', t)}
    out |= {'20' + y for y in re.findall("\\b(?:FY|Q[1-4]\\s*|')(\\d{2})\\b", t, re.I)}
    out |= {_NUM_WORDS[w] for w in re.findall('[a-z]+', t.lower()) if w in _NUM_WORDS}
    out |= {m.group(1).replace('.', '') for m in _THOUSANDS_DOT.finditer(t)}
    return {_trim(n) for n in out}

def _trim(n: str) -> str:
    return re.sub('(\\.\\d*?)0+$', '\\1', n).rstrip('.') if '.' in n else n

def _word_in(tok: str, words: Set[str]) -> bool:
    """A name word is in the evidence as written or as a close form: "Estonian"/"Estonia", "Banks"/"Bank"."""
    if tok in words:
        return True
    if len(tok) < 4:
        return False
    for w in words:
        short, long_ = (tok, w) if len(tok) <= len(w) else (w, tok)
        if len(short) >= 4 and long_.startswith(short) and (long_[len(short):] in _INFLECT):
            return True
    return False

def _role_on(word: str, page_words: Set[str], page_text: str) -> bool:
    """A title the page gives, as written or spelled out ("CEO": "chief executive officer", or "chief executive")."""
    full = _norm(_ABBR.get(word.lower(), ''))
    return _norm(word) in page_words or (bool(full) and (f' {full} ' in page_text or f" {re.sub(' officer$', '', full)} " in page_text))

def _initials_in(word: str, ctx: str) -> bool:
    """An acronym ("EVP", "RSUs") whose letters start consecutive words of the context ("Executive Vice President")."""
    if not re.fullmatch('[A-Z]{2,6}s?', word):
        return False
    letters = (word[:-1] if word.endswith('s') and len(word) > 2 else word).lower()
    toks = [t for t in _norm(ctx).split() if t not in ('and', 'of', 'the', 'for')]
    n = len(letters)
    return any((''.join((t[0] for t in toks[i:i + n])) == letters for i in range(len(toks) - n + 1)))
_CAPS_ABBR = (('\\bU\\.?S\\.?(?:A\\.?)?(?![A-Za-z])', 'united states america'), ('\\bU\\.?K\\.?(?![A-Za-z])', 'united kingdom'), ('\\bE\\.?U\\.?(?![A-Za-z])', 'european union'))
_CONNECT = {'of', 'and', 'for', 'the', 'on', 'in'}

def _acronyms(ctx: str) -> Set[str]:
    """Acronyms the evidence uses ("MCAS", "AOA", "RSUs"), as lower-case letters; a plural "s" is dropped too."""
    out: Set[str] = set()
    for a in re.findall('\\b[A-Z][A-Za-z&]*[A-Z]s?\\b', ctx):
        low = re.sub('[^a-z]', '', a.lower())
        out |= {low, low[:-1] if a.endswith('s') else low}
    return {a for a in out if len(a) >= 3}

def _spelled_out(claim: str, ctx: str, pn: str) -> List[Tuple[int, int]]:
    """Spans of the claim that spell out an acronym the evidence uses ("Technical Advisory Board" for "TAB",
    "Angle-of-Attack" for "AOA"). Only when the page itself has the spelled-out words, so the expansion is the page's."""
    acr = _acronyms(ctx)
    if not acr or not pn:
        return []
    toks = [(m.start(), m.end(), m.group(0)) for m in re.finditer("[A-Za-z][\\w'’]*", claim)]
    spans: List[Tuple[int, int]] = []
    for i in range(len(toks)):
        if not toks[i][2][0].isupper():
            continue
        for j in range(len(toks) - 1, i, -1):
            win = toks[i:j + 1]
            if not win[-1][2][0].isupper() or any((not t[2][0].isupper() and t[2].lower() not in _CONNECT for t in win)):
                continue
            sig = ''.join((t[2][0] for t in win if t[2].lower() not in _CONNECT)).lower()
            allw = ''.join((t[2][0] for t in win)).lower()
            if (sig in acr or allw in acr) and f" {_norm(' '.join((t[2] for t in win)))} " in pn:
                spans.append((toks[i][0], toks[j][1]))
                break
    return spans

def _self_names(quote_words: Set[str], page: str) -> Set[str]:
    """The filer's own name words ("The Boeing Company") when the quote speaks of it as "we", "the Company" or "the
    registrant": the page gives the name on its cover ("(Exact name of registrant ...)") or defines the short forms."""
    if not quote_words & {'we', 'our', 'us', 'company', 'registrant', 'registrants'}:
        return set()
    names = [m.group(1) for m in re.finditer("((?:[A-Z][\\w&.,'’-]*\\s+){0,5}[A-Z][\\w&.,'’-]*)\\s*\\(Exact name of registrant", page)]
    names += [m.group(1) for m in re.finditer('((?:[A-Z][\\w&.\'’-]*\\s+){0,5}(?:Inc\\.?|Corp\\.?|Corporation|Company|Co\\.|Ltd\\.?|LLC|plc|PLC|N\\.V\\.|AG|S\\.A\\.))[^()]{0,120}\\([^)]{0,80}[“\\"](?:we|us|our|the Company|Company|registrant)', page)]
    return {w for n in names[:3] for w in _norm(n).split()}
_KB_CONTRAST = re.compile('\\b(?:but|however|although|though|yet|while|whereas|despite|nevertheless|nonetheless|still)\\b', re.I)
_KB_TAIL = re.compile('(?:[,;]|\\s[–—-])\\s*(but|however|although)\\b,?\\s+(.+)$', re.I | re.S)
_KB_LEAD = re.compile('^\\s*(although)\\s+([^,]{8,}),\\s+(.+)$', re.I | re.S)
_KB_MAX = 300

def keep_but_clause(claim: str, quote: str) -> str:
    """The claim with its quote's contrast clause appended, or "" when there is nothing to add (see _KB_TAIL)."""
    if _KB_CONTRAST.search(claim):
        return ''
    q = str(quote or '').strip()
    m = _KB_TAIL.search(q)
    if m:
        word, clause, main = (m.group(1).lower(), m.group(2), q[:m.start()])
    else:
        m = _KB_LEAD.match(q)
        if not m:
            return ''
        word, clause, main = ('although', m.group(2), m.group(3))
    clause = re.split('(?<=[.!?])\\s+(?=[A-Z])', clause)[0].strip().rstrip(' .;,')
    tc, tm, tk = (_tokens(clause), _tokens(main), _tokens(claim))
    if not tc or not tk or len(clause) > _KB_MAX or (len(tc & tk) / len(tc) >= 0.5):
        return ''
    if len(tm & tk) / len(tk) < 0.3:
        return ''
    return f"{claim.strip().rstrip(' .')}, {word} {clause}."
_KH_CLAIM = re.compile('\\b(?:alleg\\w*|suspect\\w*|reported(?:ly)?|reporting|reports?|accus\\w*|purport\\w*|may|might|possibl\\w*|potential\\w*|whether|rumou?r\\w*|unconfirmed|unverified)\\b', re.I)
_KH_CUE = re.compile('\\b(?P<cue>(?:as )?alleged(?:ly)?|suspected(?: of)?|reportedly|accused of|purportedly|(?:may|might) have|(?P<rep>(?:(?:recent|news|media|press) )?(?:reports?|reporting) that))[\\s,]+', re.I)
_KH_REPORT_NOUN = re.compile('\\b(?:recent|news|media|press|of|on|amid|after|following|to)\\s+$', re.I)
_KH_END = re.compile('[;,]|(?<!\\bMr)(?<!\\bMs)(?<!\\bDr)(?<!\\bMrs)(?<!\\bSt)(?<!\\b[A-Z])\\.(?=\\s|$)')
_KH_STOP = {'that', 'this', 'with', 'from', 'have', 'been', 'were', 'which', 'their', 'there', 'about', 'into', 'also', 'they', 'them', 'than', 'then', 'when', 'what', 'will', 'would', 'could', 'should', 'being', 'after'}
_KH_MAX = 200

def _kh_words(text: str) -> Set[str]:
    return {t for t in _norm(text).split() if len(t) > 3 and t not in _KH_STOP}

def keep_hedge_clause(claim: str, quote: str) -> Tuple[str, str]:
    """(claim with the quote's hedged words appended, lowered status "reported" or "alleged"), or ("", "") when the
    claim keeps its hedge, the quote has none, or the hedge governs something the claim does not state."""
    if _KH_CLAIM.search(claim or ''):
        return ('', '')
    q = ' '.join(str(quote or '').split())
    for m in _KH_CUE.finditer(q):
        if m.group('rep') and (not re.match('(?i)(?:recent|news|media|press) ', m.group('rep'))) and (not _KH_REPORT_NOUN.search(q[:m.start()])):
            continue
        rest = q[m.end():]
        end = _KH_END.search(rest)
        gov = rest[:end.start()] if end else rest
        tg, tk = (_kh_words(gov), _kh_words(claim))
        if len(tg) < 3 or len(tg & tk) / len(tg) < 0.5:
            continue
        cue = m.group('cue').strip()
        words = f"{cue}{(',' if q[m.end('cue'):m.end()].strip() == ',' else '')} {gov.strip().rstrip(' ,')}"
        if len(words) > _KH_MAX:
            words = words[:_KH_MAX].rsplit(' ', 1)[0] + ' ...'
        kind = 'alleged' if re.match('(?i)(?:as )?alleg|suspect|accus|purport', cue) else 'reported'
        return (f'''{claim.strip().rstrip(' .')} (the source's words: "{words}").''', kind)
    return ('', '')
_DOC_WORDS = {'indictment', 'indictments', 'complaint', 'plea', 'judgment', 'judgement', 'verdict', 'conviction', 'lawsuit', 'affidavit', 'subpoena', 'settlement'}

def clean_attribution(attribution: str, page: str) -> str:
    """The attribution without a legal-document word its page never uses ("United States District Court (Indictment)"
    on a page headed INFORMATION -> "United States District Court"). Other words are left as the model gave them."""
    pw = set(_norm(page).split())
    out = re.sub('[A-Za-z]+', lambda m: '' if m.group(0).lower() in _DOC_WORDS and m.group(0).lower() not in pw else m.group(0), str(attribution or ''))
    out = re.sub('\\(\\s*\\)|\\[\\s*\\]', '', out)
    out = re.sub('\\(\\s+', '(', re.sub('\\s+([,.;)])', '\\1', re.sub('\\s{2,}', ' ', out)))
    return out.strip(' ,;:-')
_ANAPHOR = re.compile('\\b(?:he|she|him|his|her|hers|they|them|their|theirs|its|this|these|those)\\b', re.I)
_QUOTE_ACRONYM = re.compile('\\b[A-Z]{2,}s?\\b')
NAME_WINDOW_MAX = 600

def _name_window(quote: str, page: str) -> Set[str]:
    """The words of the page's sentence before and after the quote's own sentences, when the quote needs them."""
    acronyms = [a for a in _QUOTE_ACRONYM.findall(quote) if a.lower().rstrip('s') not in _ROLE]
    if not (_ANAPHOR.search(quote) or acronyms):
        return set()
    span = _quote_span(quote, page)
    if not span:
        return set()
    lo0 = max(0, span[0] - NAME_WINDOW_MAX)
    ends = [m.end() for m in _SENT_END.finditer(page, lo0, span[0] + 1) if m.end() <= span[0]]
    lo = ends[-2] if len(ends) >= 2 else lo0
    hi0 = min(len(page), span[1] + NAME_WINDOW_MAX)
    after = [m.start() + 1 for m in _SENT_END.finditer(page, max(span[0], span[1] - 1), hi0)]
    hi = after[1] if len(after) >= 2 else hi0
    return set(_norm(page[lo:hi]).split())

def claim_gap(claim: str, quote: str, title: str='', subject: str='', date: str='', attribution: str='', page: str='', use_forms: Optional[bool]=None) -> List[str]:
    """What a claim states that its evidence does not: names (capitalised words after the first), numbers
    and dates, and rank words ("top", "second", "only") must appear in the quote, the page title, the claim's subject,
    date or attribution. Empty
    when the claim stays within its evidence; never judges paraphrase."""
    claim, quote, title = (_fold(claim), _fold(quote), _fold(title))
    skip: List[Tuple[int, int]] = []
    pw: Set[str] = set()
    pn = ''
    if page:
        pw = set(_norm(_fold(page)).split())
        pn = f' {_norm(_fold(page))} '
        q_words = set(_norm(quote + ' ' + title).split())
        follows = {(_norm(a), _norm(b)) for a, b in re.findall('\\b([A-Z][\\w]*)\\s+([A-Z][\\w]*)', quote)}
        for run in re.finditer('\\b[A-Z][\\w\'’.-]*(?:\\s+(?:[A-Z][\\w\'’.-]*|[“\\"‘][A-Z]\\w*[”\\"’]))+', claim):
            toks = [(t.start(), t.end(), _norm(re.sub("['’]s$", '', t.group(0)))) for t in re.finditer('\\S+', run.group(0))]
            for j, (_, _, quoted) in enumerate(toks):
                if quoted not in q_words or quoted in _NAME_STOP:
                    continue
                done = False
                for i in range(j + 1):
                    for k in range(len(toks) - 1, j - 1, -1):
                        if i == j == k or any((t[2] in _QUALIFIER for t in toks[i:j] + toks[j + 1:k + 1])):
                            continue
                        if k > j and any((a == quoted and b != toks[j + 1][2] for a, b in follows)):
                            continue
                        if f" {' '.join((t[2] for t in toks[i:k + 1]))} " in pn:
                            skip.append((run.start() + toks[i][0], run.start() + toks[k][1]))
                            done = True
                            break
                    if done:
                        break
        subject = subject if set(_norm(_fold(subject)).split()) <= pw else ''
        attribution = attribution if set(_norm(_fold(attribution)).split()) <= pw else ''
    ctx = ' '.join([quote, title, _fold(subject), date, _fold(attribution)])
    words = set(_norm(ctx).split())
    if page:
        words |= _self_names(set(_norm(quote).split()), _fold(page))
        skip += _spelled_out(claim, ctx, pn)
    for short, full in _ABBR.items():
        if len(short) >= 3 and '.' not in short and (short in words):
            words |= set(_norm(full).split())
    for pat, full in _CAPS_ABBR:
        if re.search(pat, f'{quote} {title}'):
            words |= set(full.split())
    name_words = words
    if page:
        name_words = words | _name_window(quote, _fold(page))
    gap = []
    for m in re.finditer("\\b[A-Z][\\w&'’.-]*", claim):
        w = re.sub("['’]s$", '', m.group(0)).strip(".'’-")
        if m.start() == 0 or not w or w.lower() in _NAME_STOP or any((a <= m.start() < b for a, b in skip)):
            continue
        if w.lower() in _ROLE and re.match('\\s+[A-Z][a-z]', claim[m.end():]) and (not page or _role_on(w, pw, pn)):
            continue
        forms = [w, _ABBR.get(w.lower().rstrip('.'), '')]
        if not any((f and all((_word_in(t, name_words) for t in _norm(f).split())) for f in forms)) and (not _initials_in(w, ctx)):
            gap.append(w)
    if True if use_forms is None else use_forms:
        claim_n, ctx_n = (_SPACE_NUM.sub(_join_digits, claim), _SPACE_NUM.sub(_join_digits, ctx))
        gap = [w for w in gap if not _derived_in(w, words)]
        gap = _us_covered(gap, quote, page)
    else:
        claim_n, ctx_n = (claim, ctx)
    gap += sorted({_trim(n) for n in _nums(claim_n)} - _num_forms(ctx_n) - {'0'}, key=lambda n: (len(n), n))
    rank_words = words | set(_norm(quote + ' ' + title).split())
    gap += [w.lower() for g in _RANK.findall(claim) for w in g if w and w.lower() not in rank_words]
    return list(dict.fromkeys(gap))
_SPACE_NUM = re.compile('(?<![\\d.,])\\d{1,3}(?:[ \\u00a0\\u202f]\\d{3})+(?![\\d.,])')

def _join_digits(m: 're.Match') -> str:
    return re.sub('\\D', '', m.group(0))
_DERIV = {'chair': ('chair', 'chairs', 'chaired', 'chairing', 'chairman', 'chairwoman', 'chairperson'), 'lead': ('lead', 'leads', 'led', 'leading', 'leader'), 'head': ('head', 'heads', 'headed', 'heading'), 'own': ('own', 'owns', 'owned', 'owner'), 'found': ('found', 'founds', 'founded', 'founder'), 'direct': ('direct', 'directs', 'directed', 'directing', 'director')}
_DERIV_OF = {f: k for k, forms in _DERIV.items() for f in forms}

def _derived_in(word: str, words: Set[str]) -> bool:
    fam = _DERIV_OF.get(word.lower())
    return bool(fam) and any((f in words for f in _DERIV[fam]))
_US_ONLY = re.compile('\\b(?:FBI|OFAC)\\b')
_US_BODY = re.compile('\\b(?:DOJ|DoJ|SEC|Treasury|Department of Justice|Justice Department)\\b')
_US_ON_PAGE = re.compile('\\bU\\.S\\.|\\bUS\\b|\\bUnited States\\b')

def _us_covered(gap: List[str], quote: str, page: str) -> List[str]:
    """A missing "US"/"U.S."/"United States" is supported by a US-only body in the quote (FBI, OFAC), or by a body
    that exists elsewhere too (DoJ, SEC, Treasury) when the page itself says U.S./US/United States."""
    us = {'US', 'U.S', 'U.S.', 'United', 'States'}
    if not any((g in us for g in gap)):
        return gap
    if _US_ONLY.search(quote) or (_US_BODY.search(quote) and _US_ON_PAGE.search(page or '')):
        return [g for g in gap if g not in us]
    return gap
_OPENS_ON_REFERENT = re.compile('^\\W*(?:he|she|they|it|this|that|these|those|his|her|their|its|the (?:defendant|company|bank|board|firm|group|court|agency|committee))\\b', re.I)
_SENT_START = re.compile('(?:[.!?][\\"”’)]?\\s+|\\n\\s*\\n)')

def _back_text(quote: str, anchored: str, page, window: str='') -> str:
    """The text a quote may be extended over. A PDF's layout text interleaves columns, so the line above a quote can
    belong to the other column: on a PDF, only a plain-mode page the model read whole (its layout
    section ends within the window, as in quote_anchor) that holds the quote; none when there is no such page. Other
    pages: the text the quote was anchored on."""
    alt = getattr(page, 'alt_pages', ()) or ()
    if alt:
        q_ns = _norm(quote).replace(' ', '')
        spans, cut = (_page_spans(getattr(page, 'content', '') or ''), len(window))
        for n, text in alt:
            if n not in spans or spans[n][1] > cut:
                continue
            if quote_in_page(quote, text) or (len(q_ns) >= 40 and _nospace_in(q_ns, text)):
                return text
        return ''
    if _PAGE_MARK.search(anchored or ''):
        return ''
    return anchored

def extend_quote_back(quote: str, page: str, sentences: int=2, limit: int=400) -> List[str]:
    """Longer forms of the quote, nearest first: the quote plus 1..sentences preceding sentences, as on the page
    (whitespace collapsed), each at most limit characters. Empty when the quote does not open on a referent or is not
    found verbatim (tokens in order) on the page."""
    if not _OPENS_ON_REFERENT.match(quote) or not page:
        return []
    toks = re.findall('\\w+', quote)
    if len(toks) < 3:
        return []
    m = re.search('\\W+'.join((re.escape(t) for t in toks)), page, re.I)
    if not m:
        return []
    end = m.end()
    trail = re.search('\\W*$', quote).group(0).strip()
    if trail and page[end:end + len(trail)] == trail:
        end += len(trail)
    starts = [0] + [x.end() for x in _SENT_START.finditer(page, 0, m.start())]
    before = [st for st in starts if st < m.start()]
    out = []
    for st in reversed(before[-sentences:] if len(before) >= sentences else before):
        text = re.sub('\\s+', ' ', page[st:end]).strip()
        if len(text) > limit:
            break
        if text != re.sub('\\s+', ' ', page[m.start():end]).strip():
            out.append(text)
    return out
_YEAR = re.compile('(?<!\\d)(?:19|20)\\d{2}(?!\\d)')
_RELATIVE_YEAR = re.compile('\\b(?:last|previous|past|prior|next|coming|following|that) (?:year|decade|fiscal)\\b|\\byears? (?:ago|earlier|later|before|after)\\b|\\bfiscal\\b|\\bFY\\s?\\d', re.I)
_NEAR_TIME = re.compile('\\b(?:on |last |this |next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\\b|\\b(?:earlier|later) this (?:week|month)\\b|\\bthis (?:week|month)\\b|\\b(?:yesterday|today|tonight)\\b|\\blast (?:week|month|night)\\b', re.I)

def _url_years(url: str) -> Set[str]:
    """Years in a page address's path that read as its publication date."""
    path = urllib.parse.urlparse(str(url or '')).path
    return set(re.findall('(?<![\\d])((?:19|20)\\d{2})(?:[/_-](?:0?[1-9]|1[0-2])(?:[/_-]|$)|(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\\d|3[01])(?!\\d))', path))

def page_year_note(date: str, quote: str, title: str, url: str, page: str='') -> str:
    """Date sanity check, flag only: a claim's date whose year differs from every year its source gives
    (the page title, the date in its address, and the page text when there is one), when the quote states no year. With the page text (at extraction) the year must be nowhere on the page; without it (old ledgers) only a quote that
    dates from the day of publication (_NEAR_TIME) is judged. Returns a short note, or "" when nothing is wrong
    or nothing can be said."""
    y = (date or '')[:4]
    if not _YEAR.fullmatch(y) or _YEAR.search(quote or '') or _RELATIVE_YEAR.search(quote or ''):
        return ''
    if not page and (not _NEAR_TIME.search(quote or '')):
        return ''
    where = {'title': set(_YEAR.findall(title or '')), 'address': _url_years(url), 'text': set(_YEAR.findall(page or ''))}
    given = set().union(*where.values())
    if not given or y in given:
        return ''
    return f"dated {y}, a year its source does not give; its {' and '.join((k for k, v in where.items() if v))} give{('s' if sum((bool(v) for v in where.values())) == 1 else '')} {', '.join(sorted(given)[-3:])}"


_MONTH = '(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)'
_QUOTE_DATE = re.compile('(?<!\\d)(?:19|20)\\d{2}(?!\\d)|\\b' + _MONTH + '\\b\\.?\\s+\\d{1,2}\\b|\\b\\d{1,2}\\s+' + _MONTH + '\\b|'
                         '\\b(?:january|february|march|april|june|july|august|september|october|november|december)\\b|'
                         '(?<!\\d)\\d{1,2}/\\d{1,2}(?:/\\d{2,4})?(?!\\d)', re.I)


_VAGUE_PAST = re.compile('\\b(?:recent(?:ly)?|lately|previously|formerly|to date|in the past|'
                         'over (?:the )?(?:past|last) (?:few )?(?:days?|weeks?|months?|years?)|in (?:the )?(?:past|last|recent|coming) (?:few )?(?:days?|weeks?|months?|years?)|'
                         '(?:a few|several|some|many|a couple of) (?:days|weeks|months|years) ago|for (?:years|months|weeks|decades)|has (?:long|already)|have (?:long|already))\\b', re.I)

_RELATIVE_CLAUSE = re.compile(r',\s*(?:who|which|whose)\b[^,]*,', re.I)


def _same_time(a: str, b: str) -> bool:
    n = min(len(a), len(b))
    return bool(a and b) and a[:n] == b[:n]


def bound_dates(ledger: list, page_dates: Optional[Dict[str, str]] = None) -> Tuple[list, int]:
    """(the ledger with each date its quote does not carry told as a bound, how many changed). A date the quote gives,
    or that a near time resolves ("on Thursday", "last year"), stays a point. One that only repeats the day its page was
    published becomes "by DAY": the page says it happened by then, not that day. One the quote places vaguely before ("recently", "in recent weeks") becomes "before DAY". The extraction's
    date is kept in the date note. Any other date (from elsewhere on the page) stays as it is."""
    out, n = [], 0
    for c in ledger:
        d = (c.date or "").strip()
        page = str((page_dates or {}).get(c.url) or "")[:10]
        q = c.quote or ""
        if not re.fullmatch(r"\d{4}(?:-\d\d(?:-\d\d)?)?", d) or _QUOTE_DATE.search(q) or _NEAR_TIME.search(q) or _RELATIVE_YEAR.search(q):
            out.append(c)
            continue
        vague = bool(_VAGUE_PAST.search(_RELATIVE_CLAUSE.sub(" ", q)))
        if not vague and not (page and _same_time(d, page)):          # no page day known, or a date from elsewhere: kept
            out.append(c)
            continue
        day = page[:len(d)] if page and _same_time(d, page) else d          # never more precise than the claim
        n += 1
        note = f"dated {d} by the extraction; its quote gives no date"
        out.append(_dc.replace(c, date=("before " if vague else "by ") + day, date_note="; ".join(x for x in (c.date_note, note) if x)))
    return out, n

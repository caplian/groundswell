"""Render rules of the report."""
import datetime
import re
import urllib.parse
from typing import Dict, List, Optional, Set, Tuple

from investigator.sentences import (CITE_GROUP, SENT_SPLIT, WHO_STOP, cite_ids, claim_date, cue_search, hedge_at, hedge_of, host_of, numbers_in, source_attributed, with_alleged_sources)
from investigator.verify import (check_causes, check_contradictions, check_date_years, check_explanation_influence, check_figure_scope, check_ledger_statements, check_scope_notes, check_section_scope, check_timeline_dates, check_writer_notes)


def _origin_key(originator: str, url: str) -> str:
    """Who a claim ultimately comes from: the originator the page names, else the page's own site."""
    name = re.sub('[\\W_]+', '', str(originator or '').lower())
    if name:
        return name
    labels = [p for p in host_of(url).split('.') if p]
    return ''.join(labels[-2:-1] or labels[:1])


def _norm(text: str) -> str:
    return re.sub('[\\W_]+', ' ', str(text or '').lower()).strip()

_KH_CLAIM = re.compile('\\b(?:alleg\\w*|suspect\\w*|reported(?:ly)?|reporting|reports?|accus\\w*|purport\\w*|may|might|possibl\\w*|potential\\w*|whether|rumou?r\\w*|unconfirmed|unverified)\\b', re.I)

_KH_STOP = {'that', 'this', 'with', 'from', 'have', 'been', 'were', 'which', 'their', 'there', 'about', 'into', 'also', 'they', 'them', 'than', 'then', 'when', 'what', 'will', 'would', 'could', 'should', 'being', 'after'}

_FRAME_VERBS = 'reported|reports|said|says|alleged|alleges|claimed|claims|stated|states|wrote|writes|found|finds|concluded|concludes|estimated|estimates|revealed|reveals'

_REPORT_FRAME = re.compile("^\\s*(?:the\\s+)?([A-Z][\\w.&'’ -]{1,60}?)\\s+(?:has\\s+|had\\s+)?(?:" + _FRAME_VERBS + ')\\s+(?:in\\s+\\w+\\s+)?(?:that\\s+)?')

_DOC_FRAME = re.compile('^\\s*(?:the|a|an|its|their)\\s+(?:[a-z-]+\\s+){0,2}(?:report|study|review|investigation|audit|analysis|inquiry|probe|filing|complaint|lawsuit|suit|survey)\\s+(?:has\\s+|had\\s+)?(?:' + _FRAME_VERBS + '|showed|shows|determined)\\b', re.I)

_NOT_IN_A_NAME = {'about', 'on', 'into', 'over', 'with', 'that', 'whether', 'to', 'if', 'as', 'by', 'from', 'at', 'in', 'was', 'were', 'is', 'are', 'has', 'had', 'have', 'not'}


def source_name_like(who: str) -> bool:
    """True when a frame's subject reads as a source's name ("The New York Times", "Bruun & Hjejle report"), not as
    a clause ("Lawmakers questioned Nvidia about", from "Lawmakers questioned Nvidia about its claims that ...")."""
    words = who.split()
    if not words or len(words) > 8 or (not any((w[0].isupper() for w in words))):
        return False
    return not any((w.islower() and (w in _NOT_IN_A_NAME or re.search('(?:ed|ing)$', w)) for w in words))


def _claim_source(c: 'Claim') -> str:
    """Who a claim's content rests on when the claim is itself a report or an allegation, else ""."""
    m = _REPORT_FRAME.match(c.claim or '')
    who = re.sub('^(?:the|a|an|its|their|this|that)\\s+', '', m.group(1).strip(), flags=re.I) if m else ''
    if who and who[0].isupper() and (who.lower() not in WHO_STOP) and source_name_like(who):
        return m.group(1).strip()
    if c.tier != 1 and _DOC_FRAME.match(c.claim or ''):
        return re.sub('^\\s*(according to|per)\\s+', '', c.attribution or '', flags=re.I).strip(' .,;')
    if (c.status or '') == 'alleged':
        return re.sub('^\\s*(according to|per)\\s+', '', c.attribution or '', flags=re.I).strip(' .,;')
    return ''

_HEDGE_SKIP_SECTIONS = re.compile('^## (?:Timeline|Open leads|What the evidence does not|Other matters|Sanctions|Sources|Network|Records?\\b)', re.I)

_HEDGE_SENT = re.compile('\\b(?:(?i:suspect\\w*|potential\\w*|speculat\\w*|likely|possibl\\w*|could)|may)\\b')

_HEDGE_CONJ = re.compile(',?\\s+and\\s+(?:might|could|may|appears?|possibly|reportedly)\\b(.*)', re.I)

_ATTRIB_PAREN = re.compile('\\((?:according to|per)\\b[^()]*\\)|\\([^()]*\\bsays\\b[^()]*\\)', re.I)


def _attributions_before(prefix: str) -> List[str]:
    """The attribution parentheses ("(according to ...)", "(per ...)") stacked right before a citation (other citations
    between them skipped), innermost
    parentheses included ("(according to Rep. Hakeem Jeffries (D-NY))"). final_pass run on its own output must
    not add them again."""
    out, t = ([], prefix.rstrip())
    while t.endswith((')', ']')):
        cite = re.search('\\[[^\\]\\[]*\\bC\\d+[^\\]\\[]*\\]$', t)
        if cite:
            t = t[:cite.start()].rstrip()
            continue
        if t.endswith(']'):
            break
        depth, k = (0, len(t) - 1)
        while k >= 0:
            depth += {')': 1, '(': -1}.get(t[k], 0)
            if depth == 0:
                break
            k -= 1
        if k < 0 or not re.match('\\((?:according to|per)\\b', t[k:], re.I):
            break
        out.append(t[k:])
        t = t[:k].rstrip()
    return out

_JOINED_DIGITS = re.compile('\\b(?![A-Z]{3}\\d[\\d,.]*[,.]\\d)(?!(?i:dkk|eur|usd|gbp|sek|nok|chf|rub|kr)\\d)[A-Za-z]+\\d\\w*|\\b\\d+[A-Za-z]+\\d\\w*')


_RECORDS_LINE = re.compile(r'^\s*(?:[-*]\s+)?\*\*Official records?\b')


def _own_groups(s: str):
    return [g for g in CITE_GROUP.finditer(s) if not re.search(r'superseded by\s*$', s[:g.start()])]


def check_sentences(text: str, claims: Dict[str, 'Claim'], hedged: Optional[List[str]]=None) -> Tuple[str, List[str], List[Tuple[str, str, List[str]]]]:
    """A claim attributed to an interested party (one the ledger has as a subject: "Megaspeed said ..." about
    Megaspeed), passed on by another source or not documented, is that party's statement, not a fact. Each sentence citing one must name the party with a reporting
    cue ("said", "according to", ...); when it does not, "(according to <party>)" is put before the citation.
    Attributions to others (a newspaper, an agency) are left to the writer, except where the cited claim is itself a
    report or an allegation ("The New York Times reported that ...", status alleged) and the sentence states it with no
    reporting cue and without naming the source: then "(according to <source>)" is put before the citation too.
    Numbers and dates in a sentence must appear
    in its cited claims (claim, date, quote or page title); misses are returned, not removed. Table rows and headings
    are left alone. a cited claim whose own text is hedged ("suggest", "may", "could" ...),
    stated in a sentence with no hedge and no reporting cue, gets "(according to <source>, the evidence suggests this)" before
    its citation (Timeline, Open leads, What the evidence does not establish and list sections skipped); the
    "<claim id>: <sentence>" entries are appended to `hedged` when given.
    Returns (text, attributions added, [(sentence, claim ids, missing numbers)])."""
    subjects = [set(re.findall('[a-z0-9]+', (c.subject or '').lower())) - WHO_STOP for c in claims.values()]
    subjects = [s for s in subjects if s]
    added: List[str] = []
    done: Set[str] = set()
    missing: List[Tuple[str, str, List[str]]] = []
    out_lines = []
    hedge_on, hedge_skip = (True, False)
    numcheck2, doc_t1 = (True, True)
    for line in text.split('\n'):
        if line.startswith('## '):
            hedge_skip = bool(_HEDGE_SKIP_SECTIONS.match(line))
        if not line.strip() or line.lstrip().startswith(('|', '#')) or '[C' not in line or _RECORDS_LINE.match(line):
            out_lines.append(line)
            continue
        sents = SENT_SPLIT.split(line)
        for si, s in enumerate(sents):
            groups = list(_own_groups(s))
            ids = [i for g in groups for i in cite_ids(g.group(1)) if i in claims]
            if not ids:
                continue
            low, original = (s.lower(), s)
            for cid in dict.fromkeys(ids):
                c = claims[cid]
                who = re.sub('^\\s*(according to|per)\\s+', '', c.attribution or '', flags=re.I).strip(' .,;')
                if not who or (c.tier == 1 and c.status == 'documented'):
                    continue
                words = [w for w in re.findall('[a-z0-9]+', who.lower()) if len(w) > 2 and w not in WHO_STOP]
                if not words or not any((set(words) <= subj for subj in subjects)):
                    continue
                if source_attributed(words, s):
                    continue
                g = next((g for g in _own_groups(s) if cid in cite_ids(g.group(1))))
                if f'(according to {who})' in _attributions_before(' '.join(sents[:si] + [s[:g.start()]])):
                    done.add(cid)
                    continue
                s = s[:g.start()].rstrip() + f' (according to {who}) ' + s[g.start():]
                low = s.lower()
                added.append(cid)
            plain_fact = any((claims[i].status == 'documented' and (not _claim_source(claims[i])) and (claims[i].tier == 1 or not doc_t1) for i in ids))
            for cid in dict.fromkeys(ids):
                if cid in added or cid in done or plain_fact:
                    continue
                who = _claim_source(claims[cid])
                g = next((g for g in _own_groups(s) if cid in cite_ids(g.group(1))))
                if who and f'(according to {who})' in _attributions_before(' '.join(sents[:si] + [s[:g.start()]])):
                    done.add(cid)
                    continue
                words = [w for w in re.findall('[a-z0-9]+', who.lower()) if len(w) > 2 and w not in WHO_STOP]
                plain = re.sub('\\[[^\\]]*\\]|[*_`]', ' ', s)
                if not words or len(plain.split()) < 6 or cue_search(s) or any((re.search(f'\\b{re.escape(w)}\\b', low) for w in words)):
                    continue
                s = s[:g.start()].rstrip() + f' (according to {who}) ' + s[g.start():]
                low = s.lower()
                added.append(cid)
            for cid in dict.fromkeys(ids) if hedge_on and (not hedge_skip) else ():
                c = claims[cid]
                at, say = hedge_at(c.claim or '')
                if cid in added or not say:
                    continue
                conj = _HEDGE_CONJ.search(c.claim or '')
                if conj and at >= conj.start() and (len(set(re.findall('[a-z]{5,}', conj.group(1).lower())) & set(re.findall('[a-z]{5,}', s.lower()))) < 2):
                    continue
                g = next((g for g in _own_groups(s) if cid in cite_ids(g.group(1))))
                tail = s[:g.start()].rstrip()
                if any((m.end() == len(tail) for m in _ATTRIB_PAREN.finditer(tail))) or _attributions_before(' '.join(sents[:si] + [tail])):
                    continue
                own = _ATTRIB_PAREN.sub(' ', s)
                plain = CITE_GROUP.sub(' ', own)
                if cue_search(plain) or hedge_of(plain) or _HEDGE_SENT.search(plain):
                    continue
                who = re.sub('^\\s*(according to|per)\\s+', '', c.attribution or '', flags=re.I) or _claim_source(c)
                who = re.sub('\\s*\\([^)]*\\)', '', who).strip(' .,;') or 'the source'
                s = s[:g.start()].rstrip() + f' (according to {who}, {say}) ' + s[g.start():]
                if hedged is not None:
                    hedged.append(f'{cid}: ' + re.sub('\\s+', ' ', s).strip()[:300])
            body = re.sub('\\bC\\d+\\b', ' ', CITE_GROUP.sub(' ', original))
            body = re.sub('^[\\s*_]*(\\d+\\.|[-•])?[\\s*_]*([A-Z][a-z]+ \\d+\\s*[—–:.-])?', '', body)
            evidence = set()
            for cid in dict.fromkeys(ids):
                c = claims[cid]
                evidence |= numbers_in(f'{c.claim} {c.date} {c.quote} {c.title}')
                if numcheck2:
                    evidence |= numbers_in(c.attribution or '')
            if numcheck2:
                body = _JOINED_DIGITS.sub(' ', body)
            miss = sorted(numbers_in(body) - evidence - {'0'}, key=lambda n: (len(n), n))
            if miss:
                missing.append((re.sub('\\s+', ' ', s).strip()[:200], ','.join(dict.fromkeys(ids)), miss))
            sents[si] = s
        out_lines.append(' '.join(sents))
    return ('\n'.join(out_lines), added, missing)

T1_COVER_CAP = 4

T1_COVER_LEAD_DAYS = 30

T1_COVER_OUTLIER_DAYS = 90

_CROSS_HEADS = re.compile('^## (?:Competing explanations|Contradictions|Timeline|What the evidence does not|Open leads for a human|Network of relationships|Sanctions and trade|Sources)\\b', re.M)

_ELSEWHERE_LIST = re.compile('established elsewhere in this report:', re.I)


def _date_span(date: str) -> Optional[Tuple[datetime.date, datetime.date]]:
    """First and last day a claim's date covers: a full day, or a month; None for a year alone or no date."""
    m = re.match('^\\s*(?:(?:by|before) )?((?:19|20)\\d{2})-(\\d{2})(?:-(\\d{2}))?', date or '')     # a bound at its day
    if not m or not 1 <= int(m.group(2)) <= 12:
        return None
    y, mo = (int(m.group(1)), int(m.group(2)))
    if m.group(3):
        try:
            d = datetime.date(y, mo, int(m.group(3)))
        except ValueError:
            return None
        return (d, d)
    nxt = datetime.date(y + (mo == 12), mo % 12 + 1, 1)
    return (datetime.date(y, mo, 1), nxt - datetime.timedelta(days=1))


def t1_cover_window(claims: Dict[str, 'Claim'], run_date: Optional[datetime.date]=None) -> Optional[Tuple[datetime.date, datetime.date]]:
    """The event window of or None when no premise T1 claim has a month or day. It ends on the run's
    date, else today."""
    firsts = sorted((sp[0] for c in claims.values() if (c.subq == 0 or c.extra.get('read_for') == 0) and c.tier == 1 for sp in [_date_span(claim_date(c))] if sp))
    if not firsts:
        return None
    med = firsts[len(firsts) // 2]
    first = min((d for d in firsts if abs((d - med).days) <= T1_COVER_OUTLIER_DAYS))
    return (first - datetime.timedelta(days=T1_COVER_LEAD_DAYS), run_date or datetime.date.today())


def check_t1_cover(text: str, claims: Dict[str, 'Claim'], run_date: Optional[datetime.date]=None) -> Tuple[str, List[str]]:
    """uncited T1 claims of a section's own question, dated in the event window, appended under its
    **Documented** label (see the comment above)."""
    if not re.search('^## Premise check\\b', text, re.M):
        return (text, [])
    win = t1_cover_window(claims, run_date)
    if not win:
        return (text, [])

    def in_window(c):
        sp = _date_span(claim_date(c))
        return bool(sp) and sp[1] >= win[0] and (sp[0] <= win[1])

    def line_of(c):
        who = (c.attribution or '').strip()
        sp = _date_span(claim_date(c))
        day = '' if not sp else sp[0].isoformat() if sp[0] == sp[1] else sp[0].isoformat()[:7]
        return c.claim.strip().rstrip('.') + (f' (according to {who})' if who else '') + (f' (as of {day})' if day else '') + f' [{c.id}].'
    gen = {c.id: line_of(c) for c in claims.values() if c.tier == 1 and in_window(c)}
    own = set(gen.values())
    cross = _CROSS_HEADS.search(text)
    prose = '\n'.join((ln for ln in text[:cross.start() if cross else len(text)].split('\n') if not _ELSEWHERE_LIST.search(ln) and ln.strip() not in own))
    cited = set(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', prose))))
    lines = text.split('\n')
    stop = text[:cross.start()].count('\n') if cross else len(lines)
    heads = [(i, 0 if ln.startswith('## Premise check') else int(re.match('## (\\d+)\\. ', ln).group(1))) for i, ln in enumerate(lines[:stop]) if ln.startswith('## Premise check') or re.match('## \\d+\\. ', ln)]
    added, inserts = ([], [])
    for i, subq in heads:
        end = next((j for j in range(i + 1, stop) if re.match('#{1,3} ', lines[j])), stop)
        doc = next((j for j in range(i + 1, end) if lines[j].strip().startswith('**Documented**')), None)
        if doc is None:
            continue
        nxt = next((j for j in range(doc + 1, end) if re.match('\\s*\\*\\*(?:Reported|Not found)', lines[j])), end)
        ids = [c.id for c in sorted(claims.values(), key=lambda c: int(re.sub('\\D', '', c.id) or 0)) if c.subq == subq and c.id in gen and (c.id not in cited)][:T1_COVER_CAP]
        there = {ln.strip() for ln in lines[i:end]}
        ids = [cid for cid in ids if gen[cid] not in there]
        if not ids:
            continue
        new = [gen[cid] for cid in ids]
        last = max((j for j in range(doc, nxt) if lines[j].strip()), default=doc)
        body = [lines[j].strip() for j in range(doc + 1, nxt) if lines[j].strip()]
        if len(body) == 1 and re.match('^none\\b[^\\[]*$', body[0], re.I):
            inserts.append((last, last + 1, new))
        else:
            inserts.append((last + 1, last + 1, ([''] if last > doc else []) + new))
        added += [f'section {subq}: {cid}' for cid in ids]
    for a, b, new in sorted(inserts, reverse=True):
        lines[a:b] = new
    return ('\n'.join(lines), added) if added else (text, [])

_GA_ACT = re.compile('\\b(illegal(?:ly)?|unlawful(?:ly)?|divert(?:ed|ing|s)?|diversions?|smuggl\\w*|launder\\w*|brib\\w*|embezzl\\w*|defraud\\w*|fraudulent(?:ly)?|espionage|spied|spying|kickbacks?)\\b', re.I)

_GA_EST = re.compile(f'{_GA_ACT.pattern}|\\b(fraud|spy)\\b', re.I)

_GA_KEYS = (('divers', 'divert'), ('divert', 'divert'), ('illegal', 'illegal'), ('unlawful', 'unlawful'), ('smuggl', 'smuggl'), ('launder', 'launder'), ('brib', 'brib'), ('embezzl', 'embezzl'), ('defraud', 'fraud'), ('fraud', 'fraud'), ('espionage', 'spy'), ('spied', 'spy'), ('spying', 'spy'), ('spy', 'spy'), ('kickback', 'kickback'))

_GA_HEDGED = re.compile('\\b(?:alleg\\w*|suspect\\w*|possibl\\w*|potential\\w*|risks?|investigat\\w*|inquir\\w*|probe\\w*|whether|if|accus\\w*|charg\\w*|indict\\w*|may|might|could|reported(?:ly)?|reports?|no|not|never|den(?:y|ies|ied))\\b', re.I)

_GA_ADMIT = re.compile('\\b(?:ple(?:a|ad|aded|d) guilty|guilty plea|admit\\w*|convicted|found guilty|accepted responsibility)\\b', re.I)

_GA_CUE = re.compile('\\b(?:alleg\\w*|suspect\\w*|possibl\\w*|potential\\w*|whether|if|reported(?:ly)?|reports?|reporting|risk of|investigat\\w*|inquir\\w*|probes?|accus\\w*|charg\\w*|indict\\w*|posits?|hypothe\\w*|said|says|state|stated|states|testified|believ\\w*|claim\\w*|den(?:y|ies|ied)|questioned|according to|asked|warned|feared|no evidence|found no|unproven|unknown|unconfirmed)\\b', re.I)

_GA_STRONG = re.compile('\\b(?:alleg\\w*|suspect\\w*)\\b', re.I)

_GA_FACTIVE = re.compile('\\b(?:knew|know|knows|known|knowing|aware|realis\\w*|realiz\\w*|understood)\\b(?:\\W+(?:of|about|that)\\b)?', re.I)

_GA_FUNC = {'the', 'a', 'an', 'of', 'to', 'in', 'on', 'for', 'by', 'with', 'from', 'that', 'this', 'these', 'those', 'specific', 'any', 'which', 'its', 'their', 'his', 'her', 'and', 'or', 'exact', 'total', 'such', 'some', 'about', 'into', 'through', 'than', 'more', 'most', 'whose', 'our', 'other', 'same', 'actual', 'full'}

_GA_NEG = re.compile("\\b(?:no|not|never|any|without|nor)\\s+(?:[\\w’'-]+\\s+){0,2}$|\\bzero\\s+$", re.I)

_GA_TOPIC = re.compile('\\s+(?:risks?|concerns?|allegations?|suspicions?|charges?|cases?|probes?|inquir\\w*|investigations?|scandal|claims?|accusations?|laws?|controls?|rules?|statutes?|counts?)\\b', re.I)

_GA_COMPOUND = re.compile('\\b(?:anti-?\\s*)?money[\\s-]+$', re.I)

_GA_TO_VERB = re.compile('\\b(?:intend\\w*|tr(?:y|ied|ies)|help\\w*|use[sd]?|sought|seek\\w*|agree[sd]?|plann?\\w*|conspir\\w*|attempt\\w*|want\\w*|able|fail\\w*|continu\\w*|beg[au]n|chose|decided|aim\\w*|meant|sought|order\\w*|in order)\\s+to\\s+$', re.I)

_GA_ACTUAL = re.compile('\\b(?:actually|really|truly|in fact)\\W*\\s*$', re.I)

_GA_NOUN_BEFORE = re.compile("(?:\\b(?:the|a|an|its|their|his|her|this|that|these|those|any|such|specific|of|'s)|[’']s)\\s+(?:[\\w-]+\\s+)?$", re.I)

_GA_AUX = re.compile('\\b(?:is|was|were|are|be|been|being)\\s+$', re.I)

_GA_SECTIONS = re.compile('^## (?:What the evidence does not|Competing explanations)', re.I)


def _ga_key(word: str) -> str:
    w = word.lower()
    return next((k for p, k in _GA_KEYS if w.startswith(p)), w)


def _ga_established(claims: Dict[str, 'Claim']) -> Set[str]:
    """Wrongdoing words the ledger itself establishes (see the comment above)."""
    out: Set[str] = set()
    for c in claims.values():
        if (c.status or '') != 'documented':
            continue
        admit = bool(_GA_ADMIT.search(c.claim or ''))
        if not admit and (c.tier != 1 or _GA_HEDGED.search(c.claim or '')):
            continue
        for m in _GA_EST.finditer(c.claim or ''):
            if not _GA_COMPOUND.search(c.claim[:m.start()]):
                out.add(_ga_key(m.group(0)))
    return out


def _ga_clause(clause: str, est: Set[str]) -> str:
    pos = 0
    while True:
        m = _GA_ACT.search(clause, pos)
        if not m:
            return clause
        pos = m.end()
        before, word = (clause[:m.start()], m.group(1))
        fact = [f for f in _GA_FACTIVE.finditer(before)]
        scope = before[fact[-1].end():] if fact else before
        if _ga_key(word) in est or _GA_COMPOUND.search(before) or _GA_TOPIC.match(clause[m.end():]) or _GA_CUE.search(scope) or _GA_NEG.search(before) or _GA_STRONG.search(clause[fact[-1].end():] if fact else clause) or (before[-1:] in '"“\'‘*_') or _GA_ACTUAL.search(before):
            continue
        adverb = word.lower().endswith(('ly', 'ed')) or (word.lower().endswith('ing') and _GA_AUX.search(before)) or (re.search('\\bto\\s+$', before) and (not word.lower().endswith(('ion', 'ions', 'ing', 'al', 'age'))))
        ins = 'allegedly' if adverb else 'alleged'
        prev = re.search('(?<![\\w-])([a-z][\\w-]*)\\s+$', before)
        if prev and (prev.group(1).endswith('ly') if adverb else prev.group(1) not in _GA_FUNC) and (not _GA_TO_VERB.search(before[:prev.start(1)])):
            at = prev.start(1)
        else:
            at = len(before)
        scheme = re.search('(?<![\\w-])(conspirac(?:y|ies)|schemes?|plots?|plans?|attempts?|efforts?)\\s+to\\s+$', before)
        tried = re.search('(?<![\\w-])(?:tr(?:y|ies|ied)|attempt(?:s|ed)?|plan(?:s|ned)?|plott?(?:s|ed)?|scheme[sd]?|conspire[sd]?|sought|seeks?)\\s+to\\s+$', before)
        if scheme and (scheme.group(1).lower().startswith('conspirac') or scheme.group(1).lower() == 'efforts' or _GA_NOUN_BEFORE.search(before[:scheme.start()])):
            at, ins = (scheme.start(), 'alleged')
        elif tried:
            at, ins = (tried.start(), 'allegedly')
        head, tail = (clause[:at], clause[at:])
        if not head.strip(' *_"“(') and tail[:1].isupper():
            ins, tail = (ins.capitalize(), tail if tail[1:2].isupper() else tail[0].lower() + tail[1:])
        clause = f'{head}{ins} {tail}'
        pos = m.end() + len(ins) + 1

_NET_HEDGE = re.compile('\\b(?:(?i:alleg\\w*|suspect\\w*|accus\\w*|purport\\w*|reportedly|possibl\\w*|potential\\w*|unconfirmed|unverified)|may|might)\\b')

_NET_ALLEGED = re.compile('\\b(?:alleg\\w*|suspect\\w*|accus\\w*)\\b', re.I)

_GA_OPENER = re.compile('^[\\s*•\\d.-]*(?:\\*\\*[^*]+\\*\\*:?\\s*)?(?:while|although|though|whereas|even though)\\b', re.I)

_GA_VERBISH = re.compile('\\b(?:is|are|was|were|be|been|has|have|had|do|does|did|can|could|may|might|will|would|[a-z]{3,}ed|said|says|found|finds|shows?|cites?|notes?|states?|lists?)\\b', re.I)

_GA_AND = re.compile('\\s(?:but\\s|and\\s+(?=(?:it|he|she|they|there|the ledger)\\b))')


def _ga_subclauses(sentence: str) -> List[str]:
    """The sentence cut into clauses (joined again they give the sentence back)."""
    cuts = []
    op = _GA_OPENER.match(sentence)
    if op:
        for cm in re.finditer(',\\s', sentence[op.end():]):
            if _GA_VERBISH.search(sentence[op.end():op.end() + cm.start()]):
                cuts.append(op.end() + cm.end())
                break
    cuts += [m.start() for m in _GA_AND.finditer(sentence)]
    cuts = sorted(set((c for c in cuts if 0 < c < len(sentence))))
    return [sentence[a:b] for a, b in zip([0] + cuts, cuts + [len(sentence)])]

_GA_GLOSS = re.compile('\\b(C\\d+)\\s+\\((?!(?:reported|alleged):)([^()]{3,200})\\)')


def _ga_glosses(text: str, claims: Dict[str, 'Claim']) -> str:

    def fix(m):
        c, gloss = (claims.get(m.group(1)), m.group(2))
        if c is None or _GA_CUE.search(gloss) or _NET_HEDGE.search(gloss) or re.match('\\s*C\\d', gloss):
            return m.group(0)
        st = c.status or ''
        if st == 'documented' or _GA_ADMIT.search(c.claim or ''):
            return m.group(0)
        if st == 'alleged' or (st in ('reported', 'disputed') and _NET_ALLEGED.search(c.claim or '')):
            kind = 'alleged'
        elif (c.status or '') in ('reported', 'disputed') and _KH_CLAIM.search(c.claim or ''):
            kind = 'reported'
        else:
            return m.group(0)
        return f'{m.group(1)} ({kind}: {gloss})'
    return _GA_GLOSS.sub(fix, text)


def check_gap_alleged(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """(see the comment above). Returns (text, ["old -> new" per changed line])."""
    est = _ga_established(claims)
    lines, changed, on = (text.split('\n'), [], False)
    for k, line in enumerate(lines):
        if line.startswith('## '):
            on = bool(_GA_SECTIONS.match(line))
            continue
        if not on or not line.strip() or line.lstrip().startswith(('#', '|')):
            continue
        if re.fullmatch('\\s*(?:[-*•]|\\d+\\.)?\\s*\\*\\*[^*]+\\*\\*[:.]?\\s*', line):
            continue
        lab = re.match('\\s*(?:[-*•]|\\d+\\.)?\\s*(?:\\*\\*([^*]+?)\\*\\*:?|([A-Z][\\w /]{0,30}):(?=\\s))\\s*', line)
        if lab and re.match('(?i)\\s*(?:confirm|refute|what would)', lab.group(1) or lab.group(2) or ''):
            continue
        head = lab.end() if lab else 0
        body = _ga_glosses(line[head:], claims)
        parts = re.split('((?<=[.;])\\s+)', body)
        new = line[:head] + ''.join((p if i % 2 else ''.join((_ga_clause(c, est) for c in _ga_subclauses(p))) for i, p in enumerate(parts)))
        if new != line:
            changed.append(f'{line.strip()} -> {new.strip()}')
            lines[k] = new
    return ('\n'.join(lines), changed) if changed else (text, [])

_SS_ABSENT = re.compile("\\b(?:did not|didn't|does not|do not|has not|have not|had not|never)\\s+(?:give|provide|disclose|state|explain|offer|specify|cite)\\b[^.;]{0,40}?\\b(?:reasons?|explanation|cause)\\b|\\bneither\\b[^.;]{0,60}?\\b(?:gives?|gave|provides?|provided|states?|stated)\\b[^.;]{0,20}?\\b(?:reasons?|explanation)\\b|\\bno (?:reason|explanation|cause)s? (?:was|were|has been|had been) (?:given|provided|offered|stated|disclosed)\\b", re.I)

_SS_REASON = re.compile('\\b(?:due to|because|after considering|as a result of|on the grounds? that|resigned over|the reasons? (?:was|were|is|for))\\b', re.I)

_SS_FILED = re.compile('\\bfiled (\\d{4}-\\d{2}-\\d{2})\\b')

_SS_GENERIC = {'reaso', 'expla', 'cause', 'provi', 'state', 'compa', 'would', 'which', 'their', 'about', 'after', 'initi', 'descr', 'speci', 'detai'}


def _ss_stems(text: str) -> Set[str]:
    return {t[:5] for t in _norm(text).split() if len(t) > 3 and t not in _KH_STOP} - _SS_GENERIC


def _ss_day(c: 'Claim') -> Optional[datetime.date]:
    """When a claim became public: its date's first day, or its filing's date when the title gives a later one."""
    sp = _date_span(claim_date(c))
    f = _SS_FILED.search(c.title or '')
    filed = datetime.date.fromisoformat(f.group(1)) if f else None
    days = [d for d in (sp[0] if sp else None, filed) if d]
    return max(days) if days else None


def superseded_claims(claims: Dict[str, 'Claim']) -> Dict[str, List[str]]:
    """{early claim id: [later claim ids that give the reason it says was not given]} (at most two each)."""
    out: Dict[str, List[str]] = {}
    for a in claims.values():
        sp = _date_span(claim_date(a))
        if not sp or not _SS_ABSENT.search(a.claim or ''):
            continue
        sa = _ss_stems(a.claim)
        later = [b for b in claims.values() if b is not a and _SS_REASON.search(b.claim or '') and (not _SS_ABSENT.search(b.claim or '')) and _ss_day(b) and (_ss_day(b) > sp[1]) and (sa & _ss_stems(b.claim))]
        if later:
            later.sort(key=lambda b: (b.tier, _ss_day(b), int(b.id[1:]) if b.id[1:].isdigit() else 0))
            out[a.id] = [b.id for b in later[:2]]
    return out


def check_superseded(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """(see the comment above). Returns (text, ["C# -> C#, C#" per pair, then "C#: sentence" per
    sentence marked])."""
    sup = superseded_claims(claims)
    if not sup:
        return (text, [])
    marked: List[str] = []
    lines, timeline = (text.split('\n'), False)
    for k, line in enumerate(lines):
        if line.startswith('## '):
            timeline = line.startswith('## Timeline')
        if timeline or not line.strip() or line.lstrip().startswith(('#', '|')) or ('[C' not in line):
            continue
        sents = SENT_SPLIT.split(line)
        for si, s in enumerate(sents):
            if 'superseded by [' in s:
                continue
            for g in CITE_GROUP.finditer(s):
                ids = cite_ids(g.group(1))
                hit = next((i for i in ids if i in sup), None)
                if not hit:
                    continue
                cited = set(cite_ids(' '.join((x.group(1) for x in CITE_GROUP.finditer(s)))))
                if cited & set(sup[hit]):
                    break
                note = f" (as of {claim_date(claims[hit])}; superseded by [{', '.join(sup[hit])}])"
                at = g.start()
                while at > 0 and s[at - 1] == ' ':
                    at -= 1
                sents[si] = s[:at] + note + ' ' + s[g.start():]
                marked.append(f'{hit}: {s.strip()[:160]}')
                break
        lines[k] = ' '.join(sents) if len(sents) > 1 else sents[0]
    pairs = [f"{a} -> {', '.join(b)}" for a, b in sup.items()]
    return ('\n'.join(lines), pairs + marked) if marked else (text, pairs)

_DOC_VERB = re.compile('(?<![\\w\'’])((?:[A-Z][\\w&.\'’-]*\\s+){1,5}?)((?:has|have|had)\\s+)?(documented|documents|recorded)(?=\\s+(?:that\\b|[a-z$\\d\\"“\']))(?!\\s+(?:that\\s+)?(?:were|was|are|is|be|been|being|show\\w*|have|has|had|of|from|in|on|and|or|for|to|by|at|with|which|who|cited|obtained|seen|reviewed|released|leaked)\\b)')

_DOC_TO = {'documented': 'reported', 'documents': 'reports', 'recorded': 'reported'}

_QUOTED = re.compile('\\"[^\\"\\n]*\\"|“[^”\\n]*”')


def check_doc_verbs(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """Returns (text, the sentences changed)."""
    changed: List[str] = []
    lines = text.split('\n')
    for k, line in enumerate(lines):
        if line.lstrip().startswith('>'):
            continue
        sents = re.split('((?<=[.!?])\\s+)', line)
        for si, sent in enumerate(sents):
            if si % 2:
                continue
            ids = [i for i in dict.fromkeys(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', sent)))) if i in claims]
            if not ids:
                continue
            quoted = [m.span() for m in _QUOTED.finditer(sent)]
            pubs = [(re.sub('[\\W_]+', '', str(claims[i].originator or '').lower()), _origin_key('', claims[i].url), claims[i].tier) for i in ids]

            def swap(m: 're.Match') -> str:
                if any((a <= m.start() < b for a, b in quoted)):
                    return m.group(0)
                subj = re.sub('[\\W_]+', '', m.group(1).lower())
                hit = [t for o, h, t in pubs if len(o) >= 4 and o in subj or (len(h) >= 4 and h in subj)]
                if not hit or 1 in hit:
                    return m.group(0)
                return m.group(1) + (m.group(2) or '') + _DOC_TO[m.group(3)]
            new = _DOC_VERB.sub(swap, sent)
            if new != sent:
                sents[si] = new
                changed.append(new.strip()[:160])
        lines[k] = ''.join(sents)
    return ('\n'.join(lines), changed) if changed else (text, [])


def final_pass(text: str, claims: Dict[str, 'Claim'], run_date: Optional[datetime.date]=None) -> Tuple[str, Dict[str, list]]:
    """The code checks run on the written report, in order (one place, so the regression corpus runs exactly what the
    pipeline runs: bench/corpus_check.py). Returns (text, what each check changed). run_date: the day the run
    started (the T1-cover window end; None: today)."""
    claims = with_alleged_sources(claims)
    text, notes_cut, withdrawn = check_writer_notes(text)
    text, date_steps = check_contradictions(text, claims)
    backrefs: List[str] = []
    text, figure_scope = check_figure_scope(text, claims, backrefs)
    text, scope_notes = check_scope_notes(text)
    hedges: List[str] = []
    text, added, unmatched = check_sentences(text, claims, hedges)
    text, causes = check_causes(text, claims)
    text, tl_dates = check_timeline_dates(text, claims)
    text, ledger_words = check_ledger_statements(text)
    text, scope_words = check_section_scope(text)
    text, year_flags = check_date_years(text, claims)
    info = {'writer_notes_cut': notes_cut, 'contradictions_withdrawn_by_writer_note': withdrawn, 'timeline_years_flagged': year_flags, 'timeline_dates_relabelled': tl_dates, 'ledger_statements_replaced': ledger_words, 'section_scope_reworded': scope_words, 'attributions_added': added, 'numbers_not_in_cited_claims': unmatched, 'cause_wording_without_support': causes, 'date_steps_moved_from_contradictions': date_steps, 'scope_notes_moved_from_contradictions': scope_notes, 'figures_of_different_measures_moved': figure_scope}
    info['contradiction_backrefs_dropped'] = backrefs
    info['hedge_attributions_added'] = hedges
    text, info['explanations_influence_unsupported'] = check_explanation_influence(text, claims)
    text, info['t1_claims_appended'] = check_t1_cover(text, claims, run_date)
    text, info['doc_verbs_rewritten'] = check_doc_verbs(text, claims)
    text, info['superseded'] = check_superseded(text, claims)
    text, info['gap_allegations_hedged'] = check_gap_alleged(text, claims)
    return (text, info)


# A link that no unhedged documented claim supports, and that an allegation supports (a claim of status alleged, or one whose words allege, suspect, accuse or charge), gets "(alleged)" after its relationship. A link only reported (a fine or a job the press reports) is not an allegation and stays; so does one whose relationship already says "suspected"/"alleged", and one that names a role, ownership, tie, statement or procedure ("co-founder of", "acquired", "testified about", "charged by"). A relationship that itself names wrongdoing (a _GA_ACT word: "smuggled chips to") is marked whatever the claims' status, unless an unhedged documented claim supports it.
_NET_SPEECH = re.compile(r"\b(?:warn\w*|said|says|stat(?:ed|es)|report\w*|testif\w*|accus\w*|alleg\w*|flag\w*|"
                         r"(?:probes?|investigations?|inquir(?:y|ies))\s+(?:over|into|of|on))\b", re.I)
# who someone is, what they own, said or face is not the alleged act: roles, ownership, ties, testimony, procedure
_NET_NOT_ACT = re.compile(r"\b(?:found\w*|co-?found\w*|ceo|chief|executive|director|officer|chair\w*|president|"
                          r"employee|employ\w*|worked|works|work|served|serves|joined|member|subsidiary|parent|owns?|"
                          r"owned|acquired|registered|representative|controller|affiliate\w*|relationship|affair|ties|"
                          r"linked|married|related|testified|warned|said|stated|reported|named|investigat\w*|"
                          r"complaint|subject|fined|settle\w*|agreed|charged|sued|customer|supplier|partner|report|filed|lawsuits?|"
                          r"class actions?)\b", re.I)
# a relation that begins with the source's role ("whistleblower inside", "informant for") is not the alleged act;
# anchored, so "tampered with witness" or "fired whistleblower" still count
_NET_ROLE_SRC = re.compile(r"^\s*(?:whistle-?blow\w*|informants?|witness(?:es)?)\b", re.I)
NETWORK_HEAD = ["## Network of relationships",
                "*Each link is stated by the claims it cites. A relationship is not an accusation of wrongdoing.*", "",
                "| From | Relationship | To | Claims | Best source |", "|---|---|---|---|---|"]


def network_alleged(rows: List[dict], claims: Dict[str, 'Claim']) -> Tuple[List[dict], List[str]]:
    """(rows with "(alleged)" added where the rule above says, each changed row as drawn before the change)."""
    out, changed = [], []
    for r in rows:
        rel = r["rel"]
        ids = [i for i in r["ids"] if i in claims]
        mark = not ("(alleged)" in rel or not ids or _NET_HEDGE.search(rel)
                    or any((claims[i].status or '') == 'documented' and not _NET_HEDGE.search(claims[i].claim or '')
                           for i in ids))
        if mark and _GA_ACT.search(rel) and _NET_SPEECH.search(rel):
            mark = False                                  # "warned about laundering": the warning is the relation
        if mark and not _GA_ACT.search(rel) and (_NET_NOT_ACT.search(rel) or _NET_ROLE_SRC.search(rel)
                                                 or not any((claims[i].status or '') == 'alleged'
                                                            or _NET_ALLEGED.search(claims[i].claim or '') for i in ids)):
            mark = False
        if mark:
            changed.append(network_row(r).strip())
            r = {**r, "rel": f"{rel.rstrip()} (alleged)"}
        out.append(r)
    return out, changed


def network_row(r: dict) -> str:
    return f"| {r['a']} | {r['rel']} | {r['b']} | {', '.join(r['ids'])} | T{r['tier']} |"


_OUTCOME_REL = re.compile(r"\b(?:convict\w*|acquit\w*|sentenc\w*|fined|ordered to pay|settled|pleaded guilty|"
                          r"plea agreement|discharged|cleared)\b", re.I)


def network_as_cited(rows: List[dict], claims: Dict[str, 'Claim']) -> List[dict]:
    """Each row's names as its cited claims write them (the merged node's display form can name another legal entity of
    the group: "Trafigura PTE Ltd convicted" where the claim says "Trafigura"): the longest leading part of the name
    found word for word in the cited claims. A relation that is a court's or a settlement's outcome never gets
    "(alleged)": the Basis column says who reports it."""
    out = []
    for r in rows:
        text = " ".join(f"{claims[i].claim} {claims[i].quote}" for i in r["ids"] if i in claims)

        def cited(name):
            words = name.split()
            for k in range(len(words), 0, -1):
                part = " ".join(words[:k]).rstrip(",.")
                if len(part) > 2 and re.search(r"(?<![\w-])" + re.escape(part) + r"(?![\w-])", text, re.I):
                    return part
            return name
        rel = r["rel"]
        if _OUTCOME_REL.search(rel):
            rel = re.sub(r"\s*\(alleged\)\s*$", "", rel)
        out.append({**r, "a": cited(r["a"]), "b": cited(r["b"]), "rel": rel})
    return out


def network_table(rows: List[dict], top: List[str], basis: Optional[Dict[str, str]] = None) -> str:
    """The network section from typed rows ("" when there is none). `basis`: the last column says what each link rests on instead of the best tier - "record" when any cited claim
    is documented on the record itself, else who reports it."""
    if not rows:
        return ''
    if basis is None:
        out = NETWORK_HEAD + [network_row(r) for r in rows]
    else:
        out = NETWORK_HEAD[:3] + ["| From | Relationship | To | Claims | Basis |", "|---|---|---|---|---|"]
        for r in rows:
            labels = [basis[i] for i in r["ids"] if i in basis]
            b = "record" if "record" in labels else "; ".join(dict.fromkeys(labels)) or "unknown"
            out.append(f"| {r['a']} | {r['rel']} | {r['b']} | {', '.join(r['ids'])} | {b} |")
    if top:
        out += ['', 'Most connected: ' + ', '.join(top) + '.']
    return '\n'.join(out)


# ---- the report -------------------------------------------------------------------------------------------------

def footnote(unmatched: list) -> str:
    """The sentence-check line (empty when every number is in its cited claims)."""
    if not unmatched:
        return ''
    return ('\n\n*Sentence check: ' + str(len(unmatched)) + ' sentence(s) give a number or date that their '
            'cited claims do not contain; read them with care: '
            + '; '.join(f"\"{re.sub(r'[*_`]+', '', s).strip()[:90]}\" (cites {ids}; not in them: "
                        f"{', '.join(m)})" for s, ids, m in unmatched[:5])
            + (' ...' if len(unmatched) > 5 else '') + '.*')


def unknown_citations(report: str, known: set) -> str:
    """An id not in the ledger becomes "[unknown citation]", with a note."""
    bad = sorted({m for m in re.findall(r'\[(C\d+)\]', report) if m not in known})
    if not bad:
        return report
    for b in bad:
        report = report.replace(f'[{b}]', '[unknown citation]')
    return report + f'\n\n*Citation check: {len(bad)} citation(s) did not match any ledger claim and were removed.*'


def render_report(question: str, ledger: list, an, sections: List[dict], cross_text: str,
                  lead_starts: Optional[Dict[int, int]] = None, day=None,
                  basis: Optional[Dict[str, str]] = None) -> Tuple[str, Dict[str, list]]:
    """(markdown, what the final pass changed): title, method and search notes, the sections, other matters and the cross part."""
    parts = [f'# Investigation: {question[:140]}', '', an.method]
    if an.search:
        parts.append(an.search)
    ends = sorted(lead_starts or {})
    shown = set()
    for s in sections:
        rnd = next((lead_starts[a] for a in reversed(ends) if a <= s['item']), None)
        if rnd is not None and rnd not in shown:
            shown.add(rnd)
            parts += [f'## Leads followed from the evidence (round {rnd})',
                      '*Not asked for: picked from names and relationships that turned up in the sources.*', '']
        parts += [s['text'].rstrip('\n'), '']
    if an.other:
        parts += [an.other, '']
    if cross_text:
        parts.append(cross_text.strip())
    by_id = {c.id: c for c in ledger}
    written, found = final_pass('\n'.join(parts).rstrip('\n'), by_id, day)
    rows, found['network_edges_alleged'] = network_alleged(list(an.network), by_id)
    if basis is not None:
        rows = network_as_cited(rows, by_id)
    net = network_table(rows, list(an.network_top), basis)
    report = (written + footnote(found.get('numbers_not_in_cited_claims') or [])
              + ('\n\n' + net if net else '') + ('\n\n' + an.lists if an.lists else '') + '\n\n' + an.sources)
    return unknown_citations(report, set(by_id)) + '\n', found

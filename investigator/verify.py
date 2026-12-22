"""Validators of the writer's text: the checks whose change sends a section or the cross part back to the model (the
detector keys of RETRY_KEYS: writer notes, contradiction date steps, figures of different measures, scope notes,
timeline dates and years, unsupported influence wording) and the data validators (cause wording, ledger words,
section scope). Claims are investigator.io014.Claim."""
import datetime
import re
import urllib.parse
from typing import Dict, List, Optional, Set, Tuple

from investigator.sentences import (CAUSE_ANY, CAUSE_REWRITE, CITE_GROUP, INFLUENCE, INFLUENCE_NOT, LEAK_NOTE, LEDGER_STATEMENT, LEDGER_SUBJECT, MONTHS, SENT_SPLIT, cause_supported, cite_ids, claim_date, influence_in, whether_cause)


_CAUSE_HEDGE = re.compile('\\?|\\bwhether\\b|\\bif\\b|\\bcould\\b|\\bmight\\b|\\bmay\\b|\\bpossibl\\w*|\\bhypothes\\w*|\\bunclear\\b|\\bperhaps\\b|\\bsuggest\\w*|\\bnot (?:clear|established|shown|known|stated)\\b|\\bdo(?:es)? not (?:say|state|show|establish|clarify|resolve|explain)\\b', re.I)

_CAUSE_SKIP_SECTIONS = re.compile('^## (?:Competing explanations|Open leads|Contradictions|What the evidence does not)', re.I)


def check_causes(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """Cause words no cited claim supports become order words, or get a note (see above). Returns (text, changes)."""
    changes: List[str] = []
    out_lines, skip = ([], False)
    for line in text.split('\n'):
        if line.startswith('## '):
            skip = bool(_CAUSE_SKIP_SECTIONS.match(line))
        if skip or not line.strip() or line.lstrip().startswith(('|', '#')) or ('[C' not in line):
            out_lines.append(line)
            continue
        sents = SENT_SPLIT.split(line)
        for si, s in enumerate(sents):
            if not CAUSE_ANY.search(s) or _CAUSE_HEDGE.search(s) or whether_cause(s):
                continue
            ids = [i for g in CITE_GROUP.finditer(s) for i in cite_ids(g.group(1)) if i in claims]
            if not ids or cause_supported(s, [f'{claims[i].claim} {claims[i].quote}' for i in ids]):
                continue

            def outside_quotes(pos: int, t: str) -> bool:
                return (t[:pos].count('"') + t[:pos].count('“') + t[:pos].count('”')) % 2 == 0

            def sub(m, rep):
                if not outside_quotes(m.start(), m.string):
                    return m.group(0)
                first = not m.string[:m.start()].strip(' *_-•\t')
                return rep[0].upper() + rep[1:] if first else rep
            new = s
            for pat, rep in CAUSE_REWRITE:
                new = re.sub(pat, lambda m, rep=rep: sub(m, rep), new, flags=re.I)
            m = CAUSE_ANY.search(new)
            if m and outside_quotes(m.start(), new):
                g = next((g for g in CITE_GROUP.finditer(new) if g.start() > m.start()), None) or list(CITE_GROUP.finditer(new))[-1]
                if not new[:g.start()].rstrip().endswith('(no cited source states this cause)'):   # once
                    new = new[:g.start()].rstrip() + ' (no cited source states this cause) ' + new[g.start():]
            if new != s:
                changes.append(re.sub('\\s+', ' ', s).strip()[:200])
                sents[si] = new
        out_lines.append(' '.join(sents))
    return ('\n'.join(out_lines), changes)

_ACT_STEP = re.compile('\\beffective\\b|\\btook effect|\\btakes effect|\\binto force\\b|\\baccepted\\b|\\bvoted\\b|\\bapproved\\b|\\bdecided\\b|\\badopted\\b|\\bsigned\\b|\\bresolved\\b', re.I)

_NEWS_STEP = re.compile('\\bannounc\\w*|press release|\\bdisclos\\w*|\\bfiled\\b|\\bfiling\\b|\\bpublish\\w*|federal register', re.I)

_DATEISH = re.compile('\\bdates?\\b|\\bdated\\b|\\b(?:19|20)\\d{2}\\b|\\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\\.? \\d', re.I)

STEP_DAYS = 3


def _full_day(c: 'Claim') -> Optional[datetime.date]:
    try:
        return datetime.date.fromisoformat(re.sub('^(?:by|before) ', '', claim_date(c))[:10])     # a bound at its day
    except ValueError:
        return None


def _from_claims(item: str, claims: Dict[str, 'Claim'], span: Optional[Set[datetime.date]]=None) -> str:
    """A moved date item written again from its cited claims, as check_figure_scope does: its bold title, then each
    cited claim that has a full date (the ones the step test read), with that date and its id. Claims of a cited
    range with no full date are left out. With span (the dates the step
    test used), only claims dated inside it get their date; the others follow as "also reported: [C#]", so the
    note's "at most 3 days apart" is not contradicted by a later report or a wrong extraction year."""
    ids = [i for i in dict.fromkeys(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', item)))) if i in claims and _full_day(claims[i])]
    title = re.match('\\s*(?:[-*•]|\\d+\\.)?\\s*\\*\\*([^*]+?):?\\*\\*', item)
    name = title.group(1).strip().rstrip('.:').strip() if title else ''
    out = [i for i in ids if span and (not min(span) <= _full_day(claims[i]) <= max(span))]
    ids = [i for i in ids if i not in out]
    return '- ' + (f'**{name}:** ' if name else '') + ' '.join((f"{claims[i].claim.strip().rstrip('.')} ({_full_day(claims[i]).isoformat()}) [{i}]." for i in ids)) + (' Also reported: ' + ', '.join((f'[{i}]' for i in out)) + '.' if out else '')

_NEWS_STEP2 = re.compile('\\badded to\\b|\\bis being added\\b|\\bwas added\\b|\\blisted (?:on|in)\\b|\\breleased\\b|\\bmade public\\b|\\bposted\\b', re.I)

_ITEM_DATE = re.compile('\\b(?:(?P<m1>[A-Za-z]{3,9})\\.?\\s+(?P<d1>\\d{1,2})(?:st|nd|rd|th)?(?:,?\\s+(?P<y1>(?:19|20)\\d{2}))?|(?P<d2>\\d{1,2})(?:st|nd|rd|th)?\\s+(?P<m2>[A-Za-z]{3,9})\\.?(?:,?\\s+(?P<y2>(?:19|20)\\d{2}))?)\\b')

STEP_OUTLIER_DAYS = 30


def _item_text_days(item: str, years: List[int]) -> Set[datetime.date]:
    """Full dates the item text names; a date written without a year takes the cited claims' most common year."""
    year = max(set(years), key=years.count) if years else None
    out = set()
    for m in _ITEM_DATE.finditer(item):
        mon, day, yr = (m.group('m1'), m.group('d1'), m.group('y1')) if m.group('m1') else (m.group('m2'), m.group('d2'), m.group('y2'))
        key = next((k for k in MONTHS if k.startswith(mon.lower()[:3])), None) if len(mon) >= 3 else None
        if not key or not (mon.lower() == key or mon.lower() == key[:3] or (mon.lower() == 'sept' and key == 'september')):
            continue
        y = int(yr) if yr else year
        if not y:
            continue
        try:
            out.add(datetime.date(y, MONTHS[key], int(day)))
        except ValueError:
            continue
    return out


def _step_days(item: str, ids: List[str], claims: Dict[str, 'Claim']) -> Set[datetime.date]:
    """the dates whose span decides whether a dated item is steps of one event."""
    dated = [(d, claims[i].tier) for i in ids for d in [_full_day(claims[i])] if d]
    named = _item_text_days(item, [d.year for d, _ in dated])
    if len(named) >= 2:
        return named
    if not dated:
        return set()
    ords = sorted((d.toordinal() for d, _ in dated))
    med = ords[len(ords) // 2]
    dated = [(d, t) for d, t in dated if abs(d.toordinal() - med) <= STEP_OUTLIER_DAYS]
    t1 = {d for d, t in dated if t == 1}
    return t1 if len(t1) >= 2 else {d for d, _ in dated}


def check_contradictions(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """In the "## Contradictions" section, an item about dates is moved to a labelled note at the end of the section
    (never deleted) when its cited claims give full dates at most STEP_DAYS apart and, between them, describe both
    an act (decided, accepted, effective) and its announcement (announced, filed, published): those are steps of one
    event. Anything else stays a contradiction. Returns (text, moved items)."""
    m = re.search('(^## Contradictions[^\\n]*\\n)(.*?)(?=^## |\\Z)', text, re.S | re.M)
    if not m:
        return (text, [])
    section = m.group(2)
    n = re.search('^\\*(?:Date|Scope|Figure) check', section, re.M)
    section, notes = (section[:n.start()], section[n.start():]) if n else (section, '')
    items, cur = ([], [])
    for line in section.split('\n'):
        if re.match('\\s*([-*•]|\\d+\\.)\\s+', line) and cur:
            items.append('\n'.join(cur))
            cur = []
        cur.append(line)
    if cur:
        items.append('\n'.join(cur))
    kept, moved, spans = ([], [], {})
    for item in items:
        ids = [i for i in dict.fromkeys(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', item)))) if i in claims]
        days = {d for d in (_full_day(claims[i]) for i in ids) if d}
        texts = [f'{claims[i].claim} {claims[i].quote}' for i in ids]
        news = _NEWS_STEP
        days = _step_days(item, ids, claims) if re.match('\\s*([-*•]|\\d+\\.)\\s+', item) else set()
        news = re.compile(f'{_NEWS_STEP.pattern}|{_NEWS_STEP2.pattern}', re.I)
        steps = len(days) >= 2 and (max(days) - min(days)).days <= STEP_DAYS and any((_ACT_STEP.search(x) for x in texts)) and any((news.search(x) for x in texts))
        (moved if _DATEISH.search(item) and steps else kept).append(item)
        if steps:
            spans[len(moved) - 1 if moved and moved[-1] is item else -1] = days
    if not moved:
        return (text, [])
    body = '\n'.join(kept).strip()
    if not re.search('C\\d+', body):
        body = (body + '\n\n' if body and (not re.fullmatch('(?i)\\W*none found\\W*', body)) else '') + 'None found.'
    shown = [x.strip() for x in moved]
    shown = [_from_claims(x, claims, spans.get(k)) for k, x in enumerate(moved)]
    note = f'*Date check: probably not conflicts. The dates are at most {STEP_DAYS} days apart and the claims describe different steps of one event (decided or effective, then announced, filed or published); see the Timeline:*\n' + '\n'.join(shown)
    rest = '\n\n' + notes.strip() if notes.strip() else ''
    return (text[:m.start(2)] + body + '\n\n' + note + rest + '\n\n' + text[m.end(2):].lstrip('\n'), moved)

_NOT_CONFLICT = re.compile('difference(?:s)? (?:in|of) scope|different scopes?\\b|not (?:a |an )?(?:real |true |genuine |direct )?(?:contradiction|conflict)|rather than (?:a |an )?(?:real |true |genuine |direct )?(?:contradiction|conflict)|(?:do|does|need) not (?:conflict|contradict)|(?:can|could|may) both be (?:right|true|correct)|not directly comparable|definitional|(?:likely|may|might|could|probably) (?:refer|relate|apply) to different', re.I)

_NOT_CONFLICT2 = re.compile('change (?:in|of) (?:\\w+ )?position|not a simultaneous', re.I)

_POSITION_CHANGE = re.compile('\\bchange (?:in|of) (?:\\w+ )?position\\b', re.I)

_POSITION_NOT = re.compile('\\b(?:no|not|never|without|rather than|than|merely|only|beyond)\\b(?:\\W+\\w+){0,3}\\W*$', re.I)

_CONFLICT_STATED = re.compile('\\b(?:is|are|was|were|remains?|represents?|constitutes?|creates?|shows?|poses?|presents?)\\s+(?:a |an |the )?(?:[\\w-]+ ){0,3}?(?:conflict|contradiction|discrepanc(?:y|ies))\\b|\\bconflicting\\b|\\bcontradicts?\\b|\\bcontradicted\\b', re.I)

_NEGATED = re.compile("\\b(?:not|no|never|neither|nor)\\b|n['’]t\\b|rather than", re.I)


def _not_conflict(item: str) -> bool:
    """The item's own words say it is no conflict: _NOT_CONFLICT: also _NOT_CONFLICT2, and only
    in a sentence that does not itself state a conflict."""
    for sent in SENT_SPLIT.split(' '.join(item.split())):
        if not (_NOT_CONFLICT.search(sent) or _NOT_CONFLICT2.search(sent)):
            continue
        if not any((not _NEGATED.search(m.group(0)) for m in _CONFLICT_STATED.finditer(sent))):
            return True
        if any((not _POSITION_NOT.search(sent[:m.start()]) for m in _POSITION_CHANGE.finditer(sent))):
            return True
    return False


def check_scope_notes(text: str) -> Tuple[str, List[str]]:
    """In "## Contradictions", an item whose own words say it is a difference of scope or not a real conflict is moved
    to a labelled note at the end of the section (never deleted). Items are blocks under a bold heading line when the
    section has them, else top-level bullets. Returns (text, moved items)."""
    m = re.search('(^## Contradictions[^\\n]*\\n)(.*?)(?=^## |\\Z)', text, re.S | re.M)
    if not m:
        return (text, [])
    section = m.group(2)
    n = re.search('^\\*(?:Date|Scope|Figure) check', section, re.M)
    section, notes = (section[:n.start()], section[n.start():]) if n else (section, '')
    lines = section.split('\n')
    head = re.compile('\\s*\\*\\*[^*]+\\*\\*:?\\s*$|\\s*\\*\\*[^*]+:\\*\\*')
    starts = head if any((head.match(x) for x in lines)) else re.compile('([-*•]|\\d+\\.)\\s+')
    items, cur = ([], [])
    for line in lines:
        if starts.match(line) and cur:
            items.append('\n'.join(cur))
            cur = []
        cur.append(line)
    if cur:
        items.append('\n'.join(cur))
    if re.match('(?i)\\W*none found\\b', section.strip()):
        return (text, [])
    kept = [x for x in items if re.match('\\s*\\*note\\b', x, re.I) or not (_not_conflict(x) and re.search('C\\d+', x))]
    moved = [x for x in items if x not in kept]
    if not moved:
        return (text, [])
    body = '\n'.join(kept).strip()
    if not re.search('C\\d+', body):
        body = (body + '\n\n' if body and (not re.fullmatch('(?i)\\W*none found\\W*', body)) else '') + 'None found.'
    note = '*Scope check: the writer itself describes these as differences of scope or measure, not conflicts between sources:*\n' + '\n'.join((x.strip() for x in moved))
    rest = '\n\n' + notes.strip() if notes.strip() else ''
    return (text[:m.start(2)] + body + '\n\n' + note + rest + '\n\n' + text[m.end(2):].lstrip('\n'), moved)

_MONEY = re.compile('(€|\\beur(?:os?)?\\b|us\\$|\\$|\\busd\\b|\\bdollars?\\b|\\bdkk\\b|\\bkroner\\b|\\bkr\\.?(?=\\s?\\d)|£|\\bgbp\\b|\\brub(?:les?)?\\b|\\brubles?\\b|\\bsek\\b|\\bnok\\b|\\bchf\\b)\\s?\\d|\\d[\\d.,]*\\s?(?:bn|billion|million|m)?\\s?(€|\\beur(?:os?)?\\b|\\busd\\b|\\bdollars?\\b|\\bdkk\\b|\\bkroner\\b|\\brub(?:les?)?\\b|\\brubles?\\b)', re.I)

_CURRENCY = {'€': 'eur', 'eur': 'eur', 'euro': 'eur', 'euros': 'eur', '$': 'usd', 'us$': 'usd', 'usd': 'usd', 'dollar': 'usd', 'dollars': 'usd', 'dkk': 'dkk', 'kroner': 'dkk', 'kr': 'dkk', 'kr.': 'dkk', '£': 'gbp', 'gbp': 'gbp', 'rub': 'rub', 'ruble': 'rub', 'rubles': 'rub', 'rubles': 'rub', 'sek': 'sek', 'nok': 'nok', 'chf': 'chf'}

_PERIOD = re.compile('(?:between|from)\\s+((?:19|20)\\d{2})\\s+(?:and|to|until|through)\\s+((?:19|20)\\d{2})|\\b((?:19|20)\\d{2})\\s*[–-]\\s*((?:19|20)\\d{2})\\b', re.I)


def _figure_measure(text: str) -> Tuple[Set[str], Optional[Tuple[str, str]]]:
    """The currencies of a text's money figures and the first period it gives ("between 2007 and 2015")."""
    cur = {_CURRENCY.get((a or b).lower().rstrip('.'), (a or b).lower()) for a, b in _MONEY.findall(text)}
    p = _PERIOD.search(text)
    return (cur, (p.group(1) or p.group(3), p.group(2) or p.group(4)) if p else None)

_BACKREF_CONFLICT = re.compile('\\b(?:contradict\\w*|conflict\\w*)', re.I)

_BACKREF_POINTER = re.compile('\\b(?:above|previous|earlier|first|remains)\\b', re.I)

_BACKREF_GENERIC = {'figure', 'figures', 'amount', 'amounts', 'with', 'from', 'between', 'versus', 'about', 'over', 'under', 'their', 'these', 'those', 'this', 'that', 'into', 'than'}

_CURRENCY_WORD = re.compile('(€|£|us\\$|\\$)|\\b(' + '|'.join(sorted((re.escape(k.rstrip('.')) for k in _CURRENCY if k[0].isalpha()), key=len, reverse=True)) + ')\\b', re.I)


def _currency_codes(text: str) -> Set[str]:
    return {_CURRENCY.get((a or b).lower(), (a or b).lower()) for a, b in _CURRENCY_WORD.findall(text)}


def _figure_backrefs(kept: List[str], moved: List[str], claims: Dict[str, 'Claim']) -> Tuple[List[str], List[str]]:
    """In the kept Contradictions items, drop each sentence that calls something a contradiction/conflict, points back
    (above, previous, earlier, first, remains) and names a moved item: a content word of its bold title or one of its
    currencies ("figure"/"amount" are too generic). The sentence goes, never the item; kept numbered items are
    renumbered 1, 2, ... Returns (kept items, dropped sentences)."""
    words: Set[str] = set()
    codes: Set[str] = set()
    for item in moved:
        title = re.match('\\s*(?:[-*•]|\\d+\\.)?\\s*\\*\\*([^*]+?):?\\*\\*', item)
        if title:
            words |= {w.lower().rstrip('s') for w in re.findall('[A-Za-z][A-Za-z-]{3,}', title.group(1)) if w.lower() not in _BACKREF_GENERIC}
        ids = [i for i in cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', item))) if i in claims]
        codes |= _currency_codes(item + ' ' + ' '.join((f'{claims[i].claim} {claims[i].quote}' for i in ids)))

    def about_moved(sent: str) -> bool:
        if {w.lower().rstrip('s') for w in re.findall('[A-Za-z][A-Za-z-]{3,}', sent)} & words:
            return True
        return bool(_currency_codes(sent) & codes)
    out, cut = ([], [])
    for item in kept:
        lines = []
        for li, line in enumerate(item.split('\n')):
            sents = SENT_SPLIT.split(line)
            keep = [x for x in sents if not (_BACKREF_CONFLICT.search(x) and _BACKREF_POINTER.search(x) and about_moved(x))]
            if len(keep) == len(sents):
                lines.append(line)
                continue
            cut += [re.sub('\\s+', ' ', x).strip() for x in sents if x not in keep]
            new = ' '.join(keep).rstrip()
            if li and (not re.sub('^[\\s*_\\-•]*(?:\\d+\\.)?', '', new).strip()):
                continue
            lines.append(new)
        out.append('\n'.join(lines))
    num = 0
    for k, item in enumerate(out):
        mm = re.match('(\\s*)\\d+\\.(?=\\s)', item)
        if mm:
            num += 1
            out[k] = f'{mm.group(1)}{num}.' + item[mm.end():]
    return (out, cut)


def check_figure_scope(text: str, claims: Dict[str, 'Claim'], dropped: Optional[List[str]]=None) -> Tuple[str, List[str]]:
    """In "## Contradictions", an item that sets money figures against each other is moved to a labelled note (never deleted) when its cited claims give those figures in different currencies or for different periods."""
    m = re.search('(^## Contradictions[^\\n]*\\n)(.*?)(?=^## |\\Z)', text, re.S | re.M)
    if not m:
        return (text, [])
    section = m.group(2)
    if re.match('(?i)\\W*none found\\b', section.strip()):
        return (text, [])
    n = re.search('^\\*(?:Date|Scope|Figure) check', section, re.M)
    section, notes = (section[:n.start()], section[n.start():]) if n else (section, '')
    lines = section.split('\n')
    head = re.compile('\\s*\\*\\*[^*]+\\*\\*:?\\s*$|\\s*\\*\\*[^*]+:\\*\\*')
    starts = head if any((head.match(x) for x in lines)) else re.compile('([-*•]|\\d+\\.)\\s+')
    items, cur = ([], [])
    for line in lines:
        if starts.match(line) and cur:
            items.append('\n'.join(cur))
            cur = []
        cur.append(line)
    if cur:
        items.append('\n'.join(cur))
    kept, moved, why, rewritten = ([], [], [], [])
    for item in items:
        ids = [i for i in dict.fromkeys(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', item)))) if i in claims]
        figs = [(i,) + _figure_measure(f'{claims[i].claim} {claims[i].quote}') for i in ids]
        figs = [f for f in figs if f[1]]
        currencies = set().union(*(f[1] for f in figs)) if figs else set()
        periods = {f[2] for f in figs if f[2]}
        if len(figs) >= 2 and (len(currencies) >= 2 or len(periods) >= 2):
            moved.append(item)
            title = re.match('\\s*(?:[-*•]|\\d+\\.)?\\s*\\*\\*([^*]+?):?\\*\\*', item)
            rewritten.append('- ' + (f'**{title.group(1).strip()}:** ' if title else '') + ' '.join((f"{claims[i].claim.strip().rstrip('.')} [{i}]." for i, _, _ in figs)))
            why.append(', '.join((f"{i}: {'/'.join(sorted(c)).upper()}" + (f' {p[0]}-{p[1]}' if p else '') for i, c, p in figs)))
        else:
            kept.append(item)
    if not moved:
        return (text, [])
    kept, cut = _figure_backrefs(kept, moved, claims)
    if dropped is not None:
        dropped += cut
    body = '\n'.join(kept).strip()
    if not re.search('C\\d+', body):
        body = (body + '\n\n' if body and (not re.fullmatch('(?i)\\W*none found\\W*', body)) else '') + 'None found.'
    note = '*Figure check: these figures are given in different currencies or for different periods, so they measure different things and are not two values of one measure (' + '; '.join(why) + '):*\n' + '\n'.join(rewritten)
    rest = '\n\n' + notes.strip() if notes.strip() else ''
    return (text[:m.start(2)] + body + '\n\n' + note + rest + '\n\n' + text[m.end(2):].lstrip('\n'), moved)

_TL_ITEM = re.compile('^(\\s*[*-]\\s+\\*\\*)(\\d{4}(?:-\\d{2}){0,2})(:\\*\\*|\\*\\*:)(.*)$')

_TL_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')

_TL_RELATION = re.compile('\\b(since|prior to|following|as of)\\b', re.I)

_TL_NEAR = re.compile('\\b(by|after|before|from|through)\\s+(?:(?:early|mid|late|the|end|start|beginning|of)[\\s-]+){0,3}$', re.I)


def _date_mentions(date: str, text: str):
    """Spans in text that name the timeline date in a source's own wording. A 00 month or day means the writer did not know it; an
    impossible month or day ("2007-15", "2024-13") names no date and gives no mention."""
    parts = date.split('-')
    if len(parts) > 1 and parts[1].isdigit() and (int(parts[1]) == 0):
        parts = parts[:1]
    elif len(parts) == 3 and parts[2].isdigit() and (int(parts[2]) == 0):
        parts = parts[:2]
    if not all((p.isdigit() for p in parts)) or (len(parts) > 1 and (not 1 <= int(parts[1]) <= 12)) or (len(parts) == 3 and (not 1 <= int(parts[2]) <= 31)):
        return []
    year = parts[0]
    if len(parts) == 1:
        pats = [f'(?<![\\d-]){year}(?![\\d-])']
    else:
        m = _TL_MONTHS[int(parts[1]) - 1]
        name = f'(?:{m}|{m[:3]}\\.?)'
        day = f'(?:0?{int(parts[2])}(?:st|nd|rd|th)?)' if len(parts) == 3 else '(?:\\d{1,2}(?:st|nd|rd|th)?)'
        pats = [f'(?:{day}\\s+)?{name}\\s+(?:{day},?\\s+)?{year}\\b', f'\\b{year}-{parts[1]}' + (f'-{parts[2]}' if len(parts) == 3 else '')]
    return [mt for p in pats for mt in re.finditer(p, text, re.I)]


def _date_relation(date: str, sources: List[str]):
    """How the cited sources use the date: None when one names it plainly (the event happened then), else the
    relational word (since, until, by, ...) that makes every mention a start or end point, not the event's date.
    The word counts when it opens the clause that holds the date (no comma, semicolon or full stop in between)."""
    rels = []
    for src in sources:
        src = re.sub('\\s+', ' ', src)
        for mt in _date_mentions(date, src):
            clause = re.split('[.;,:!?]\\s', src[:mt.start()])[-1]
            near = _TL_NEAR.search(clause)
            found = [near.group(1)] if near else _TL_RELATION.findall(clause)
            if not found:
                return None
            rels.append(found[-1].lower())
    return rels[0] if rels and len(set(rels)) == 1 else None


def check_timeline_dates(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """A timeline date must be the date the event happened according to the claims the entry cites. When every
    mention of that date in those claims is the start or end of a period ("lost 50 % since ... March 2017"), the entry
    is labelled with that relation ("Since 2017-03") instead of dating the event to it."""
    out, changed, in_tl = ([], [], False)
    for line in text.split('\n'):
        if line.startswith('## '):
            in_tl = line.strip().lower() == '## timeline'
        mt = _TL_ITEM.match(line) if in_tl else None
        if mt:
            ids = [i for g in CITE_GROUP.findall(mt.group(4)) for i in re.findall('C\\d+', g)]
            sources = [f'{claims[i].claim} {claims[i].quote}' for i in ids if i in claims]
            rel = _date_relation(mt.group(2), sources) if sources else None
            if rel:
                line = f'{mt.group(1)}{rel.capitalize()} {mt.group(2)}{mt.group(3)}{mt.group(4)}'
                changed.append(line.strip())
        out.append(line)
    return ('\n'.join(out), changed)


def check_section_scope(text: str) -> Tuple[str, List[str]]:
    """'The ledger does not ...' in a question or lead section becomes 'The claims found for this question do not ...'."""
    changed, out, inside = ([], [], False)
    for line in text.split('\n'):
        if line.startswith('## '):
            inside = bool(re.match('## (?:Premise check|\\d+\\.|Leads followed)', line))
        elif inside and (not line.startswith('|')) and LEDGER_SUBJECT.search(line):
            changed.append(line.strip()[:160])
            line = LEDGER_SUBJECT.sub(lambda m: ('The' if m.group(0)[0].isupper() else 'the') + ' claims found for this question', line)
            line = re.sub("(claims found for this question\\s+(?:also |further )?)(does not|doesn['’]t)", '\\1do not', line)
            line = re.sub('(claims found for this question\\s+(?:also |further )?)(contains|lacks|has|provides|offers|makes|is)\\b', lambda m: m.group(1) + {'contains': 'contain', 'lacks': 'lack', 'has': 'have', 'provides': 'provide', 'offers': 'offer', 'makes': 'make', 'is': 'are'}[m.group(2)], line)
        out.append(line)
    return ('\n'.join(out), changed)


def check_ledger_statements(text: str) -> Tuple[str, List[str]]:
    """A section's words about the evidence as a whole ("No claims in the ledger are categorized as reported or alleged."""
    changed = []

    def sub(m):
        changed.append(m.group(0).strip())
        return 'None in the claims for this section.'
    out = []
    for line in text.split('\n'):
        out.append(line if line.startswith('|') else LEDGER_STATEMENT.sub(sub, line))
    return ('\n'.join(out), changed)

_LEAK_LABEL = re.compile('^(\\s*(?:[-*•]|\\d+\\.)\\s+)\\*\\*(?:Actual|Hard|Real|True|Genuine|Clear(?:er)?|Direct)\\s+(?:Conflict|Contradiction)s?:?\\*\\*:?\\s+(?=\\*\\*)', re.I)

_LEAK_NOT_CONFLICT = re.compile('\\bnot (?:a |an )?(?:\\w+ ){0,2}(?:conflict|contradiction)|rather than (?:a |an )?(?:\\w+ ){0,2}(?:conflict|contradiction)|temporal change|change (?:in|of) status|clearer (?:conflict|contradiction)|not (?:in )?conflict', re.I)

_LEAK_NOTE2 = re.compile('(?<=[.!?:;)\\]*\\"”])\\s+(?:->\\s*\\*\\*Revised\\b|The prompt (?:says|asks)\\b)[^\\n]*$')


def _leak_note(line: str, leak2: bool):
    """The first leaked note in a line: LEAK_NOTE, and also _LEAK_NOTE2 (whichever starts first)."""
    hits = [m for m in (LEAK_NOTE.search(line), _LEAK_NOTE2.search(line) if leak2 else None) if m]
    return min(hits, key=lambda m: m.start()) if hits else None


def check_writer_notes(text: str) -> Tuple[str, List[str], List[str]]:
    """The writer's reasoning left inline in a bullet (a trailing "*Note: ...*" or "*Correction: ...*", a label like
    "**Hard Conflict:**") is cut from the bullet. In "## Contradictions", a bullet whose leaked note says it is no
    conflict is dropped from the section. Returns (text, cut notes, dropped
    bullets)."""
    out, cut, dropped, sec, dropping = ([], [], [], '', False)
    leak2 = True
    for line in text.split('\n'):
        if line.startswith('## '):
            sec, dropping = (line[3:].strip().lower(), False)
        bullet = re.match('\\s*(?:[-*•]|\\d+\\.)\\s+\\S', line)
        if dropping and line.strip() and (not bullet) and (not line.startswith(('#', '*Date', '*Scope', '*Figure'))):
            dropped[-1] += '\n' + line
            continue
        dropping = False
        m, drop = (_leak_note(line, leak2), False)
        while m and re.search('[A-Za-z]', line[:m.start()]):
            note = m.group(0).strip()
            cut.append(note)
            if sec.startswith('contradictions') and bullet and (_NOT_CONFLICT.search(note) or _LEAK_NOT_CONFLICT.search(note)):
                drop = True
                break
            line = (line[:m.start()] + line[m.end():]).rstrip()
            m = _leak_note(line, leak2) if leak2 else None
        if drop:
            dropped.append(line.strip())
            dropping = True
            continue
        if sec.startswith('contradictions'):
            lm = _LEAK_LABEL.match(line)
            if lm:
                cut.append(line[lm.end(1):lm.end()].strip())
                line = lm.group(1) + line[lm.end():]
        out.append(line)
    text = '\n'.join(out)
    if dropped:
        m = re.search('(^## Contradictions[^\\n]*\\n)(.*?)(?=^## |\\Z)', text, re.S | re.M)
        if m and (not re.search('C\\d+', m.group(2))):
            text = text[:m.start(2)] + 'None found.\n\n' + text[m.end(2):].lstrip('\n')
    return (text, cut, dropped)

_YEAR = re.compile('(?<!\\d)(?:19|20)\\d{2}(?!\\d)')

_RELATIVE_YEAR = re.compile('\\b(?:last|previous|past|prior|next|coming|following|that) (?:year|decade|fiscal)\\b|\\byears? (?:ago|earlier|later|before|after)\\b|\\bfiscal\\b|\\bFY\\s?\\d', re.I)

_NEAR_TIME = re.compile('\\b(?:on |last |this |next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\\b|\\b(?:earlier|later) this (?:week|month)\\b|\\bthis (?:week|month)\\b|\\b(?:yesterday|today|tonight)\\b|\\blast (?:week|month|night)\\b', re.I)

_TL_ROW = re.compile('^\\|\\s*(\\d{4}(?:-\\d{2}){0,2})\\s*\\|(.*)$')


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


def check_date_years(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """A Timeline entry whose year its cited sources do not support gets a short italic note on its own line, and is
    never changed otherwise (flag only): (a) no cited claim gives the entry's year in its date, claim or quote, while
    they give other years; (b) the entry's year comes from claims whose date year their own source does not give. Bullet entries take the note right after the date; table rows in their event cell. Returns (text,
    flagged)."""
    m = re.search('(^## Timeline[^\\n]*\\n)(.*?)(?=^## |\\Z)', text, re.S | re.M)
    if not m:
        return (text, [])
    out, flagged = ([], [])
    for line in m.group(2).split('\n'):
        mt, row = (_TL_ITEM.match(line), _TL_ROW.match(line))
        if (mt or row) and '*(Date check:' not in line:
            day, rest = (mt.group(2), mt.group(4)) if mt else (row.group(1), row.group(2))
            groups = CITE_GROUP.findall(rest) if mt else [rest.rstrip(' |').rsplit('|', 1)[-1]]
            ids = [i for i in dict.fromkeys((i for g in groups for i in cite_ids(g))) if i in claims]
            why, ye = ('', day[:4])
            dated = {i: re.sub('^(?:by|before) ', '', claims[i].date or '')[:4] for i in ids}
            years = {i: ({dated[i]} if _YEAR.fullmatch(dated[i]) else set()) | set(_YEAR.findall(f'{claims[i].claim} {claims[i].quote}')) for i in ids}
            if ids and all(years.values()) and (not any((ye in v for v in years.values()))):
                why = '; '.join((f"{i} gives {', '.join(sorted(v))}" for i, v in years.items())) + f', not {ye}'
            elif ids:
                notes = [(i, claims[i].date_note or page_year_note(claims[i].date, claims[i].quote, claims[i].title, claims[i].url)) for i in ids if dated[i] == ye]
                if notes and all((n for _, n in notes)) and (not any((ye in v for i, v in years.items() if dated[i] != ye))):
                    why = '; '.join((f'{i} is {n}' for i, n in notes))
            if why:
                note = f'*(Date check: {why}.)*'
                if mt:
                    line = f'{mt.group(1)}{mt.group(2)}{mt.group(3)} {note}{mt.group(4)}'
                else:
                    k = line.rstrip().rstrip('|').rstrip().rfind('|')
                    line = line[:k].rstrip() + ' ' + note + ' ' + line[k:]
                flagged.append(f"{day} [{', '.join(ids)}]: {why}")
        out.append(line)
    if not flagged:
        return (text, [])
    return (text[:m.start(2)] + '\n'.join(out) + text[m.end(2):], flagged)

_INFLUENCE_BARE = re.compile('\\b(?:pressure[sd]?|lobbying|lobbied|demands?|demanded|influenced by)\\b', re.I)

_INFLUENCE_KIND = re.compile('\\b(request|demand|pressure|instruction|lobby|urging|assurance|incentive|influence)', re.I)

_EXPLAIN_HEAD = re.compile('^\\s*(?:#{3,4}\\s+\\S|\\*\\*(?!(?:For|Against|Support|Supports|Confirm|Refute|Missing|What)\\b)\\S|\\d+\\.\\s+\\*\\*\\S)')

_EXPLAIN_FOR = re.compile('^\\s*(?:[-*•]\\s+)?\\*\\*(?:For|Support|Supports|Supporting evidence)\\b', re.I)

_EXPLAIN_AGAINST_NONE = re.compile('^(\\s*(?:[-*•]\\s+)?\\*\\*Against:?\\*\\*:?\\s*)None\\b(?:\\s*[.;:])?\\s*(.*)$', re.I)

_NO_CLAIM_DOC = re.compile('^No claim in this report documents\\b', re.I)

_GUARD_NOTE = '(no cited claim states this {word})'


def _influence_hit(text: str) -> Optional[Tuple[str, int]]:
    """(the influence word the text uses, not negated; its position), else None. Citations are blanked first."""
    text = re.sub('\\[[^\\]]*\\]', lambda b: ' ' * len(b.group(0)), text)
    hits = [m for m in INFLUENCE.finditer(text) if not INFLUENCE_NOT.search(text[:m.start()])]
    hits += [m for m in _INFLUENCE_BARE.finditer(text) if not INFLUENCE_NOT.search(text[:m.start()])]
    if not hits:
        return None
    m = min(hits, key=lambda h: (h.group(0).lower().startswith('influenced'), h.start()))
    k = _INFLUENCE_KIND.search(m.group(0))
    return ({'lobby': 'lobbying'}.get(k.group(1).lower(), k.group(1).lower()) if k else m.group(0).lower(), m.start())


def _note_at_sentence_end(line: str, pos: int, note: str) -> str:
    """The note put at the end of the sentence of `line` holding position `pos`, before its final stop."""
    ends = [x.start() for x in SENT_SPLIT.finditer(line)] + [len(line.rstrip())]
    e = next((x for x in ends if x > pos))
    stop = e - 1 if e and line[e - 1] in '.!?' else e
    return line[:stop].rstrip() + ' ' + note + line[stop:]


def check_explanation_influence(text: str, claims: Dict[str, 'Claim']) -> Tuple[str, List[str]]:
    """in "## Competing explanations" only: an explanation whose heading or For line uses an
    influence word, when no claim cited there (bracketed or bare C#) states an influence (influence_in), gets
    "(no cited claim states this <word>)" after its heading, or, when the word is only in a For line, at the end of
    that sentence; when its Against is "None" and the item holds the writer's "No claim in this report documents ..."
    sentence, that sentence is moved into Against."""
    m = re.search('^## Competing explanations[^\\n]*\\n(.*?)(?=^#{1,2} |\\Z)', text, re.M | re.S)
    if not m:
        return (text, [])
    lines = m.group(1).split('\n')
    starts = [i for i, ln in enumerate(lines) if _EXPLAIN_HEAD.match(ln)]
    changed = []
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        head = lines[s]
        if any(('(no cited claim states this' in lines[i] for i in range(s, end))):
            continue
        fors = [i for i in range(s + 1, end) if _EXPLAIN_FOR.match(lines[i])]
        bold = re.match('^\\s*(?:\\d+\\.\\s+)?\\*\\*.+?\\*\\*', head)
        head_text = bold.group(0) if bold else head
        hit, where = (_influence_hit(head_text), s)
        for i in fors:
            if hit:
                break
            hit, where = (_influence_hit(lines[i]), i)
        if not hit:
            continue
        word, pos = hit
        own = ' '.join([head_text] + [lines[i] for i in fors])
        ids = [i for i in dict.fromkeys(cite_ids(' '.join(re.findall('C\\d+(?:\\s*[–-]\\s*C?\\d+)?', own)))) if i in claims]
        if any((influence_in(claims[i].claim or '') for i in ids)):
            continue
        if where == s:
            cut = bold.end() if bold else len(head.rstrip())
            lines[s] = head[:cut] + ' ' + _GUARD_NOTE.format(word=word) + head[cut:]
        else:
            lines[where] = _note_at_sentence_end(lines[where], pos, _GUARD_NOTE.format(word=word))
        note = f'{head.strip()[:80]}: {word}'
        against = next((i for i in range(s + 1, end) if _EXPLAIN_AGAINST_NONE.match(lines[i])), None)
        if against is not None:
            for i in range(s + 1, end):
                if i == against:
                    continue
                sent = next((x for x in SENT_SPLIT.split(lines[i]) if _NO_CLAIM_DOC.match(x.strip())), None)
                if not sent:
                    continue
                lines[i] = re.sub('  +', ' ', lines[i].replace(sent, '', 1)).rstrip()
                a = _EXPLAIN_AGAINST_NONE.match(lines[against])
                lines[against] = a.group(1) + sent.strip() + (' ' + a.group(2) if a.group(2) else '')
                note += '; the no-claim sentence moved into Against'
                break
        changed.append(note)
    if not changed:
        return (text, [])
    return (text[:m.start(1)] + '\n'.join(lines) + text[m.end(1):], changed)


# Rows: (step, key, layer, kind, fate).
CHECK_ROLES = (
    ('check_writer_notes', 'writer_notes_cut', 'data_validator', 'edit', 'validator (writer_notes)'),
    ('check_writer_notes', 'contradictions_withdrawn_by_writer_note', 'detector_retry', 'edit', 'gone with typed contradiction pairs'),
    ('check_contradictions', 'date_steps_moved_from_contradictions', 'detector_retry', 'edit', 'validator on pairs (cross part)'),
    ('check_figure_scope', 'figures_of_different_measures_moved', 'detector_retry', 'edit', 'validator on pairs (cross part)'),
    ('ODB_FIG_BACKREF', 'contradiction_backrefs_dropped', 'detector_retry', 'edit', 'gone with typed contradiction pairs'),
    ('check_scope_notes', 'scope_notes_moved_from_contradictions', 'detector_retry', 'edit', 'validator on pairs (measure field)'),
    ('check_sentences', 'attributions_added', 'render_rule', 'edit', 'render rule (kept as code)'),
    ('ODB_HEDGE_SOURCE', 'hedge_attributions_added', 'render_rule', 'edit', 'render rule + validator (hedge)'),
    ('ODB_ALLEGED_SRC', 'with_alleged_sources', 'render_rule', 'input', 'render input (kept)'),
    ('check_sentences', 'numbers_not_in_cited_claims', 'data_validator', 'list', 'validator; list kept'),
    ('check_causes', 'cause_wording_without_support', 'data_validator', 'edit', 'validator (cause words)'),
    ('check_timeline_dates', 'timeline_dates_relabelled', 'detector_retry', 'edit', 'validator on timeline entries (cross part)'),
    ('check_ledger_statements', 'ledger_statements_replaced', 'data_validator', 'edit', 'validator (ledger words)'),
    ('check_section_scope', 'section_scope_reworded', 'data_validator', 'edit', 'validator (ledger words)'),
    ('check_date_years', 'timeline_years_flagged', 'detector_retry', 'list', 'validator on timeline entries (cross part)'),
    ('check_explanation_influence', 'explanations_influence_unsupported', 'detector_retry', 'edit', 'validator on explanations (cross part)'),
    ('check_t1_cover', 't1_claims_appended', 'render_rule', 'edit', 'render rule'),
    ('check_doc_verbs', 'doc_verbs_rewritten', 'render_rule', 'edit', 'render rule (source kind)'),
    ('check_superseded', 'superseded', 'render_rule', 'list', 'render rule from code pairs'),
    ('check_gap_alleged', 'gap_allegations_hedged', 'render_rule', 'edit', 'render rule'),
    ('check_network_alleged', 'network_edges_alleged', 'table_renderer', 'edit', 'stays in the network table renderer'),
    ('ODB_WEEKDAY_DATE', 'weekday_dated', 'render_rule', 'input', 'dates rendered by code'),
    ('_check_citations', 'citations', 'render_rule', 'edit', 'citations come from claim ids (renderer)'),
)
RETRY_KEYS = frozenset(key for _, key, layer, _, _ in CHECK_ROLES if layer == 'detector_retry')

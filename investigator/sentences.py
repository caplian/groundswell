"""Sentence primitives shared by the writer's validators and render rules: numbers and dates in a sentence, hedge
and reporting-cue words, whether a sentence names its source, cause and influence wording and whether a claim
supports it, the ledger's own words leaking into prose, and the alleged source of a claim. Pure functions on text
and claims (investigator.io014.Claim)."""
import datetime
import re
import urllib.parse
from typing import Dict, List, Optional, Set, Tuple

def host_of(url: str) -> str:
    return (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')


_PARTY_AFTER = "\\s+(?:the\\s+)?(?:[A-Z][\\w.&'’-]*|board|government|administration|regulators?|prosecutors?|court|department|ministry|committee)"
INFLUENCE = re.compile('\\b(?:(?i:at the (?:request|behest|urging|direction|instruction|insistence|demand)s? of)|(?i:(?:requested|demanded|instructed|ordered|urged|pressed|pressured|directed|lobbied|asked) by)' + _PARTY_AFTER + '|(?i:(?:requests?|demands?|pressure|instructions?|lobbying|urging|assurances?|incentives?) (?:from|of|by)|under (?:\\w+ )?pressure|after (?:being )?(?:asked|told|pressured|lobbied|urged)))\\b')
_IN_RETURN = re.compile('\\bin (?:exchange|return) for\\b', re.I)
_INCENTIVE_WORD = re.compile('\\b(?:brib\\w*|kickbacks?|requests?|demands?|favou?rs?|promis\\w*|assurances?|incentives?)\\b', re.I)
INFLUENCE_NOT = re.compile('\\b(?:not|no|never|without|rather than|instead of|denie[sd]|deny|if|unless|whether)\\s+(?:\\w+\\s+){0,2}$', re.I)
def influence_in(text: str) -> bool:
    for m in INFLUENCE.finditer(text):
        if not INFLUENCE_NOT.search(text[:m.start()]):
            return True
    return bool(_IN_RETURN.search(text) and _INCENTIVE_WORD.search(text))


CUE = re.compile('\\b(said|says|say|stated|states|state|according|claims?|claimed|alleg\\w*|told|tells|denie[sd]|deny|denies|asserts?|asserted|maintains?|maintained|argues?|argued|announced|announces|reported|reports|wrote|writes|testified|insists?|insisted|acknowledg\\w*|admit\\w*|describ\\w*|accus\\w*|characteri[sz]\\w*|disclos\\w*|confirm\\w*|noted|explain\\w*|warn\\w*|contend\\w*|disput\\w*|per)\\b', re.I)
_CUE_NOUN_BEFORE = re.compile('\\b(?:the|these|those|provided|available|established|cited|ledger|other)\\s+$', re.I)
# One definition with the structured writer's renderer.
_RECORD_VERB = '(?:documented|documents|recorded|records|found|finds|concluded|concludes|determined|determines|ruled|rules)'
def record_subject(words, text: str) -> bool:
    """A source word (lower-case significant word of the source) as the subject of a record verb + "that": the word,
    then at most two more words (none possessive), then the verb. "Bank's" fails at once: the word must be followed by
    a space."""
    gap = "(?:\\s+(?![\\w.&-]*[’']s\\b)[\\w.&-]+){0,2}"
    return any(re.search(f"\\b{re.escape(w)}{gap}\\s+{_RECORD_VERB}\\s+that\\b", text, re.I) for w in words)


def source_attributed(words, text: str) -> bool:
    """The sentence names its source (a significant word of it) and says so: with a reporting cue, or as the subject
    of a record verb."""
    low = text.lower()
    named = any(re.search(f"\\b{re.escape(w)}\\b", low) for w in words)
    return bool(named and (cue_search(text) or record_subject(words, text)))


def cue_search(text: str):
    """CUE.search, except that the noun "claim(s)" after the/these/... is no cue."""
    for m in CUE.finditer(text):
        if m.group(1).lower() in ('claim', 'claims') and _CUE_NOUN_BEFORE.search(text[:m.start()]):
            continue
        return m
    return None


WHO_STOP = {'the', 'and', 'for', 'its', 'his', 'her', 'their', 'company', 'statement', 'statements', 'spokesperson', 'spokesman', 'spokeswoman', 'official', 'officials', 'said', 'according', 'report', 'reports', 'reported', 'source', 'sources', 'people', 'familiar', 'with', 'matter', 'person', 'persons', 'representative', 'press', 'release', 'filing', 'letter', 'told'}
CITE_GROUP = re.compile('\\[([^\\]\\[]*\\bC\\d+[^\\]\\[]*)\\]')
_NUM = re.compile('\\d[\\d,]*(?:\\.\\d+)?')
MONTHS = {m: i + 1 for i, m in enumerate(('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'))}
_MONTH_RE = re.compile('\\b(' + '|'.join(list(MONTHS) + [m[:3] for m in MONTHS if m != 'may']) + ')\\b\\.?', re.I)
def numbers_in(text: str) -> Set[str]:
    """Numbers in a text, normalised (no thousands commas, no leading zeros); month names count as their number."""
    out = {str(MONTHS[next((k for k in MONTHS if k.startswith(m.group(1).lower()[:3])))]) for m in _MONTH_RE.finditer(text)}
    for m in _NUM.findall(text):
        n = m.replace(',', '').rstrip('.')
        n = re.sub('\\.0+$', '', n)
        out.add(n.lstrip('0') or '0')
    return out


_HEDGE_WORDS = [(re.compile('\\bsuggest\\w*', re.I), 'the evidence suggests this'), (re.compile('\\bpossibly\\b|\\bpossible\\s+(?:that|for|to)\\b', re.I), 'this is possible'), (re.compile('\\breportedly\\b', re.I), 'this is reported'), (re.compile('\\bmight\\b(?!\\s+not\\b)|\\bcould\\s+(?:have|be)\\b', re.I), 'this may be so'), (re.compile('\\bmay\\b(?!\\s+not\\b)'), 'this may be so'), (re.compile('\\bappears?\\s+to\\b', re.I), 'this appears to be so')]
_HEDGE_AUX = '(?:to|is|was|were|are|be|been|being|has|had|have)'
_HEDGE_IRREGULAR = '(?:paid|sent|made|took|gave|held|ran|sold|bought|built|led|met|told|knew|got|put|set|kept|left|brought|hid|stole|lent|spent|won|fled)'
_HEDGE_ALLEGED = [(re.compile(f'\\balleged\\s+{_HEDGE_AUX}\\b|\\ballegedly\\s+(?:{_HEDGE_AUX}|{_HEDGE_IRREGULAR}|\\w+ed|\\w+ing)\\b', re.I), 'this is alleged'), (re.compile(f'\\bsuspected\\s+{_HEDGE_AUX}\\b|\\bsuspectedly\\s+(?:{_HEDGE_AUX}|{_HEDGE_IRREGULAR}|\\w+ed|\\w+ing)\\b', re.I), 'this is suspected')]
def hedge_at(text: str) -> Tuple[int, str]:
    """(position, attribution wording) of the first hedge in a text, else (-1, "")."""
    hits = [(m.start(), say) for rx, say in _HEDGE_WORDS + _HEDGE_ALLEGED for m in [rx.search(text)] if m]
    return min(hits) if hits else (-1, '')


def hedge_of(text: str) -> str:
    """The attribution wording for the first hedge in a text ("the evidence suggests this"), else ""."""
    return hedge_at(text)[1]


CAUSE_REWRITE = [('\\b(?:was|were) driven by\\b', 'followed'), ('\\bwhich (?:triggered|prompted|sparked|led to|resulted in|caused)\\b', 'which was followed by'), ('\\b(?:leading to|resulting in|prompting|triggering|sparking|causing)\\b', 'followed by'), ('\\b(?:triggered|prompted|sparked|caused|led to|resulted in)\\b', 'preceded'), ('\\bdriven by\\b', 'following'), ('\\b(?:as a result of|in response to)\\b', 'after'), ('(?<!\\bwas )(?<!\\bwere )(?<!\\bis )(?<!\\bare )(?<!\\bbe )\\b(?:due to|because of)\\b', 'after'), ('(?<=\\w)-triggering\\b', '-related')]
CAUSE_ANY = re.compile('|'.join((f'(?:{p})' for p, _ in CAUSE_REWRITE)) + '|\\bbecause\\b|\\b(?:was|were|is|are|be) due to\\b', re.I)
_CAUSE_IN_QUOTE = re.compile('\\b(?:because|due to|as a result|led to|lead(?:s|ing)? to|result(?:ed|ing|s)? in|caus\\w+|trigger\\w*|prompt\\w*|spark\\w*|in response|stemm\\w+|driv(?:en|ing|es)|drove|reasons?|why|in light of|forc(?:ed|ing)|over (?:the|his|her|its|their|a|an)\\b|amid)\\b', re.I)
_CAUSE_NOT_CONTENT = {'actio', 'taken', 'measu', 'steps', 'claim', 'claims', 'indic', 'provi', 'confi', 'state', 'repor', 'accor', 'speci', 'which', 'these', 'those', 'their', 'there', 'where', 'about', 'after', 'befor', 'while', 'under', 'into'}
_CAUSE_SAME = {'depar': 'leave', 'resig': 'leave', 'stepp': 'leave', 'ouste': 'leave', 'leave': 'leave', 'dismi': 'leave', 'fired': 'leave', 'remov': 'leave', 'exit': 'leave'}
def _cause_stems(text: str) -> List[str]:
    text = re.sub('\\((?:according to|as stated by|per|source:)[^)]*\\)', ' ', text, flags=re.I)
    out = []
    for w in re.findall("[A-Za-z][A-Za-z'-]{3,}", text):
        st = w.lower()[:5]
        st = _CAUSE_SAME.get(st, st)
        if st not in _CAUSE_NOT_CONTENT and len(w) >= 5:
            out.append(st)
    return out


def cause_supported(sentence: str, sources: List[str]) -> bool:
    """The cited claims support a cause sentence only if they give a cause (because, in light of, led to ...) AND name
    both sides: the effect before the cause word and the cause after it."""
    m = CAUSE_ANY.search(sentence)
    if not m:
        return True
    left = set(_cause_stems(CITE_GROUP.sub(' ', sentence[:m.start()]))[-8:])
    right_text = sentence[m.end():]
    g = CITE_GROUP.search(right_text)
    right = set(_cause_stems(right_text[:g.start()] if g else right_text)[:8])
    if not any((_CAUSE_IN_QUOTE.search(src) for src in sources)):
        return False
    have = set(_cause_stems(' '.join(sources)))
    return (not left or bool(left & have)) and (not right or bool(right & have))


def whether_cause(s: str) -> bool:
    """A sentence whose only cause word sits inside a "whether" clause states no cause ("Whether X caused Y is not
    established"). Exempt only then: one cause word, after "whether"."""
    found = list(CAUSE_ANY.finditer(s))
    w = list(re.finditer(r"\bwhether\b", s[:found[0].start()], re.I)) if len(found) == 1 else []
    return bool(w) and not re.search(r"[,;]", s[w[-1].end():found[0].start()])     # a noun clause, not "Whether X, Y caused"


LEDGER_STATEMENT = re.compile('(?:^|(?<=[.!?]\\s)|(?<=\\*\\*\\s))(?:No (?:claims?|ledger entries|entries)\\b[^.\\n]*?\\b(?:categori[sz]ed|classified|carry|hold|have) (?:the )?(?:status|a status|as)?[^.\\n]*?\\b(?:reported|alleged|documented)\\b[^.\\n]*\\.|(?:All|all) (?:provided|available) (?:evidence|entries|claims)\\b[^.\\n]*?\\b(?:documented|classified)\\b[^.\\n]*\\.)')
LEDGER_SUBJECT = re.compile("\\b(?:[Tt]he|[Tt]his) (?:provided |available |current )?(?:evidence )?ledger\\b(?=\\s+(?:does not|doesn['’]t|contains no|contains nothing|lacks|has no|provides no|offers no|makes no|is silent|(?:also |further )?(?:does not|do not)))")
LEAK_NOTE = re.compile('(?<=[.!?:;)\\]*\\"”])\\s+\\*(?!(?:Date|Scope|Figure) check|The sources also discuss)(?:Note|Correction|Clarification|Self-correction|Wait|Actually|Revision|Re-?evaluation|Reasoning|On reflection)\\s*:(?:[^\\n]*?\\*(?=\\s*(?:\\[[^\\]\\n]*\\]\\s*)*$)|[^*\\n]*$)', re.I)
def alleged_source(c: 'Claim') -> str:
    """who an alleged claim with no attribution is alleged by, for writing: the originator the page names,
    else the page's host. The claim's text is never changed."""
    if (c.status or '') != 'alleged' or (c.attribution or '').strip():
        return c.attribution or ''
    return (c.originator or '').strip() or host_of(c.url)


def with_alleged_sources(claims: Dict[str, 'Claim']) -> Dict[str, 'Claim']:
    """Copies of the claims with alleged_source() as attribution where it was empty; the ledger
    itself is left as extracted."""
    from dataclasses import replace
    return {k: replace(c, attribution=alleged_source(c)) if c.status == 'alleged' and (not (c.attribution or '').strip()) else c for k, c in claims.items()}


# A title or an initial before a name ("Mr. Huang", "Colette M.
SENT_SPLIT = re.compile('(?<![A-Z]\\.[A-Z]\\.)(?<!\\bMr\\.)(?<!\\bMs\\.)(?<!\\bMrs\\.)(?<!\\bDr\\.)(?<!\\bProf\\.)(?<!\\bSen\\.)(?<!\\bRep\\.)(?<!\\bGov\\.)(?<!\\bGen\\.)(?<!\\bSt\\.)(?<!\\b[A-Z]\\.)(?<=[.!?])\\s+(?=[A-Z0-9*\\[\\"“(])')


def cite_ids(group: str) -> List[str]:
    """Claim ids in one citation bracket: "C3", "C3, C7", and ranges "C33–C40"."""
    out = []
    for a, b in re.findall('C(\\d+)(?:\\s*[–-]\\s*C?(\\d+))?', group):
        lo, hi = (int(a), int(b or a))
        out += [f'C{i}' for i in range(lo, min(hi, lo + 50) + 1)] if hi >= lo else [f'C{lo}']
    return out


def claim_date(c: 'Claim') -> str:
    """The claim's date as the checks and the writer read it (drops a year the source does not give)."""
    d = c.date or ''
    if c.date_note and re.match('(?:19|20)\\d{2}-\\d', d):
        return d[5:]
    return d

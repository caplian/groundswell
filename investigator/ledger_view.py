"""The writer's prompts and the helpers that format claims for them. Claims are investigator.io014.Claim."""
import re
import urllib.parse
from typing import Dict, List
TIER_NAMES = {1: 'primary record', 2: 'reporting', 3: 'analysis or community', 4: 'social or unsourced'}

def _host(url: str) -> str:
    return (urllib.parse.urlparse(str(url or '')).netloc or '').lower().removeprefix('www.')
SECTION_PROMPT = 'Write one section of an investigative report from the claims below, and nothing else. They are the\nclaims found for this sub-question only; other sections of the report hold other claims.\n\nSub-question: {subq}\n\nClaims found for this question (id | status | tier | claim | source):\n{ledger}\n\nWrite in {language}. Use exactly these three bold labels, in this order:\n**Documented** (claims with status documented, or stated by a primary record)\n**Reported or alleged** (everything else; always say who reports or alleges it)\n**Not found** (what this sub-question asks that these claims do not answer; say "the claims found for this question",\nnever "the ledger" or "the evidence": you do not see the rest of the report)\nCite every statement with its claim id like [C3]. Use only these claims: no outside knowledge, no guesses.\nA relationship between people or companies is not evidence of wrongdoing; do not imply it. If there are no claims,\nwrite only the Not found part and say nothing was found.\nSequence is not cause: when one event follows another, do not say it caused or led to it unless a source states\nthat, and then say who states it.\nNever join figures from different claims into one statement: two claims may count different things (a subset and a\ntotal, one country and all countries). Give each figure with its own claim and say what it counts.'
_DOC_LABEL = '**Documented** (claims with status documented, or stated by a primary record)'
_DOC_LABEL_T1 = '**Documented** (only claims with status documented from a T1 primary record)'
_OTHER_LABEL = '**Reported or alleged** (everything else; always say who reports or alleges it)'
_OTHER_LABEL_T1 = '**Reported or alleged** (everything else, documented claims from T2-T4 sources included; always say who reports or alleges it)'

def section_prompt() -> str:
    return SECTION_PROMPT.replace(_DOC_LABEL, _DOC_LABEL_T1).replace(_OTHER_LABEL, _OTHER_LABEL_T1)
CROSS_PROMPT = 'From the evidence ledger below, write the final cross-cutting part of an investigative report.\n\nRequest: {question}\n\nLedger (id | status | tier | claim | source):\n{ledger}\n\nWrite in {language}, with exactly these headings:\n## Competing explanations\nAt least two explanations of the main event when the ledger allows. For each: what supports it [C#], what would\nconfirm it, what would refute it, and what is missing. If the ledger supports only one, say so.\n## Contradictions\nClaims in the ledger that disagree, citing both ids. This includes different dates, amounts, counts or figures given\nfor the same event or the same measure (for example two values for one total). List only real conflicts: two sources\nthat cannot both be right about the same thing. Before listing a pair, check that both describe the same thing:\ndifferent steps of one process (decided, announced, filed, effective) have their own dates and do not conflict; a\nparty that says one thing and later says or does another has changed its position, which is not a conflict between\nsources. Put such sequences in the Timeline instead. Do not list differences of wording, detail or scope, or a claim\nsomeone merely disputes without evidence. Write "none found" if there are none.\n## Timeline\nEvents of this case only (the conduct, how it came to light, investigations, charges, penalties, and changes the\ncase itself caused), with a full date (year included, as shown in the ledger), in date order, citing ids. Leave out a\nparty\'s history that no claim ties to the case. Put claims whose date shows "(year unstated)" or is empty in a short\nseparate list "Undated", never in the dated order.\n## What the evidence does not establish\nThe central facts of the request that the ledger leaves unproven: for example who ultimately controlled or benefited,\nhow much money or how many goods actually went where and to whom, who knew what and when, and whether conduct was\nintended. Name each gap in one line. Where a ledger claim itself states a limit (a party says it cannot estimate or\nidentify something, an investigation found no evidence, a document leaves a name out), say so and cite it [C#].\n## Open leads for a human reporter\nSpecific records, documents or parties to request or check next (name the registry, filing type or party), based only\non gaps in the ledger.\nUse only the ledger. Never present an allegation as established fact. Sequence is not cause: do not say one event\ncaused another unless a ledger claim states it, and then say who states it. Finish every section.\nKeep each section short enough that all five fit.'
_EXPLAIN_OLD = 'At least two explanations of the main event when the ledger allows. For each: what supports it [C#], what would\nconfirm it, what would refute it, and what is missing. If the ledger supports only one, say so.'
_EXPLAIN_NEW = 'At least two explanations of the main event when the ledger allows. For each:\n- For: the claims that support it [C#]. An explanation no claim supports is not listed.\n- Against: the claims of the ledger that speak against it [C#], or "none".\n- What would confirm it, what would refute it, and what is missing.\nIf the ledger supports only one, say so.'
_EXPLAIN_REQUEST = '\nClaims {ids} say that a party acted at another party\'s request, demand, pressure, instruction, assurance or\nincentive. For each explanation that relies on one of them, say whether a primary-record (T1) claim of the ledger\ndocuments that same act (the request, demand, pressure, instruction, assurance or incentive itself): cite it, or write\n"no claim in this report documents <it>". Each claim documents only its own kind of act: input documents input, an\nassurance documents an assurance, and neither documents a request, demand, pressure or lobbying; when such a claim is\nthe closest evidence, cite it for what it states ("[C#] documents <party>\'s input, not a request"). Write the "no claim" sentence only when the ledger holds a T1 claim from\nthe acting party\'s own records (its filings, releases or official statements); otherwise say only who states the\ninfluence. Never write that no record exists.'
_PARTY_AFTER = "\\s+(?:the\\s+)?(?:[A-Z][\\w.&'’-]*|board|government|administration|regulators?|prosecutors?|court|department|ministry|committee)"
_INFLUENCE = re.compile('\\b(?:(?i:at the (?:request|behest|urging|direction|instruction|insistence|demand)s? of)|(?i:(?:requested|demanded|instructed|ordered|urged|pressed|pressured|directed|lobbied|asked) by)' + _PARTY_AFTER + '|(?i:(?:requests?|demands?|pressure|instructions?|lobbying|urging|assurances?|incentives?) (?:from|of|by)|under (?:\\w+ )?pressure|after (?:being )?(?:asked|told|pressured|lobbied|urged)))\\b')
_IN_RETURN = re.compile('\\bin (?:exchange|return) for\\b', re.I)
_INCENTIVE_WORD = re.compile('\\b(?:brib\\w*|kickbacks?|requests?|demands?|favou?rs?|promis\\w*|assurances?|incentives?)\\b', re.I)
_INFLUENCE_NOT = re.compile('\\b(?:not|no|never|without|rather than|instead of|denie[sd]|deny|if|unless|whether)\\s+(?:\\w+\\s+){0,2}$', re.I)

def _influence(text: str) -> bool:
    for m in _INFLUENCE.finditer(text):
        if not _INFLUENCE_NOT.search(text[:m.start()]):
            return True
    return bool(_IN_RETURN.search(text) and _INCENTIVE_WORD.search(text))

def influence_claims(claims: List['Claim']) -> List[str]:
    """Ids of claims that attribute a party's action to another party's request, demand, pressure, instruction,
    assurance or incentive."""
    return [c.id for c in claims if _influence(c.claim or '')]

def cross_prompt(claims: List['Claim']) -> str:
    """CROSS_PROMPT: the Competing explanations part asks for evidence for and against,
    and, when the ledger has influence claims, whether a record documents them."""
    ids = influence_claims(claims)
    extra = _EXPLAIN_REQUEST.format(ids=', '.join(ids[:12])) if ids else ''
    return CROSS_PROMPT.replace(_EXPLAIN_OLD, _EXPLAIN_NEW + extra.replace('{', '{{').replace('}', '}}'))
SHORT_SECTION_PROMPT2 = "This question of an investigation has no evidence of its own. The claims below were\nestablished in other parts of the report.\n\nQuestion: {subq}\n\nClaims (id | subject | status | where established | claim):\n{rows}\n\nWrite at most three sentences in {language}: what these claims show for this question, citing ids like [C3], and\nwhat stays unknown. Each claim is about its own subject: never apply it to another person or party. A claim whose status\nis reported or alleged is someone's account: say whose. Do not restate details that do not answer this question. Never\npresent an allegation as fact."
LEDGER_IN_PROMPT = 500
STEP_DAYS = 3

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

def alleged_source(c: 'Claim') -> str:
    """who an alleged claim with no attribution is alleged by, for writing: the originator the page names,
    else the page's host. The claim's text is never changed."""
    if (c.status or '') != 'alleged' or (c.attribution or '').strip():
        return c.attribution or ''
    return (c.originator or '').strip() or _host(c.url)

def with_alleged_sources(claims: Dict[str, 'Claim']) -> Dict[str, 'Claim']:
    """Copies of the claims with alleged_source() as attribution where it was empty; the ledger
    itself is left as extracted."""
    from dataclasses import replace
    return {k: replace(c, attribution=alleged_source(c)) if c.status == 'alleged' and (not (c.attribution or '').strip()) else c for k, c in claims.items()}


def ledger_text(claims: List['Claim'], limit: int = 60) -> str:
    """The claims as the writer's prompts show them (one row per claim), alleged claims with their source filled in."""
    rows = []
    for c in claims[:limit]:
        attribution = alleged_source(c)
        who = f' ({attribution})' if attribution else ''
        day = _claim_date(c)
        when = f' | date {day}' + ('' if re.search('\\d{4}', day) else ' (year unstated)') if day else ''
        extra = f', {c.corroborated_by} independent originators' if c.corroborated_by > 1 else ''
        if c.repeats > c.corroborated_by:
            extra += f', repeated on {c.repeats} pages'
        rows.append(f'{c.id} | {c.status}{who} | T{c.tier} {TIER_NAMES[c.tier]}{extra} | {_claim_text(c)}{when} | {_host(c.url)}')
    return '\n'.join(rows) or '(empty)'

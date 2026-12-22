"""Planning prompts and rules, pure: the scope, query and lead prompts, when two queries or two lead questions are the
same, which names are government bodies, and how a claim's date and text are shown to the planner.

No hand changes."""
import re
TIER_NAMES = {1: 'primary record', 2: 'reporting', 3: 'analysis or community', 4: 'social or unsourced'}
_ROLE_WORDS = {'chief', 'officer', 'president', 'vice', 'director', 'executive', 'manager', 'head', 'senior', 'company', 'corporation', 'inc', 'ltd', 'former', 'interim', 'board', 'member', 'founder', 'the', 'and', 'of'}

def _norm(text: str) -> str:
    return re.sub('[\\W_]+', ' ', str(text or '').lower()).strip()

def _tokens(text: str) -> set:
    return {t for t in _norm(text).split() if len(t) > 2}

def _same_claim(a: str, b: str) -> bool:
    ta, tb = (_tokens(a), _tokens(b))
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.7

def _similar(a: str, b: str, threshold: float) -> bool:
    ta, tb = (_tokens(a), _tokens(b))
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= threshold
_LEGAL_FORMS = {'inc', 'incorporated', 'ltd', 'llc', 'llp', 'lp', 'corp', 'corporation', 'co', 'company', 'plc', 'gmbh', 'limited', 'pte', 'pty', 'sdn', 'bhd', 'sa', 'ag', 'nv', 'bv', 'ab', 'asa', 'oyj', 'spa', 'srl', 'kk', 'as', 'aps', 'ou', 'oy', 'ooo', 'oao', 'zao', 'pao', 'jsc', 'pjsc', 'ojsc', 'cjsc', 'sarl', 'kft', 'doo', 'tov', 'pt', 'tbk'}
SCOPE_PROMPT = 'You scope an investigation.\n\nUser request:\n{question}\n{focus_line}\nReturn ONLY JSON: {{"premise": "...", "parties": ["..."], "subquestions": ["...", "..."]}}\n- parties: the organisations the request itself names, exactly as written ([] if none).\n- premise: the triggering event or claim in one short, checkable sentence that must be established from\n  sources first ("" if the request has no such event).\n- subquestions: if the request lists numbered or bulleted points, keep each one as one sub-question, in the same\n  order and language. If it is only an event or a claim, cover these angles that investigators use: what exactly\n  happened and when; the reasons officially given; who gains and who loses; legal, regulatory or government\n  actions connected to it; the business relationships, ownership and funding of the parties named; where those\n  parties are registered, owned and operate; and what else could explain it. When the subject is a company, also\n  cover the checks any business reporter runs: sanctions, export or trade-control issues involving it or its\n  customers, distributors and intermediaries; its main subsidiaries and acquisitions and who owned them before;\n  where its operations, research and key suppliers are located, by country; and related-party dealings in its\n  filings. Hold every party and country to the same standard. Order the sub-questions by how much they can add,\n  most informative first: the event itself, then ownership, subsidiaries, funding and footprint by country, then\n  legal, sanctions and trade-control questions, and last the reasons given and the alternative explanations, so that\n  if time runs out the cheapest-to-answer headline questions are the ones left. At most 8 (more only when the request itself lists\n  more points). Same language as the request.\n- Do not add facts of your own.'
QUERY_PROMPT = 'Plan web searches for one sub-question of an investigation.\n\nSub-question: {subq}\nPremise: {premise}\n{have}\nReturn ONLY a JSON array of 3 or 4 search queries. At least one must aim at primary records (regulatory filings,\ncompany registries, court dockets, official statements or releases) and at least one at independent reporting.\nUse names exactly as written. Keep each query short, no surrounding quotes.'
LEAD_PROMPT = 'You are an investigative reporter reading the evidence gathered so far. Decide what to chase next.\n\nRequest: {question}\n{focus_line}Sub-questions already covered:\n{covered}\n\nEvidence ledger (id | status | tier | claim | source):\n{ledger}\n\nPick up to {n} leads, spread over these angles (skip an angle the evidence gives no thread for):\n- money: who funded, paid, bought or owns what, and through which vehicle\n- goods: shipments, transfers, or anything missing, unaccounted for or unexplained; gaps between what was\n  officially stated and what records show\n- people: public roles only (officers, directors, officials, intermediaries) and how they connect to the parties\n- legal and regulatory trail: investigations, filings, court cases, rules and sanctions that touch the parties\n- timing: what else was happening around the event, in the days before and after: filings, votes, rulings, contracts\n  or announcements by the same parties, their regulators or their counterparties. List what was happening; a date\n  coincidence is not intent, and ordinary routine on the same dates counts against reading anything into it\n- jurisdiction and footprint: where each party is registered, owned, funded and operating, applying the same\n  scrutiny to every country and party, none more and none less\n- who benefits, and what else could explain it\n- challenge: exactly one lead per round that tries to break the leading account: official denials, reports that\n  contradict it, and the strongest competing explanation. Name the account it tests\nPrefer parties that appear in records or only in passing (subsidiaries, intermediaries, funders, former owners,\ncounterparties) over the headline names everyone already covers. Do not repeat a covered sub-question. A\nrelationship is a lead, not a finding of wrongdoing. Do not take any company\'s or government\'s account at face value.\nAlso list, from the ledger only:\n- "records_for": up to {n} ORGANISATIONS (companies, banks, funds, firms) worth looking up in registries and filings.\n  Never a government body (ministry, department, agency, regulator, court, prosecutor, legislature): they are the ones\n  investigating, and a registry search by their name returns everything they publish.\n  Never a person: people share names.\n- "people_for": up to {n} people worth looking up in filings, each with "context", the employer or role exactly as\n  the ledger states it, so that a namesake is not mistaken for them.\nReturn ONLY JSON: {{"records_for": ["organisation"], "people_for": [{{"name": "full name", "context": "employer or role"}}], "leads": [{{"angle": "money | goods | people | legal | jurisdiction | timing | benefit | challenge", "why": "what in the evidence points to it", "subquestion": "a concrete question to investigate"}}]}}\nSame language as the request. Use only names that appear in the ledger.'
LEDGER_IN_PROMPT = 500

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
_GOV_BODY = re.compile('\\b(?:Department|Ministry|Office|Secretary|Attorney General)\\s+(?:of|for)\\b|\\b(?:Attorney General|Prosecutor|Prosecution Service|Police|Parliament|Senate|Congress|Supreme Court|House of Representatives|House Committee|Senate Committee|Government of|Federal Reserve)\\b|\\b(?:Supreme|District|High|Appeals?|Circuit|Federal|Chancery|Bankruptcy|City|Regional|Administrative) Court\\b|\\bCourt of\\b|\\bTribunal\\b|\\b(?:House|Senate)\\s+(?:[A-Z]\\w*\\s+){0,3}Committee\\b|\\bSelect Committee\\b|^(?:the\\s+)?(?:U\\.?S\\.?|US|United States|UK|EU|European|Federal|State|National|[A-Z][a-z]+(?:ian|ish|ese|ch|an|ic))\\s+(?:[A-Z][\\w&]*\\s+){0,3}(?:Department|Agency|Commission|Authority|Administration|Service|Committee|Regulator|Inspectorate|Directorate|Ministry)\\b|\\bCentral Bank\\b|\\bNational Bank of\\b|\\b(?:Commerce|Treasury|Justice|State|Defense|Energy|Homeland Security|Labor) Department\\b|\\b(?:Financial (?:Supervisory |Conduct |Services )?Authority|Finanstilsynet|Finantsinspektsioon|FinCEN|Securities and Exchange Commission|Department of Justice|Bureau of Industry and Security|Federal Bureau of Investigation)\\b|\\b(?:DOJ|BIS|FBI|SEC|OFAC|CFTC|FTC|IRS|DHS)\\b')
_COMPANY_END = _LEGAL_FORMS | {'company', 'corp', 'holdings', 'holding', 'group', 'limited'}

def is_government_body(name: str) -> bool:
    n = ' '.join(str(name or '').split())
    words = _norm(n).split()
    if words and words[-1] in _COMPANY_END:
        return False
    return bool(_GOV_BODY.search(n))

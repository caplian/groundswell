"""Where a legal case stands, from the prosecutors and courts themselves. After the base questions, one search per country where the
evidence shows a proceeding is limited to that country's official hosts; only pages that name the case are read.

What such a page proves is the procedural step and what the prosecutor alleges, not that the allegation is true: the
hosts get no better tier here than `claim_rules.source_tier` gives them. Rulings published without names are not read:
a date and a court do not identify a case."""
from __future__ import annotations

import re
from typing import Dict, List, Sequence, Tuple

from investigator.claim_rules import _fold

MAX_COUNTRIES = 3
RESULTS = 8
PAGES = 8                   # pages read in all, shared between the countries
QUESTION = "Where does each legal proceeding stand, according to prosecutors and courts?"

# country -> (official hosts, words added to the case name in its language, what in a claim points to that country)
COUNTRIES: Dict[str, Tuple[Tuple[str, ...], str, str]] = {
    "Portugal": (("ministeriopublico.pt", "tribunalconstitucional.pt", "stj.pt", "csm.org.pt"),
                 "recurso decisão tribunal acusação arquivamento",
                 r"portug\w*|lisbo[an]|lisbon|dciap|ministerio publico"),
    "Switzerland": (("bundesanwaltschaft.ch", "news.admin.ch", "bstger.ch", "bger.ch"),
                    "Federal Criminal Court judgment conviction appeal",
                    r"swiss|switzerland|bellinzona|geneva|office of the attorney general of switzerland"),
    "United States": (("justice.gov", "uscourts.gov", "sec.gov", "cftc.gov"),
                      "guilty plea sentence dismissal court decision appeal",
                      r"(?-i:U\.?S\.?)|united states|doj|department of justice|fbi|(?:southern|northern|eastern|western) district of"),
    "Brazil": (("mpf.mp.br", "stf.jus.br", "stj.jus.br", "gov.br"),
               "acordo de leniência condenação recurso decisão",
               r"brazil\w*|brasil\w*|mpf|petrobras|lava jato|car wash"),
}
_COUNTRY = {c: re.compile(rf"(?<!\w)(?:{marks})(?!\w)", re.I) for c, (_, _, marks) in COUNTRIES.items()}
_PROCEEDING = re.compile(r"\b(?:prosecut\w+|indict\w+|charged with|criminal|convict\w+|plead\w*|pled|guilty|sentenc\w+|acquit\w+|"
                         r"trial|appeal\w*|court|arguidos?|formal suspects?|arrest\w*|detained|inquiry|bribery|corruption)\b", re.I)
MIN_CLAIMS = 2


def countries(question: str, claims: Sequence[str]) -> List[str]:
    """Where the evidence shows a legal proceeding: the countries with most such claims first, at most three. One
    named in the question needs no second claim."""
    n = {c: 0 for c in COUNTRIES}
    for text in (_fold(c) for c in claims):
        if _PROCEEDING.search(text):
            for c, rx in _COUNTRY.items():
                n[c] += bool(rx.search(text))
    asked = {c for c, rx in _COUNTRY.items() if rx.search(_fold(question))}
    found = [c for c in COUNTRIES if n[c] >= MIN_CLAIMS or (n[c] and c in asked)]
    return sorted(found, key=lambda c: (c not in asked, -n[c]))[:MAX_COUNTRIES]


def query(question: str, country: str) -> str:
    """The question without its request words, then the country's words for an outcome."""
    name = re.sub(r"['\u2019]s\b", "", question)
    name = re.sub(r"(?i)^\s*(?:please\s+)?(?:investigate|research|look into)\s+(?:the\s+)?|\b(?:cases?)\b|\?", " ", name)
    return re.sub(r"\s+", " ", f"{name} {COUNTRIES[country][1]}").strip()


def hosts(country: str) -> Tuple[str, ...]:
    return COUNTRIES[country][0]


# A prosecutor is a party: its page proves the step it took, what a court decided and what a defendant admitted.
# The SEC's and the CFTC's own announcements accuse too; a company's filing on sec.gov is the company's record.
_PROSECUTORS = re.compile(r"//(?:[\w-]+\.)*(?:(?:justice\.gov|ministeriopublico\.pt|mpf\.mp\.br|bundesanwaltschaft\.ch|cftc\.gov)"
                          r"(?::\d+)?(?:/|$)|sec\.gov/(?:litigation|news|newsroom|enforcement)\b)", re.I)
# Whole phrases where a word alone also fits an accusation ("agreed to pay bribes", "filed false reports", "bribed a
# judge"). A step this misses only becomes "reported by the prosecutors".
_STEP = re.compile(r"\b(?:plead\w*|pled|guilty|admit\w*|admission|acknowledg\w*|"
                   r"(?:plea|prosecution|settlement|leniency|cooperation) agreement|agreed to (?:plead|settle|admit|forfeit|resolve)|"
                   r"charged with|charges|indict\w*|convict\w*|sentenc\w*|acquit\w*|fined|penalt(?:y|ies)|forfeit\w*|"
                   r"(?:court|judge|jury|tribunal)\b[^.]{0,40}\b(?:ruled|ordered|rejected|found|decided|dismissed|upheld|denied|granted|approved|released|reduced|confirmed)|"
                   r"court'?s?\b[^.]{0,30}\b(?:decision|ruling|order|judgment)|on trial|trial (?:began|begins|starts|date)|appeal\w*|"
                   r"dismiss(?:ed|al)|archived|case (?:was )?closed|filed (?:an? |the |its )?(?:\w+ )?(?:motion|complaint|affidavit|charges|indictment|appeal|information)|"
                   r"warrants?|searches|arrested|detained|investigation|inquir(?:y|ies)|unsealed|settled|alleg\w*|arguidos?)\b", re.I)


def status_on_page(url: str, claim: str, status: str, attribution: str) -> Tuple[str, str]:
    """(status, attribution): on a prosecutor's page a claim that names no step, ruling or admission is what the
    prosecutor says ("reported"), never "documented"."""
    if status == "documented" and _PROSECUTORS.search(url) and not _STEP.search(claim):
        return "reported", attribution or "the prosecutors"
    return status, attribution

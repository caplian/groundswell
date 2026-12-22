"""The typed evidence record of one claim: who says it, how firmly, from what kind of source, and when - derived by
code from fields the claim already has, kept in Claim.extra["ev"] so the claim and its identity anchors are unchanged. A field code cannot fill is "unknown", never a default: every unknown is counted (`unknown_counts`)."""
from __future__ import annotations

import re
import urllib.parse
from typing import Dict, List, Optional

UNKNOWN = "unknown"

# who states it: words of the speaker's own name (any language the cases use), most specific first
_KINDS = [
    ("court", r"\b(?:court|tribunal|judge|court of justice|chief justice|magistrate|chamber|senate of the|bgh|olg|landgericht|cassazione|"
              r"supremo|relaç[aã]o|stj|tribunale|gericht|juez|juzgado|audiencia)\b"),
    ("prosecutor", r"\b(?:prosecutors?|prosecution|attorney general|attorney'?s office|u\.s\. attorney|district attorney|"
                   r"department of justice|doj|justice department|minist[eé]rio p[uú]blico|procura(?:dor|doria|tore)?|"
                   r"staatsanwaltschaft|fiscal[ií]a|parquet|dciap|eppo|olaf|pgr|procuradoria-geral)\b"),
    ("regulator", r"\b(?:sec|securities and exchange|regulators?|commission|authority|autoridade|cmvm|bafin|consob|"
                  r"cnmv|ofac|department of commerce|bureau of industry|finra|fca|competition)\b"),
    ("ngo", r"\b(?:amnesty|greenpeace|transparency international|human rights watch|global witness|ngo|"
            r"foundation|public eye|associa[çc][aã]o|opera[çc][aã]o nariz|charity|institute|instituto)\b"),
    ("party_political", r"\b(?:party|partido|parti|partei|labour|socialist|social democrat)\b"),
    ("government", r"\b(?:government|ministry|minister|white house|parliament|congress|senate|bundestag|department of|"
                   r"attorney general of|governor|state of|"
                   r"treasury|office of the|"
                   r"governo|governor|mayor|president(?! of the (?:company|board)))\b"),
    ("company", r"\b(?:corporation|corp\.?|inc\.?|ltd|plc|s\.a\.|ag|gmbh|spa|bank|group|company|board of directors|"
                r"spokes(?:man|woman|person)|proxy statements?|def 14a|form 8-k|10-k|annual report|press releases?|"
                r"quarterly|financial report|board|chair|properties|consultores|consultants?|advisors?|partners|"
                r"holdings?|capital|ventures|lda|sl|bv|nv)\b"),
    ("academic", r"\b(?:university|professor|researchers?|study|journal|et al\.?)\b"),
    ("anonymous", r"\b(?:sources?|people familiar|person familiar|anonymous|unnamed|insiders?)\b"),
    ("outlet", r"\b(?:news|times|journal|post|reuters|bloomberg|associated press|ap|bbc|cnn|cbs|nbc|abc|npr|"
               r"guardian|financial times|ft|público|expresso|observador|spiegel|zeit|repubblica|corriere|el pa[ií]s|"
               r"editorial|cnbc|propublica|politico|axios|wsj|yahoo|forbes|fortune|el confidencial|eco|sapo|"
               r"revista|imprensa|lusa|rtp|sic|tvi|jornal|di[aá]rio)\b"),
]
_KIND_RE = [(k, re.compile(p, re.I)) for k, p in _KINDS]

_JOURNAL_HOSTS = ("ncbi.nlm.nih.gov/pmc", "pmc.ncbi.nlm.nih.gov", "europepmc.org", "arxiv.org", "biorxiv.org",
                  "medrxiv.org", "ssrn.com", "doi.org", "sciencedirect.com", "springer.com", "nature.com", "wiley.com",
                  "tandfonline.com", "jstor.org", "plos.org", "frontiersin.org", "mdpi.com", "academic.oup.com")
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s\"<>]+", re.I)
_JOURNAL_WORDS = re.compile(r"\b(?:journal of|et al\.|abstract|doi:|preprint|peer[- ]reviewed|vol\. \d+)\b", re.I)
_RECORD_PATHS = re.compile(r"/(?:Archives/edgar|cgi-bin/browse-edgar|opinions?|judgments?|rulings?|press-?releases?|"
                           r"pressemitteilungen|comunicados?|acordaos?|documents?/(?:filing|order))\b", re.I)

_DATEISH = (r"\s+(?:the\s+|o\s+|a\s+|dem\s+|il\s+)?(?:\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|"
            r"janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|"
            r"januar|februar|märz|mai|juni|juli|oktober|dezember|gennaio|febbraio|marzo|aprile|maggio|giugno|"
            r"luglio|settembre|ottobre|dicembre|early|late|mid|end of|spring|summer|autumn|fall|winter)\w*)")
_BOUND = [("before", re.compile(r"\b(?:before|by|until|no later than|prior to|antes de|até|vor|bis|entro|prima del?)" + _DATEISH, re.I)),
          ("after", re.compile(r"\b(?:after|since|from|following|depois de|desde|seit|nach|dopo|dal)" + _DATEISH, re.I)),
          ("as of", re.compile(r"\b(?:as of|at the time|ainda|atualmente|derzeit|attualmente)\b", re.I))]
_PERSON = re.compile(r"^(?:(?:Dr|Mr|Ms|Mrs|Prof)\.?\s+)?[A-ZÀ-Ý][\w'’.-]+(?:\s+(?:de|da|do|dos|van|von|di|del|la)?\s*[A-ZÀ-Ý][\w'’.-]+){1,3}(?:\s*\(.*\))?$")


def speaker_kind(name: str, parties=()) -> str:
    """The kind of speaker. A company, person or unnamed kind that is one of the case's parties (whoever the case is
    about) is "party": its statements are a party's own account. Official kinds (court, prosecutor, regulator,
    government) and outlets keep their kind even when a party's name is in them ("Banco de Portugal")."""
    kind = next((k for k, rx in _KIND_RE if name and rx.search(name)), None)
    if kind is None:
        kind = "person" if name and _PERSON.match(name.strip()) else UNKNOWN
    low = (name or "").lower()
    if kind in ("company", "person", UNKNOWN) and any(p and len(p) > 2 and p.lower() in low for p in parties):
        return "party"
    return kind


def host(url: str) -> str:
    return (urllib.parse.urlparse(url or "").netloc or "").lower().removeprefix("www.")


def _party_host(url: str, parties) -> bool:
    h = host(url).replace("-", "")
    return any(p and len(p) > 3 and re.sub(r"\W", "", p.lower()) in h for p in parties)


def source_kind(url: str, title: str, quote: str, tier: int, parties=()) -> str:
    """record | journal | company | press | other: content signals first (DOI, journal wording), the host only as one
    signal. A paper on a .gov journal host (PubMed Central) is a journal article, never a record; a party's own site
    (its press releases) is the company's account, never a record."""
    u = (url or "").lower()
    if _party_host(url, parties):
        return "company"
    text = f"{title or ''} {quote or ''}"
    journalish = any(h in u for h in _JOURNAL_HOSTS) or bool(_DOI.search(u)) or bool(_JOURNAL_WORDS.search(text))
    if journalish:
        return "journal"
    if tier == 1 or _RECORD_PATHS.search(u):
        return "record"
    if tier == 2:
        return "press"
    return "other" if tier in (3, 4) else UNKNOWN


_PREFIX = re.compile(r"^\s*(by|before|until|after|since|from|as of)\b", re.I)
_PREFIX_KIND = {"by": "before", "before": "before", "until": "before", "after": "after", "since": "after",
                "from": "after", "as of": "as of"}
_STATE = re.compile(r"\b(?:is|are|remains?|has been|have been|is being|are being|continues? to|still|currently|"
                    r"faces?|facing|holds?|serves?|owns?)\b", re.I)


_RANGE = re.compile(r"\b(?:between\b.{1,40}?\band\b|from\b.{1,40}?\b(?:to|until|through)\b|entre\b.{1,40}?\be\b|"
                    r"zwischen\b.{1,40}?\bund\b|tra\b.{1,40}?\be\b)\s*(?-i:\d|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|"
                    r"[A-Z][a-z]+ \d{4}|early|late|mid))", re.I)


def date_kind(claim_text: str, date: str) -> str:
    """How the date bounds the claim: a prefix the extraction wrote first; then a state the claim
    describes in the present (true as of the date, not an event on it); then bound words before a date; else "on"."""
    if not date:
        return UNKNOWN
    m = _PREFIX.match(date)
    if m:
        return _PREFIX_KIND[m.group(1).lower()]
    if _RANGE.search(claim_text or ""):
        return "range"
    for kind, rx in _BOUND:
        if rx.search(claim_text or ""):
            return kind
    if _STATE.search(claim_text or ""):
        return "as of"
    return "on"


def stance(status: str, source: str) -> str:
    """How firmly the claim stands, from the extraction's label and the source: "documented" only when the page is
    itself the record (the extraction prompt's own definition); a documented label on any other page is "reported".
    Never raised: alleged and disputed stay."""
    if not status:
        return UNKNOWN
    return "reported" if status == "documented" and source != "record" else status


def record(c, page_dates: Optional[Dict[str, str]] = None, parties=()) -> dict:
    """The derived record of one claim (an io014.Claim or a dict with its fields)."""
    get = (lambda k, d="": (c.get(k) if isinstance(c, dict) else getattr(c, k, d)) or d)
    attribution, originator, url = str(get("attribution")).strip(), str(get("originator")).strip(), str(get("url"))
    if attribution:
        speaker, frm = attribution, "attribution"
    elif originator:
        speaker, frm = originator, "originator"
    else:
        speaker, frm = host(url) or UNKNOWN, "outlet" if host(url) else UNKNOWN
    if frm != "outlet":
        kind = speaker_kind(speaker, parties)
    else:                                    # the page's own host: a party's site is the party speaking
        kind = "party" if _party_host(url, parties) else "outlet"
    tier = int(get("tier", 0) or 0)
    status = str(get("status"))
    claim_text, date = str(get("claim")), str(get("date"))
    src = source_kind(url, str(get("title")), str(get("quote")), tier, parties)
    return {"speaker": speaker, "speaker_from": frm, "speaker_kind": kind, "stance": stance(status, src),
            "status": status or UNKNOWN, "source_kind": src,
            "stated_date": date or UNKNOWN, "page_date": (page_dates or {}).get(url) or UNKNOWN,
            "date_kind": date_kind(claim_text, date)}


def unknown_counts(records: List[dict]) -> Dict[str, int]:
    """For the run record (root problem 5): how many records leave each field unknown."""
    keys = ("speaker", "speaker_kind", "stance", "source_kind", "stated_date", "page_date", "date_kind")
    return {f"ev_unknown_{k}": sum(r.get(k) == UNKNOWN for r in records) for k in keys}


def with_stance(claims, ev: dict) -> list:
    """The ledger as the writer reads it: a claim the extraction called documented keeps
    that label only when its stance is documented (on the record itself), else it reads "reported". Only that label is
    ever replaced, so no change to stance() can raise a claim. claims.json keeps the extraction's label."""
    import dataclasses
    return [dataclasses.replace(c, status=ev[c.id]["stance"])
            if c.status == "documented" and c.id in ev and ev[c.id]["stance"] == "reported" else c for c in claims]


def _party_named(url: str, parties) -> str:
    """The party whose own site the page is on ("" if none): a company release is the company's account."""
    h = host(url).replace("-", "")
    return next((p for p in parties if p and len(p) > 3 and re.sub(r"\W", "", p.lower()) in h), "")


_BASIS_VERB = {"alleged": "alleged by", "disputed": "disputed by", "reported": "reported by"}


def basis(ev: dict, claims: dict, parties=()) -> dict:
    """What each claim rests on, for the network table's Basis column: "record", else "<alleged|disputed|reported> by
    <speaker>" from the label the writer reads (with_stance). A speaker that is only the host of a party's own site is
    named as the party ("reported by NVIDIA", not "reported by investor.nvidia.com")."""
    out = {}
    for i, r in ev.items():
        c = claims.get(i)
        st = r["stance"] if c is None else ("reported" if c.status == "documented" and r["stance"] == "reported" else c.status)
        if st == "documented":
            out[i] = "record"
            continue
        who = r["speaker"] or UNKNOWN
        if r["speaker_from"] == "outlet" and c is not None:
            who = _party_named(c.url, parties) or who
        out[i] = f"{_BASIS_VERB.get(st, 'reported by')} {who}"
    return out


def with_party_names(claims, parties) -> list:
    """A claim read on a party's own site with no attribution or originator gets the party as its originator, so a
    sentence says "(according to NVIDIA)", not "(according to investor.nvidia.com)"."""
    import dataclasses
    out = []
    for c in claims:
        who = "" if (c.attribution or "").strip() or (c.originator or "").strip() else _party_named(c.url, parties)
        out.append(dataclasses.replace(c, originator=who) if who else c)
    return out

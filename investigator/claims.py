"""The claim rules for one page's model reply (`extract_page`: which claims its quotes support, and how each is
stored) and the ledger merge (`merge`: a claim already in the ledger is a repeat of it, any other gets the next id)."""
from __future__ import annotations

from typing import Dict, List

from investigator.io014 import Claim
from investigator.types import Page


def by_id(ledger: List[Claim]) -> Dict[str, Claim]:
    return {c.id: c for c in ledger}


# ---- per-page extraction rules ----------------

import dataclasses as _dc
import re

from investigator import claim_rules as R
from investigator import foreign_terms as F

SAMPLE_LIMITS = {"anchor": 50, "extended": 50, "gap_forms": 50, "unsupported": 400, "foreign_kept": 200}

MAX_CLAIMS_PER_PAGE = 8
QUOTE_MAX = 400


def unknown_language(quote: str) -> bool:
    """A quote is_foreign does not take for another language yet with no English function word in six or more words
    (Dutch, Danish, Polish...): counted only, so the record shows what the support check never sees."""
    words = re.findall(r"[a-z]+", F._fold(quote).lower())
    return len(words) >= 6 and not F.is_foreign(quote) and not any(w in F._EN for w in words)

@_dc.dataclass
class PageResult:
    """What one page's model reply gives before it is merged into the ledger: candidate claims, counters and audit samples."""
    url: str
    item: int
    candidates: List[Claim] = _dc.field(default_factory=list)
    counters: Dict[str, int] = _dc.field(default_factory=dict)
    anchor_paths: Dict[str, int] = _dc.field(default_factory=dict)
    samples: Dict[str, List[dict]] = _dc.field(default_factory=dict)
    twin_only: set = _dc.field(default_factory=set)   # replays: claim texts that may only repeat a ledger claim

    def bump(self, name: str, n: int = 1) -> None:
        self.counters[name] = self.counters.get(name, 0) + n

    def sample(self, kind: str, row: dict) -> None:
        self.samples.setdefault(kind, []).append(row)


def extract_page(data, url: str, title: str, item: int, content: str, page: Page, cognates: bool = False,
                 foreign_ok=None, most: int = MAX_CLAIMS_PER_PAGE) -> PageResult:
    """The claims of one model reply that survive the claim rules, in reply order. `content` is the page text the model
    was shown (cut to max_content_chars); `page` the whole fetched page (its `content` and plain `alt_pages`).

    `foreign_ok(claim, quote)`: asked only for a claim the rules would drop whose quote is in another
    language; True keeps it (counted foreign_checked / foreign_kept, sampled), anything else leaves it dropped."""
    out = PageResult(url=url, item=item)
    items = ((data or {}).get("claims") or []) if isinstance(data, dict) else []
    tier = R.source_tier(url)
    for raw in items[:most]:
        if not isinstance(raw, dict):
            continue
        text, quote = str(raw.get("claim") or "").strip(), str(raw.get("quote") or "").strip()
        path, anchored_text = R.quote_anchor(quote, content, page.content, page.alt_pages)
        if not text or not path:
            out.bump("dropped_quotes")
            continue
        page_title = title or getattr(page, "title", "") or url
        subject, date = str(raw.get("subject") or ""), str(raw.get("date") or "")
        attribution = str(raw.get("attribution") or "")

        def gap_of(claim_text, q, **kw):
            gap = R.claim_gap(claim_text, q, page_title, subject, date, attribution, page=anchored_text, **kw)
            return F.still_missing(gap, claim_text, q, page_title, cognates=cognates)
        gap = gap_of(text, quote)
        if path == "bag":                     # every bag-path quote, kept or not
            out.sample("anchor", {"url": url, "claim": text[:200], "quote": quote[:400], "gap": gap[:8]})
        if gap and path != "bag":             # no extension on a page the model read in part
            for k, longer_q in enumerate(R.extend_quote_back(quote, R._back_text(quote, anchored_text, page, content)), 1):
                if not gap_of(text, longer_q):
                    out.sample("extended", {"url": url, "claim": text[:200], "quote": quote[:300], "extended": longer_q,
                                            "gap": gap[:8], "form": k, "added_chars": len(longer_q) - len(quote)})
                    quote, gap = longer_q, []
                    out.bump("quote_extended")
                    break
        if not gap and gap_of(text, quote, use_forms=False):        # kept only thanks to the number/name forms
            out.bump("gap_forms_kept")
            out.sample("gap_forms", {"url": url, "claim": text[:200], "quote": quote[:300]})
        if not gap:
            out.anchor_paths[path] = out.anchor_paths.get(path, 0) + 1
        if gap and foreign_ok is not None and F.is_foreign(quote):
            out.bump("foreign_checked")
            if foreign_ok(text, quote) is True:
                out.bump("foreign_kept")
                out.sample("foreign_kept", {"url": url, "claim": text[:200], "quote": quote[:400], "missing": gap[:8]})
                gap = []
        if gap and unknown_language(quote):
            out.bump("dropped_unknown_language")
        if gap:                               # the claim says more than its quote: not evidence
            out.bump("dropped_unsupported")
            out.sample("unsupported", {"url": url, "claim": text[:200], "missing": gap[:8], "quote": quote[:400],
                                       "title": str(page_title)[:120], "subject": subject[:80], "date": date[:40]})
            continue
        if len(quote) <= QUOTE_MAX:           # the stored quote holds the clause
            longer = R.keep_but_clause(text, quote)
            if longer and not gap_of(longer, quote):
                text = longer
                out.bump("kept_but")
        hedge_status = ""
        if len(quote) <= QUOTE_MAX:           # after the but-clause: both may add to one claim
            hedged, hedge_status = R.keep_hedge_clause(text, quote)
            if hedged and not gap_of(hedged, quote):
                text = hedged
                out.bump("kept_hedge")
            else:
                hedge_status = ""
        status = str(raw.get("status") or "reported").lower().strip()
        if hedge_status == "alleged" and status in ("documented", "reported"):
            status = "alleged"
        elif hedge_status == "reported" and status == "documented":
            status = "reported"
        fixed = F.fix_terms(text, quote)
        if fixed != text:
            out.bump("terms_fixed")
            text = fixed
        stored_quote = quote if len(quote) <= QUOTE_MAX else quote[:QUOTE_MAX].rsplit(" ", 1)[0]
        originator = str(raw.get("originator") or "")[:80]
        if not originator:
            originator = R.originator_from_text(page.content if path == "exact" else anchored_text, quote)[:80]
        c = Claim(id="", subq=item, claim=text, subject=subject, quote=stored_quote, url=url, title=page_title,
                  tier=tier, status=status if status in R._STATUSES else "reported",
                  attribution=R.clean_attribution(attribution, anchored_text)[:120], date=date[:20],
                  originator=originator, origins=[R._origin_key(originator, url)], repeats=1, corroborated_by=1,
                  also=[], found_at=0.0, date_note=R.page_year_note(date[:20], stored_quote, page_title, url,
                                                                    page.content))
        asked = str(raw.get("question", "")).strip()
        if asked.isdigit():                   # an official record is read for all of the run's questions
            c.extra["question"] = int(asked)
        out.candidates.append(c)
    return out


@_dc.dataclass
class LedgerState:
    """The ledger being built and the extraction counters of the run."""
    ledger: List[Claim] = _dc.field(default_factory=list)
    counters: Dict[str, int] = _dc.field(default_factory=dict)
    anchor_paths: Dict[str, int] = _dc.field(default_factory=dict)
    samples: Dict[str, List[dict]] = _dc.field(default_factory=dict)


def merge(state: LedgerState, result: PageResult, found_at) -> int:
    """Merge one page's result into the ledger, in merge order: a claim that is the same as one already in the ledger
    (earlier claims of this page included) is a repeat of it (and a new independent origin when its originator is
    new); any other gets the next id. Returns the claims added (the page's `n`: a page with only repeats added none).
    `found_at`: seconds into the run, or (replays) one value per claim added, in order. A candidate whose text is in
    `result.twin_only` and has no twin is left out (a replay re-offers a repeated claim on pages that may not be
    where it was found again)."""
    for k, v in result.counters.items():
        state.counters[k] = state.counters.get(k, 0) + v
    for k, v in result.anchor_paths.items():
        state.anchor_paths[k] = state.anchor_paths.get(k, 0) + v
    for kind, rows in result.samples.items():
        have = state.samples.setdefault(kind, [])
        have += rows[:max(0, SAMPLE_LIMITS[kind] - len(have))]
    kept = 0
    for c in result.candidates:
        key = c.origins[0]
        twin = next((t for t in state.ledger if R._same_ledger_claim(t.claim, c.claim)), None)
        if twin is None and c.claim in result.twin_only:
            continue
        if twin is not None:
            twin.repeats += 1
            if not any(R._same_origin(key, o) for o in twin.origins):
                twin.origins.append(key)
                twin.corroborated_by = len(twin.origins)
            continue
        at = found_at[kept] if isinstance(found_at, (list, tuple)) and kept < len(found_at) else \
            (found_at[-1] if isinstance(found_at, (list, tuple)) and found_at else found_at)
        c.id, c.found_at = f"C{len(state.ledger) + 1}", round(float(at or 0.0), 1)
        state.ledger.append(c)
        kept += 1
    return kept

"""Replaying a saved run: its web tape answers every outside call, its plan log every planning call, its record every
time-decided choice, and its kept claims stand in for the extraction."""
from __future__ import annotations

import collections
import re
from typing import Callable, Dict, List, Optional

from investigator import claim_rules as R
from investigator.claims import PageResult, extract_page
from investigator.gatherer import Gatherer, OrderedMerger, RecordTiming
from investigator.plan import RecordedPlanner


class LedgerReplay:
    """A page's model reply, rebuilt from the run's ledger: the claims the run kept from it, plus each claim the run
    found again elsewhere (repeats > 1) on any other page whose text holds its quote, as a repeat only (it never
    becomes a new claim: `twin_only`). The run's later origins of such a claim are given to its repeats in order.
    `offered` counts the repeats offered per claim id."""

    def __init__(self, ledger):
        self._by_url = collections.defaultdict(list)
        ordered = sorted(ledger, key=lambda c: int(c.id[1:]))
        for c in ordered:
            self._by_url[c.url].append(c)
        self._multi = [c for c in ordered if c.repeats > 1]
        self._k = collections.Counter()
        self.offered = collections.Counter()

    @staticmethod
    def _row(c, originator=None) -> dict:
        return {"claim": c.claim, "quote": c.quote, "subject": c.subject, "date": c.date, "attribution": c.attribution,
                "status": c.status, "originator": c.originator if originator is None else originator}

    def extract(self, url, title, item, subq, content, page, head="") -> PageResult:
        rows = [self._row(c) for c in self._by_url.get(url, [])]
        twins = set()
        for c in self._multi:
            if c.url == url or not R.quote_anchor(c.quote, content, page.content, page.alt_pages)[0]:
                continue
            self._k[c.id] += 1
            origin = c.origins[self._k[c.id]] if self._k[c.id] < len(c.origins) else c.origins[0]
            rows.append(self._row(c, origin))
            twins.add(c.claim)
            self.offered[c.id] += 1
        result = extract_page({"claims": rows}, url, title, item, content, page)
        result.twin_only = twins
        return result


def gatherer(record: dict, ledger: List, ctx, transport, records, screen_list=None, day=None) -> Gatherer:
    """A Gatherer that replays `record` (the saved run's JSON; `ledger`: its claims, typed)."""
    times = transport.fetch_times() if hasattr(transport, "fetch_times") else None
    timing = RecordTiming(record, ledger, ctx.clock, times)
    return Gatherer(ctx, transport, records, RecordedPlanner(record["plan_log"]), LedgerReplay(ledger), timing,
                    screen_list=screen_list, day=day, merger=OrderedMerger(timing.merge_order()))


_ROW = re.compile(r"^\| (.+?) \| (.+?) \| (.+?) \| (C\d+(?:, C\d+)*) \| T\d \|$", re.M)


class AmbiguousIds(ValueError):
    pass


def id_map(theirs: List, ours: List) -> Dict[str, str]:
    """The run's claim ids -> ours, matched by page, quote and claim text (whitespace aside). Our rules can drop a
    claim the run kept, and ids are given in order, so every later id moves: the run's recorded answers name claims
    by its ids. One page and quote can hold several claims, hence the claim text in the key. A key that two of our
    claims share, or two of the run's claims mapped to one of ours, stops the replay (AmbiguousIds) rather than
    route a claim's answers to another claim."""
    norm = lambda t: " ".join((t or "").split())
    key = lambda c: (c.url, norm(c.quote), norm(c.claim))
    by_key: Dict[tuple, str] = {}
    for c in ours:
        if key(c) in by_key:
            raise AmbiguousIds(f"our claims {by_key[key(c)]} and {c.id} share page, quote and claim text")
        by_key[key(c)] = c.id
    out, seen = {}, {}
    for c in theirs:
        if key(c) in by_key:
            mine = by_key[key(c)]
            if mine in seen:
                raise AmbiguousIds(f"the run's claims {seen[mine]} and {c.id} both match our {mine}")
            seen[mine] = c.id
            out[c.id] = mine
    return out


def recorded_analysis(record: dict, ids: Optional[Callable[[], Dict[str, str]]] = None) -> Dict[str, Callable]:
    """Answers for the analysis calls from the saved run: the claims it set apart (what its model proposed when the
    record keeps that), the items it routed claims to, and its network rows as the proposed edges (a row showing a
    party under its merged display name may not stand again: see the analysis record check). For StubModel.
    `ids`: called when an answer is asked for, the run's claim ids -> ours (id_map); a claim of the run we do not
    keep drops out of the answers. None: the ids are taken as they are."""
    sc = record.get("sentence_check") or {}
    other = sc.get("other_matters_proposed") or sc.get("other_matters") or {}
    routes = {c["id"]: c["also"] for c in record.get("ledger") or [] if c.get("also")}
    edges = [{"a": a, "relation": r, "b": b, "claims": ids_.split(", ")}
             for a, r, b, ids_ in _ROW.findall(record.get("result") or "")]

    def m():
        return ids() if ids is not None else None

    def keyed(d, mp):
        return dict(d) if mp is None else {mp[k]: v for k, v in d.items() if k in mp}

    def mapped_edges(mp):
        if mp is None:
            return edges
        return [{**e, "claims": [mp[i] for i in e["claims"] if i in mp]} for e in edges]
    return {"other_matters": lambda msgs, s: {"other": keyed(other, m())},
            "route": lambda msgs, s: {"routes": keyed(routes, m())},
            "network": lambda msgs, s: {"edges": mapped_edges(m()), "same": []}}

"""The analysis stage: what the report is written from and the parts code builds around the writer's text.

Then the code-built notes and tables: method and
limits, search health, other matters, the lists section, sources.

Model calls go through one `Model.chat` seam (json_call), so a
replay or a check answers them with set replies. No wall clock: dates come from the run day."""
from __future__ import annotations

import dataclasses
import json
import math
import re
from typing import Callable, Dict, List, Optional, Tuple

from investigator import analysis_rules as A
from investigator import empty_sections as ES
from investigator import screening as S
from investigator.io014 import Claim
from investigator.plan import host_of
from investigator.replies import json_call

ANALYSIS_TIMEOUT = 180
_OFFICIAL_HOSTS = ("federalregister.gov", "bis.gov", "bis.doc.gov", "treasury.gov", "state.gov")


@dataclasses.dataclass
class Analysis:
    off: Dict[str, str]                       # claim id -> the other matter it is about (outside the request)
    off_proposed: Dict[str, str]              # what the model proposed, before the code's filter and the share limit
    also: Dict[str, List[int]]                # claim id -> further items it answers (routing)
    network: List[dict]                       # network rows {a, rel, b, ids, tier}, table order ([] when none)
    network_top: List[str]                    # most connected parties, "Name (links)"
    network_nodes: List[str]
    network_left_out: List[str]               # edges dropped for an unnamed party or only its people named
    screened: Dict[str, Tuple[str, list]]     # after the second screening pass
    lists: str                                # the lists section ("" without lists)
    method: str
    search: str
    other: str
    sources: str
    unrouted: Dict[str, List[str]] = dataclasses.field(default_factory=dict)    # question -> claims nobody judged for it (route_each)


def writing_ledger_text(claims: List[Claim], limit: int) -> str:
    """Claims as the writing-stage prompts show them: the attribution filled with the alleged source."""
    rows = []
    for c in claims[:limit]:
        attribution = A.alleged_source(c)
        who = f" ({attribution})" if attribution else ""
        day = A._claim_date(c)
        when = f" | date {day}" + ("" if re.search(r"\d{4}", day) else " (year unstated)") if day else ""
        extra = f", {c.corroborated_by} independent originators" if c.corroborated_by > 1 else ""
        if c.repeats > c.corroborated_by:
            extra += f", repeated on {c.repeats} pages"
        rows.append(f"{c.id} | {c.status}{who} | T{c.tier} {A.TIER_NAMES[c.tier]}{extra} | {A._claim_text(c)}{when} | "
                    f"{host_of(c.url)}")
    return "\n".join(rows) or "(empty)"


# ---- other matters ----------------------------------------------------------------------------------------------

def other_matters_proposed(model, question: str, ledger: List[Claim], parties: List[str]) -> Dict[str, str]:
    names = A.request_names(question, parties)
    open_ = [c for c in ledger if not A.names_request(c, names)]
    if not open_:
        return {}
    rows = "\n".join(f"{c.id} | {c.subject} | {c.claim}" for c in open_[:A.LEDGER_IN_PROMPT])
    data = json_call(model, "other_matters", A.CASE_PROMPT.format(question=question, rows=rows),
                     timeout=ANALYSIS_TIMEOUT, max_tokens=2048) or {}
    other = data.get("other") if isinstance(data, dict) else None
    allowed = {c.id for c in open_}
    return {str(k): " ".join(str(v or "").split())[:80] or "another matter"
            for k, v in (other.items() if isinstance(other, dict) else []) if str(k) in allowed}


def other_matters(model, question: str, ledger: List[Claim], parties: List[str]) -> Tuple[Dict[str, str], Dict[str, str]]:
    """(off, proposed): the code's filter first, then the share limit on what is left."""
    proposed = other_matters_proposed(model, question, ledger, parties)
    off = A.removable_off(proposed, ledger, question, parties)
    if len(off) > A.CASE_GATE_MAX_SHARE * len(ledger):
        return {}, proposed
    return off, proposed


UNLINKED = "page not about the case"


def other_matters_note(off: Dict[str, str]) -> str:
    pages = [m for m in off.values() if m == UNLINKED]
    left_out = (f"*Left out: {len(pages)} claims from pages that name neither the case nor anyone in it (kept in "
                "claims.json).*") if pages else ""
    off = {cid: m for cid, m in off.items() if m != UNLINKED}
    if not off:
        return left_out
    groups: Dict[str, List[str]] = {}
    for cid, matter in off.items():
        groups.setdefault(matter, []).append(cid)
    rows = [f"- {m} " + ", ".join(f"[{i}]" for i in ids) for m, ids in groups.items()]
    return ("## Other matters in the sources\n*The sources also discuss these. They are outside this request, were not "
            "investigated, and are not part of the findings above.*\n" + "\n".join(rows) + (f"\n\n{left_out}" if left_out else ""))


# ---- routing ----------------------------------------------------------------------------------------------------

def route(model, scope: List[str], case: List[Claim], premise: bool) -> Dict[str, List[int]]:
    """Each claim may count for a question with no claim of its own (and for the premise check, which must see what
    other sections found about the event). Returns claim id -> items; claims not routed are absent."""
    if len(scope) < 2 or not case:
        return {}
    empty = [i for i in range(len(scope)) if not any(c.subq == i for c in case)]
    if premise and 0 not in empty:
        empty = [0] + empty
    if not empty:
        return {}
    rows = "\n".join(f"{c.id} | {c.subq} | {c.claim}" for c in case[:240])
    data = json_call(model, "route", A.ROUTE_PROMPT.format(questions="\n".join(f"{i}: {scope[i]}" for i in empty),
                                                           ledger=rows), timeout=ANALYSIS_TIMEOUT, max_tokens=4096) or {}
    routes = data.get("routes") if isinstance(data, dict) else None
    by_id = {c.id: c for c in case}
    out: Dict[str, List[int]] = {}
    for cid, targets in (routes or {}).items() if isinstance(routes, dict) else []:
        c = by_id.get(str(cid))
        if c is None or not isinstance(targets, list):
            continue
        out[c.id] = sorted({t for t in targets if isinstance(t, int) and not isinstance(t, bool) and t in empty})
    return out


ROUTE_BATCH = 40
ROUTE_EACH = """Below are one question of an investigation and some claims from its ledger. The claims were found while looking for
something else. Answer in JSON only: each id with one word.

Question: {question}

Claims (id | date | claim):
{rows}

"yes": the claim itself states a fact that answers the question, or a part of it.
"no": it does not, even when it is about the same company or person.
Judge each claim by itself. Do not judge whether it is true."""


def _judge(model, question: str, part: List[Claim]) -> Optional[Dict[str, bool]]:
    """Claim id -> does it answer the question; None when the reply is cut off, malformed or leaves a claim out."""
    ids = [c.id for c in part]
    schema = {"type": "object", "properties": {i: {"type": "string", "enum": ["yes", "no"]} for i in ids}, "required": ids,
              "additionalProperties": False}
    rows = "\n".join(f"{c.id} | {c.date or '-'} | {c.claim[:260]}" for c in part)
    try:
        text = model.chat("route", [{"role": "user", "content": ROUTE_EACH.format(question=question, rows=rows)}], schema=schema,
                          max_tokens=3072, timeout=ANALYSIS_TIMEOUT)
        reply = json.loads(text)
        return {i: {"yes": True, "no": False}[reply[i]] for i in ids}
    except Exception:                                     # asked again in halves, then recorded
        return None


def route_each(model, scope: List[str], case: List[Claim], premise: bool, n_base: int, parties: List[str],
               stop: Callable[[], bool]) -> Tuple[Dict[str, List[int]], Dict[str, List[str]]]:
    """Our own runs: (claim id -> the questions it also answers, question -> the claims nobody could judge for it). A
    question with no claim of its own takes claims, never the premise, whose claims the opening tells. A records lead
    takes the claims that name its organisation (code); for any other the model answers for every claim. A question of
    the plan that has claims but none from an official record is shown the official ones found elsewhere."""
    out: Dict[str, List[int]] = {}
    unjudged: Dict[str, List[str]] = {}
    for i, question in enumerate(scope):
        own = [c for c in case if c.subq == i]
        if (premise and i == 0) or (own and (i >= n_base or any(c.tier == 1 for c in own))):
            continue
        asked = [c for c in case if c.tier == 1] if own else case
        if i >= n_base and ES.RECORDS_ITEM.match(question):
            name = ES.record_target(question)
            yes = [c.id for c in case if name and ES.names_target(c, name, parties, unnamed=False)]
        else:
            yes = []
            for k in range(0, len(asked), ROUTE_BATCH):
                part = asked[k:k + ROUTE_BATCH]
                half = (len(part) + 1) // 2
                got = None if stop() else _judge(model, question, part)
                for piece in ([part] if got is not None else [part[:half], part[half:]]):
                    said = got if got is not None else (_judge(model, question, piece) if piece and not stop() else None)
                    if said is None:
                        unjudged.setdefault(question, []).extend(c.id for c in piece)
                    else:
                        yes += [c.id for c in piece if said[c.id]]
        for cid in yes:
            out.setdefault(cid, []).append(i)
    return out, {q: ids for q, ids in unjudged.items() if ids}


def unrouted_note(unjudged: Dict[str, List[str]]) -> str:
    return "".join(f"*{len(ids)} claims could not be checked against the question \"{q}\": it may have an answer elsewhere in this report.*\n"
                   for q, ids in unjudged.items())


# ---- network ----------------------------------------------------------------------------------------------------

def _named(x: str, words) -> bool:
    """Whole words; "Inc" or "Ltd" alone proves nothing."""
    toks = [w for w in A._norm(x).split() if len(w) > 2 and w not in A._SUFFIXES] or A._norm(x).split()
    return bool(toks) and sum(w in words for w in toks) >= max(1, (len(toks) + 1) // 2)


def network(model, ledger: List[Claim], case: List[Claim]) -> Tuple[List[dict], List[str], List[str], List[str]]:
    """(rows, most connected, nodes, left out): typed rows {a, rel, b, ids, tier} in table order; render.py draws the table. An edge is kept only if the claims it cites contain both names; one node per party;
    the model proposes, the code keeps the NETWORK_EDGES that matter most."""
    if not ledger:
        return [], [], [], []
    data = json_call(model, "network", A.NETWORK_PROMPT.format(ledger=writing_ledger_text(case, A.LEDGER_IN_PROMPT)),
                     timeout=ANALYSIS_TIMEOUT, max_tokens=4500)
    by_id = {c.id: c for c in ledger}
    claim_words = {c.id: set(A._norm(f"{c.claim} {c.subject} {c.quote}").split()) for c in ledger}
    aliases = A.name_aliases(f"{c.claim} {c.quote}" for c in ledger)
    all_words = set().union(*claim_words.values())
    for pair in ((data or {}).get("same") or [])[:20]:       # the model's pairs, checked by the code
        if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair):
            x, y = pair
            if A.same_party(x, y) and all(set(A._norm(n).split()) <= all_words for n in (x, y)):
                kx, ky = A.canonical(x, aliases), A.canonical(y, aliases)
                if kx != ky:
                    aliases[max(kx, ky)] = min(kx, ky)
    kept, unnamed = [], []
    for e in ((data or {}).get("edges") or [])[:60]:
        if not isinstance(e, dict):
            continue
        ids = [i for i in (e.get("claims") or []) if i in by_id]
        a, b, rel = str(e.get("a") or "").strip(), str(e.get("b") or "").strip(), str(e.get("relation") or "").strip()
        words = set().union(*(claim_words[i] for i in ids)) if ids else set()
        if not (ids and a and b and rel and _named(a, words) and _named(b, words)):
            continue
        if A.unnamed_party(a) or A.unnamed_party(b):          # "the chipmaker", "plaintiffs": not a named party
            unnamed.append(f"{a} | {rel} | {b}")
            continue
        texts = [f"{by_id[i].claim} {by_id[i].quote}" for i in ids]
        if not A._TOPIC_LINK.search(A._norm(rel)) and A.object_only_as_topic(b, texts):
            continue                                          # b is only what the matter is about
        if not re.search(r"\b(?:" + A._GROUP_NOUNS + r")\b", rel, re.I) and \
                any(A.named_only_as_employer(x, texts) for x in (a, b)):
            unnamed.append(f"{a} | {rel} | {b} (only its people are named)")
            continue
        kept.append((a, rel, b, ids))
    node = A.merge_parties([x for a, _, b, _ in kept for x in (a, b)], aliases)
    edges: Dict[tuple, tuple] = {}
    forms: Dict[str, Dict[str, int]] = {}
    for a, rel, b, ids in kept:
        ka, kb = node[a], node[b]
        if ka == kb:                                          # "NVIDIA subsidiary of NVIDIA Corporation"
            continue
        for k, x in ((ka, a), (kb, b)):
            forms.setdefault(k, {}).setdefault(x, 0)
            forms[k][x] += 1
        key = (ka, rel.lower(), kb)
        prev = edges.get(key)
        edges[key] = (rel, sorted(set(ids) | set(prev[1] if prev else []),
                                  key=lambda i: int(i[1:]) if i[1:].isdigit() else 0))
    if not edges:
        return [], [], [], unnamed

    def shown(k):    # the node's own name before the forms merged into it, then the spelling used most, the shorter
        return sorted(forms[k].items(), key=lambda kv: (A.party_key(kv[0], aliases) != k, -kv[1], len(kv[0])))[0][0]
    mentions = {k: sum(1 for w in claim_words.values() if any(_named(x, w) for x in forms[k])) for k in forms}
    rows = []
    for (ka, _, kb), (rel, ids) in edges.items():
        tier = min(by_id[i].tier for i in ids)
        weight = {1: 1.0, 2: 0.7, 3: 0.4}.get(tier, 0.2) * (1 + 0.25 * min(len(ids), 4))
        weight *= math.log1p(mentions[ka]) + math.log1p(mentions[kb])
        if A._KEY_RELATION.search(rel):
            weight *= 1.5
        rows.append((weight, tier, ka, rel, kb, ids))
    rows = sorted(rows, key=lambda r: -r[0])[:A.NETWORK_EDGES]
    degree: Dict[str, int] = {}
    for _, _, ka, _, kb, _ in rows:
        for k in (ka, kb):
            degree[k] = degree.get(k, 0) + 1
    rows.sort(key=lambda r: (-len(r[5]), -r[0]))              # links the most claims state first
    table = [{"a": shown(ka), "rel": rel, "b": shown(kb), "ids": list(ids), "tier": tier}
             for _, tier, ka, rel, kb, ids in rows]
    nodes = [shown(k) for k in degree]
    ranked = [kv for kv in sorted(degree.items(), key=lambda kv: -kv[1]) if not A.is_country_key(kv[0])]
    top = [f"{shown(k)} ({d})" for k, d in ranked[:5] if d >= 2]
    return table, top, nodes, unnamed


# ---- screening with all the evidence in -------------------------------------------------------------------------

def screen_again(lst, screened: Dict[str, Tuple[str, list]], names: List[str], ledger: List[Claim],
                 parties: List[str], looked_up: List[str], kinds: Dict[str, bool], day) -> Dict[str, Tuple[str, list]]:
    """Every name screened again (gathering screened as names turned up); a new copy of `screened`."""
    out = dict(screened)
    if lst is None:
        return out
    for n in names:
        n = str(n or "").strip()
        k = A.canonical(n)
        if not k or S.is_country(n):
            continue
        others = parties + looked_up + [x for x, _ in out.values()] + [c.subject for c in ledger]
        ms = S.screen_party(lst, n, ledger, others, kinds.get(k), day)
        out[k] = (out.get(k, (n,))[0], [S.as_dict(m) for m in ms])
    return out


def official_record_claims(listed_name: str, ledger: List[Claim]) -> List[str]:
    """Tier-1 claims from an official trade or sanctions host that name the listed party (every word)."""
    words = set(A.canonical(listed_name).split()) - S.GENERIC
    return [c.id for c in ledger if c.tier == 1 and any(host_of(c.url).endswith(h) for h in _OFFICIAL_HOSTS)
            and words and words <= set(A._norm(f"{c.claim} {c.quote}").split())]


def lists_section(lst, screened: Dict[str, Tuple[str, list]], ledger: List[Claim]) -> str:
    """Every party checked, grouped by legal instrument; a hit is a lead, the official record is the evidence.
    People whose match is not identified are counted, never named."""
    if lst is None or not screened:
        return ""
    groups: Dict[str, list] = {}
    namesakes, clean, unconfirmed = [], [], set()
    for name, ms in screened.values():
        if not ms:
            clean.append(name)
        for m in ms:
            if m["status"] == "unconfirmed person":
                unconfirmed.add(name)
            elif m["status"] == "possible namesake":
                namesakes.append((name, m))
            else:
                for grp, which in m["instruments"]:
                    groups.setdefault(grp, []).append((name, m, which))
    versions = "; ".join(f"{ds} version {p.get('version', '?')}, updated {p.get('opensanctions_updated_at', '?')}"
                         for ds, p in sorted(lst.provenance.items()))
    out = ["## Sanctions and trade lists",
           f"*Each party in this report was checked against US lists as compiled by OpenSanctions ({versions}). "
           "OpenSanctions is not the legal authority: a listing here is a lead, and only an official record cited "
           "with a claim is evidence. Export controls, financial sanctions and other restrictions are separate "
           f"legal instruments and are shown apart. {S.ATTRIBUTION}.*", ""]
    for grp in ("export controls", "financial sanctions", "other restrictions"):
        rows = groups.get(grp)
        if not rows:
            continue
        out += [f"### {grp[0].upper() + grp[1:]}", "",
                "| Party | Listed as | List | Identified by | In OpenSanctions since | Official record |",
                "|---|---|---|---|---|---|"]
        for name, m, which in rows:
            ids = official_record_claims(m["listed_name"], ledger)
            rec = f"read [{'], ['.join(ids)}]" if ids else "not read: listed according to OpenSanctions only"
            out.append(f"| {name} | {m['listed_name']} | {which} | {m['identified_by']} | {m['first_seen'][:10]} "
                       f"| {rec} |")
        out.append("")
    if namesakes:
        out += ["### Possible namesakes (not established)",
                "*An organisation on a list with the same name, but the evidence here does not place the party in "
                "the listed country. Not a finding about the party.*", "",
                "| Party | List entry | List | Listed country |", "|---|---|---|---|"]
        out += [f"| {n} | {m['listed_name']} | {m['instruments'][0][1]} | {', '.join(m['countries']) or '?'} |"
                for n, m in namesakes[:10]]
        if len(namesakes) > 10:
            out.append(f"\n*{len(namesakes) - 10} more possible namesakes not shown.*")
        out.append("")
    if unconfirmed:
        out += [f"*{len(unconfirmed)} person(s) named in this report share a name with a list entry. Nothing in the "
                "evidence identifies them as the listed person (no matching birth year, no official record), so "
                "they are not named here; a name alone does not identify a person.*", ""]
    shown = [n for n in clean if n not in unconfirmed]
    if shown:
        out.append("Checked, not on the lists: " + ", ".join(sorted(set(shown), key=str.lower)[:60]) + ".")
    return "\n".join(out).rstrip()


# ---- code-built notes -------------------------------------------------------------------------------------------

def method_note(ledger: List[Claim], counters: Dict[str, int], focus: str = "") -> str:
    tiers = {t: sum(1 for c in ledger if c.tier == t) for t in A.TIER_NAMES}
    unsupported = counters.get("dropped_unsupported", 0)
    namesakes = counters.get("namesakes_skipped", 0)
    copies, found = counters.get("search_copies", 0), counters.get("outcome_copies", 0)
    refused = counters.get("refused_copies", 0)
    return ("**Method and limits.** Every claim below comes from a ledger of statements whose quotes were checked "
            f"against the page text. {len(ledger)} claims kept from {counters.get('pages_read', 0)} pages; "
            f"{counters.get('dropped_quotes', 0)} claims dropped because their quote was not found on the page"
            + (f"; {unsupported} because they stated names, figures or ranks their quote does not" if unsupported else "")
            + (f"; {namesakes} record pages skipped because they were about someone else with the same name"
               if namesakes else "")
            + (f"; {copies} official pages read from a search provider's copy of their text" if copies else "")
            + (f"; {found} other pages, found for how the cases ended, read from such a copy" if found else "")
            + (f"; {refused} pages that their own sites did not open to us, read from a search provider's copy, which may be "
               "an extract or an earlier version" if refused else "") + ". "
            "By source tier: " + ", ".join(f"{n} {A.TIER_NAMES[t]}" for t, n in tiers.items()) + ". "
            "A documented relationship between people or companies is not evidence of wrongdoing. "
            "Allegations are attributed to whoever makes them."
            + (f" **Focus set by the requester:** \"{focus}\". It decided where effort went; every claim was held "
               "to the same checks." if focus else "") + "\n")


def search_note(health: Optional[dict], sec_refused: int = 0) -> str:
    """Which search engines answered and which failed during the run. `health`: {"queries": n, "answered": {engine:
    results}, "failed": {"engine: reason": n}} from the live search transport; None (a replayed tape does not keep
    engine failures) gives no note."""
    if not health or not health.get("queries"):
        return ""
    used = ", ".join(f"{e} {n}" for e, n in sorted(health["answered"].items(), key=lambda kv: -kv[1])[:6]) or "none"
    failed = ", ".join(f"{k} x{n}" for k, n in sorted(health["failed"].items(), key=lambda kv: -kv[1])[:6])
    line = f"**Search health.** {health['queries']} searches; results came from: {used}."
    if failed:
        line += f" Engines that failed or were blocked: {failed}. A thin result can reflect this, not an absence of sources."
    if health.get("warnings"):
        line += " Searching was degraded: " + "; ".join(health["warnings"]) + "."
    if sec_refused > 0:
        line += (f" The SEC refused {sec_refused} filing request(s) (403 or 429); SEC requests were paused, "
                 "so filings may be missing from this report.")
    return line + "\n"


def sources_table(ledger: List[Claim]) -> str:
    by_url: Dict[str, Claim] = {}
    for c in ledger:
        by_url.setdefault(c.url, c)
    rows = ["## Sources", "", "| Tier | Source | Claims |", "|---|---|---|"]
    for url, c in sorted(by_url.items(), key=lambda kv: (kv[1].tier, kv[0])):
        n = sum(1 for x in ledger if x.url == url)
        rows.append(f"| T{c.tier} {A.TIER_NAMES[c.tier]} | [{(c.title or url)[:70]}]({url}) | {n} |")
    return "\n".join(rows)


# ---- the stage --------------------------------------------------------------------------------------------------

def analyse(model, g, *, screen_list=None, day=None, health: Optional[dict] = None, sec_refused: int = 0,
            focus: str = "", stop: Optional[Callable[[], bool]] = None, own: bool = False) -> Analysis:
    """`g`: the Gathered. Model calls: other matters, routes, network (each answered by `model`). `stop`: asked
    before each call; once true, the calls left are not made (the run is stopping: its analysis is partial).
    `own`: one of our own runs, where every claim is judged for an unanswered question (route_each)."""
    stopping = stop or (lambda: False)
    ledger = list(g.ledger)
    pages = set(getattr(g, "unlinked", None) or ())
    unlinked = {c.id: UNLINKED for c in ledger if c.url in pages}
    linked = [c for c in ledger if c.id not in unlinked]
    try:
        off, proposed = other_matters(model, g.question, linked, list(g.parties)) if not stopping() else ({}, {})
    except Exception:                                     # the gate only removes; the report stands without it
        off, proposed = {}, {}
    off = {**off, **unlinked}
    case = [c for c in ledger if c.id not in off]
    unrouted: Dict[str, List[str]] = {}
    try:
        if own:
            also, unrouted = route_each(model, list(g.scope), case, bool(g.premise), g.n_base, list(g.parties), stopping)
        else:
            also = route(model, list(g.scope), case, bool(g.premise)) if not stopping() else {}
    except Exception:                                     # routing only adds; the report stands without it
        also = {}
    net, top, nodes, left_out = network(model, ledger, case) if not stopping() else ([], [], [], [])
    screened = screen_again(screen_list, g.screened, list(g.parties) + list(g.looked_up) + nodes, ledger,
                            list(g.parties), list(g.looked_up), dict(g.kinds), day)
    return Analysis(off=off, off_proposed=proposed, also=also, network=net, network_top=top, network_nodes=nodes,
                    network_left_out=left_out, screened=screened, lists=lists_section(screen_list, screened, ledger),
                    method=method_note(ledger, g.counters, focus) + unrouted_note(unrouted), unrouted=unrouted, search=search_note(health, sec_refused),
                    other=other_matters_note(off), sources=sources_table(linked))

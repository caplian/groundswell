"""The model chooses what to read in a long document.

Per item, once: the model writes search terms for the item (`terms`). Per (item, long document): the code ranks the
document's passages of ~1,000 characters by BM25 under two queries (item + its search queries + the model's terms;
item + premise + parties), fuses the two rankings by rank (RRF), keeps the top POOL and every passage of the text just
after the first window and
shows the model each passage's most telling sentence; one call returns the passages worth reading (`rerank`). The text
read is the document's first passage (what the document is) and the picks in the model's order, up to the budget. A reply that cannot be read gives None (counted, nothing is read for it); an empty pick list is the model's "none"."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from investigator import gather_rules as G

POOL = 100
PREVIEW_CHARS = 250
PICKS = 12
POSITION_CHARS = (14200, 43400)          # windows 2-3 of a page cut at 15,000 characters with 800 overlap
RRF_K = 60
TERMS_SCHEMA = {"type": "object", "properties": {"terms": {"type": "array", "items": {"type": "string"}}}, "required": ["terms"]}
PICK_SCHEMA = {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "integer"}}}, "required": ["ids"]}
CALL_SECONDS = 60.0

TERMS = ("An investigator asks:\n{q}\nCase: {prem} Parties: {parties}\nWrite 8-12 search terms (words or short phrases) "
         "that the passages answering this question in long documents (filings, court opinions, reports) are likely to "
         "contain: synonyms, agencies, countries, products, legal terms. Return ONLY JSON {{\"terms\": [...]}}.")
RERANK = ("Question an investigator is answering:\n{q}\n\nNumbered excerpts from one document ({doc}). Each line is the "
          "most telling sentence of a longer passage. Pick the passages worth reading in full because they likely help "
          "answer the question (facts, decisions, amounts, dates, who did what). Return ONLY JSON {{\"ids\": [numbers]}}, "
          "best first, at most {k} ids, or {{\"ids\": []}} if none helps.\n\n{rows}")


def _ranks(spans: List[Tuple[int, int]], text: str, query: Sequence[str], k1: float = 1.2, b: float = 0.75) -> Dict[int, int]:
    terms = G.query_terms(*query)
    toks = [Counter(G._fold_plural(w) for w in G._words(text[a:z])) for a, z in spans]
    n = len(spans)
    avg = sum(sum(c.values()) for c in toks) / max(1, n)
    df = {t: sum(1 for c in toks if t in c) for t in terms}
    scores = []
    for c in toks:
        length, s = sum(c.values()), 0.0
        for t in terms:
            tf = c.get(t, 0)
            if tf:
                s += math.log(1 + (n - df[t] + .5) / (df[t] + .5)) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / max(1, avg)))
        scores.append(s)
    order = sorted(range(n), key=lambda j: (-scores[j], j))
    return {k: i + 1 for i, k in enumerate(order)}


def pool(text: str, item: str, queries: Sequence[str], premise: str, parties: Sequence[str],
         terms: Sequence[str]) -> Tuple[List[Tuple[int, int]], List[int], List[str]]:
    """(passage spans, the pooled passage numbers in fused order, each one's preview)."""
    spans = G.split_passages(text, 1000)
    r1 = _ranks(spans, text, [item, *queries, *terms])
    r2 = _ranks(spans, text, [item, premise, *parties])
    fused = sorted(range(len(spans)), key=lambda k: (-(1 / (RRF_K + r1[k]) + 1 / (RRF_K + r2[k])), k))
    chosen = fused[:POOL]
    near = [k for k, (a, z) in enumerate(spans) if a >= POSITION_CHARS[0] and z <= POSITION_CHARS[1] and k not in chosen]
    chosen = chosen + near
    words = G.query_terms(item, *queries, *terms, premise, *parties)
    return spans, chosen, [preview(text[spans[k][0]:spans[k][1]], words) for k in chosen]


def preview(passage: str, words) -> str:
    sents = re.findall(r"[^.;:?!]{10,}[.;:?!]?", passage) or [passage]
    best = max(sents, key=lambda s: sum(1 for w in G._words(s) if G._fold_plural(w) in words))
    return " ".join(best.split())[:PREVIEW_CHARS]


def _json(reply: str, key: str):
    m = re.search(r"\{.*\}", reply or "", re.S)
    if not m:
        return None
    try:
        val = json.loads(m.group()).get(key)
    except (ValueError, AttributeError):
        return None
    return val if isinstance(val, list) else None


def terms(model, item: str, premise: str, parties: Sequence[str]) -> List[str]:
    """The model's search terms for one item ([] when the reply cannot be read: the pool then goes without them)."""
    try:
        reply = model.chat("terms", [{"role": "user", "content": TERMS.format(q=item, prem=premise, parties=", ".join(parties))}],
                           TERMS_SCHEMA, temperature=0.2, max_tokens=200, timeout=CALL_SECONDS)
    except Exception:
        return []
    got = _json(reply, "terms")
    return [str(t)[:60] for t in got[:12]] if got else []


def rerank(model, item: str, doc: str, previews: List[str]) -> Optional[List[int]]:
    """Positions (0-based, into `previews`) the model picks, best first, at most PICKS; [] for its "none"; None when the
    call fails or the reply cannot be read."""
    rows = "\n".join(f"{n + 1}. {pv}" for n, pv in enumerate(previews))
    try:
        reply = model.chat("rerank", [{"role": "user", "content": RERANK.format(q=item, doc=doc, k=PICKS, rows=rows)}],
                           PICK_SCHEMA, temperature=0.2, max_tokens=300, timeout=CALL_SECONDS)
    except Exception:
        return None
    got = _json(reply, "ids")
    if got is None:
        return None
    out: List[int] = []
    for i in got:
        if isinstance(i, int) and 1 <= i <= len(previews) and i - 1 not in out:
            out.append(i - 1)
    return out[:PICKS]


def compose(text: str, spans: List[Tuple[int, int]], picked: List[int], budget: int) -> str:
    """The first passage, then the picked passages in the model's order while the budget lasts, each set apart."""
    parts, used, seen = [], 0, set()
    for k in [0] + picked:
        if k in seen or k >= len(spans):
            continue
        seen.add(k)
        piece = text[spans[k][0]:spans[k][1]].strip()
        if used + len(piece) > budget:
            break
        parts.append(piece)
        used += len(piece) + 5
    return "\n\n[...]\n\n".join(parts)


DOC = ("An investigation asks several questions. Below is each open question with the three most relevant excerpts found "
       "in one long document ({doc}). Which questions does this document substantively answer (facts, decisions, amounts, "
       "dates about that question's subject), not just mention in passing? Return ONLY JSON {{\"ids\": [numbers]}}, best "
       "first, at most {k}, or {{\"ids\": []}} if none.\n\n{rows}")
DOC_PICKS = 2
NOT_FACT_ITEM = re.compile(r"^(?:Filings that mention|Official records? (?:of|on))", re.I)   # say yes to every filing


def docmap(model, doc: str, questions: List[str], previews: List[List[str]], seed: str) -> Optional[List[int]]:
    """Which of `questions` (indexes) the document answers, best first, at most DOC_PICKS; [] for none; None when the
    call fails. The questions are shown in an order shuffled by `seed` (hashlib: the same in a replay)."""
    import hashlib
    import random
    order = list(range(len(questions)))
    random.Random(int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)).shuffle(order)
    rows = "\n".join(f"{n + 1}. QUESTION: {questions[i]}\n" + "\n".join(f"   - {p}" for p in previews[i][:3])
                     for n, i in enumerate(order))
    try:
        reply = model.chat("docmap", [{"role": "user", "content": DOC.format(doc=doc[:150], k=DOC_PICKS, rows=rows)}],
                           PICK_SCHEMA, temperature=0.2, max_tokens=200, timeout=CALL_SECONDS * 2)
    except Exception:
        return None
    got = _json(reply, "ids")
    if got is None:
        return None
    out: List[int] = []
    for k in got:
        if isinstance(k, int) and 1 <= k <= len(order) and order[k - 1] not in out:
            out.append(order[k - 1])
    return out[:DOC_PICKS]


_SCALE = re.compile(r"\((?:[^()]{0,30}\b)?in (millions|thousands|billions)\b[^()]{0,60}\)", re.I)


SCALE_HEADINGS = 10      # a 10-Q or 10-K gives its scale 29-50 times; a proxy in whole dollars had 3 or 4 such tables


def scale(text: str) -> str:
    """The scale a financial report gives for its amounts ("millions"), "" when fewer than SCALE_HEADINGS table headings
    give one. It stands in the headings, outside the passages read."""
    found = [m.lower() for m in _SCALE.findall(text)]
    best = max(sorted(set(found)), key=found.count) if found else ""
    return best if found.count(best) >= SCALE_HEADINGS else ""


_NAMED = re.compile(r"(?<![.!?:;\u2022] )(?<=\s)(?!U\.S\.|USG\b|United\b|States\b|I\b)[\"(\u201c]?[A-Z][\w.&-]+")


def risk_boilerplate(quote: str) -> bool:
    """A filing's standing risk wording: something could or may happen, with no figure, date or name ("such proceedings
    involve or could involve claims by the U.S. or foreign governments for fines"). Not a fact about the case."""
    return bool(re.search(r"\b(?:could|may|might)\b", quote)) and not re.search(r"\d", quote) and not _NAMED.search(quote.strip())


def unscaled(claim: str, quote: str) -> bool:
    """The claim repeats an amount the filing prints in its table scale ("$ 689", a tagged figure: space after the
    sign, no unit) as if it were whole dollars."""
    if re.search(r"\bper share\b|\ba share\b", quote, re.I):
        return False
    for n in re.findall(r"\$\s+(\d[\d,]*(?:\.\d+)?)(?![\d,.]*\d)(?!\s*(?:thousand|million|billion|trillion|per\b|a share|%))", quote, re.I):
        n = n.rstrip(",")
        if n.strip("0.,") and len(n.replace(",", "").split(".")[0]) < 7 and re.search(
                r"\$\s*" + re.escape(n) + r"(?![\d,.]*\d)(?!\s*(?:thousand|million|billion|trillion|per\b|a share|%))", claim, re.I):
            return True
    return False

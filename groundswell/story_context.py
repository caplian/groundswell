"""The words around each claim's quote, taken from the saved page texts on the run's tapes, so that the writer has the
sentence that carries a date next to each claim. Nothing is fetched. save(run, tapes) writes RUN/context.json:
{"around": {claim id: text around the quote}, "page_dates_all": {url: full dates written on the page}, "page_case": {url: docket}}."""
import json, os, re, unicodedata
from . import story_fields as F
from .fetch import html_text, pdf_text

SIDE = 1200


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


def pages_for(urls, tapes):
    """url -> page texts saved for it on any tape (a fetch, or an official-record body)."""
    out = {}
    for t in tapes:
        idx = os.path.join(t, "index.jsonl")
        if not os.path.exists(idx): continue
        for line in open(idx, encoding="utf-8"):
            try: e = json.loads(line)
            except ValueError: continue
            b = e.get("blob")
            if not b: continue
            path = os.path.join(t, "blobs", b)
            if e["kind"] == "fetch" and e["key"] in urls and os.path.exists(path):
                out.setdefault(e["key"], []).append(open(path, encoding="utf-8", errors="replace").read())
            elif e["kind"] == "get" and e["key"] in urls and os.path.exists(path):      # official records read raw
                raw = open(path, "rb").read()
                try:
                    if raw[:5] == b"%PDF-":
                        out.setdefault(e["key"], []).append(pdf_text(raw, e["key"]))
                    else:
                        out.setdefault(e["key"], []).append(html_text(raw.decode("utf-8", "replace"))[1])
                except Exception:
                    pass
            elif e["kind"] == "official" and os.path.exists(path):
                try:
                    for p in json.load(open(path, encoding="utf-8")):
                        if p.get("url") in urls: out.setdefault(p["url"], []).append(p.get("content") or "")
                except ValueError: pass
    return out


def around(text, quote):
    """The words around the quote in the page, or "" when the quote is not found (tried on its first 80, then 40 characters)."""
    t, q = norm(text), norm(quote)
    for n in (80, 40):
        k = q[:n]
        if len(k) < 20: break
        i = t.find(k)
        if i >= 0:
            return t[max(0, i - SIDE): i + len(q) + SIDE]
    return ""


def build(run, tapes):
    g = json.load(open(os.path.join(run, "gather.json"), encoding="utf-8"))
    urls = {c["url"] for c in g["ledger"]}
    pages = pages_for(urls, tapes)
    ctx, dates = {}, {}
    cases = {}
    for u, texts in pages.items():          # every full date written anywhere on the page (an official record's own dates)
        dates[u] = sorted({d.isoformat() for t in texts for d in F.full_dates(t)})
        whole = " ".join(texts)              # the page's court case: the district docket it names (an appeal's "D.C. No." too)
        m = re.search(r"(?:\d\s*:\s*)?(\d{2})\s*[- ]\s*c[vr]\s*[- ]?\s*(\d{3,6})", whole, re.I)
        court = re.search(r"(?:court|uscourts|ca\d+\.|supremecourt|justia|casetext|law\.cornell)", u.split("/")[2] if "//" in u else u, re.I)
        if m and court: cases[u] = f"{m.group(1)}-cv-{m.group(2)}"     # only a court's own page: elsewhere a docket is only mentioned
    for c in g["ledger"]:
        for text in pages.get(c["url"], []):
            a = around(text, c.get("quote") or "")
            if a: ctx[c["id"]] = a; break
    return g, ctx, dates, cases


def save(run, tapes):
    """Writes RUN/context.json for the writer; returns (claims, claims with their page's words, pages with dates)."""
    g, ctx, dates, cases = build(run, tapes)
    with open(os.path.join(run, "context.json"), "w", encoding="utf-8") as fh:
        json.dump({"around": ctx, "page_dates_all": dates, "page_case": cases}, fh, ensure_ascii=False)
    return len(g["ledger"]), len(ctx), sum(bool(v) for v in dates.values())

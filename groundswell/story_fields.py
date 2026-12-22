"""Claim fields by code, no model: where each date comes from, who said it and who published it, the kind of statement,
and a court case key when one can be read. fields(gathered, day, run) returns {claim id: dict} for the writer (story.py)."""
import datetime, json, os, re
from urllib.parse import urlparse

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())}); MONTHS["sept"] = 9
for _names in (["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"],
               ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"],
               ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]):
    MONTHS.update({m: i for i, m in enumerate(_names, 1)})
MON = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
FULL = [re.compile(rf"\b{MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+((?:19|20)\d\d)\b", re.I),        # December 9, 2026
        re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|º|er)?\s+(?:de\s+)?{MON},?\s+(?:de\s+)?((?:19|20)\d\d)\b", re.I),   # 9 December 2026, 7 de novembro de 2023
        re.compile(r"\b((?:19|20)\d\d)-(\d\d)-(\d\d)\b"),
        re.compile(r"\b(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)\b")]                                  # 12/10/2026: either order
MONTH_DAY = [re.compile(rf"\b{MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?!,?\s*(?:19|20)\d\d)", re.I),
             re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|º|er)?\s+(?:de\s+)?{MON}\b(?!,?\s*(?:de\s+)?(?:19|20)\d\d)", re.I)]
MONTH_YEAR = re.compile(rf"\b{MON},?\s+(?:de\s+)?((?:19|20)\d\d)\b", re.I)
YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
REL = re.compile(r"\b(yesterday|today|last week|(?:on |last |this )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.I)
URL_DATE = re.compile(r"/((?:19|20)\d\d)[/-](\d\d)(?:[/-](\d\d))?(?=[/-])")
URL_YMD = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_]?(\d\d)[-_]?(\d\d)(?!\d)")
URL_DMY = re.compile(r"(?<!\d)(\d\d)[-_]?(\d\d)[-_]?((?:19|20)\d\d)(?!\d)")


def url_day(u, limit=None):
    """A full date the page's address gives, if any (none after limit)."""
    path = urlparse(u).path
    for rx, order in ((URL_DATE, (0, 1, 2)), (URL_YMD, (0, 1, 2)), (URL_DMY, (2, 1, 0))):
        for m in rx.finditer(path):
            g = m.groups()
            if g[order[2]] is None: continue
            x = _d(g[order[0]], g[order[1]], g[order[2]])
            if x and (limit is None or x <= limit): return x
    return None
COURT = re.compile(r"(?:(\d):)?(\d{2})-?c[vr]-?(\d{3,6})|/(\d{2})-(\d{5})(?:[/.]|$)", re.I)
OFFICIAL = re.compile(r"(?:\.gov(?:\.\w\w)?$|\.gc\.ca$|\.gouv\.\w\w$|\.gob\.\w\w$|europa\.eu$|\.int$|uscourts\.gov|courtlistener\.com$|"
                      r"finanstilsynet|fca\.org\.uk$|bafin\.de$|amf-france\.org$|consob\.it$|cnmv\.es$|cmvm\.pt$|bportugal\.pt$|prokuratuur|"
                      r"riigikohus|politsei\.ee$|parliament\.uk$|bundestag\.de$|europarl\.europa\.eu$)", re.I)
NOT_OFFICIAL = re.compile(r"(?:ncbi\.nlm\.nih\.gov|pmc\.ncbi|pubmed)", re.I)        # journal articles on a .gov host
NOT_LAW = re.compile(r"(?:lawfare|law360|abovethelaw|lawandcrime|reuters|bloomberg)", re.I)
ADVOCACY = re.compile(r"(?:(?<!de)law(?!n|are)|legal|attorneys?|lawyers?|llp|pllc|kessler|rosen|pomerantz|(?<!te)levi|bernstein|glancy|wardbradel|classaction|shareholder|"
                      r"investor-?(?:alert|rights)|willkie|jdsupra|legal500|lexology|natlawreview|mondaq|solicitors?)", re.I)
ALLEGED = re.compile(r"\b(alleg\w*|accus(?:e|es|ed|ing|ation|ations)|charged with|claimed that|claims that|suspected of|purported\w*|reportedly)\b", re.I)
BELIEF = re.compile(r"\b(believe[sd]?|confident|assur\w+|no evidence|not aware|not that I know|do not recall|in light of (?:recent )?report\w*|to (?:my|our) knowledge)\b", re.I)
DENIAL = re.compile(r"\b(den(?:y|ies|ied|ial)|refut(?:e|es|ed)|rejected (?:the )?(?:allegation|claim|report|accusation)s?)\b", re.I)
PLAN = re.compile(r"\b(will|plans? to|intends? to|expects? to|is expected|would|to be (?:held|named|decided))\b", re.I)


def _d(y, m, d):
    try:
        return datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None


def full_dates(text):
    out = []
    for i, rx in enumerate(FULL):
        for m in rx.finditer(text):
            if i == 0: out.append(_d(m.group(3), MONTHS[_mkey(m.group(1))], m.group(2)))
            elif i == 1: out.append(_d(m.group(3), MONTHS[_mkey(m.group(2))], m.group(1)))
            elif i == 2: out.append(_d(*m.groups()))
            else: out += [_d(m.group(3), m.group(1), m.group(2)), _d(m.group(3), m.group(2), m.group(1))]
    return [x for x in out if x]


def _mkey(s):
    s = s.lower().rstrip(".")
    return s if s in MONTHS else s[:3] if s[:3] in MONTHS else s


def month_days(text):
    out = []
    for i, rx in enumerate(MONTH_DAY):
        for m in rx.finditer(text):
            mon, day = (m.group(1), m.group(2)) if i == 0 else (m.group(2), m.group(1))
            if mon == "may":                         # lower-case "may" is the verb ("10 may face")
                continue
            out.append((MONTHS[_mkey(mon)], int(day)))
    return out


def page_day(c, page_dates):
    p = page_dates.get(c["url"]) or ""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", p)
    if m:
        return _d(*m.groups())
    return url_day(c["url"])


def stated(s, q, pd):
    """Whether the quote states the date s (YYYY-MM-DD, YYYY-MM or YYYY); a day without a year counts when the year is
    the page's own."""
    r = re.match(r"(\d{4})\s*[-–]\s*(\d{4})$", s or "")
    if r: return r.group(1) in q and r.group(2) in q                  # a span of years: both in the quote
    m = re.match(r"(\d{4})(?:-(\d\d))?(?:-(\d\d))?$", s or "")
    if not m: return False
    y, mo, d = int(m.group(1)), m.group(2) and int(m.group(2)), m.group(3) and int(m.group(3))
    fd = full_dates(q)
    if d:
        return any(x == datetime.date(y, mo, d) for x in fd) or (
            (mo, d) in month_days(q) and (str(y) in q or (pd and pd.year == y)))
    if mo:
        return any((x.year, x.month) == (y, mo) for x in fd) or any(
            (MONTHS[_mkey(a)], int(b)) == (mo, y) for a, b in MONTH_YEAR.findall(q))
    return str(y) in q


def norm(s):
    """As context.py writes the page text: curly quotes straightened, spaces squeezed, lower case."""
    import unicodedata
    s = unicodedata.normalize("NFKC", s or "").replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip().lower()


PERIODIC = re.compile(r"(?:10-?q|10-?k|nt\s?10|20-?f|40-?f|annual[\s_-]?report|quarterly[\s_-]?report|interim[\s_-]?report|-\d{8}\.htm|form[\s_-]?12b-?25)", re.I)   # a periodic filing: its dates are period ends and filing days, not events
CTX = {}            # claim id -> words around its quote on the saved page (context.json), set by fields()
ON_PAGE = {}        # url -> every full date written on the saved page
ON_CASE = {}        # url -> the district court case the saved page names


def window(c):
    """The quote with the sentence before it and the rest of its own sentence, from the saved page text; empty if the page is not saved."""
    t = CTX.get(c["id"]) or ""
    q = norm(c.get("quote") or "")[:40]
    i = t.find(q) if q else -1
    if i < 0: return ""
    start = max(t.rfind(". ", 0, max(0, t.rfind(". ", 0, i))), i - 250, 0)     # never a page header far above
    end = t.find(". ", i + len(c.get("quote") or ""))
    return t[start: end if end > 0 else len(t)]


def date_field(c, page_dates, day):
    """(date, source, note): source is quote, quote+page year, url, relative, reported on (page date: when the page
    told it, never the event's day), none. A date after the page's day or the run day is refused."""
    for text, where in (((c.get("quote") or ""), "quote"), (window(c), "page text")):
        r = _date_in(c, text, page_dates, day, where)
        if r: return r
    return _date_fallback(c, page_dates, day)


def _date_in(c, q, page_dates, day, where):
    if not q: return None
    pd = page_day(c, page_dates)
    limit = min(x for x in (pd, day) if x) if (pd or day) else None
    ok = lambda x: x and (limit is None or x <= limit)
    s = (c.get("date") or "").strip()
    if stated(s, q, pd) and (limit is None or s[:10] <= limit.isoformat()):
        return s, where if where == "quote" else "page text", ""     # the extractor's date, and the source's words say it
    fd = [x for x in full_dates(q) if ok(x)]
    if fd:
        return max(fd).isoformat(), "quote", ""
    md = month_days(q)
    if md and pd:                                    # a day without a year takes the page's year, never the run's
        base = pd
        cands = []
        for mo, dd in md:
            x = _d(base.year, mo, dd)
            if x and x > base:
                x = _d(base.year - 1, mo, dd)
            if ok(x): cands.append(x)
        if cands:
            return max(cands).isoformat(), "quote+page year", f"the quote gives {len(md)} day(s) without a year"
    my = [(MONTHS[_mkey(m.group(1))], int(m.group(2))) for m in MONTH_YEAR.finditer(q)]
    my = [(mo, y) for mo, y in my if not limit or (y, mo) <= (limit.year, limit.month)]     # a later month is a plan
    if my:
        mo, y = max(my, key=lambda t: (t[1], t[0]))
        return f"{y}-{mo:02d}", "quote", ""
    r = REL.search(q)
    if r and pd:
        w = r.group(1).lower()
        if w == "today": x = pd
        elif w.startswith("last ") and w != "last week":
            k = WEEKDAYS.index(w.split()[-1]); back = (pd.weekday() - k) % 7 or 7
            x = pd - datetime.timedelta(back + (7 if back < 2 else 0))
        elif w == "yesterday": x = pd - datetime.timedelta(1)
        elif w == "last week": return pd.isoformat()[:7], "relative", "last week, counted from the page date"
        else:
            k = WEEKDAYS.index(w.split()[-1]); back = (pd.weekday() - k) % 7
            x = pd - datetime.timedelta(back)
        if w == "today": return x.isoformat(), "reported on", '"today": the day the page was published'     # an announcement's day, not any event's
        return x.isoformat(), "relative", f'"{r.group(1)}" counted from the page date {pd}'
    ys = [int(y) for y in YEAR.findall(q) if (not limit or int(y) <= limit.year)]
    if ys and where == "quote":
        return str(max(ys)), "quote", "year only"
    return None


def _date_fallback(c, page_dates, day):
    pd = page_day(c, page_dates)
    limit = min(x for x in (pd, day) if x) if (pd or day) else None
    ok = lambda x: x and (limit is None or x <= limit)
    s = (c.get("date") or "").strip()
    if s and publisher_kind(c) == "official record" and re.match(r"\d{4}-\d\d-\d\d$", s) and (limit is None or s <= limit.isoformat()) \
            and (pd and pd.isoformat() == s or s in ON_PAGE.get(c["url"], [])):
        return s, "record date", "the official record's own date, written on the page"
    x = url_day(c["url"], limit)
    if x:
        press = re.search(r"(?:press|news|release|/pr\d|announce)", urlparse(c["url"]).path, re.I)
        filing = re.search(r"(?:10-?[qk]|20-?f|8-?k|-\d{8}\.htm)", urlparse(c["url"]).path, re.I)
        if filing: return "", "none", f"the address gives {x} (a filing's period end)"
        return x.isoformat(), "release date" if press and publisher_kind(c) in ("company", "official record") else "reported on", "the page's address date"
    if pd and ok(pd):
        return pd.isoformat(), "release date" if publisher_kind(c) == "company" else "reported on", "the page's date"
    return "", "none", ""


def host(u):
    h = urlparse(u).netloc.lower()
    return h[4:] if h.startswith("www.") else h


PARTY_LABELS = set()            # the parties' names squeezed ("danskebank"), set by fields()


def publisher_kind(c):
    h = host(c["url"])
    if OFFICIAL.search(h) and not NOT_OFFICIAL.search(h): return "official record"
    if ADVOCACY.search(h) and not NOT_LAW.search(h): return "law firm or advocacy"
    label = re.sub(r"\W", "", h.split(".")[-2] if h.count(".") >= 1 else h)
    if c.get("tier") == 1 or any(p and (label == p or label.startswith(p)) for p in PARTY_LABELS): return "company"
    return "outlet"


def case_key(c):
    if ON_CASE.get(c["url"]): return ON_CASE[c["url"]]                  # one key per page, read from the whole page
    dc = re.search(r"d\.\s?c\.\s?no\.?\s*(?:\d:)?(\d{2})-?c[vr]-?(\d{3,6})", CTX.get(c["id"]) or "", re.I)
    if dc: return f"{dc.group(1)}-cv-{dc.group(2)}"             # an appeal: the district case it comes from
    m = COURT.search(c["url"]) or COURT.search(c.get("quote") or "")
    if not m: return ""
    if not m.group(2): return f"{m.group(4)}-appeal-{m.group(5)}"        # an appeal: its number gives the year it was filed
    if m.group(2): return f"{m.group(2)}-cv-{m.group(3)}"           # the year is what counts: "cv" stands for both kinds
    return "appeal"


HEDGE = re.compile(r"\b(in light of (?:recent )?report\w*|reportedly|allegedly|purportedly|is said to|are said to)\b", re.I)


def kind_of(c):
    """allegation / belief or assurance / denial, from the claim's status and its own words (the quote only for a few
    hedges); "" when code cannot tell. Used to add who says it, never to cut."""
    cl = c.get("claim") or ""
    if DENIAL.search(cl): return "denial"
    if BELIEF.search(cl) or HEDGE.search(c.get("quote") or ""): return "belief or assurance"
    if c.get("status") == "alleged" or ALLEGED.search(cl): return "allegation"
    return ""


def fields(g, day, run=None):
    pd = g.get("page_dates") or {}
    CTX.clear(); ON_PAGE.clear(); ON_CASE.clear()
    if run and os.path.exists(os.path.join(run, "context.json")):
        cj = json.load(open(os.path.join(run, "context.json"), encoding="utf-8"))
        CTX.update(cj.get("around", {})); ON_PAGE.update(cj.get("page_dates_all", {})); ON_CASE.update(cj.get("page_case", {}))
    PARTY_LABELS.clear(); PARTY_LABELS.update(re.sub(r"\W", "", p.lower()) for p in g.get("parties") or [] if len(p) > 3)
    out = {}
    for c in g["ledger"]:
        d, src, note = date_field(c, pd, day)
        pdy = page_day(c, pd)
        sd = c.get("date") or ""
        rec = sd if publisher_kind(c) in ("official record", "company") and re.match(r"\d{4}-\d\d-\d\d$", sd) and sd <= day.isoformat() \
            and sd in ON_PAGE.get(c["url"], []) else ""
        as_of = " ".join(x for x in (pdy.isoformat() if pdy and pdy <= day else "", rec) if x)      # the record's own dates (period end, filing)
        periodic = bool(PERIODIC.search(c["url"]) or PERIODIC.search(c.get("title") or ""))
        out[c["id"]] = {"date": d, "date_source": src, "date_note": note, "stored_date": c.get("date") or "", "as_of": as_of, "periodic": periodic,
                        "speaker": (c.get("attribution") or "").strip(), "publisher": host(c["url"]),
                        "publisher_kind": publisher_kind(c), "kind": kind_of(c), "case": case_key(c)}
    return out


class Stopped(RuntimeError):
    """The writer cannot go on, or went on without one reply: the message says which."""


NOT_SOURCES = ("grokipedia.com",)     # sites whose pages are written by a model from other pages: never a source of a fact

# ---- what a stored day is: the day of the act, or the day it was told

_WD = """monday|segunda-feira|lunes|lundi|montag tuesday|ter[cç]a-feira|martes|mardi|dienstag
      wednesday|quarta-feira|mi[eé]rcoles|mercredi|mittwoch thursday|quinta-feira|jueves|jeudi|donnerstag friday|sexta-feira|viernes|vendredi|freitag
      saturday|s[aá]bado|samedi|samstag sunday|domingo|dimanche|sonntag""".split()
WEEK = [re.compile(rf"\b(?:{w})", re.I) for w in _WD]
SAY = r"(?:said|says|told|announc\w+|report\w+|stat(?:ed|es)|wrote|writes|publish\w+|filed|testif\w+|disclos\w+|confirm\w+|reveal\w+|according|disse|afirmou|anunci\w+|noticiou|divulg\w+|comunic\w+)"
DAY = rf"(?:{MON}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+(?:19|20)\d\d)?|\d{{1,2}}(?:st|nd|rd|th|º)?\s+(?:de\s+)?{MON}(?:,?\s+(?:de\s+)?(?:19|20)\d\d)?|(?:19|20)\d\d-\d\d-\d\d)"
SPAN = re.compile(rf"\b(?:between|from|entre|de)\s+{DAY}\s+(?:and|to|until|e|a|até)\s+{DAY}|{DAY}\s*(?:-|–|to)\s*{DAY}|\b{MON}\s+(?:and|e)\s+{MON}\s+(?:de\s+)?(?:19|20)\d\d", re.I)
MONTH_OF = re.compile(rf"\b{MON},?\s+(?:of\s+|de\s+)?((?:19|20)\d\d)\b", re.I)
_WIRE = r"(?:GLOBE NEWSWIRE|PRNewswire|BUSINESS WIRE|Reuters|AP|Lusa)"
# a day the quote gives to the telling: said on DAY, announced DAY, a statement released DAY, a wire's dateline, Published DAY
# (a letter's day is the day of what the letter does: it stays the act's)
TOLD_DAY = re.compile(rf"\b{SAY}\b[^.;]{{0,60}}?\b(?:on|in a statement on|dated|em|a|no dia)\s+(?P<a>{DAY})|\b{SAY}\s+(?P<b>{DAY})"
                      rf"|\b(?:statement|press release|comunicado)\s+(?:\w+\s+){{0,2}}?(?:on\s+)?(?P<c>{DAY})"
                      rf"|(?P<d>{DAY})[^.]{{0,25}}[(/]\s*{_WIRE}\s*[)/]|(?P<e>{DAY})\s*(?:--|—)\s|\bPublished:?[^.]{{0,25}}?(?P<f>{DAY})"
                      rf"|(?P<g>{DAY}),?\s+[^.;,]{{0,60}}?\b{SAY}\s+(?:that|que)\b", re.I)      # On DAY, the office announced that ...
TOLD_WEEKDAY = re.compile(rf"\b{SAY}\b[^.;,]{{0,30}}?\b(?P<a>{'|'.join(_WD)})|\b(?P<b>{'|'.join(_WD)})\s+{SAY}\b", re.I)      # said Tuesday; on Tuesday said
TOLD_TODAY = re.compile(r"\b(?:announced|said|reported|anunciou|disse) (?:today|hoje)\b|\b(?:today|hoje) (?:announced|said|reported|anunciou|disse)\b", re.I)
EARLIER = re.compile(r"\b(?:has|have|had) (?:previously|already|earlier)\b|\bpreviously (?:concluded|announced|reported|disclosed)\b", re.I)


def told(q, d, page):
    """Whether the quote `q` gives the stored day `d` to the telling and not to the act: a day, a weekday or
    "today" next to a verb of saying counts only when it is that day; words that put the act before the telling count for any day."""
    if EARLIER.search(q):
        return True
    for m in TOLD_DAY.finditer(q):
        t = next(g for g in m.groups() if g)
        days = {(x.year, x.month, x.day) for x in full_dates(t)}
        if len(d) == 4 and d in t or len(d) == 7 and (any(MONTHS.get(_mkey(mo)) == int(d[5:]) and y == d[:4] for mo, y in MONTH_OF.findall(t))
                                                         or int(d[5:]) in {x for x, _ in month_days(t)}):
            return True
        if len(d) == 10 and ((int(d[5:7]), int(d[8:])) in {x[1:] for x in days} | set(month_days(t)) or d in t):
            return True
    if len(page) == 10 and d == page[:len(d)] and TOLD_TODAY.search(q):
        return True
    if len(d) == 10 and len(page) == 10:
        full = _d(*d.split("-")); gap = (_d(*page.split("-")) - full).days
        return 0 <= gap < 7 and any(WEEK[full.weekday()].match(next(g for g in m.groups() if g)) for m in TOLD_WEEKDAY.finditer(q))
    return len(page) == 10 and d == page[:len(d)] and bool(TOLD_WEEKDAY.search(q))

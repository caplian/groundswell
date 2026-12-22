"""The report writer: choose the facts, settle them, give each one place, write section by section, check, sum up.
Usage: python -m groundswell write GATHERED_DIR OUT_DIR --model URL --model-name NAME [--tape DIR ...] [--date YYYY-MM-DD]

One sentence tells one event from one publisher. The model writes and judges; the code settles days, figures, order and partners first."""
import calendar, collections, datetime, hashlib, json, os, re, time, unicodedata
import httpx
from . import story_fields as F

URL, MODEL = "", ""                # the model server's chat address and the model's name: main() sets them
TO_SERVER = {}                     # request fields for a server that is not llama.cpp (thinking off its way): main() sets them
SECTIONS, FACTS, CENTRAL, MORE, LINES = 6, 60, 12, 12, 12          # at most: sections, their facts, central facts, facts the second look adds, lines of the timeline
EVENTS = {"happened": 2, "cause": 2, "size": 1, "charged": 2, "ended": 2, "persons": 3, "answer": 1, "now": 1}      # what the opening must tell, and how many of each at most
S = {"type": "string"}
arr = lambda x, **k: {"type": "array", "items": x, **k}
obj = lambda p: {"type": "object", "properties": p, "required": list(p), "additionalProperties": False}
enum = lambda xs: {"type": "string", "enum": list(xs)}
SENT = {"text": S, "claims": arr(S, minItems=1, maxItems=5)}
num = lambda i: int(i[1:])
cut = lambda s, n: " ".join(str(s or "").split())[:n]
chunks = lambda xs, n: [xs[k:k + n] for k in range(0, len(xs), n)]
each = lambda part, **p: arr(obj(p), minItems=len(part), maxItems=len(part))


class Model:
    def __init__(self, out):
        """A run that stopped goes on from the replies its folder already holds."""
        self.t0, self.failed, self.calls = time.time(), [], open(f"{out}/calls.jsonl", "a+", encoding="utf-8")
        self.calls.seek(0)
        self.old = {x["key"]: x["reply"] for x in (json.loads(line) for line in self.calls if line.endswith("}\n"))}
        self.calls.write("\n")                              # ends a line cut off

    def ask(self, kind, prompt, **fields):
        """The reply as JSON; one cut off or refused is asked for once more, then () stands for each field. A server that is gone stops the run."""
        schema = obj(fields)
        for k in range(2):
            t, key = time.time(), hashlib.sha1(f"{k}{prompt}{json.dumps(schema)}".encode()).hexdigest()
            if (text := self.old.get(key)) is None:
                try:
                    r = httpx.post(URL, timeout=600, trust_env=False, json={
                        "model": MODEL, "temperature": .2 * k, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}],
                        "chat_template_kwargs": {"enable_thinking": False}, "top_p": .8, "top_k": 20, "min_p": 0, "presence_penalty": 1.5, **TO_SERVER,   # the tested server's
                        "response_format": {"type": "json_schema", "json_schema": {"name": "x", "schema": schema, "strict": True}}})
                    r.raise_for_status()
                    text = r.json()["choices"][0]["message"]["content"] or ""
                except httpx.TransportError as e:
                    if k: raise F.Stopped(f"the model server does not answer ({e!r}): run again with the same folder")
                    time.sleep(30); continue
                except (httpx.HTTPStatusError, LookupError, TypeError, ValueError) as e:
                    print(f"{kind}: {e!r}", flush=True); continue
                self.calls.write(json.dumps({"kind": kind, "secs": round(time.time() - t, 1), "key": key, "prompt": prompt, "reply": text}) + "\n"); self.calls.flush()
            try:
                if set(fields) <= set(a := json.loads(text)): return a
            except (TypeError, ValueError):
                pass
        self.failed.append(kind)
        return dict.fromkeys(fields, ())


# ---- the facts and their days

_ISO = re.compile(r"(?:19|20)\d\d(?:-(?:0[1-9]|1[0-2])(?:-\d\d)?)?(?!-?\d)")          # "2009-2016" is a period, no day
_fold = lambda t: "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
_figures = lambda t: {re.sub(r"\D", "", x).lstrip("0") or "0" for x in re.findall(r"\b\d{1,3}(?:[ \u00a0\u202f]\d{3}\b)+|\d+(?:[.,]\d+)*", t)}
_days = lambda t: {str(d) for d in F.full_dates(t)}


def written(d):
    """A stored day in the form the report writes it: 2025-01-31 as 31 January 2025."""
    y, m, k = (d + "--").split("-")[:3]
    return f"{k.lstrip('0')} {calendar.month_name[int(m or 0)]} {y}".strip()


class Facts:
    def __init__(self, run, day):
        g = json.load(open(f"{run}/gather.json", encoding="utf-8"))
        self.day, self.question, self.log = day, g["question"], []
        self.fields = F.fields(g, day, run)
        self.by = {c["id"]: c for c in g["ledger"] if c["url"] not in (g.get("unlinked") or ()) and not any(x in c["url"] for x in F.NOT_SOURCES)}
        self.page = {i: str(F.page_day(c, g.get("page_dates") or {}) or "") for i, c in self.by.items()}
        self.quoted = {d for c in self.by.values() for d in _days(c["quote"] or "")}      # the days that quotes write
        lost = set()                                        # addresses whose own day contradicts their claims' days
        self.event = {i: self._event_day(i, c, lost) for i, c in self.by.items()}
        self.page = {i: "" if self.by[i]["url"] in lost or d > str(day) else d for i, d in self.page.items()}
        self.kind = {i: self._kind(i) for i in self.by}
        self.ended, self.later, self.answer = {}, {}, {}      # later: said to end a fact without naming anyone it names
        text = _fold(" \n ".join(f"{c['claim']} \n {c['quote']}" for c in self.by.values()))
        common = {*re.findall(r"\b[a-z]+\b", text), *F.MONTHS, *re.findall(r"\w+", _fold(" ".join(g.get("parties") or [])).lower())}
        often = lambda x: len(re.findall(rf"\b{x}\b", text))
        pairs = {(a, b) for a, b in re.findall(r"\b([A-Z][a-z]+) (?:[A-Z][\w-]*\.? )?(?=([A-Z][a-z][\w-]+))", text) if not {a.lower(), *b.lower().split("-")} & common}
        self.surnames = {b for _, b in pairs if sum(b == x for _, x in pairs) < 6 and often(rf"the (?:[A-Z][\w.&'-]* )*{b}") * 5 < often(b)}

    def people(self, t):
        """The surnames in a text: second words of names, after few first names (not "Ltd") and seldom after "the" (not "the Justice Department")."""
        return set(re.findall(r"[A-Z][\w-]+", _fold(t))) & self.surnames

    def partners(self, i):
        """What a fact may not be told without: what ended it, and the answer of each one accused."""
        return list(dict.fromkeys([*filter(None, [self.ended.get(i)]), *self.answer.get(i, ())]))

    def stands(self, j, here):
        """Told already: the fact itself, or one of the same day, people and figures on another page (one sentence of a court, told by two papers).
        A charge never stands for its own outcome or answer; where no person is named, the other fact must have each name (two firms may pay the same fine)."""
        what = lambda i: (self.event[i], self.people(self.by[i]["claim"]), _figures(self.by[i]["claim"]) - _figures(self.event[i].replace("-", " ")))
        names = lambda i: set(re.findall(r"[A-Z][\w.-]*", _fold(self.by[i]["claim"])))
        return j in here or len(self.event[j]) > 6 and bool(what(j)[2]) and any(
            what(j) == what(k) and self.by[j]["url"] != self.by[k]["url"] and j not in self.partners(k) and (what(j)[1] or names(j) <= names(k)) for k in here)

    def _event_day(self, i, c, lost):
        """The stored day, when a quote or the page writes it, or a weekday of the quote falls on it; the day of the page alone is only when it was told.
        A day later than the page is the stamp of a news feed; an end of a period ("between April 2009 and October 2011") is no event."""
        m, q, page = _ISO.match(c.get("date") or ""), c["quote"] or "", self.page[i]
        d = m[0] if m else ""
        full = F._d(*d.split("-")) if len(d) == 10 else None
        years = re.finditer(r"(?=\b((?:19|20)\d\d)\b.{1,25}?\b((?:19|20)\d\d)\b)", c["claim"])
        if not d or d > str(self.day) or len(d) == 10 and not full or any(d[:4] in m.groups() and m[1] < m[2] for m in years):
            return ""
        text = " ".join((c["claim"], q, F.CTX.get(c["id"]) or "", c.get("title") or ""))
        year = d[:4] in text + page                         # "on December 19" is no day of a year not given
        if not full:
            return d if year else ""
        if d in self.quoted or year and (full.month, full.day) in F.month_days(q):
            return d
        gap = (F._d(*page.split("-")) - full).days if page else 0
        if gap < 0:
            if gap < -1: lost.add(c["url"])
            return ""
        if page and gap < 7 and F.WEEK[full.weekday()].search(q) or d != page and (year and re.search(rf"\b{full.day}\b", q) or d in F.ON_PAGE.get(c["url"], [])):
            return d
        return d[:4] if d[:4] in text else ""

    def _kind(self, i):
        """What the stored day is, by the fact's own quote, with no model. "act": the quote writes the day, or names its weekday within a week before its page, and no word
        says it is the day of the telling. "told": the day of its page, or one the quote gives to the saying, the announcing or the publishing. "span": the quote gives a range or two months. "other": a day from elsewhere, that the quote does not write."""
        d, q, page = self.event[i], self.by[i]["quote"] or "", self.page[i]
        if not d:
            return ""
        if F.SPAN.search(q):
            return "span"
        told = F.told(q, d, page)
        if len(d) == 10:
            full = F._d(*d.split("-"))
            gap = (F._d(*page.split("-")) - full).days if len(page) == 10 else -1
            own = (full.month, full.day) in {(x.month, x.day) for x in F.full_dates(q)} | set(F.month_days(q)) or 0 <= gap < 7 and bool(F.WEEK[full.weekday()].search(q))
            return "act" if own and not told else "told" if own or d == page else "other"
        if len(d) == 7:
            own = any(F.MONTHS.get(F._mkey(m)) == int(d[5:]) and y == d[:4] for m, y in F.MONTH_OF.findall(q)) or int(d[5:]) in {x for x, _ in F.month_days(q)}
            return "act" if own and not told else "told" if d == page[:7] else "other"
        return "act" if d in q and not told else "other"

    def card(self, i, quote=0):
        c, f, day, who = self.by[i], self.fields[i], self.page[i], self.fields[i]["speaker"]
        alleged, kind = c.get("status") == "alleged", f["publisher_kind"]
        if not alleged and re.sub(r"\W|^the ", "", _fold(who).lower()) in re.sub(r"\W", "", f["publisher"]):
            who = ""                                        # the paper itself is printed after the sentence
        if re.search(r"(?:house|senate)\.gov/.*(?:news|press)", c["url"]): kind = "politician's own account"
        o = f"{i} | {written(self.event[i]) if self.kind[i] == 'act' else 'day not given'} | {f['publisher']}, {kind}, {'page of ' + written(day) if day else 'page without a day'} | {cut(c['claim'], 320)}"
        if alleged or who:
            o += f" | {'ALLEGED' if alleged else 'said'} by {cut(who, 80) or 'whom the page does not name'}"
        if quote:
            o += f' | its words: "{cut(c["quote"], quote)}"'
            if j := self.ended.get(i) or self.later.get(i):
                o += f" | LATER{'' if i in self.ended else ', without naming the same person'}, {j}: {cut(self.by[j]['claim'], 140)}"
            elif self.when(i) and self.when(i)[:7] < str(self.day - datetime.timedelta(30))[:7] and STATE.search(c["claim"]):
                o += f" | OLD: so on {written(self.when(i))}, it may have changed"
        return o

    def cards(self, ids, quote=0):
        return "\n".join(self.card(i, quote) for i in ids)

    def when(self, i):
        return self.event[i] or self.page[i]

    def in_time(self, ids):
        return sorted(ids, key=lambda i: (self.when(i) or "0", num(i)))


# ---- 1. choose and settle

CHOOSE = '''Request: {q}

Claims (id | day | publisher | claim):
{rows}

Choose what goes into an investigative report on the request. Answer in JSON only: {{"main": [ids], "detail": [ids]}}; an id you do not list tells nothing about the matter.
"main": a reader needs it: what happened, when, why, how, who decided it, what each side says, how it stands now; every charge, investigation, lawsuit, sanction or hearing about someone with a part in it; a denial, or that
something is not proven; money or a post gained or lost; what was changed, found or admitted because of it.
"detail": it belongs to the matter, but a reader can do without it: court routine, forms, a career before the matter, praise.'''
AGAIN = '''Request: {q}

Already in the report:
{have}

Left out (id | day | publisher | claim):
{rows}

Say of each fact left out "in" or "out", in JSON only. "in": it is about the matter or someone with a part in it, and tells a charge, a decision, an outcome, a finding, a sum, a reason or a denial
that the facts already in the report do not tell. "out": all else.'''
FACTS_FIRST = '''Facts on the request "{q}", oldest first (id | day of the event | publisher, kind, day of the page | fact):
{rows}

'''
ENDED = '''Some of these facts accuse somebody, or tell a state, a plan or a position that held on its day. For each id below, say which LATER fact ends it, and which facts answer it:
{asked}

"why": at most twelve words, naming who and which case BOTH facts are about.
"by": the id of the later fact that tells the outcome or the opposite, for the SAME person or body in the SAME case; "" when nothing ends it. A fact about another person, company, country's case or matter does not end it;
a civil ruling does not end a criminal case; a plea, a denial, an appeal or a step that is only announced ends nothing.
"answers": for a charge, an accusation or a suspicion, the ids of the facts in which each one accused answers it (a plea, a denial, an admission, an explanation, "will appeal"), or is cleared of it: one id for each person; [] when there is none.
Answer in JSON only: {{"items": [{{"id": "C1", "why": "...", "by": "C2", "answers": ["C3"]}}]}}.'''
# these two read claims only, always in English
STATE = re.compile(r"\b(?:alleg\w+|sued|is|are|has|have|will|faces?|rejects?|den(?:y|ies)|remains?|plans?|intends?|seeks?|expects?|accus\w+|charg\w+|indict\w*|suspended|interim|pending|ongoing|currently)\b", re.I)
WEIGHTY = re.compile(r"\d|charg|indict|sentenc|convict|acquit|fine|penalt|sanction|den[iy]|reject|not |violat|settle|dismiss|drop|lawsuit|investigat|resign|appeal", re.I)


def choose(m, f):
    main, order = [], sorted(f.by, key=lambda i: (f.by[i]["subq"], num(i)))
    for part in chunks(order, 40):
        a = m.ask("choose", CHOOSE.format(q=f.question, rows=f.cards(part)), main=arr(enum(part)), detail=arr(enum(part)))
        main += [i for i in part if a["main"] == () or i in a["main"]]          # no reply: all of them
    have = "\n".join("- " + cut(f.by[i]["claim"], 150) for i in main)
    for part in chunks([i for i in order if i not in main and WEIGHTY.search(f.by[i]["claim"])], 40):
        a = m.ask("again", AGAIN.format(q=f.question, have=have, rows=f.cards(part)), **{i: enum(("in", "out")) for i in part})
        main += [i for i in part if a[i] == "in"]
    f.log += [("not chosen", i, f.by[i]["claim"]) for i in order if i not in main]
    return f.in_time(main)


def settle(m, f, main, asked):
    head = FACTS_FIRST.format(q=f.question, rows=f.cards(main))
    for part in chunks([i for i in asked if STATE.search(f.by[i]["claim"]) or f.by[i].get("status") == "alleged"], 12):
        a = m.ask("ended", head + ENDED.format(asked="\n".join(f"{i}: {cut(f.by[i]['claim'], 160)}" for i in part)),
                  items=each(part, id=enum(part), why={**S, "maxLength": 160}, by=S, answers=arr(S, maxItems=3)))
        for x in a["items"]:
            i, who = x["id"], f.people(f.by[x["id"]]["claim"])
            for kind, j in (("ending", x["by"]), *(("answer", j) for j in x["answers"])):
                if j not in main or i == j:
                    continue
                blind = not f.when(i) and f.by[i]["url"] == f.by[j]["url"]      # which is later is not known
                stranger = who and not who & f.people(f"{f.by[j]['claim']} {f.by[j]['quote']}")      # one person's outcome is not another's
                if stranger and kind == "answer" or kind == "ending" and (blind or f.when(j) < f.when(i)[:len(f.when(j))]):
                    f.log.append((kind + " refused", i, j, x["why"]))
                elif kind == "answer":
                    f.answer.setdefault(i, []).append(j)
                else:
                    (f.later if stranger else f.ended)[i] = j
    f.ended = {i: j for i, j in f.ended.items() if f.ended.get(j) != i}      # two that end each other end nothing


# ---- 2. one place for each fact

PLAN = '''Plan the body of an investigative report on the request. Answer in JSON only: {{"heart": "...", "central": [ids], "sections": [{{"title": ..., "claims": [ids]}}], "labels": [six texts]}}.
"heart": in at most 60 words, what happened, WHY it matters, and the accusation, suspicion or cause behind it: what a reader would tell a friend.
"central": the {c} ids without which that cannot be understood: the main event, the accusation or cause behind it and who makes it, its size, who answers for it and what they say, each outcome, how it stands today.
"sections": three to {n}, in the order a reader wants them: how it came about and how it was done; then one for each case or country with its own outcome (what was charged, against whom, what they answer, how it ended, where it
stands today); then what is disputed or changed since. Each id stands in ONE section, at most {each} in each and {most} in all. Every outcome of weight, for each person, goes in; leave out what tells nearly the same.
A title is three to eight plain words about this matter, in the language of the request; not a question, never an accusation told as a fact.
"labels": these six in the language of the request, each as it is when that is English: {labels}.'''
MISSING = '''Request: {q}
The matter: {heart}

The report as planned:
{have}

Left out (id | day | publisher | claim):
{rows}

Which facts left out must go in after all? Answer in JSON only: {{"add": [{{"id": "C1", "section": "1"}}]}}, at most {most}, the most needed first, each with the number of its section: those without which a reader would not understand
the matter, or would be misled about a person: the cause or accusation behind it, who somebody is, an admission, a denial, a charge, the outcome for each accused, how the scheme worked. Nothing that the planned facts tell already.'''
LABELS = ["In short", "Timeline", "What is not known", "Sources", "An accusation is given with who makes it. [C…] is the fact in the list of sources.", "reported"]


def plan(m, f, facts):
    a = m.ask("plan", FACTS_FIRST.format(q=f.question, rows=f.cards(facts)) + PLAN.format(n=SECTIONS, most=FACTS, each=FACTS // SECTIONS, c=CENTRAL, labels=LABELS), heart=S, central=arr(enum(facts), maxItems=CENTRAL),
              sections=arr(obj({"title": S, "claims": arr(enum(facts), maxItems=FACTS // SECTIONS)}), minItems=1, maxItems=SECTIONS), labels=arr(S, minItems=6, maxItems=6))
    f.labels = [cut(x, 160) for x in a["labels"] or LABELS]
    central, sections, seen = list(dict.fromkeys(a["central"] or facts[-CENTRAL:])), [], set()
    for s in a["sections"] or [{"title": "", "claims": facts[-FACTS:]}]:
        ids = [i for i in dict.fromkeys(s["claims"]) if i not in seen]; seen |= set(ids)
        if ids:
            sections.append((cut(s["title"], 120).strip("# ") or f.question, ids))
    sections = sections or [(f.question, [])]
    sections[-1][1].extend(i for i in central if i not in seen)
    if left := [i for i in facts if i not in {*seen, *central}]:
        have = "\n".join(f"{n}. {t}\n" + "\n".join("   - " + cut(f.by[i]["claim"], 150) for i in ids) for n, (t, ids) in enumerate(sections, 1))
        add = m.ask("missing", MISSING.format(q=f.question, heart=a["heart"] or f.question, have=have, rows=f.cards(left), most=MORE),
                    add=arr(obj({"id": enum(left), "section": enum(map(str, range(1, len(sections) + 1)))}), maxItems=MORE))["add"]
        for i, n in {x["id"]: int(x["section"]) for x in add}.items():
            sections[n - 1][1].append(i); f.log.append(("put in at the second look", i, f.by[i]["claim"]))
    placed, new = set(), {i for _, ids in sections for i in ids}
    while new:                                             # what ended or answers a fact is asked for the facts of the report only, among all the chosen ones
        settle(m, f, facts, f.in_time(new)); placed |= new; new = set()
        for _, ids in sections:                            # an outcome or answer no section has comes in beside its charge; one told elsewhere may be cited here, not told again
            for i in list(ids):
                add = [j for j in f.partners(i) if not f.stands(j, placed | new)]; ids += add; new |= set(add)
    f.log += [("left out by the plan", i, f.by[i]["claim"]) for i in facts if not any(i in ids for _, ids in sections)]
    return [(t, f.in_time(set(ids))) for t, ids in sections], central


# ---- 3. write and check

RULES = '''Use only these facts, and cite the ids each sentence rests on. Write in the language of the request.
- One sentence tells one EVENT, from one publisher: up to three facts that belong to it. Who a person is may come from one more fact, cited too.
- One to four sentences to a paragraph, each paragraph with a point of its own. Vary how sentences begin; join small facts of one event. Tell each thing once.
- Repeat a name when the subject changes, and say who somebody is the first time. Two people who share a surname: always give the first name.
- Say in the sentence who says it, unless it is an official record: always for an accusation, a claim, an estimate, a denial. That is the one named after "said by" or "ALLEGED by"; when nobody is named, "reportedly" or "is said to". The program prints the publisher and the day of its page after your sentence: never write them yourself. A charge or an indictment is an accusation. Keep "alleged", "about", "up to", "part of".
- What the charge says of one accused is not said of another: a company and a person often face different charges.
- Write the day of the event as the fact gives it, as the language writes days, never "on Friday". When it is not given, give none, or for a decision or an outcome the day of the page as the day it was REPORTED.
- What a page says "is" or "will be" was so on that day. LATER: tell it as past, and what the later fact changes, as far as it says so; never that something held until then. OLD: tell it with its day, never as today's.
- An accusation stands with the answer to it, a charge with its outcome. No cause or link between facts that no fact gives. No opinion of yours, no remark on the sources, or on what is not known.'''
WRITE = '''Write the section "{title}" of an investigative report on the request "{q}". Today is {day}. Answer in JSON only: {{"paragraphs": [[{{"text": ..., "claims": [ids]}}, ...], ...]}}.

Facts of this section (id | day of the event | publisher, kind, day of the page | fact | its words):
{rows}

{rules}
- Every fact of this section is told, unless another tells the same. As short as that allows, without dropping a sum, a name or a denial: no event spread over two sentences, none about a record, a page or its publication. Other sections tell: {others}. Do not tell that here; what LATER says of a fact is worth half a sentence, no more.{more}'''
OPENING = '''Write the opening of an investigative report on the request "{q}", its timeline and what stays unknown. Today is {day}. Answer in JSON only:
{{"events": {{"happened": [ids], ...}}, "opening": [sentence, ...], "timeline": [sentence, ...], "unknown": [sentence, ...]}}, each sentence {{"text": ..., "claims": [ids]}}.

Facts (id | day of the event | publisher, kind, day of the page | fact | its words):
{rows}

Also told in the report:
{rest}

"events": the ids, from both lists, that a reader who reads nothing else must know; an id stands once, and never two that tell the same. "happened": the event the request is about, and what reversed or followed it. "cause": the accusation
or cause behind it. "size": how large it was. "charged": what authorities charged or decided. "ended": how each case ended for the organisations. "persons": the persons at the centre, each with how it ended for them: a sentence, an acquittal, a
criminal charge dropped. "answer": what the accused say. "now": the newest state.
"opening", one sentence for each event, in that order, two events in one sentence when they belong together. Begin with the event the request is about. No sentence that tells nothing, like "the matter concerns".
"timeline": one short sentence for each of these ids, citing that id alone, without its day, which is printed before it: {dated}.
"unknown", at most four sentences: what the facts above leave open: a verdict under appeal, a charge with no outcome found, sums that differ. Nothing that a fact in either list answers.
{rules}
- In the opening a sentence may join facts of several publishers when they agree. Only "unknown" says what is not known.'''
ADD = '''The opening of an investigative report on "{q}" leaves out facts a reader must have. Today is {day}. It reads:
{have}

Facts it leaves out (id | day of the event | publisher, kind, day of the page | fact | its words):
{rows}

Write one sentence for each fact left out, none for what the opening tells already. Answer in JSON only: {{"items": [{{"after": 1, "text": ..., "claims": [ids]}}]}}; "after" is the number of the sentence it is to follow.
{rules}'''
CHECK = '''Compare each numbered sentence of a report with the facts it cites. Today is {day}. Answer in JSON only: {{"items": [{{"n": 1, "reason": "...", "verdict": "keep"}}]}}, one item for each sentence.
"keep", with an empty reason: the words of the sources support it, even when it is shorter than its source or leaves something out without changing the sense. Do not object to style.
"drop", with the reason in at most 25 words, only when it says something false or misleading:
- something the sources do not say: a name, a role, a sum, a cause, a day (the day of a page is when it was told, not when it happened), that somebody did not answer;
- of one person, company or case what the source says of another;
- an accusation, a claim or an estimate told as a fact, or put in the mouth of someone who did not say it;
- an old state or plan told as today's, or a charge whose outcome the facts give and the sentence hides.{known}

{items}'''
KNOWN = '''
These sentences say what is not known, which is no fault. Drop one when a fact here answers it:
{rows}'''
REWRITE = '''Sentences of a report on "{q}" were refused. Write each again from its facts alone, so that the reason no longer holds; change nothing else. Today is {day}.
Answer in JSON only: {{"items": [{{"n": 1, "text": "...", "claims": [ids]}}]}}; an empty text when the facts do not support any such sentence.

{rules}

{items}'''


def wrong(f, s, ids, joined=False):
    """What the code can tell: ids, figures and days no source gives, two publishers in one sentence."""
    cl = s["claims"] = [i for i in dict.fromkeys(re.findall(r"C\d+", " ".join(s["claims"]))) if i in ids]
    if not cl:
        return "it cites none of the facts given"
    pubs = [f.fields[i]["publisher"] for i in cl]
    text = re.sub(r"\s*\[?\(?\bC\d+(?:, ?C\d+)*\b\)?\]?", "", " ".join(s["text"].split()))
    for p in set(pubs):                                    # the program prints it
        text = re.sub(rf"\s*\((?:[^()]*\W)?{re.escape(p)}[^()]*\)", "", text)
    s["text"] = text
    source = " ".join(f"{f.by[i]['claim']} {f.by[i]['quote']}" for i in cl)
    days = {d for i in cl for d in (f.event[i], f.page[i])} | _days(source)
    months = lambda t: {f"{y}-{F.MONTHS[F._mkey(m)]:02d}" for m, y in F.MONTH_YEAR.findall(t)}
    figures = _figures(" ".join((source, *days, str(f.day.year), *(f.by[i].get("title") or "" for i in cl))).replace("-", " "))
    for what, odd in (("figure", _figures(text) - figures), ("day", _days(text.replace("/", " ")) - days), ("month", months(text) - months(source) - {d[:7] for d in days})):
        if odd:
            return f"no cited fact gives the {what} {', '.join(sorted(odd))}"
    if not joined and len(pubs) - max(map(pubs.count, pubs)) > 1:
        return "it joins what several publishers say: tell the event from one of them"
    return ""


def judge(m, f, sents, ids, joined=False, known=""):
    """{position: reason} for the sentences refused."""
    bad = {n: r for n, s in enumerate(sents) if (r := wrong(f, s, ids, joined))}
    for part in chunks([n for n in range(len(sents)) if n not in bad], 12):
        items = "\n\n".join(f"{k}. {sents[n]['text']}\n" + f.cards(sents[n]["claims"], 600) for k, n in enumerate(part, 1))
        a = m.ask("check", CHECK.format(day=f.day, items=items, known=known), items=each(part, n={"type": "integer"}, reason={**S, "maxLength": 240}, verdict=enum(("keep", "drop"))))
        said = {x["n"]: x["verdict"] == "drop" and (x["reason"] or "not supported") for x in a["items"]}
        bad.update({n: r for k, n in enumerate(part, 1) if (r := said.get(k, "it could not be checked"))})
    return bad


def quoted(f, i):
    q, who = cut(f.by[i]["quote"] or f.by[i]["claim"], 9999).strip(' “”"'), f.fields[i]["speaker"]
    return {"text": f"“{q if len(q) < 400 else q[:400].rsplit(' ', 1)[0] + ' […]'}”{who and ' — ' + who}", "claims": [i]}


told = lambda paras: set(re.findall(r"C\d+", str([s["claims"] for p in paras for s in p])))


def checked(m, f, paras, ids, central=(), joined=False, known=""):
    """The paragraphs, each sentence checked. One refused goes when the others tell its facts; else it is written again once, and a central fact
    is then given in its source's words. One that is true but hides an outcome or answer is written again with it."""
    sents = [s for p in paras for s in p]
    bad = judge(m, f, sents, ids, joined, known)
    kept = told([[s for n, s in enumerate(sents) if n not in bad]])
    lack, here = {}, set(kept)
    for n, s in enumerate(sents):                          # each outcome goes into the first sentence that hides it: in a section, only what came of a person
        if n not in bad and not known and (js := [j for i in s["claims"] if (j := f.ended.get(i)) in ids and (joined or f.people(f"{f.by[i]['claim']} {f.by[j]['claim']}")) and not f.stands(j, here)]):
            lack[n], bad[n] = js, f"it does not tell what came of it: {', '.join(js)}. Say it in the same sentence, and cite it"; here |= set(js)
    order = [n for n in sorted(bad) if n in lack or not known and set(sents[n]["claims"]) - kept]
    new = {}
    if order:
        items = "\n\n".join(f"{k}. REFUSED: {sents[n]['text']}\n   REASON: {bad[n]}\n" + f.cards(dict.fromkeys(sents[n]["claims"] + lack.get(n, [])), 420) for k, n in enumerate(order, 1))
        a = m.ask("rewrite", REWRITE.format(q=f.question, day=f.day, rules=RULES, items=items), items=arr(obj({"n": {"type": "integer"}, **SENT}), maxItems=len(order)))
        new = {order[x["n"] - 1]: x for x in a["items"] if 1 <= x["n"] <= len(order) and x["text"].strip()}
        still = judge(m, f, [*new.values()], ids, joined)
        new = {n: s for k, (n, s) in enumerate(new.items()) if k not in still}
    for n in sorted(bad):
        old, need = sents[n], [i for i in sents[n]["claims"] if i in central and i not in kept]
        what, sents[n] = (("written again", new[n]) if n in new else ("without its outcome or answer", old) if n in lack else
                          ("given in the source's words", quoted(f, need[0])) if need else ("left out", None))
        kept |= told([[sents[n]]]) if sents[n] else set()
        f.log.append((what, bad[n], old["text"], old["claims"]))
    it = iter(sents)
    return [q for q in ([s for s in (next(it) for _ in p) if s] for p in paras) if q]


def settled(f, paras, elsewhere=frozenset()):
    """The outcomes and answers that the report still does not tell are added in the source's words."""
    here = told(paras) | elsewhere
    for p in paras:
        for s in p:                                        # what is added is looked at too
            for j in [j for i in s["claims"] for j in f.partners(i) if not f.stands(j, here)]:
                p.append(quoted(f, j)); here.add(j); f.log.append(("outcome or answer added in the source's words", j))
    return paras


def write(m, f, sections, central):
    body, every = [], f.in_time({i for _, ids in sections for i in ids})
    for t, ids in sections:
        paras, left, more = [], ids, ""
        for _ in range(2):                                 # a central fact left out is asked for once
            paras += m.ask("write", WRITE.format(title=t, q=f.question, day=f.day, rows=f.cards(left, 420), rules=RULES, others="; ".join(x for x, _ in sections if x != t) or "nothing", more=more),
                           paragraphs=arr(arr(obj(SENT))))["paragraphs"]
            left = [i for i in left if i in central and i not in told(paras)]
            if not left:
                break
            more = "\n- The section begins like this; write only what follows, and repeat nothing of it:\n" + "\n".join(s["text"] for p in paras for s in p)
        body.append((t, checked(m, f, paras, {*ids, *(j for i in ids for j in f.partners(i))}, central)))
    for i in central:
        if i not in told(q for _, p in body for q in p):
            next(p for (_, p), (_, ids) in zip(body, sections) if i in ids).append([quoted(f, i)]); f.log.append(("central fact not told by the section", i))
    body = [(t, settled(f, p, told(q for _, p in body for q in p))) for t, p in body]
    have = told(q for _, p in body for q in p)
    f.log += [("in the plan, not told", i, f.by[i]["claim"]) for i in every if i not in have]
    every = f.in_time(have)                                # the opening tells only what the sections tell, so its answers stand there
    top = f.in_time({*central, *(j for i in central for j in f.partners(i))})
    dated = {}
    for i in sorted((i for i in every if len(f.event[i]) >= 7 and i not in f.ended and f.kind[i] in ("act", "told")), key=lambda i: (i not in central, f.kind[i] != "act")):
        dated.setdefault(f.event[i], i)
    dated = sorted(list(dated.values())[:LINES], key=lambda i: f.event[i])
    a = m.ask("opening", OPENING.format(q=f.question, day=f.day, rows=f.cards(top, 420), rest=f.cards([i for i in every if i not in top]) or "nothing", dated=", ".join(dated) or "none", rules=RULES),
              events=obj({k: arr(enum(k == "persons" and [i for i in every if f.people(f.by[i]["claim"])] or every), maxItems=n) for k, n in EVENTS.items()}), opening=arr(obj(SENT), minItems=3, maxItems=sum(EVENTS.values())), timeline=arr(obj(SENT), maxItems=max(1, len(dated))), unknown=arr(obj(SENT), maxItems=4))
    first, events = list(a["opening"]), [i for ids in dict(a["events"]).values() for i in ids]
    out = [i for i in dict.fromkeys(events) if not f.stands(i, told([first]))]
    f.log.append(("events of the opening", events, out))
    if out and first:                                      # an event it names itself and does not tell is asked for once, alone
        add = m.ask("add", ADD.format(q=f.question, day=f.day, have="\n".join(f"{n}. {s['text']}" for n, s in enumerate(first, 1)), rows=f.cards(out, 420), rules=RULES),
                    items=arr(obj({"after": {"type": "integer"}, **SENT}), maxItems=len(out)))["items"]
        for x in sorted(reversed(add), key=lambda x: -x["after"]):
            first.insert(max(1, x["after"]), {"text": x["text"], "claims": x["claims"]})
    opening = checked(m, f, [first], {*every, *(j for i in every for j in f.partners(i))}, central, True) or [[p[0][0]] for _, p in body if p]
    sents = [s for p in opening for s in p]                # a sentence that brings no new fact goes; four to a paragraph
    opening = chunks([s for n, s in enumerate(sents) if set(s["claims"]) - told([sents[:n]])], 4)
    lines = {s["claims"][0]: s for p in checked(m, f, [a["timeline"]], set(dated)) for s in p}
    unknown = checked(m, f, [a["unknown"]], set(every), (), True, KNOWN.format(rows=f.cards(every)))
    return opening, body, [(f.event[i] + (f", {f.labels[5]}" if f.kind[i] == "told" else ""), lines[i]) for i in dated if i in lines], unknown


# ---- 4. the page

def render(f, paras):
    mark = lambda s: "; ".join(dict.fromkeys(", ".join(filter(None, (f.fields[i]["publisher"], f.page[i]))) for i in s["claims"]))
    return "\n\n".join(" ".join(s["text"].rstrip() + ("" if after and mark(after) == mark(s) else f" ({mark(s)})") + "".join(f" [{i}]" for i in s["claims"])
                                for s, after in zip(p, [*p[1:], None])) for p in paras)


def report(f, opening, body, lines, unknown):
    parts = [(f.labels[0], render(f, opening)), *((t, render(f, p)) for t, p in body),
             (f.labels[1], "\n".join(f"- **{d}** {render(f, [[s]])}" for d, s in lines) * (len(lines) > 3)), (f.labels[2], render(f, unknown))]
    pages = collections.defaultdict(list)
    for i in sorted(set(re.findall(r"\[(C\d+)\]", str(parts))), key=num):
        pages[f.by[i]["url"]].append(i)
    parts.append((f.labels[3], "\n".join(f"- {cut(f.by[ids[0]].get('title') or u, 120)} <{u}>{' (read in a copy)' if any((f.by[i].get('extra') or {}).get('copy') for i in ids) else ''} [{', '.join(ids)}]" for u, ids in pages.items())))
    return "\n\n".join((f"# {f.question}", f"*{f.day}. {f.labels[4]}*", *(f"## {t}\n\n{x}" for t, x in parts if x))) + "\n"


def main(run, out, url, model, day=None, more=None):
    """Writes OUT/report.md from RUN/gather.json (and RUN/context.json, when story_context made one). `day` is the day of the gathering."""
    global URL, MODEL, TO_SERVER
    TO_SERVER = dict(more or {})
    base = url.rstrip("/")
    URL, MODEL = base if base.endswith("/chat/completions") else base + ("" if base.endswith("/v1") else "/v1") + "/chat/completions", model
    os.makedirs(out, exist_ok=True)
    m = Model(out)
    note = lambda t: print(f"{time.time() - m.t0:5.0f}s {t}", flush=True)
    f = Facts(run, datetime.date.fromisoformat(day or str(datetime.date.today())))
    chosen = choose(m, f)
    if not chosen: raise F.Stopped("no usable claim about the request: no report written")
    note(f"{len(chosen)} of {len(f.by)} claims chosen")
    sections, central = plan(m, f, chosen); note(f"plan {[(t, len(x)) for t, x in sections]}, central {central}, ended {f.ended}, later {f.later}, answers {f.answer}")
    opening, body, lines, unknown = write(m, f, sections, central)
    text = report(f, opening, body, lines, unknown)
    open(f"{out}/report.md", "w", encoding="utf-8").write(text)
    json.dump({"ended": f.ended, "later": f.later, "answers": f.answer, "sections": sections, "central": central, "log": f.log, "no reply": m.failed}, open(f"{out}/record.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    note(f"done: {len(text.rsplit('\n## ', 1)[0].split())} words, {collections.Counter(x[0] for x in f.log)}")
    if m.failed:
        raise F.Stopped(f"written, but without a usable reply to {m.failed}")


"""How each legal case ended. The ordinary search finds the press of the day a case broke, not what came of it: a man
was told as charged four years after the charges were dropped. After the last lead, one search for the case as a whole,
one in the language most of its sources are in, and one for each of up to three people the claims show as charged or
convicted. Nothing is asked when the claims show no charge, conviction or suit."""
import datetime
import re
from typing import Dict, List, Sequence, Tuple

from investigator import case_link
from investigator.claim_rules import _fold
from investigator.foreign_terms import is_foreign

SECONDS = 150.0             # no page of the item starts after this; a page takes up to 30 s, and the item is to stay under 200
PAGES, TEXT, PEOPLE, GROUPS, RESULTS, CHARS = 8, 24000, 3, 2, 8, 8000      # at most 8 pages and 24,000 characters in all: many come as an opening of 1,000
QUESTION = "How did each legal case end, or where does it stand now?"
# "charged" that is no accusation: a fee, a duty, a battery
_NO_CHARGE = (r"(?! (?:a |an )?(?:fee|price|interest|premium|more|extra|up)\b| (?:\w+ )?(?:customers|clients|users|consumers|passengers|riders|particles)\b| \D{0,3}\d[\d.,]*(?: ?%| percent\b| (?:dollars|euros)\b)| [$€£]|"
              r" by (?:congress|law|statute)| that\b| with (?:investigat|overs|monitor|supervis|protect|ensur|enforc|regulat|lead)\w*)")
CHARGED = re.compile(rf"\b(?:charging(?= (?-i:[A-Z]))|(?<!fully )(?<!battery )charged{_NO_CHARGE}|indict(?:ed|ment)|convicted|sentenced|pleaded|pled|formal suspects?|arguidos?|"
                     r"arrested|prosecuted|on trial)\b", re.I)
SUED = re.compile(r"\b(?:lawsuits?|class actions?|sued|(?<!clinical )(?<!drug )(?<!vaccine )(?<!phase \d )(?<!controlled )trial(?! (?:of|in|with|involving) (?:patients|\d))|prosecut\w+)\b", re.I)
WORDS = "charges dropped, acquitted, convicted, sentenced or appeal: outcome"
# the same words for the languages most cases come in; told by the function words of the quotes
LOCAL = {"pt": ("o os da do em uma que para com foi ao pelo dos", "acusação arquivada, absolvido, condenado, recurso: decisão"),
         "es": ("el la los las del una que para con por fue se", "cargos retirados, absuelto, condenado, recurso: sentencia"),
         "fr": ("le la les des du une que pour par est dans sur", "classement sans suite, relaxé, condamné, appel: jugement"),
         "de": ("der die das und ist von den dem mit im zu auf", "Verfahren eingestellt, freigesprochen, verurteilt, Berufung: Urteil"),
         "it": ("il di che della nel per sono una gli con del le", "archiviazione, assolto, condannato, appello: sentenza"),
         "da": ("og i at det en til er som på de med af", "sigtelse frafaldet, frifundet, dømt, anke: dom"),
         "nl": ("de het een van en dat is op te voor met zijn", "zaak geseponeerd, vrijgesproken, veroordeeld, hoger beroep: uitspraak")}
# a capital of any script that has them (Ł, Ş, Đ, Greek, Cyrillic); "al-Qahtani" is a surname too
_UP = "[" + "".join(re.escape(chr(c)) for c in (*range(0x41, 0x530), *range(0x1E00, 0x2000)) if chr(c).isupper()) + "]"
_ONE = rf"(?:[ae]l-)?{_UP}[\w’'-]+"
_NAME = re.compile(rf"(?<!\w){_ONE}(?:\s+(?:{_UP}\.|[\"“][^\"”]{{2,20}}[\"”]|d[aeo]s?|del|della|der|den|von|van|bin|al|la))*\s+{_ONE}(?:\s+{_ONE})?")
_LEAD = re.compile(r"^(?:(?:in|on|at|after|the|mr|mrs|ms|dr|sir|lawyer|interim|ceo|ex-ceo|businessman|banker|trader|executive|defendant|suspect)\.?\s+)+", re.I)
# who stands beside the accused: the word before the name, or a possessor ("Alan Poe's killer")
_BESIDE = re.compile(r"\b(?:lawyers?|attorneys?|counsel|prosecutors?|judges?|justice|detective|spokes\w+|widow|victims?|by|of|for|from|against|murdering|killing|defrauding|bribing)\s+$", re.I)
_SAID = re.compile(r"\b(?:said|says|announced|reported|testified|stated|told|confirmed|resigned|replaced|succeeded|that|after|when|while)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|never|without|nor|no longer|n[o’']t)\b(?:\W+\w+){0,5}\W*$", re.I)
_NOT_PERSON = re.compile(r"\b(?:bank|group|court|office|department|ministry|police|prosecutors?|attorney|general|commission|council|company|inc|ltd|corp|plc|"
                         r"united|states|kingdom|district|federal|national|international|committee|house|senate|board|agency|authority|bureau|former|chief|executive|"
                         r"officer|president|minister|judge|state|public|supreme|justice|securities|exchange|swiss|danish|american|hong|street|act|law|times|news|post|"
                         r"central|criminal|holdings?|energy|partners|capital|technologies|systems|airlines|southern|northern|eastern|western|city|new|january|february|march|april|may|june|july|august|september|october|november|december)\b", re.I)


def case_name(question: str) -> str:
    name = re.sub(r"['\u2019]s\b", "", question)
    name = re.sub(r"(?i)^\s*(?:please\s+)?(?:investigate|research|look into)\s+(?:the\s+)?|\?", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def language(quotes: Sequence[str]) -> str:
    """The language of the quotes that are not English, when at least a tenth of them and three share one."""
    n: Dict[str, int] = {}
    for q in quotes:
        if not is_foreign(q):
            continue
        w = re.findall(r"\w+", q.lower()); score = {k: sum(x in v[0].split() for x in w) for k, v in LOCAL.items()}
        k = max(score, key=score.get); n[k] = n.get(k, 0) + 1
    best = max(n, key=n.get, default="")
    return best if best and n[best] >= max(3, len(quotes) // 10) else ""


def _accused_in(sentence: str) -> List[str]:
    """The names a sentence gives as accused: before "was charged", after "charged" or "charging" up to what for ("with",
    "over", "in the killing of"), after "including"; not a victim, a lawyer, a prosecutor or who only tells it, and
    nobody when the sentence says no one was charged."""
    verb = CHARGED.search(sentence)
    before, after = sentence[:verb.start()], sentence[verb.end():]
    if _NEGATED.search(before):
        return []
    names = lambda text: [m for m in _NAME.finditer(text)]
    if verb[0].lower() == "indictment":                            # "an indictment charging A, B and C with"
        m = re.search(r"\b(?:charging|charges|of|against|accuses|accusing|names|naming)\b", after, re.I)
        told = re.search(r"\b(?:states|alleges|says)\b(?: that)?", after, re.I)
        if told and not (m and m.start() < told.start()):           # "the indictment states that A pressed ministers"
            return [m[0] for m in names(after[told.end():])[:1]]
        after = after[m.end():] if m else ""
    listed = re.search(r"\b(?:includ(?:e|es|ed|ing)|namely|among them)\b|:", after)
    if listed and names(after[listed.end():]):
        return [m[0] for m in names(re.split(r"\b(?:with|for|over|after|to|by|on)\b", after[listed.end():])[0])]
    after = re.split(r"\b(?:with|for|over|in|after|to|by|on|of)\b", after)[0]
    passive = re.search(r"\b(?:was|were|been|be|is|are|being|people|persons|those)(?:\s+(?:also|then|later|formally|\w+ly))?\s*$", before, re.I)
    if not passive and names(after):
        return [m[0] for m in names(after)]
    part = next((p for p in reversed(_SAID.split(before)) if names(p)), "")
    return [m[0] for m in names(part) if not _BESIDE.search(part[:m.start()]) and not re.search(r"['’]s$", m[0]) and not part[m.end():].startswith(("'s ", "’s "))]


def _same_person(a: str, b: str) -> bool:
    """One surname and one more name in common: "Sam Shao" is Shuwei "Sam" Shao; John Alder is not Paul Alder."""
    x, y = (re.findall(r"\w+", _fold(n).lower()) for n in (a, b))
    return x[-1] == y[-1] and bool(set(x[:-1]) & set(y[:-1]))


def people(claims: Sequence[dict], question: str) -> List[str]:
    """People a claim shows as charged or convicted: those in the newest such claims first."""
    seen: List[Tuple[str, str]] = []
    for c in claims:
        for part in re.split(r"(?<=[a-z\d])[.;]\s", c["claim"]):
            if not CHARGED.search(part):
                continue
            for raw in _accused_in(part):
                name = _LEAD.sub("", re.sub(r"\s+", " ", raw).strip())
                if not _NAME.fullmatch(name) or _NOT_PERSON.search(name) or _fold(name).lower() in _fold(question).lower():
                    continue
                day = c.get("date") or ""
                k = next((i for i, (_, n) in enumerate(seen) if _same_person(n, name)), None)
                if k is None:
                    seen.append((day, name))
                elif day > seen[k][0]:
                    seen[k] = (day, name)
    return [n for _, n in sorted(seen, key=lambda x: x[0], reverse=True)][:PEOPLE]


def names_person(person: str, text: str) -> bool:
    """Names person."""
    own, words = re.findall(r"\w+", _fold(person).lower()), re.findall(r"\w+", _fold(text).lower())
    return any(w == own[-1] and set(own[:-1]) & set(words[max(0, i - 3):i] + words[i + 1:i + 2]) for i, w in enumerate(words))


_WORDS = lambda s: {w[:6] for w in re.findall(r"[^\W\d_]{4,}", _fold(s).lower())}


_GROUP = re.compile(rf"(?<!fully )(?<!battery )\b(?:charged{_NO_CHARGE}|indicted|formal suspects?|arguidos?|on trial)\b", re.I)


def groups(claims: Sequence[dict], question: str, named: Sequence[str]) -> List[str]:
    """Charges against people a claim does not name ("ten former managers"), in the claim's own words, newest first."""
    rows = [c for c in claims if (m := _GROUP.search(c["claim"])) and not _NEGATED.search(c["claim"][:m.start()])
            and not any(names_person(n, c["claim"]) for n in named)]
    out: List[str] = []
    plain = _WORDS(question + " charged with former over the")      # the words of the case itself tell no two charges apart
    for c in sorted(rows, key=lambda c: c.get("date") or "", reverse=True):
        short = " ".join(c["claim"].split()[:22]).rstrip(".,")
        mine = _WORDS(short) - plain
        if mine and all(len(mine & (_WORDS(o) - plain)) < .6 * min(len(mine), len(_WORDS(o) - plain) or 1) for o in out):
            out.append(short)
    return out[:GROUPS]


def queries(question: str, claims: Sequence[dict]) -> List[Tuple[str, str]]:
    """[(query, the person asked about or "")]; empty when nobody is shown charged, tried or sued."""
    if sum(bool(CHARGED.search(c["claim"]) or SUED.search(c["claim"])) for c in claims) < 2:
        return []
    case = case_name(question); lang = language([c.get("quote") or "" for c in claims])
    out = [(f"{case} {WORDS}", "")] + ([(f"{case} {LOCAL[lang][1]}", "")] if lang else [])
    who = people(claims, question)
    return out + [(f"{p} {case} {WORDS}", p) for p in who] + [(f"{g}. {WORDS}", "") for g in groups(claims, question, who)]


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_FULL_DAY = re.compile(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\.? (\d{1,2}),? (20\d\d)\b|\b(\d{1,2}) (" + "|".join(_MONTHS) + r")[a-z]*\.? (20\d\d)\b|\b(20\d\d)-(\d\d)-(\d\d)\b", re.I)


def day_told(page, today) -> str:
    """The day of publication, unless the page itself tells of a full day more than a month later and already past: such a
    page is kept up to date and the day given is only its first."""
    try:
        first = datetime.date.fromisoformat(page.published)
    except ValueError:
        return ""
    for m in _FULL_DAY.finditer(page.content or ""):
        y, mo, d = (m[3], _MONTHS.index(m[1].lower()) + 1, m[2]) if m[1] else (m[6], _MONTHS.index(m[5].lower()) + 1, m[4]) if m[5] else (m[7], m[8], m[9])
        try:
            if first + datetime.timedelta(31) < datetime.date(int(y), int(mo), int(d)) <= today:
                return ""
        except ValueError:
            continue
    return page.published


# what a headline says came of it: one cleared and another convicted on the same day are two news
_ENDS = [re.compile(x, re.I) for x in (
    r"acquit|\bclear(?:s|ed)\b|not guilty|absolv|absuel|relax[ée]|freigesproch|assolt|frifund|vrijgesprok",
    r"convict|(?<!not )guilty|sentenc|jailed|condena|condamn|verurteil|condann|dømt|veroordeel",
    r"\bdrop(?:s|ped)?\b|dismiss|withdr|arquiv|archiv|retira|sans suite|eingestellt|frafald|geseponeer",
    r"appeal|recurso|\bappel\b|berufung|appello|\banke|hoger beroep")]


def pick(question: str, parties: Sequence[str], asked: Sequence[Tuple[str, str]], found: Sequence[Sequence], seen=()) -> List:
    """Pages in turn, one from each query, in search order: a page counts when it names the case, or the person asked about.
    The same news of the same days is read once, so that three papers on one ruling do not crowd out another ruling."""
    def day(p):
        try: return datetime.date.fromisoformat(p.published[:10])
        except ValueError: return None
    ends = lambda p: {k for k, rx in enumerate(_ENDS) if rx.search(p.title or "")}

    def told(p):
        a, d, x = _WORDS(p.title), day(p), ends(p)
        return any(d and (e := day(o)) and abs((d - e).days) <= 5 and len(a & (b := _WORDS(o.title))) >= max(1, .4 * min(len(a), len(b)))
                   and not (x and (y := ends(o)) and x.isdisjoint(y)) for o in out)

    def good(p, person):
        text = f"{p.title} {p.content}"
        return case_link.names_case(question, parties, text) or bool(person) and names_person(person, text)
    rows = [[p for p in pages if p.url not in seen and len(p.content or "") > 400 and good(p, who)] for (_, who), pages in zip(asked, found)]
    out, urls, size = [], set(), 0
    for k in range(RESULTS):
        for r in rows:
            if k < len(r) and r[k].url not in urls and len(out) < PAGES and size + len(r[k].content) <= TEXT and not told(r[k]):
                out.append(r[k]); urls.add(r[k].url); size += len(r[k].content)
    return out

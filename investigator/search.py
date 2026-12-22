"""Web search through the local SearXNG JSON API.

Request: GET {instance}/search with q, format=json, language=en, safesearch (2 = strict, production) and either
categories=news (a news query: no engines) or categories=general with engines=<general engines> (production:
braveapi). A query is a news query when its lower-cased text contains one of the news phrases below (substring) or a
news-event word (whole word), and none of the software-release phrases (substring). When an answer has no hit, the next step is asked, and the first answer with hits is kept (the ladder):
  news query: general with the engines -> the same without language -> without engines;
  general query: without language -> without engines. Hits: the answer's results in order, those with a url, at most `count`: url, title, snippet (the result's content),
engines, published date.

Bing is not used, nor the engines that mostly resell its results (DuckDuckGo, Yahoo): a result
only these returned is dropped before the cut to `count`, their
names are taken off results another engine also returned, and an answer left with nothing counts as empty, so the next step
(or the reserve) is asked. Tapes are not filtered: a replay serves what was recorded.

A failed answer
is a failure, recorded in SearchHealth; the search returns no hits and the run goes on.

SearchHealth (one per run): per query, the steps asked (category, language, engines), the step that answered, the
answering engines, SearXNG's unresponsive engines and any failure; per run, the share of searched queries with hits,
each engine's share of hits, and warnings: an expected engine silent in the first `silent_after` searches. `floor_ok`
says whether the run's share of queries with hits is at or above the floor (decided on the whole run); `early_dead` is
the early stop, for a dead search only (<= 0.5 over the first 10). SearXNG suspends an engine after an error (Google
CSE "unusual traffic": 900 s; Brave 402: 3600 s), so one error silences an engine for many searches: the warnings say so."""
from __future__ import annotations

import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

import httpx

from investigator.paid_store import PaidStore
from investigator.types import Page, SearchHit

NEWS_PHRASES = ("news", "nyheter", "headlines", "breaking", "idag", "current events", "what's happening",
                "what is happening")
NEWS_EVENTS = re.compile(r"\b(?:deport(?:ation|ed|ing)?|arrest(?:ed|s)?|elections?|evacuat(?:e|ed|ion)|"
                         r"flood(?:ing|s|ed)?|sanction(?:s|ed)?)\b", re.I)
SOFTWARE_PHRASES = ("github", "gitlab", "release", "version", "changelog", "change log", "pypi", "npm", "package")
RECENT = re.compile(r"\b(?:latest|recent|today|this\s+(?:week|month)|past\s+(?:week|month))\b", re.I)
DEVELOPMENTS = re.compile(r"\bdevelopments\b", re.I)

SEARCH_TIMEOUT = 15.0
UA = "Investigator/0.1 (self-hosted research tool)"
EXPECTED_ENGINES = ("google cse", "braveapi")   # engines a healthy run hears from when SearXNG is asked first
NEWS_TIMEOUT = 6.0          # the news engine is extra: a slow answer is not waited for long
NEWS_ENGINE = "brave.news"     # asked beside Exa ("both"): on 27 saved queries the two shared 6 of 374 pages
# never used: Bing, and the engines that mostly resell its results
DROPPED_ENGINES = ("bing", "bing news", "duckduckgo", "duckduckgo news", "yahoo", "yahoo news")
FLOOR = 0.8
EARLY_DEAD = 0.5    # first 10 searches at or below this share: stop early (dead search)
SILENT_AFTER = 10    # searches before an expected engine that answered none is named


def is_news(query: str) -> bool:
    q = query.lower()
    if any(p in q for p in SOFTWARE_PHRASES):
        return False
    return (any(p in q for p in NEWS_PHRASES) or bool(NEWS_EVENTS.search(query))
            or (bool(DEVELOPMENTS.search(query)) and bool(RECENT.search(query))))


def ladder(query: str, engines: str, safesearch: str = "2") -> List[Dict[str, str]]:
    """The requests asked in order until one answers with hits."""
    base = {"q": query, "format": "json", "language": "en", "safesearch": safesearch}
    steps = []
    if is_news(query):
        steps.append({**base, "categories": "news"})
        cur = {**base, "categories": "general", **({"engines": engines} if engines else {})}
        steps.append(cur)
    else:
        cur = {**base, "categories": "general", **({"engines": engines} if engines else {})}
        steps.append(cur)
    cur = {k: v for k, v in cur.items() if k != "language"}
    steps.append(cur)
    if "engines" in cur:
        steps.append({k: v for k, v in cur.items() if k != "engines"})
    return steps


def drop_engines(results: Sequence[dict], dropped: Sequence[str]) -> Tuple[List[dict], int]:
    """The results without the dropped engines, and how many went: a result only they returned goes; one that another
    engine also returned stays, without their names. A result naming no engine stays."""
    kept, gone = [], 0
    for r in results:
        engines = list(r.get("engines") or ())
        left = [e for e in engines if e not in dropped]
        if engines and not left:
            gone += 1
            continue
        kept.append({**r, "engines": left} if len(left) < len(engines) else r)
    return kept, gone


def parse(answer: dict, count: int) -> List[SearchHit]:
    return [SearchHit(url=r["url"], title=r.get("title") or "", snippet=r.get("content") or "",
                      engines=tuple(r.get("engines") or ()), published_date=r.get("publishedDate") or "")
            for r in (answer.get("results") or [])[:count] if r.get("url")]


def in_turn(a: Sequence[SearchHit], b: Sequence[SearchHit]) -> List[SearchHit]:
    """One of each in turn, a page only once (its first place; both engines named)."""
    out: Dict[str, SearchHit] = {}
    for k in range(max(len(a), len(b))):
        for h in (*a[k:k + 1], *b[k:k + 1]):
            if h.url in out:
                old = out[h.url]
                out[h.url] = replace(old, engines=tuple(dict.fromkeys(old.engines + h.engines)), published_date=old.published_date or h.published_date)
            else:
                out[h.url] = h
    return list(out.values())


@dataclass
class QueryTrace:
    query: str
    steps: List[Dict[str, str]] = field(default_factory=list)   # params asked (q left out)
    answered: int = -1                                          # index of the step that answered with hits
    hits: int = 0
    engines: Dict[str, int] = field(default_factory=dict)
    unresponsive: List[str] = field(default_factory=list)
    why: Dict[str, str] = field(default_factory=dict)          # SearXNG's reason per unresponsive engine
    error: str = ""
    secs: float = 0.0
    searxng_hits: int = 0                                       # hits before the reserve
    reserve: str = ""                                           # "" (not asked) | answered | empty | failed: .. | skipped: ..
    cost: float = 0.0                                           # dollars the reserve charged for this search
    dropped: int = 0                                            # results only dropped engines returned
    from_store: bool = False                                    # the reserve's answer was already paid for
    reserve_first: bool = False                                 # the reserve was asked before SearXNG


class SearchHealth:
    def __init__(self, expected: Sequence[str] = EXPECTED_ENGINES, floor: float = FLOOR,
                 silent_after: int = SILENT_AFTER):
        self.expected, self.floor, self.silent_after = tuple(expected), floor, silent_after
        self.traces: List[QueryTrace] = []
        self.official: List[QueryTrace] = []     # official searches: paid, limited to hosts, never SearXNG's to answer
        self._lock = threading.Lock()

    def add(self, t: QueryTrace) -> None:
        with self._lock:
            self.traces.append(t)

    def add_official(self, t: QueryTrace) -> None:
        with self._lock:
            self.official.append(t)

    def share_with_hits(self) -> float:
        return sum(t.hits > 0 for t in self.traces) / len(self.traces) if self.traces else 1.0

    def share_before_reserve(self) -> float:
        """The share SearXNG alone gave, over the searches it was asked (the reserve hides a degraded SearXNG from the
        floor, not from the record)."""
        asked = [t for t in self.traces if not (t.reserve_first and t.reserve == "answered")]
        return sum(t.searxng_hits > 0 for t in asked) / len(asked) if asked else 1.0

    def reserve_counts(self) -> Dict[str, int]:
        return dict(Counter(t.reserve.split(":")[0] for t in self.traces if t.reserve))

    def cost(self) -> float:
        return round(sum(t.cost for t in self.traces + self.official), 4)

    def engine_shares(self) -> Dict[str, float]:
        c = Counter()
        for t in self.traces:
            c.update(t.engines)
        total = sum(c.values()) or 1
        return {e: round(n / total, 3) for e, n in c.most_common()}

    def warnings(self) -> List[str]:
        first = self.traces[:self.silent_after]
        if len(first) < self.silent_after:
            return self.reserve_warnings()
        out = []
        for e in self.expected:
            heard = sum(1 for t in first if t.engines.get(e))
            if not heard:
                why = next((t.why[e] for t in reversed(self.traces) if e in t.why), "")
                out.append(f"{e} silent in {len(first)}/{len(first)} searches" + (f" ({why})" if why else ""))
        failed = sum(1 for t in self.traces if t.error)
        if failed:
            out.append(f"{failed} of {len(self.traces)} searches failed")
        return out + self.reserve_warnings()

    def reserve_warnings(self) -> List[str]:
        """Any search the reserve answered is named, from the first one (not only after `silent_after`); when it is
        asked first, the searches it did not answer are named instead."""
        missed = sum(1 for t in self.traces if t.reserve_first and t.reserve != "answered")
        if missed:
            return [f"the first search ({RESERVE_NAME}) left {missed} of {len(self.traces)} searches to SearXNG"]
        answered = sum(1 for t in self.traces if t.reserve == "answered" and not t.reserve_first)
        if not answered:
            return []
        return [f"the reserve search ({RESERVE_NAME}) answered {answered} of {len(self.traces)} searches that SearXNG "
                f"left empty"]

    def early_dead(self, first: int = SILENT_AFTER, dead: float = EARLY_DEAD) -> bool:
        """The early tripwire: over the first `first` searches, a share with hits at or below `dead` (a dead search,
        not a degraded one: at 10 searches one empty query moves the share by 0.1, so 0.8 is decided on the run)."""
        head = self.traces[:first]
        return len(head) >= first and sum(t.hits > 0 for t in head) / len(head) <= dead

    def floor_ok(self, at_least: int = 1) -> bool:
        return len(self.traces) < at_least or self.share_with_hits() >= self.floor

    def note_health(self) -> dict:
        """The shape the report's search note reads: searches, hits per engine, failures and suspensions by engine
        and reason, and the warnings."""
        answered, failed = Counter(), Counter()
        for t in self.traces:
            answered.update(t.engines)
            if t.error:
                failed[f"searxng: {t.error}"] += 1
            for e in set(t.unresponsive):
                failed[f"{e}: {t.why.get(e, 'no answer')}"[:120]] += 1
            if t.reserve.startswith(("failed", "skipped")):
                failed[f"{RESERVE_NAME}: {t.reserve.split(': ', 1)[1]}"[:120]] += 1
        for t in self.official:
            if t.reserve.startswith(("failed", "skipped")):
                failed[f"official search: {t.reserve.split(': ', 1)[1]}"[:120]] += 1
        return {"queries": len(self.traces), "answered": dict(answered), "failed": dict(failed),
                "warnings": self.warnings()}

    def summary(self) -> dict:
        unresp = Counter(u for t in self.traces for u in t.unresponsive)
        why = {}
        for t in self.traces:
            why.update(t.why)
        return {"searches": len(self.traces), "unresponsive_why": why, "share_with_hits": round(self.share_with_hits(), 3),
                "engine_shares": self.engine_shares(), "unresponsive": dict(unresp.most_common()),
                "answered_at_step": dict(Counter(t.answered for t in self.traces)),
                "failed": sum(1 for t in self.traces if t.error), "warnings": self.warnings(),
                "floor": self.floor, "floor_ok": self.floor_ok(), "early_dead": self.early_dead(),
                "share_before_reserve": round(self.share_before_reserve(), 3), "reserve": self.reserve_counts(),
                "search_cost_usd": self.cost(), "dropped_results": sum(t.dropped for t in self.traces),
                "reserve_from_store": sum(t.from_store for t in self.traces),
                **({"official": {"searches": len(self.official), "pages": sum(t.hits for t in self.official),
                                 "answers": dict(Counter(t.reserve.split(":")[0] for t in self.official)),
                                 "cost_usd": round(sum(t.cost for t in self.official), 4)}} if self.official else {})}


class Searxng:
    """search(query, count=10) -> hits. `last_search` describes the last answer (for the tape)."""

    def __init__(self, instance: str, engines: str = "braveapi", safesearch: str = "2",
                 health: Optional[SearchHealth] = None, transport: Optional[httpx.BaseTransport] = None,
                 timeout: float = SEARCH_TIMEOUT, reserve: Optional["Exa"] = None, reserve_first: bool = False,
                 dropped: Sequence[str] = DROPPED_ENGINES, news_too: bool = False):
        self.news_too = news_too and reserve_first and reserve is not None
        self.instance, self.engines, self.safesearch = instance.rstrip("/"), engines, safesearch
        self.reserve, self.reserve_first, self.dropped = reserve, reserve_first and reserve is not None, tuple(dropped)
        self.health = health if health is not None else SearchHealth()
        # local instance, so not behind the public-address guard: kept narrow instead (only this URL, no redirects
        # followed, no proxy settings from the environment), so an answer cannot lead the client anywhere else
        self.http = httpx.Client(transport=transport, trust_env=False, follow_redirects=False, timeout=timeout,
                                 headers={"User-Agent": UA})
        self.last_search: dict = {}

    def search(self, query: str, count: int = 10) -> List[SearchHit]:
        t = QueryTrace(query)
        t0 = time.time()
        hits: List[SearchHit] = []
        providers: List[str] = []
        if self.reserve_first:
            t.reserve_first = True
            hits, t.reserve, t.cost = self.reserve.search(query, count)
            t.from_store = self.reserve.last.from_store
            providers = [RESERVE_NAME] if hits else []
            if self.news_too:            # news beside the paid answer; without one (capped, failed, empty) the general search still comes first
                news = self._news(query, count, t)
                web = [] if hits else self._ladder(query, count, t)
                providers = ([RESERVE_NAME] if hits else ["searxng"] if web else []) + [NEWS_ENGINE] * bool(news)
                t.searxng_hits = len(web) + len(news)
                hits = in_turn(hits or web, news)
        if not hits:
            hits = self._ladder(query, count, t)
            t.searxng_hits = len(hits)
            providers = ["searxng"] if hits else []
        if not hits and self.reserve is not None and not self.reserve_first:
            hits, t.reserve, t.cost = self.reserve.search(query, count)
            t.from_store = self.reserve.last.from_store
            providers = [RESERVE_NAME] if hits else []
        t.hits, t.secs = len(hits), round(time.time() - t0, 3)
        t.engines = dict(Counter(e for h in hits for e in h.engines))
        self.health.add(t)
        self.last_search = {"providers": providers, "error": t.error}
        return hits

    @property
    def has_official(self) -> bool:
        return self.reserve is not None

    def official(self, query: str, hosts: Sequence[str], count: int = 8, chars: int = 15000) -> List[Page]:
        """Pages of these hosts that answer the query (paid search only: SearXNG's engines may ignore a host limit)."""
        t, t0 = QueryTrace(query), time.time()
        pages, t.reserve, t.cost = self.reserve.official(query, hosts, count, chars)
        t.from_store, t.hits = self.reserve.last.from_store, len(pages)
        t.engines, t.secs = ({RESERVE_NAME: len(pages)} if pages else {}), round(time.time() - t0, 3)
        self.health.add_official(t)
        return pages

    @property
    def has_copy(self) -> bool:
        return self.reserve is not None

    def copy(self, url: str, chars: int = 20000) -> Page:
        """The paid search's copy of one page (an unsuccessful Page when it has none); counted with the official searches."""
        t, t0 = QueryTrace(url), time.time()
        page, t.reserve, t.cost = self.reserve.copy(url, chars)
        t.from_store, t.hits = self.reserve.last.from_store, int(page.success)
        t.engines, t.secs = ({RESERVE_NAME: 1} if page.success else {}), round(time.time() - t0, 3)
        self.health.add_official(t)
        return page

    def _news(self, query: str, count: int, t: QueryTrace) -> List[SearchHit]:
        """The news engine's own answer. A failure is recorded and leaves the paid search's results alone."""
        if not self.instance:
            return []
        params = {"q": query, "format": "json", "language": "en", "safesearch": self.safesearch, "engines": NEWS_ENGINE}
        t.steps.append({k: v for k, v in params.items() if k != "q"})
        try:
            r = self.http.get(self.instance + "/search", params=params, timeout=NEWS_TIMEOUT)
            r.raise_for_status()
            answer = r.json()
            if not isinstance(answer, dict):
                raise ValueError("not an object")
        except (httpx.HTTPError, ValueError) as e:
            t.unresponsive.append(NEWS_ENGINE)
            t.why[NEWS_ENGINE] = type(e).__name__
            return []
        for u in answer.get("unresponsive_engines") or []:
            name = str(u[0] if isinstance(u, (list, tuple)) and u else u)
            t.unresponsive.append(name)
            t.why[name] = str(u[1])[:200] if isinstance(u, (list, tuple)) and len(u) > 1 else "no answer"
        answer["results"], gone = drop_engines(answer.get("results") or [], self.dropped)
        t.dropped += gone
        return parse(answer, count)

    def _ladder(self, query: str, count: int, t: QueryTrace) -> List[SearchHit]:
        if not self.instance:           # the paid search alone: no SearXNG instance was given
            return []
        for i, params in enumerate(ladder(query, self.engines, self.safesearch)):
            t.steps.append({k: v for k, v in params.items() if k != "q"})
            try:
                r = self.http.get(self.instance + "/search", params=params)
                r.raise_for_status()
                answer = r.json()
            except (httpx.HTTPError, ValueError) as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                t.error = f"HTTP {status}" if status else type(e).__name__
                break
            for u in answer.get("unresponsive_engines") or []:
                name = str(u[0]) if isinstance(u, (list, tuple)) and u else str(u)
                t.unresponsive.append(name)
                if isinstance(u, (list, tuple)) and len(u) > 1 and u[1]:
                    t.why[name] = str(u[1])[:200]
            answer["results"], gone = drop_engines(answer.get("results") or [], self.dropped)
            t.dropped += gone
            hits = parse(answer, count)
            if hits:
                t.answered = i
                return hits
        return []

    def settings(self) -> dict:
        """What the run record states about its search: instance engines and the reserve's mode and request."""
        return {"engines": self.engines, "safesearch": self.safesearch, "dropped_engines": list(self.dropped),
                "reserve": {**self.reserve.settings(), "mode": "both" if self.news_too else "first" if self.reserve_first else "reserve"}
                if self.reserve is not None else "off"}


# Off unless the live command turns it on; replays never reach it (the tape answers every search).
RESERVE_NAME = "exa"
EXA_URL = "https://api.exa.ai/search"
EXA_CONTENTS_URL = "https://api.exa.ai/contents"
EXA_TYPE = "neural"         # pinned (what "auto" resolved to on the probe), so a change of Exa's default cannot move runs
EXA_TEXT_CHARS = 400        # text asked per result; the snippet is then cut to SearXNG's length
SNIPPET_CHARS = 165
EXA_MAX_CALLS = 80
EXA_MAX_USD = 1.0
EXA_MAX_MONTH_USD = 5.0     # over all runs of a calendar month, below the free monthly credit
EXA_COST_GUESS = 0.01       # charged per call before any answer gave its cost (probes: 0.004-0.007)


def _whole(t) -> str:
    """Text without half an emoji (text cut by Exa), which cannot be written to a tape."""
    return str(t or "").encode("utf-8", "ignore").decode("utf-8")


def exa_snippet(text: str, title: str = "") -> str:
    """Exa's page text cut to a SearXNG-sized snippet: markdown headings and the repeated title dropped, spaces
    collapsed, cut at a word boundary."""
    lines = [re.sub(r"^#+\s*", "", x).strip() for x in str(text or "").splitlines()]
    lines = [x for x in lines if x and x != title.strip()]
    flat = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if len(flat) <= SNIPPET_CHARS:
        return flat
    cut = flat[:SNIPPET_CHARS + 1].rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + " ..."


class Exa:
    """search(query, count) -> (hits, status, cost). Fatal answers (401 bad key, 402 out of credit) stop it for the
    rest of the run; a 429 is retried once after a pause; caps on calls and dollars per run. With a `store`, a request
    already paid for in the last days is answered from it (cost 0, no call), and dollars are capped per calendar month
    (UTC) across runs; a store that cannot be read or written stops the paid search, so no spending goes uncounted. The key goes in its
    header only and never into a status, record or error."""

    def __init__(self, key: str, transport: Optional[httpx.BaseTransport] = None, max_calls: int = EXA_MAX_CALLS,
                 max_usd: float = EXA_MAX_USD, timeout: float = SEARCH_TIMEOUT, sleep=time.sleep,
                 store: Optional[PaidStore] = None, max_month_usd: float = EXA_MAX_MONTH_USD):
        if not key:
            raise ValueError("the reserve search needs its key")
        self.max_calls, self.max_usd, self.sleep = max_calls, max_usd, sleep
        self.http = httpx.Client(transport=transport, trust_env=False, follow_redirects=False, timeout=timeout,
                                 headers={"User-Agent": UA, "x-api-key": key})
        self.store, self.max_month_usd = store, max_month_usd
        self.calls, self.spent, self.dead = 0, 0.0, ""
        self._max_seen = EXA_COST_GUESS
        self._lock = threading.Lock()
        self.last = threading.local()                      # .from_store: this thread's last answer cost nothing

    def _charge(self, body: dict, results: Optional[List[dict]], cost: Optional[float]) -> float:
        """Count a call; `cost` None: it may have been charged but did not say, so the dearest seen is counted."""
        with self._lock:
            cost = self._max_seen if cost is None else cost
            self.spent += cost
            self._max_seen = max(self._max_seen, cost)
            if self.store is not None:
                try:
                    self.store.put(body, results, cost)
                except OSError as e:
                    self.dead = f"spending record not usable ({type(e).__name__})"
        return cost

    def settings(self) -> dict:
        return {"mode": "reserve", "provider": RESERVE_NAME, "type": EXA_TYPE, "text_chars": EXA_TEXT_CHARS,
                "snippet_chars": SNIPPET_CHARS, "max_calls": self.max_calls, "max_usd": self.max_usd,
                **({"max_month_usd": self.max_month_usd, "cache_days": self.store.cache_days} if self.store else {})}

    def _hits(self, results: List[dict], count: int) -> List[SearchHit]:
        return [SearchHit(url=x["url"], title=_whole(x.get("title")), snippet=_whole(exa_snippet(x.get("text"), x.get("title") or "")),
                          engines=(RESERVE_NAME,), published_date=x.get("publishedDate") or "")
                for x in results[:count] if isinstance(x, dict) and x.get("url")]

    def search(self, query: str, count: int = 10):
        results, status, cost = self._ask({"query": query, "numResults": count, "type": EXA_TYPE,
                                           "contents": {"text": {"maxCharacters": EXA_TEXT_CHARS}}})
        hits = self._hits(results, count)
        return hits, (("answered" if hits else "empty") if status == "ok" else status), cost

    def official(self, query: str, hosts: Sequence[str], count: int, chars: int):
        """(pages, status, cost): results on these hosts only (any host when none is given), each with the provider's copy of
        the page's text; with no host list also the day of publication the provider gives (`published`)."""
        results, status, cost = self._ask({"query": query, "numResults": count, "type": EXA_TYPE,
                                           **({"includeDomains": list(hosts)} if hosts else {}), "contents": {"text": {"maxCharacters": chars}}})
        on = lambda u: not hosts or any((urlsplit(u).hostname or "").lower() == h or (urlsplit(u).hostname or "").lower().endswith("." + h)
                           for h in hosts)
        day = lambda x: next(iter(re.findall(r"^\d{4}-\d\d-\d\d", str(x.get("publishedDate") or ""))), "") if not hosts else ""
        pages = [Page(url=str(x["url"]), success=True, content=_whole(x.get("text")), title=_whole(x.get("title")),
                      retrieval="search copy", published=day(x)) for x in results[:count]
                 if isinstance(x, dict) and x.get("url") and x.get("text") and on(str(x["url"]))]
        return pages, (("answered" if pages else "empty") if status == "ok" else status), cost

    def copy(self, url: str, chars: int):
        """(page, status, cost): the provider's copy of the text at this address, under the same caps and store."""
        results, status, cost = self._ask({"urls": [url], "text": {"maxCharacters": chars}}, EXA_CONTENTS_URL)
        x = next((r for r in results if isinstance(r, dict) and r.get("text")), {})
        page = Page(url=url, success=bool(x), content=_whole(x.get("text")), title=_whole(x.get("title")),
                    retrieval="search copy", error="" if x else "no copy")
        return page, (("answered" if x else "empty") if status == "ok" else status), cost

    def _ask(self, body: dict, address: str = EXA_URL):
        """(results, "ok" or why not, cost) of one request, within the caps."""
        self.last.from_store = False
        with self._lock:
            if self.store is not None:
                try:
                    saved, month = self.store.get(body), self.store.month_spent()
                    if saved is None:
                        self.store.check_writable()             # before paying: a call that cannot be counted is not made
                except OSError as e:
                    self.dead = f"spending record not usable ({type(e).__name__})"
                    return [], f"skipped: {self.dead}", 0.0
                if saved is not None:
                    self.last.from_store = True
                    return saved, "ok", 0.0
                if not self.dead and month + self._max_seen > self.max_month_usd:
                    return [], "skipped: month cap reached", 0.0
            if self.dead:
                return [], f"skipped: {self.dead}", 0.0
            if self.calls >= self.max_calls:
                return [], "skipped: run cap reached", 0.0
            if self.spent + self._max_seen > self.max_usd:
                return [], "skipped: dollar cap reached", 0.0
            self.calls += 1
        for attempt in (1, 2):
            try:
                r = self.http.post(address, json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:          # never sent: nothing to pay
                return [], f"failed: {type(e).__name__}", 0.0
            except httpx.HTTPError as e:
                return [], f"failed: {type(e).__name__}", self._charge(body, None, None)
            if r.status_code == 429 and attempt == 1:
                self.sleep(2.0)
                continue
            break
        if r.status_code in (401, 402):
            reason = {401: "bad key (HTTP 401)", 402: "out of credit (HTTP 402)"}[r.status_code]
            with self._lock:
                self.dead = reason
            return [], f"failed: {reason}", 0.0
        if r.status_code != 200:
            return [], f"failed: HTTP {r.status_code}", 0.0
        try:
            d = r.json()
            results = list(d.get("results") or [])
        except (ValueError, TypeError, AttributeError):
            return [], "failed: not JSON", self._charge(body, None, None)
        try:
            cost = float(d["costDollars"]["total"])
            cost = cost if 0 <= cost < float("inf") else None
        except (KeyError, ValueError, TypeError):
            cost = None
        return results, "ok", self._charge(body, results, cost)


def build(config, instance: str, engines: str = "braveapi", reserve_key: str = "",
          transport: Optional[httpx.BaseTransport] = None, reserve_transport: Optional[httpx.BaseTransport] = None,
          health: Optional[SearchHealth] = None, store: Optional[PaidStore] = None) -> Searxng:
    """The run's search from its Config."""
    mode = config.search_reserve
    if mode not in ("off", "reserve", "first", "both"):
        raise ValueError(f"search_reserve must be off, reserve, first or both, not {mode!r}")
    reserve = (Exa(reserve_key, reserve_transport, config.search_reserve_max_calls, config.search_reserve_max_usd,
                   store=store, max_month_usd=config.search_reserve_max_month_usd)
               if mode != "off" else None)
    if health is None and mode in ("first", "both"):
        health = SearchHealth(expected=(RESERVE_NAME,) + ((NEWS_ENGINE,) if mode == "both" else ()))
    return Searxng(instance, engines, health=health, transport=transport, reserve=reserve, reserve_first=mode in ("first", "both"),
                   news_too=mode == "both")

"""Gathering paths no saved run reaches (the loop's port check covers the rest): a search result with no host, and a
person's record page that does not tie the name to the person's context."""
import dataclasses
import datetime

from investigator.context import Clock, Config, Progress, RunContext
from investigator.gatherer import Gatherer, LiveTiming
from investigator.plan import Leads, Scope
from investigator.types import Page, SearchHit
from investigator import claims as C


class Web:
    def __init__(self, pages, hits):
        self.pages, self.hits, self.fetched = pages, hits, []

    def search(self, q, count=10):
        return list(self.hits)

    def fetch(self, url):
        self.fetched.append(url)
        text = self.pages.get(url)
        return Page(url=url, success=text is not None, content=text or "", error="" if text else "404")


class NoRecords:
    day = datetime.date(2026, 12, 15)

    def read(self, url, focus=""):
        return None

    def edgar_recent(self, name):
        return []

    def trade_actions(self, name):
        return []


class OnePlan:
    def scope(self, question):
        return Scope(premise="", subquestions=["What happened?"], parties=[])

    def queries(self, subq, n, have="", premise="", used=()):
        return ["what happened"] if n == 1 else []

    def leads(self, *a, **k):
        return Leads(questions=[], names=[], people=[])


class Count:
    def __init__(self):
        self.urls = []

    def extract(self, url, title, item, subq, content, page):
        self.urls.append(url)
        return C.PageResult(url=url, item=item)


def gatherer(web, ex=None):
    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), extraction_concurrency=1, search_concurrency=1),
                     clock=clock, progress=Progress(None, clock))
    return Gatherer(ctx, web, NoRecords(), OnePlan(), ex or Count(), LiveTiming(clock))


def test_hostless_link_counted_and_never_read():
    web = Web({"https://example.org/a": "a page"}, [SearchHit(url="http:///go/v1/x", title="x"),
                                                    SearchHit(url="https://example.org/a", title="a")])
    got = gatherer(web).run("q")
    assert got.counters["hostless_links"] == 1
    assert web.fetched == ["https://example.org/a"]


def test_namesake_page_skipped_before_extraction():
    page = "Jane Roe chaired the board. " + "filler " * 400 + "The company makes widgets."
    web = Web({"https://example.org/p": page}, [])
    ex = Count()
    g = gatherer(web, ex)
    g.anchor["https://example.org/p"] = ("Jane Roe", "chief widget officer at Acme")
    assert g._read_page("https://example.org/p", "", 0, "q") is None
    assert g.counters["namesakes_skipped"] == 1 and ex.urls == []
    g.anchor["https://example.org/p"] = ("Jane Roe", "chaired Acme")   # "chaired" sits next to the name
    g._read_page("https://example.org/p", "", 0, "q")
    assert ex.urls == ["https://example.org/p"] and g.counters["pages_read"] == 1


def test_ordered_merge_with_three_workers_finishing_out_of_order():
    """A replay merges in the recorded claim order whatever order threads finish in: six pages, read by 3 workers,
    the earliest-picked finishing last, with a claim repeated across pages (a twin) - the ledger (ids, repeats,
    origins, found_at) equals the serial run's."""
    import time as _time
    from investigator.gatherer import OrderedMerger
    urls = [f"https://site{i}.example.org/p" for i in range(6)]
    shared = "The plant closed in March 2024 after the regulator's inspection."
    texts = {u: f"Report {i}. Output rose {i + 10} percent in 2023. {shared if i in (1, 4) else ''} Fin."
             for i, u in enumerate(urls)}
    hits = [SearchHit(url=u, title=f"t{i}") for i, u in enumerate(urls)]

    class Slow:
        def __init__(self, delays=None):
            self.delays = delays or {}

        def extract(self, url, title, item, subq, content, page):
            _time.sleep(self.delays.get(url, 0))
            i = urls.index(url)
            claims = [{"claim": f"Output rose {i + 10} percent in 2023.", "quote": f"Output rose {i + 10} percent in 2023.",
                       "status": "reported", "originator": f"Origin{i}"}]
            if i in (1, 4):
                claims.append({"claim": shared, "quote": shared, "status": "reported", "originator": f"Origin{i}"})
            return C.extract_page({"claims": claims}, url, title, item, content, page)

    class SixPlan(OnePlan):
        pass

    def run(workers, extractor, merger=None):
        clock = Clock(virtual=True)
        ctx = RunContext(config=dataclasses.replace(Config(), extraction_concurrency=workers, search_concurrency=1,
                                                    max_sources_per_subq=6),
                         clock=clock, progress=Progress(None, clock))
        g = Gatherer(ctx, Web(texts, hits), NoRecords(), SixPlan(), extractor, LiveTiming(clock), merger=merger)
        return g.run("q"), g

    ref, _ = run(1, Slow())
    assert len(ref.ledger) == 7 and sum(c.repeats > 1 for c in ref.ledger) == 1
    order = {}
    for c in ref.ledger:
        n = int(c.id[1:])
        if c.url not in order or n < order[c.url][1]:
            order[c.url] = (c.subq, n, c.found_at)
    picked = [u for u in ref.pages]
    delays = {u: 0.05 * (len(picked) - k) for k, u in enumerate(picked)}    # the first picked finishes last
    merger = OrderedMerger(order)
    got, g = run(3, Slow(delays), merger)
    fields = ("id", "url", "claim", "repeats", "origins", "corroborated_by", "found_at")
    assert [[getattr(c, f) for f in fields] for c in got.ledger] == [[getattr(c, f) for f in fields] for c in ref.ledger]
    assert merger.out_of_turn == []
    live, _ = run(3, Slow(delays))                       # without a record: the picking order
    assert [[getattr(c, f) for f in fields[:-1]] for c in live.ledger] == \
        [[getattr(c, f) for f in fields[:-1]] for c in ref.ledger]


def test_a_replay_keeps_a_spare_that_merged_before_the_picks():
    """The saved run started a spare at once, and its claim came first (C1); the picks' claims followed."""
    from investigator.gatherer import OrderedMerger
    urls = [f"https://site{i}.example.org/p" for i in range(4)]               # 0 fails; 1 and 2 are read; 3 is the spare
    texts = {u: f"Report. Output rose {i + 10} percent in 2023. Fin." for i, u in enumerate(urls) if i}

    class Read:
        def extract(self, url, title, item, subq, content, page):
            said = content.split(". ")[1] + "."
            return C.extract_page({"claims": [{"claim": said, "quote": said, "status": "reported", "originator": url}]},
                                  url, title, item, content, page)

    class Granted(LiveTiming):
        def spare_ok(self, *a):
            return True

    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), extraction_concurrency=3, search_concurrency=1,
                                                max_sources_per_subq=3), clock=clock, progress=Progress(None, clock))
    merger = OrderedMerger({urls[3]: (0, 1, 5.0), urls[1]: (0, 2, 6.0), urls[2]: (0, 3, 7.0)})
    g = Gatherer(ctx, Web(texts, [SearchHit(url=u, title="t") for u in urls]), NoRecords(), OnePlan(), Read(),
                 Granted(clock), merger=merger)
    assert [(c.id, c.url) for c in g.run("q").ledger] == [("C1", urls[3]), ("C2", urls[1]), ("C3", urls[2])]
    assert merger.out_of_turn == []


def test_the_order_pages_finish_in_changes_nothing():
    """Ten pages, three readers, every finishing order different: two picked pages and the first spare fail, one page
    gives no claim and one only repeats another's. The same pages are read and the same ledger comes out."""
    import random
    import time as _time
    urls = [f"https://site{i}.example.org/p" for i in range(10)]
    hits = [SearchHit(url=u, title=f"t{i}") for i, u in enumerate(urls)]
    texts = {u: f"Report. Output rose {10 + (0 if i == 3 else i)} percent in 2023. Fin." for i, u in enumerate(urls)
             if i not in (1, 2, 5)}                       # 1 and 2 are picked, 5 is the first spare: not readable

    def run(seed, workers):
        rnd = random.Random(seed)
        wait = {u: rnd.random() * 0.03 for u in urls}

        class SlowWeb(Web):
            def fetch(self, url):
                _time.sleep(wait[url])
                return super().fetch(url)

        class Read:
            def extract(self, url, title, item, subq, content, page):
                _time.sleep(wait[url])
                said = content.split(". ")[1] + "."
                claims = [] if url == urls[4] else [{"claim": said, "quote": said, "status": "reported", "originator": url}]
                return C.extract_page({"claims": claims}, url, title, item, content, page)

        clock = Clock(virtual=True)
        ctx = RunContext(config=dataclasses.replace(Config(), extraction_concurrency=workers, search_concurrency=1,
                                                    max_sources_per_subq=5), clock=clock, progress=Progress(None, clock))
        g = Gatherer(ctx, SlowWeb(texts, hits), NoRecords(), OnePlan(), Read(), LiveTiming(clock))
        got = g.run("q")
        return ([(c.id, c.url, c.claim, c.repeats, c.origins) for c in got.ledger], got.pages, sorted(got.fetch_failed),
                got.counters)

    ref = run(0, 1)
    assert urls[6] in ref[1] and ref[3]["spare_reads"] >= 2, ref
    for seed in range(1, 15):
        assert run(seed, 3) == ref, seed


def test_a_slow_decision_run_loses_no_recorded_work():
    """Our clock far past the saved run's: its pages, spares, second search round and lead pass still happen."""
    from investigator.gatherer import ScheduleTiming
    clock = Clock(virtual=True)
    record = {"pages": ["https://a.example/1"], "step_log": [{"item": 0, "start": 0, "secs": 50}], "lead_rounds": [],
              "plan_log": {"queries": [{"subq": "Q", "n": 1, "out": []}, {"subq": "Q", "n": 2, "out": []}], "leads": []}}
    t = ScheduleTiming(record, [], clock)
    clock.advance(5000)
    assert t.search_round(0, "Q", 2, 1, deadline=50) and not t.search_round(0, "Q", 3, 1, deadline=50)
    assert t.page_starts(0, "https://a.example/1", 50, False) and t.spare_ok(0, "https://a.example/1", 50, 0, 0, [40.0])
    assert not t.spare_ok(0, "https://a.example/2", 50, 0, 0, [])          # never a page the saved run did not start
    ran = []
    for timing in (t, LiveTiming(clock)):
        g = gatherer(Web({}, {}))
        g.timing = timing
        g._run_item = lambda idx, subq, per, **k: ran.append(type(timing).__name__)
        g._pass(["Q"], 0, 0.0, 0.0)
    assert ran == ["ScheduleTiming"]

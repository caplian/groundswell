"""A page that its site does not open is read from the paid search's copy of it, when the copy names the case: each site
and each copy is asked once, the claims say that their text is a copy, the tape replays it, the caps hold."""
import dataclasses
import json

import httpx

from investigator import claims as C
from investigator import gatherer as GA
from investigator import search
from investigator.context import Clock, Config, Progress, RunContext
from investigator.tape import RecordingTransport, TapeWriter
from investigator.transport import TapeTransport
from investigator.types import Page, SearchHit
from tests.test_gatherer import NoRecords, OnePlan, Web

URLS = [f"https://s{i}.example/p" for i in range(4)]


class Refusing(Web):
    has_copy, copies, asked = True, {}, ()

    def fetch(self, url):
        p = super().fetch(url)
        return p if p.success else dataclasses.replace(p, error="HTTP 403")

    def copy(self, url):
        self.asked += (url,)
        t = self.copies.get(url, "")
        return Page(url=url, success=bool(t), content=t, retrieval="search copy")


class Whole:
    def extract(self, url, title, item, subq, content, page, head=""):
        return C.extract_page({"claims": [{"claim": content, "quote": content, "originator": url}]}, url, title, item, content, page)


def _gather(web, **cfg):
    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), search_concurrency=1, extraction_concurrency=1, **cfg), clock=clock,
                     progress=Progress(None, clock))
    return GA.Gatherer(ctx, web, NoRecords(), OnePlan(), Whole(), GA.LiveTiming(clock)).run("Investigate the Moinho case")


def _web():
    web = Refusing({URLS[0]: "Moinho: the first court heard five suspects on Monday."}, [SearchHit(url=u, title="") for u in URLS])
    web.copies = {URLS[1]: "Moinho: the appeal of the second suspect was refused in May.",
                  URLS[2]: "A perfume for summer evenings. " * 60}
    return web


def test_a_refused_page_is_read_from_the_copy_that_names_the_case(tmp_path):
    web = _web()
    got = _gather(RecordingTransport(web, TapeWriter(str(tmp_path / "tape"))))
    assert {c.url: bool(c.extra.get("copy")) for c in got.ledger} == {URLS[0]: False, URLS[1]: True}
    assert got.copied == [URLS[1]] and sorted(got.fetch_failed) == URLS[2:] and got.counters["refused_copies"] == 1
    assert "s1.example" in got.refused_hosts                       # that the site refused stays on record
    assert sorted(web.asked) == URLS[1:] and len(web.fetched) == len(set(web.fetched))      # each asked once
    again = _gather(TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path)))
    assert [(c.id, c.claim) for c in again.ledger] == [(c.id, c.claim) for c in got.ledger]


def test_with_copies_switched_off_a_refused_page_stays_unread():
    web = _web()
    got = _gather(web, provider_copies=False)
    assert [c.url for c in got.ledger] == [URLS[0]] and web.asked == () and got.copied == []


def test_without_a_paid_search_a_refused_page_stays_unread():
    web = _web()
    web.has_copy = False
    got = _gather(web)
    assert [c.url for c in got.ledger] == [URLS[0]] and web.asked == () and got.copied == []


def test_a_copy_is_asked_at_the_contents_address_and_counted_under_the_caps():
    sent = []

    def answer(request):
        sent.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"results": [{"url": URLS[1], "title": "T", "text": "Moinho text"}], "costDollars": {"total": 0.001}})
    exa = search.Exa("k", httpx.MockTransport(answer), max_calls=1)
    page, status, cost = exa.copy(URLS[1], 20000)
    assert (page.success, page.retrieval, status, cost) == (True, "search copy", "answered", 0.001)
    assert sent == [("https://api.exa.ai/contents", {"urls": [URLS[1]], "text": {"maxCharacters": 20000}})]
    assert exa.copy(URLS[1], 20000)[1] == "skipped: run cap reached"

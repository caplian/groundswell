"""The reserve search (Exa): asked only when SearXNG's whole ladder gave nothing, off unless set, pinned request,
SearXNG-sized snippets, caps on calls and dollars, stop after 401/402, one retry after 429, the key kept out of
everything the run writes, and SearXNG's own share kept beside the final one."""
import json

import httpx
import pytest

from investigator import search as S
from investigator.context import Config

KEY = "test-key-0123456789"
EMPTY = {"results": [], "unresponsive_engines": [["google cse", "Suspended: CAPTCHA"]]}
FULL = {"results": [{"url": "https://a.example/1", "title": "A", "content": "x", "engines": ["google cse"]}]}


def exa_answer(n=2, cost=0.004):
    return {"results": [{"url": f"https://e.example/{i}", "title": "T", "text": "# T\n\n" + "word " * 100,
                         "publishedDate": "2025-01-31T00:00:00Z"} for i in range(n)], "costDollars": {"total": cost}}


class ExaServer:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, req):
        self.requests.append(req)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return a if isinstance(a, httpx.Response) else httpx.Response(200, json=a)


def make(searx_answer, exa, **cfg):
    c = Config(search_reserve="reserve", **cfg)
    return S.build(c, "http://sx:1", reserve_key=KEY,
                   transport=httpx.MockTransport(lambda r: httpx.Response(200, json=searx_answer)),
                   reserve_transport=httpx.MockTransport(exa))


def test_off_by_default_and_never_asked_when_searxng_answers():
    assert Config().search_reserve == "off"
    s = S.build(Config(), "http://sx:1", reserve_key=KEY,
                transport=httpx.MockTransport(lambda r: httpx.Response(200, json=EMPTY)))
    assert s.reserve is None and s.search("q") == [] and s.settings()["reserve"] == "off"
    srv = ExaServer(exa_answer())
    s = make(FULL, srv)
    assert len(s.search("q")) == 1 and not srv.requests and s.health.traces[0].reserve == ""
    with pytest.raises(ValueError):
        S.build(Config(search_reserve="always"), "http://sx:1")


def test_reserve_answers_an_empty_ladder_with_a_pinned_request_and_short_snippets():
    srv = ExaServer(exa_answer(3))
    s = make(EMPTY, srv)
    hits = s.search("Trafigura Angola", 10)
    body = json.loads(srv.requests[0].content)
    assert body == {"query": "Trafigura Angola", "numResults": 10, "type": S.EXA_TYPE,
                    "contents": {"text": {"maxCharacters": S.EXA_TEXT_CHARS}}}
    assert srv.requests[0].headers["x-api-key"] == KEY
    assert len(hits) == 3 and all(h.engines == ("exa",) for h in hits)
    assert all(len(h.snippet) <= S.SNIPPET_CHARS + 4 and not h.snippet.startswith(("#", "T ")) for h in hits)
    t = s.health.traces[0]
    assert (t.searxng_hits, t.hits, t.reserve, t.cost) == (0, 3, "answered", 0.004)
    assert s.last_search["providers"] == ["exa"]
    summ = s.health.summary()
    assert summ["share_before_reserve"] == 0.0 and summ["share_with_hits"] == 1.0
    assert summ["search_cost_usd"] == 0.004 and summ["reserve"] == {"answered": 1}
    assert any("reserve search (exa) answered 1 of 1" in w for w in summ["warnings"])


def test_call_cap_and_dollar_cap():
    s = make(EMPTY, ExaServer(exa_answer()), search_reserve_max_calls=2)
    for _ in range(3):
        s.search("q")
    assert [t.reserve for t in s.health.traces] == ["answered", "answered", "skipped: run cap reached"]
    s = make(EMPTY, ExaServer(exa_answer(cost=0.3)), search_reserve_max_usd=1.0)
    for _ in range(5):
        s.search("q")
    got = [t.reserve for t in s.health.traces]
    assert got[:3] == ["answered"] * 3 and got[3:] == ["skipped: dollar cap reached"] * 2
    assert s.health.cost() <= 1.0


def test_out_of_credit_stops_the_reserve_for_the_run():
    srv = ExaServer(httpx.Response(402, json={"error": "no credit"}), exa_answer())
    s = make(EMPTY, srv)
    for _ in range(3):
        assert s.search("q") == []
    assert [t.reserve for t in s.health.traces] == ["failed: out of credit (HTTP 402)"] + \
        ["skipped: out of credit (HTTP 402)"] * 2
    assert len(srv.requests) == 1
    assert s.health.note_health()["failed"] == {"google cse: Suspended: CAPTCHA": 3,
                                                "exa: out of credit (HTTP 402)": 3}
    s = make(EMPTY, ExaServer(httpx.Response(401, json={})))
    s.search("q"); s.search("q")
    assert s.health.traces[1].reserve == "skipped: bad key (HTTP 401)"


def test_rate_limit_is_retried_once():
    slept = []
    srv = ExaServer(httpx.Response(429), exa_answer(1))
    s = make(EMPTY, srv)
    s.reserve.sleep = slept.append
    assert len(s.search("q")) == 1 and slept == [2.0] and len(srv.requests) == 2
    srv = ExaServer(httpx.Response(429))
    s = make(EMPTY, srv)
    s.reserve.sleep = slept.append
    assert s.search("q") == [] and s.health.traces[0].reserve == "failed: HTTP 429" and len(srv.requests) == 2
    s.search("q")
    assert s.health.traces[1].reserve == "failed: HTTP 429"          # not fatal: still asked


def test_the_key_appears_nowhere_the_run_writes():
    srv = ExaServer(httpx.Response(402, json={"detail": f"key {KEY} has no credit"}))
    s = make(EMPTY, srv)
    s.search("q")
    written = json.dumps([s.health.summary(), s.health.note_health(), s.settings(), s.last_search,
                          [vars(t) for t in s.health.traces]])
    assert KEY not in written and "x-api-key" not in written
    assert s.settings()["reserve"]["mode"] == "reserve" and s.settings()["reserve"]["type"] == S.EXA_TYPE
    with pytest.raises(ValueError):
        S.Exa("")


def test_snippet_rule():
    assert S.exa_snippet("# Title\n\nShort text.", "Title") == "Short text."
    long = S.exa_snippet("word " * 200)
    assert len(long) <= S.SNIPPET_CHARS + 4 and long.endswith(" ...")


BING = {"results": [{"url": "https://junk.example/1", "title": "J", "content": "x", "engines": ["bing"]}]}


def test_an_answer_of_bing_alone_reaches_the_reserve():
    s = make(BING, ExaServer(exa_answer()))
    assert [h.engines for h in s.search("q")] == [("exa",)] * 2
    assert s.health.traces[0].searxng_hits == 0
    assert s.health.traces[0].dropped == len(s.health.traces[0].steps) == 3


def make_first(searx_answer, exa, asked=None, **cfg):
    def sx(req):
        if asked is not None:
            asked.append(req)
        return httpx.Response(200, json=searx_answer)
    return S.build(Config(search_reserve="first", **cfg), "http://sx:1", reserve_key=KEY,
                   transport=httpx.MockTransport(sx), reserve_transport=httpx.MockTransport(exa))


def test_first_asks_exa_and_leaves_searxng_alone_when_it_answers():
    asked = []
    s = make_first(FULL, ExaServer(exa_answer()), asked)
    for _ in range(10):
        assert [h.engines for h in s.search("q")] == [("exa",)] * 2
    assert not asked and s.last_search["providers"] == ["exa"] and s.settings()["reserve"]["mode"] == "first"
    summ = s.health.summary()
    assert summ["warnings"] == [] and summ["share_before_reserve"] == 1.0 and summ["search_cost_usd"] == 0.04


def test_first_falls_back_to_searxng_once_exa_is_out_of_credit_and_says_so():
    srv = ExaServer(httpx.Response(402, json={}))
    s = make_first(FULL, srv)
    for _ in range(2):
        assert [h.url for h in s.search("q")] == ["https://a.example/1"]
    assert len(srv.requests) == 1 and s.last_search["providers"] == ["searxng"]
    assert s.health.warnings() == ["the first search (exa) left 2 of 2 searches to SearXNG"]
    srv = ExaServer(exa_answer(0))
    s = make_first(EMPTY, srv)
    assert s.search("q") == [] and len(srv.requests) == 1 and s.health.traces[0].reserve == "empty"   # asked once only


def test_first_keeps_the_caps_and_the_key_secret():
    s = make_first(FULL, ExaServer(exa_answer()), search_reserve_max_calls=2)
    for _ in range(3):
        s.search("q")
    assert [t.reserve for t in s.health.traces] == ["answered", "answered", "skipped: run cap reached"]
    assert s.last_search["providers"] == ["searxng"]
    s = make_first(EMPTY, ExaServer(httpx.Response(402, json={"detail": KEY})))
    s.search("q")
    assert KEY not in json.dumps([s.health.summary(), s.health.note_health(), s.settings(), [vars(t) for t in s.health.traces]])


def both(news_answer, exa, asked=None):
    def sx(request):
        if asked is not None:
            asked.append(dict(request.url.params))
        return news_answer if isinstance(news_answer, httpx.Response) else httpx.Response(200, json=news_answer)
    return S.build(Config(search_reserve="both"), "http://sx:1", reserve_key=KEY, transport=httpx.MockTransport(sx),
                   reserve_transport=httpx.MockTransport(exa))


def test_both_gives_the_two_engines_in_turn_and_a_shared_page_once():
    paid = [h.url for h in make_first(FULL, ExaServer(exa_answer())).search("q")]
    row = lambda u: {"url": u, "title": "n", "content": "c", "engines": ["brave.news"]}
    asked = []
    s = both({"results": [row("https://n.example/1"), row(paid[0]), row("https://n.example/2")]}, ExaServer(exa_answer()), asked)
    hits = s.search("q")
    assert [h.url for h in hits] == [paid[0], "https://n.example/1", paid[1], "https://n.example/2"]
    assert hits[0].engines == ("exa", "brave.news") and [a["engines"] for a in asked] == ["brave.news"]
    assert s.last_search["providers"] == ["exa", "brave.news"] and s.settings()["reserve"]["mode"] == "both"


def test_both_keeps_the_paid_results_when_the_news_engine_fails_and_names_it():
    for broken in (httpx.Response(500), {"results": [], "unresponsive_engines": [["brave.news", "CAPTCHA"]]}):
        s = both(broken, ExaServer(exa_answer()))
        for _ in range(10):
            assert [h.engines for h in s.search("q")] == [("exa",)] * 2
        assert any("brave.news silent in 10/10" in w for w in s.health.warnings())
    s = both({"results": [{"url": "https://n.example/1", "title": "n", "content": "c", "engines": ["brave.news"]}]}, ExaServer(httpx.Response(402, json={})))
    assert [h.url for h in s.search("q")] == ["https://n.example/1"]


def test_both_asks_the_general_search_when_exa_gives_nothing_and_keeps_the_news():
    web = {"results": [{"url": "https://w.example/1", "title": "w", "content": "c", "engines": ["braveapi"]}]}
    news = {"results": [{"url": "https://n.example/1", "title": "n", "content": "c", "engines": ["brave.news"]}]}
    def sx(request):
        return httpx.Response(200, json=news if request.url.params.get("engines") == "brave.news" else web)
    s = S.build(Config(search_reserve="both", search_reserve_max_calls=0), "http://sx:1", reserve_key=KEY,
                transport=httpx.MockTransport(sx), reserve_transport=httpx.MockTransport(ExaServer(exa_answer())))
    assert [h.url for h in s.search("q")] == ["https://w.example/1", "https://n.example/1"]
    assert s.last_search["providers"] == ["searxng", "brave.news"]


def test_both_survives_a_news_answer_that_is_not_an_object_and_asks_exa_as_first_does():
    sent = {}
    def exa(request):
        sent.setdefault(len(sent), request.content)
        return ExaServer(exa_answer())(request)
    first = make_first(FULL, exa); a = [h.url for h in first.search("q")]
    s = both([1, 2], exa)
    assert [h.url for h in s.search("q")] == a and sent[0] == sent[1]
    assert s.reserve.calls == first.reserve.calls and s.reserve.spent == first.reserve.spent


def test_a_replay_of_a_both_run_uses_its_results_used(tmp_path):
    from investigator import pipeline, runfmt
    import json as _json
    (tmp_path / "record.json").write_text(_json.dumps({"format_version": runfmt.FORMAT_VERSION, "status": "done", "question": "q", "day": "2026-12-20", "plan_log": [{}],
                                                       "config": {"results_used": 16}}))
    (tmp_path / "gather.json").write_text(_json.dumps({"format_version": runfmt.FORMAT_VERSION, "pages": [], "step_log": [], "lead_rounds": [], "ledger": []}))
    assert pipeline.saved_run(str(tmp_path))["results_used"] == 16

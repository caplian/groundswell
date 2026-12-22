"""SearchHealth: hit share, engine shares, the floor, expected engines gone silent; failures recorded."""
import httpx

from investigator.search import DROPPED_ENGINES, QueryTrace, SearchHealth, Searxng, is_news, ladder


def trace(engines, hits=None, error=""):
    t = QueryTrace("q", engines=dict(engines), error=error)
    t.hits = sum(engines.values()) if hits is None else hits
    return t


def test_expected_engine_silent_is_named_after_ten_searches():
    h = SearchHealth(expected=("bing", "google cse", "braveapi"))
    for _ in range(9):
        h.add(trace({"bing": 8, "google cse": 2}))
    assert h.warnings() == []                                    # too early to say
    h.add(trace({"bing": 10}))
    assert h.warnings() == ["braveapi silent in 10/10 searches"]


def test_concentration_is_reported_not_warned():
    h = SearchHealth(expected=("bing",))
    for _ in range(12):
        h.add(trace({"bing": 9, "google cse": 1}))
    assert h.engine_shares() == {"bing": 0.9, "google cse": 0.1} and h.warnings() == []


def test_floor():
    h = SearchHealth(floor=0.8)
    for i in range(10):
        h.add(trace({"bing": 3} if i < 8 else {}, hits=3 if i < 8 else 0))
    assert h.share_with_hits() == 0.8 and h.floor_ok()
    h.add(trace({}, hits=0))
    assert not h.floor_ok() and h.summary()["floor_ok"] is False


def test_failure_is_recorded_and_the_run_goes_on():
    t = httpx.MockTransport(lambda req: httpx.Response(402, json={"error": "no credit"}))
    s = Searxng("http://sx:1", transport=t)
    assert s.search("Acme report") == []
    assert s.health.traces[0].error == "HTTP 402" and s.last_search == {"providers": [], "error": "HTTP 402"}
    assert s.health.summary()["failed"] == 1


def test_unresponsive_engines_and_answering_step_are_kept():
    answers = [{"results": [], "unresponsive_engines": [["braveapi", "HTTP 402"]]},
               {"results": [{"url": "https://a.org/x", "engines": ["mojeek"]}]}]
    t = httpx.MockTransport(lambda req: httpx.Response(200, json=answers.pop(0)))
    s = Searxng("http://sx:1", transport=t)
    assert [h.url for h in s.search("Acme report")] == ["https://a.org/x"]
    tr = s.health.traces[0]
    assert tr.answered == 1 and tr.unresponsive == ["braveapi"] and tr.engines == {"mojeek": 1}
    assert tr.steps[1] == {"format": "json", "safesearch": "2", "categories": "general", "engines": "braveapi"}


def test_news_rule():
    assert is_news("Acme newspaper coverage")
    assert is_news("Acme executives arrested") and not is_news("Acme arrestor patent")
    assert not is_news("Acme news release notes")                   # software words win
    assert is_news("latest developments at Acme") and not is_news("developments at Acme")
    assert [s["categories"] for s in ladder("breaking: Acme", "braveapi")] == ["news", "general", "general", "general"]


def test_early_stop_only_for_a_dead_search():
    h = SearchHealth()
    for i in range(10):
        h.add(trace({"bing": 3} if i < 8 else {}, hits=3 if i < 8 else 0))   # today's live state: 8/10
    assert not h.early_dead() and h.floor_ok()
    d = SearchHealth()
    for i in range(10):
        d.add(trace({"bing": 3} if i < 5 else {}, hits=3 if i < 5 else 0))
    assert d.early_dead()


def test_a_redirect_from_the_instance_is_not_followed():
    asked = []

    def h(req):
        asked.append(str(req.url))
        return httpx.Response(302, headers={"Location": "http://10.0.0.5/admin"})
    s = Searxng("http://sx:1", transport=httpx.MockTransport(h))
    assert s.search("Acme report") == []
    assert len(asked) == 1 and asked[0].startswith("http://sx:1/search") and s.health.traces[0].error == "HTTP 302"


def test_searxng_reason_is_kept_and_named_in_the_warning():
    answer = {"results": [{"url": "https://a.org/x", "engines": ["mojeek"]}],
              "unresponsive_engines": [["google cse", "Suspended: too many requests"]]}
    s = Searxng("http://sx:1", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answer)))
    s.health.expected = ("google cse",)
    for _ in range(10):
        s.search("Acme report")
    assert s.health.warnings() == ["google cse silent in 10/10 searches (Suspended: too many requests)"]
    assert s.health.summary()["unresponsive_why"] == {"google cse": "Suspended: too many requests"}


def test_bing_is_never_used():
    """Only-Bing results go before the cut to `count`, shared ones lose its name, and an answer left empty asks on."""
    junk = [{"url": f"https://junk.example/{i}", "engines": ["bing"]} for i in range(12)]
    good = [{"url": "https://a.org/x", "engines": ["bing", "braveapi"]}, {"url": "https://a.org/n", "engines": ["bing news", "duckduckgo news"]},
            {"url": "https://a.org/y"}]
    answers = [{"results": junk}, {"results": junk + good}]
    s = Searxng("http://sx:1", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answers.pop(0))))
    assert [(h.url, h.engines) for h in s.search("Acme report")] == [("https://a.org/x", ("braveapi",)), ("https://a.org/y", ())]
    assert s.health.traces[0].answered == 1 and s.health.summary()["dropped_results"] == 25
    assert s.settings()["dropped_engines"] == list(DROPPED_ENGINES)

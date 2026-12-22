"""The paid search's own record: the same request is never paid twice, the month's cap holds over runs, and spending
that cannot be recorded stops the paid search."""
import datetime
import os

import httpx

from groundswell import search as S
from groundswell.context import Config
from groundswell.paid_store import PaidStore

UTC = datetime.timezone.utc
FREE = {"results": [{"url": "https://free.example/1", "engines": ["google cse"]}]}


class Clock:
    def __init__(self, *a):
        self.t = datetime.datetime(*a, tzinfo=UTC)

    def __call__(self):
        return self.t


def run(store, cost=0.004, month=5.0):
    """A fresh run (its own client and health) over the same store."""
    asked = []

    def exa(req):
        asked.append(req)
        return httpx.Response(200, json={"results": [{"url": "https://e.example/1", "title": "T", "text": "Some text."}],
                                         "costDollars": {"total": cost}})
    s = S.build(Config(search_reserve="first", search_reserve_max_month_usd=month), "http://sx:1", reserve_key="k", store=store,
                transport=httpx.MockTransport(lambda r: httpx.Response(200, json=FREE)),
                reserve_transport=httpx.MockTransport(exa))
    return s, asked


def test_the_same_request_is_paid_once_until_it_is_old(tmp_path):
    clock = Clock(2026, 12, 17)
    store = PaidStore(str(tmp_path / "x" / "paid.jsonl"), now=clock)
    s, asked = run(store)
    first = s.search("Acme")
    s2, asked2 = run(PaidStore(store.path, now=clock))
    assert s2.search("Acme") == first and len(asked) == 1 and not asked2
    summ = s2.health.summary()
    assert summ["search_cost_usd"] == 0 and summ["reserve_from_store"] == 1 and s2.reserve.calls == 0
    s2.search("Acme", 5)                                # another request: paid
    clock.t += datetime.timedelta(days=8)
    s2.search("Acme")
    assert len(asked2) == 2 and round(store.month_spent(), 4) == 0.012


def test_the_month_cap_holds_over_runs_and_the_free_engines_go_on(tmp_path):
    clock = Clock(2026, 12, 30)
    store = PaidStore(str(tmp_path / "paid.jsonl"), now=clock)
    for q in "ab":
        run(store, cost=0.4, month=1.0)[0].search(q)
    s, asked = run(store, cost=0.4, month=0.8)
    assert [h.url for h in s.search("c")] == ["https://free.example/1"] and not asked
    assert s.health.traces[0].reserve == "skipped: month cap reached"
    assert s.search("a")[0].url == "https://e.example/1"                  # already paid: still served
    clock.t = datetime.datetime(2027, 1, 1, tzinfo=UTC)
    assert store.month_spent() == 0
    s.search("c")
    assert len(asked) == 1


def test_spending_that_cannot_be_recorded_stops_the_paid_search(tmp_path):
    (tmp_path / "file").write_text("")
    s, asked = run(PaidStore(str(tmp_path / "file" / "paid.jsonl")))       # its folder is a file
    assert s.search("a")[0].url == "https://free.example/1" and not asked
    assert s.health.traces[0].reserve.startswith("skipped: spending record")
    if getattr(os, "geteuid", lambda: 1)():                        # the administrator writes to a read-only file: nothing to see there
        p = tmp_path / "read-only.jsonl"
        p.write_text("")
        p.chmod(0o400)
        s, asked = run(PaidStore(str(p)))
        assert s.search("a")[0].url == "https://free.example/1" and not asked


def exa_over(store, answer, month=0.05):
    asked = []

    def h(req):
        asked.append(req)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return S.Exa("k", httpx.MockTransport(h), store=store, max_month_usd=month), asked


def test_a_call_that_may_have_been_charged_is_counted(tmp_path):
    for i, answer in enumerate((httpx.ReadTimeout("t"), httpx.Response(200, text="<html>"),
                                httpx.Response(200, json={"results": []}),
                                httpx.Response(200, json={"results": [], "costDollars": {"total": float(-1)}}))):
        store = PaidStore(str(tmp_path / f"{i}.jsonl"))
        x, asked = exa_over(store, answer)
        for n in range(30):
            x.search(f"q{n}")
        assert len(asked) == 5 and round(store.month_spent(), 4) == 0.05 == round(x.spent, 4)
    store = PaidStore(str(tmp_path / "never-sent.jsonl"))
    x, asked = exa_over(store, httpx.ConnectError("down"))
    assert x.search("q")[2] == 0 and store.month_spent() == 0


def test_half_characters_in_page_text_or_in_a_torn_line_do_no_harm(tmp_path):
    store = PaidStore(str(tmp_path / "paid.jsonl"))
    half = httpx.Response(200, content=b'{"results": [{"url": "https://e.example/1", "text": "cut \\ud83d"}], "costDollars": {"total": 0.004}}')
    x, asked = exa_over(store, half)
    assert len(x.search("q")[0]) == 1 and len(x.search("q")[0]) == 1 and len(asked) == 1 and x.last.from_store
    assert x.search("q")[0][0].snippet == "cut "
    with open(store.path, "ab") as fh:
        fh.write("é".encode()[:1])
    assert round(store.month_spent(), 4) == 0.014 and len(x.search("q")[0]) == 1
    assert os.name != "posix" or oct((tmp_path / "paid.jsonl").stat().st_mode)[-3:] == "600"


def test_a_torn_line_counts_as_spent_and_swallows_nothing(tmp_path):
    p = tmp_path / "paid.jsonl"
    p.write_text('{"at": "2026-12-17T10:00:00+00:00", "body": {"que')
    store = PaidStore(str(p))
    store.put({"query": "a"}, [], 0.004)
    assert round(store.month_spent(), 4) == 0.014 and store.get({"query": "a"}) == []

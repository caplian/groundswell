"""Recording a live run and replaying it: the recorded tape answers every call the same, with no misses."""
from __future__ import annotations

import json
import os

import pytest

from groundswell.tape import FillTransport, RecordingTransport, TapeWriter
from groundswell.transport import TapeTransport, TransportError
from groundswell.types import Page, SearchHit


class FakeLive:
    def __init__(self):
        self.calls = []
        self.last_search = {"providers": ["searxng"], "error": ""}

    def search(self, query, count=10):
        self.calls.append(("search", query))
        return [SearchHit(url=f"https://a.example/{query}/{i}", title=f"T{i} ç", snippet="s", engines=("bing",),
                          published_date="2024-01-02") for i in range(3)]

    def fetch(self, url):
        self.calls.append(("fetch", url))
        if "fail" in url:
            return Page(url=url, success=False, error="HTTP 403: HTTP 403 for " + url)
        if url.endswith(".pdf"):
            return Page(url=url, success=True, content="[Page 1]\nText é", title="x.pdf", alt_pages=((1, "Text é"),))
        return Page(url=url, success=True, content=f"words of {url}", title="Title")

    def get(self, url, timeout=25, max_bytes=8_000_000):
        self.calls.append(("get", url))
        if "403" in url:
            raise TransportError(url, 403, "HTTP 403")
        if "down" in url:
            raise TransportError(url, None, "ConnectError: refused")
        return b'{"ok": true}'


CALLS = [("search", "Acme fine"), ("fetch", "https://a.example/p"), ("fetch", "https://a.example/doc.pdf"),
         ("fetch", "https://a.example/fail"), ("get", "https://api.example/x"), ("get", "https://api.example/403"),
         ("get", "https://api.example/down"), ("search", "Acme fine"), ("fetch", "https://a.example/p")]


def answer(t, kind, key):
    try:
        if kind == "search":
            return t.search(key, 10)
        return getattr(t, kind)(key)
    except TransportError as e:
        return ("raised", e.status)


def test_a_recorded_run_replays_identically(tmp_path):
    live = FakeLive()
    rec = RecordingTransport(live, TapeWriter(str(tmp_path / "tape"), clock=lambda: 1.0))
    first = [answer(rec, k, v) for k, v in CALLS]
    replay = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
    again = [answer(replay, k, v) for k, v in CALLS]
    assert again == first
    assert replay.summary()["misses"] == {}
    assert ("raised", 403) in again and ("raised", None) in again


def test_the_tape_is_the_earlier_wire_format(tmp_path):
    rec = RecordingTransport(FakeLive(), TapeWriter(str(tmp_path / "t"), clock=lambda: 5.0))
    rec.search("Acme fine", 10)
    rec.fetch("https://a.example/doc.pdf")
    lines = [json.loads(l) for l in open(tmp_path / "t" / "index.jsonl", encoding="utf-8")]
    assert lines[0]["key"] == '["Acme fine", 10]' and lines[0]["meta"] == {"providers": ["searxng"], "error": ""}
    assert set(lines[1]["meta"]) == {"url", "title", "og_image", "success", "retrieval", "error", "alt_pages"}
    blob = open(tmp_path / "t" / "blobs" / lines[1]["blob"], "rb").read()
    assert blob.decode("utf-8") == "[Page 1]\nText é" and lines[1]["meta"]["alt_pages"] == [[1, "Text é"]]


def test_fill_goes_live_only_for_what_the_tape_lacks(tmp_path):
    rec = RecordingTransport(FakeLive(), TapeWriter(str(tmp_path / "base")))
    rec.search("Acme fine", 10)
    rec.fetch("https://a.example/p")
    live = FakeLive()
    fill = FillTransport(TapeTransport(str(tmp_path / "base" / "index.jsonl"), str(tmp_path)), live,
                         TapeWriter(str(tmp_path / "base" / "fill")))
    fill.search("Acme fine", 10)
    fill.fetch("https://a.example/p")
    assert live.calls == []
    fill.fetch("https://a.example/new")
    fill.fetch("https://a.example/new")                  # kept: served again without going live
    fill.fetch("https://a.example/fail")
    fill.fetch("https://a.example/fail")                 # a failure is asked again
    assert live.calls == [("fetch", "https://a.example/new"), ("fetch", "https://a.example/fail"),
                          ("fetch", "https://a.example/fail")]
    assert fill.summary()["filled_live"] == 3 and fill.summary()["repeat_served"] == 1
    replay = TapeTransport(str(tmp_path / "base" / "fill" / "index.jsonl"), str(tmp_path))
    assert replay.fetch("https://a.example/new").content == "words of https://a.example/new"


@pytest.mark.parametrize("run", ["tape-run42", "tape-run45"])
def test_saved_earlier_tapes_replay_every_recorded_key(run):
    logs = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "logs")
    idx = os.path.join(logs, run, "index.jsonl")
    if not os.path.exists(idx):
        pytest.skip(f"{run} is not on this machine (data/logs/{run})")
    t = TapeTransport(idx, logs)
    for kind, key in t.recorded_keys():
        if kind == "search":
            q, n = json.loads(key)
            t.search(q, n)
        elif kind in ("fetch", "browser_read"):
            if kind == "fetch":
                t.fetch(key)
        else:
            try:
                t.get(key)
            except TransportError:
                pass
    assert t.summary()["misses"] == {}


def test_live_search_is_recorded_with_its_health(tmp_path):
    import json
    import httpx
    from groundswell.fetch import LiveWeb
    from groundswell.search import Searxng
    answers = [{"results": [], "unresponsive_engines": [["braveapi", "402"]]},
               {"results": [{"url": "https://a.org/1", "title": "A", "content": "s", "engines": ["google cse"]}]}]
    sx = Searxng("http://sx:1", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answers.pop(0))))
    rec = RecordingTransport(LiveWeb(searcher=sx), TapeWriter(str(tmp_path / "tape"), clock=lambda: 2.0))
    hits = rec.search("Acme report", 10)
    assert [h.url for h in hits] == ["https://a.org/1"]
    row = json.loads(open(tmp_path / "tape" / "index.jsonl").readline())
    assert row["kind"] == "search" and row["meta"]["providers"] == ["searxng"]
    back = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path)).search("Acme report", 10)
    assert back == hits and sx.health.summary()["answered_at_step"] == {1: 1}


def test_a_search_the_reserve_answered_is_recorded_and_replays_equal(tmp_path):
    """A live search SearXNG left empty and the reserve answered: the tape keeps the hits with their engine and the
    provider; the replay serves them without any reserve (a tape never reaches it)."""
    import json
    import httpx
    from groundswell.context import Config
    from groundswell.fetch import LiveWeb
    from groundswell import search as S
    exa = {"results": [{"url": "https://e.org/1", "title": "E", "text": "Some text.", "publishedDate": "2025-01-31"}],
           "costDollars": {"total": 0.004}}
    sx = S.build(Config(search_reserve="reserve"), "http://sx:1", reserve_key="k",
                 transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"results": []})),
                 reserve_transport=httpx.MockTransport(lambda r: httpx.Response(200, json=exa)))
    rec = RecordingTransport(LiveWeb(searcher=sx), TapeWriter(str(tmp_path / "tape"), clock=lambda: 2.0))
    hits = rec.search("Acme report", 10)
    assert [(h.url, h.engines) for h in hits] == [("https://e.org/1", ("exa",))]
    row = json.loads(open(tmp_path / "tape" / "index.jsonl").readline())
    assert row["meta"]["providers"] == ["exa"]
    back = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path)).search("Acme report", 10)
    assert back == hits
    assert rec.search_health()["settings"]["reserve"]["mode"] == "reserve"

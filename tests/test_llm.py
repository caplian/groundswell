"""Model client: failures a scripted server cannot produce (connect failures, the down window), calls in flight,
the call store, and the clamp arithmetic."""
import threading
import time

import httpx
import pytest

from groundswell import llm


def ok(text="ok"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                                     "usage": {"completion_tokens": 1}})


class Script(httpx.BaseTransport):
    def __init__(self, steps):
        self.steps, self.calls = list(steps), 0

    def handle_request(self, request):
        self.calls += 1
        s = self.steps.pop(0)
        if isinstance(s, Exception):
            raise s
        return s


def client(steps, **kw):
    t = Script(steps)
    return llm.LLMClient("http://m:1", "m", context=65536, transport=t, sleep=lambda s: None, **kw), t


def test_one_connect_failure_is_tried_again():
    c, t = client([httpx.ConnectError("refused"), ok("fine")])
    r = c.call("k", [{"role": "user", "content": "q"}])
    assert (r.text, r.attempts, t.calls) == ("fine", 2, 2)


def test_two_connect_failures_mark_the_server_down():
    c, t = client([httpx.ConnectError("a"), httpx.ConnectError("b"), ok()])
    with pytest.raises(llm.ModelError) as e:
        c.call("k", [{"role": "user", "content": "q"}])
    assert e.value.status == 503 and t.calls == 2
    with pytest.raises(llm.ModelError) as e:                 # down: fails at once, nothing sent
        c.call("k", [{"role": "user", "content": "q"}])
    assert e.value.status == 503 and t.calls == 2
    c._down_until = time.time() - 1                         # window over
    assert c.call("k", [{"role": "user", "content": "q"}]).text == "ok"


def test_a_success_clears_the_connect_count():
    c, t = client([httpx.ConnectError("a"), ok(), httpx.ConnectError("b"), ok("again")])
    c.call("k", [{"role": "user", "content": "q"}])
    assert c.call("k", [{"role": "user", "content": "q"}]).text == "again"


def test_network_errors_are_tried_three_times():
    c, t = client([httpx.ReadError("x"), httpx.RemoteProtocolError("y"), httpx.ReadError("z")])
    with pytest.raises(llm.ModelError) as e:
        c.call("k", [{"role": "user", "content": "q"}])
    assert e.value.status == 502 and t.calls == 3


def test_finish_reason_and_usage_are_kept():
    c, _ = client([httpx.Response(200, json={"choices": [{"message": {"content": "cut"}, "finish_reason": "length"}],
                                            "usage": {"completion_tokens": 9}})])
    assert c.chat("k", [{"role": "user", "content": "q"}]) == "cut"
    assert c.last_finish == "length" and c.last_usage == {"completion_tokens": 9}


def test_calls_in_flight_follow_concurrency():
    for n, want in ((1, 1), (3, 3)):
        live, peak, lock = [0], [0], threading.Lock()

        class Slow(httpx.BaseTransport):
            def handle_request(self, request):
                with lock:
                    live[0] += 1
                    peak[0] = max(peak[0], live[0])
                time.sleep(0.15)
                with lock:
                    live[0] -= 1
                return ok()
        c = llm.LLMClient("http://m:1", "m", context=65536, transport=Slow(), concurrency=n)
        ts = [threading.Thread(target=c.chat, args=("k", [{"role": "user", "content": "q"}])) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert peak[0] == want


def test_failures_and_replies_go_to_the_store(tmp_path):
    from groundswell.llm import CallStore
    import json
    store = CallStore(str(tmp_path / "calls.jsonl"))
    c, _ = client([ok("a"), httpx.Response(400, text="bad")], store=store)
    c.chat("k", [{"role": "user", "content": "q"}])
    with pytest.raises(llm.ModelError):
        c.chat("k", [{"role": "user", "content": "q"}])
    rows = [json.loads(x) for x in open(tmp_path / "calls.jsonl")]
    assert [r["reply"] for r in rows] == ["a", ""] and rows[1]["error"].startswith("HTTP 400")


def test_clamp_arithmetic():
    msgs = [{"role": "user", "content": "a" * 1000 + "é" * 10}]
    assert llm.estimate(msgs) == 4 + 10 + 300
    assert llm.margin(65536) == 1310 and llm.margin(10000) == 1024 and llm.margin(500000) == 2048
    assert llm.fit_max_tokens(4096, 65536, msgs) == 4096
    assert llm.fit_max_tokens(4096, 2000, msgs) == 2000 - 314 - 1024
    assert llm.fit_max_tokens(4096, 1000, msgs) == 1 and llm.fit_max_tokens(0, 1000, msgs) == 0


def test_server_context_reads_the_running_context_not_the_trained_one():
    def router(entry, props=None):
        def h(req):
            if req.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": "other", "context_length": 9}, entry]})
            return httpx.Response(200, json=props) if props else httpx.Response(404)
        return httpx.MockTransport(h)
    ep = "http://r:1/v1/chat/completions"
    run = {"id": "m", "context_length": 262144, "meta": {"n_ctx": 65536, "n_ctx_train": 262144},
           "status": {"value": "loaded", "args": ["--ctx-size", "65536", "--parallel", "3"]}}
    assert llm.server_context(ep, "m", transport=router(run)) == 65536
    unloaded = {"id": "m", "context_length": 262144, "status": {"value": "unloaded", "args": ["-c", "32768"]}}
    assert llm.server_context(ep, "m", transport=router(unloaded)) == 32768
    meta_only = {"id": "m", "context_length": 262144, "meta": {"n_ctx": 16384}}
    assert llm.server_context(ep, "m", transport=router(meta_only)) == 16384
    assert llm.server_context(ep, "m", transport=router({"id": "x"}, {"default_generation_settings": {"n_ctx": 8192}})) == 8192
    assert llm.server_context(ep, "m", transport=router({"id": "x"})) is None


def test_read_timeout_by_kind_of_call():
    """Planning and extraction wait 90 s; writer calls wait for their reply limit at a slow decode."""
    seen = []

    class Rec(httpx.BaseTransport):
        def handle_request(self, request):
            seen.append(request.extensions["timeout"]["read"])
            return ok()
    c = llm.LLMClient("http://m:1", "m", context=65536, transport=Rec(), sleep=lambda s: None)
    c.chat("plan", [{"role": "user", "content": "x"}], max_tokens=2048)
    c.chat("section", [{"role": "user", "content": "x"}], max_tokens=1536)
    c.chat("cross", [{"role": "user", "content": "x"}], max_tokens=8192)
    c.chat("borrowed", [{"role": "user", "content": "x"}], max_tokens=1536)
    c.chat("cross", [{"role": "user", "content": "x"}], max_tokens=8192, timeout=30)
    assert seen == [90.0, 180.0, 8192 / 15, 180.0, 30.0]


def test_store_replay_answers_by_whole_request_in_recorded_order(tmp_path):
    path = str(tmp_path / "calls.jsonl")
    store = llm.CallStore(path)
    rec = llm.StoreReplay.__new__(llm.StoreReplay)          # only to build the requests a live client would send
    rec.model, rec.context, rec.extra = "m", 8192, {}
    msgs = [{"role": "user", "content": "write"}]
    _, params = rec.request("section", msgs, {"type": "object"}, 0.2, 100)
    store.add("section", msgs, params, "first", 1.0, finish="stop")
    store.add("section", msgs, params, "second", 1.0, finish="stop")
    r = llm.StoreReplay(path, "m", context=8192)
    assert r.chat("section", msgs, {"type": "object"}, max_tokens=100) == "first"
    assert r.unused() == ["section " + llm.request_key(msgs, params)[:12] + " x1"]
    assert r.chat("section", msgs, {"type": "object"}, max_tokens=100) == "second" and r.unused() == []
    with pytest.raises(llm.ReplayMiss):                     # asked a third time: the store has no more
        r.chat("section", msgs, {"type": "object"}, max_tokens=100)
    with pytest.raises(llm.ReplayMiss):                     # any field of the request changes the key
        llm.StoreReplay(path, "m", context=8192).chat("section", msgs, {"type": "object"}, max_tokens=101)


def test_writer_only_fields_stay_off_planning_and_extraction_requests():
    c = llm.LLMClient("http://model.test", "m", context=65536, extra={"chat_template_kwargs": {"enable_thinking": False}})
    msgs = [{"role": "user", "content": "q"}]
    for kind in ("scope", "queries", "leads", "extract", "other_matters", "route", "network"):
        body, params = c.request(kind, msgs, None, 0.2, 100)
        assert set(body) - set(llm.SAMPLING) == {"model", "messages", "temperature", "max_tokens"}, kind
        assert set(params) == {"model", "temperature", "max_tokens"}, kind
    for kind in ("section", "borrowed", "cross"):
        assert "chat_template_kwargs" in c.request(kind, msgs, None, 0.2, 100)[1]


def test_every_request_carries_the_tested_server_settings_and_the_key_of_a_saved_reply_leaves_them_out():
    c = llm.LLMClient("http://model.test", "m", context=65536)
    msgs = [{"role": "user", "content": "q"}]
    body, params = c.request("extract", msgs, {"type": "object"}, 0.2, 100)
    assert {k: body[k] for k in llm.SAMPLING} == llm.SAMPLING and body["temperature"] == 0.2
    assert not set(params) & set(llm.SAMPLING)
    assert llm.request_key(msgs, params) == llm.request_key(msgs, {"model": "m", "temperature": 0.2, "max_tokens": body["max_tokens"],
                                                                  "response_format": body["response_format"]})
    writer = llm.LLMClient("http://model.test", "m", context=65536, extra={"chat_template_kwargs": {"enable_thinking": True}})
    assert writer.request("section", msgs, None, 0.2, 100)[0]["chat_template_kwargs"] == {"enable_thinking": True}   # a field the caller sets wins


def test_a_server_that_is_not_llama_cpp_is_told_its_own_way_not_to_think():
    def answers(pages):
        return httpx.MockTransport(lambda req: httpx.Response(200, json=pages[req.url.path]) if req.url.path in pages else httpx.Response(404))
    assert llm.server_kind("http://h:1", transport=answers({"/health": {"status": "ok"}})) == "llama.cpp"
    assert llm.server_kind("http://h:1/v1", transport=answers({"/api/version": {"version": "0.40"}, "/v1/models": {"data": []}})) == "ollama"
    assert llm.server_kind("http://h:1/v1/chat/completions", transport=answers({"/v1/models": {"data": []}})) == "other"
    assert llm.server_kind("http://h:1", transport=answers({})) == "llama.cpp"
    studio = httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []} if req.url.path == "/v1/models" else
                                                            {"error": f"Unexpected endpoint or method. (GET {req.url.path})"}))
    assert llm.server_kind("http://h:1", transport=studio) == "other"                     # LM Studio: 200 and an error on every address it does not have
    loading = httpx.MockTransport(lambda req: httpx.Response(503, json={"error": {"message": "Loading model"}}))
    assert llm.server_kind("http://h:1", transport=loading) == "llama.cpp"
    def blip(req):                                  # /health gets no answer once and the rest answers: still llama.cpp, nothing new is sent
        if req.url.path == "/health":
            raise httpx.ConnectTimeout("no answer")
        return httpx.Response(200, json={"data": []})
    assert llm.server_kind("http://h:1", transport=httpx.MockTransport(blip)) == "llama.cpp"
    body = lambda kind: llm.LLMClient("http://h:1", "m", context=1000, kind=kind).request("extract", [{"role": "user", "content": "x"}], None, 0.2, 10)
    assert "reasoning_effort" not in body("llama.cpp")[0]
    for kind in ("ollama", "other"):
        sent, params = body(kind)
        assert sent["reasoning_effort"] == "none" and "reasoning_effort" not in params and {k: sent[k] for k in llm.SAMPLING} == llm.SAMPLING

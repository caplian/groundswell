"""The checks before a run, on a scripted model server and scripted commands (nothing is run or changed)."""
import subprocess

import httpx

from investigator import preflight as pf
from investigator.types import SearchHit

URL = "http://127.0.0.1:8081"


def server(slots_busy=False, health="ok"):
    def answer(req):
        p = req.url.path
        if p == "/health":
            return httpx.Response(200 if health == "ok" else 503, json={"status": health})
        if p == "/props":
            return httpx.Response(200, json={"model_path": "/m.gguf", "build_info": "b1",
                                             "default_generation_settings": {"n_ctx": 65536}})
        if p == "/slots":
            return httpx.Response(200, json=[{"id": 0, "is_processing": slots_busy}])
        if p == "/metrics":
            return httpx.Response(200, text="llamacpp:predicted_tokens_seconds 31.5\n",
                                  headers={"content-type": "text/plain"})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(answer))


def commands(free="9000", etimes="3600", listening=True, missing=()):
    def run(cmd):
        if cmd[0] in missing:
            raise FileNotFoundError(cmd[0])
        if cmd[0] == "nvidia-smi":
            return free + "\n"
        if cmd[0] == "ss":
            return 'LISTEN 0 512 127.0.0.1:8081 0.0.0.0:* users:(("llama-server",pid=4242,fd=3))\n' if listening else ""
        if cmd[0] == "ps":
            return f"  {etimes}\n"
        if cmd[0] == "mullvad":
            return "Connected to se-sto-wg-001\n"
        raise subprocess.CalledProcessError(1, cmd)
    return run


def go(**kw):
    http, run = kw.pop("http", server()), kw.pop("run", commands())
    return pf.run_checks(URL, held_by_run=kw.pop("held", True), try_lock=kw.pop("try_lock", lambda: ""),
                         web=kw.pop("web", False), http=http, run=run, **kw)


def by(out):
    return {c["name"]: c for c in out["checks"]}


def test_all_good():
    out = go()
    assert out["ok"] and by(out)["model_props"]["value"]["n_ctx"] == 65536
    assert by(out)["model_metrics"]["value"] == {"predicted_tokens_seconds": "31.5"}
    assert by(out)["model_uptime_s"]["value"] == 3600


def test_hard_failures_refuse():
    assert not go(http=server(slots_busy=True))["ok"]
    assert not go(http=server(health="loading"))["ok"]
    assert not go(run=commands(free="900"))["ok"]
    assert not go(run=commands(etimes=str(7 * 3600)))["ok"]
    assert go(run=commands(etimes=str(7 * 3600)), allow_long_uptime=True)["ok"]
    missing = go(held=False, try_lock=lambda: "lock file missing")
    assert not missing["ok"] and [c["value"] for c in missing["checks"] if c["name"] == "gpu_lock"] == ["lock file missing"]


def test_unknown_uptime_is_hard_unless_allowed():
    out = go(run=commands(listening=False))
    assert not out["ok"] and by(out)["model_uptime_s"]["hard"]
    assert go(run=commands(listening=False), allow_long_uptime=True)["ok"]


def test_on_another_machine_this_machines_checks_only_warn():
    out = go(run=commands(listening=False), this_machine=False)
    assert out["ok"] and not by(out)["model_uptime_s"]["ok"] and not by(out)["model_uptime_s"]["hard"]
    assert not go(http=server(health=503), this_machine=False)["ok"]         # the model server itself must still answer


def test_soft_failures_are_recorded_only():
    out = go(run=commands(missing=("nvidia-smi", "mullvad")), web=True)
    assert out["ok"] and not by(out)["gpu_free_mib"]["ok"] and not by(out)["vpn_status"]["ok"]


def test_web_checks_probe_one_search_and_never_the_reserve():
    class S:
        asked = []

        def search(self, q, n):
            self.asked.append(q)
            return [SearchHit(url="https://a.example", engines=("bing",))]
    s = S()
    out = go(web=True, searcher=s, reserve_key_set=True)
    assert s.asked == [pf.PROBE_QUERY] and by(out)["search_probe"]["value"]["counts_as_a_search"]
    assert by(out)["vpn_status"]["value"].startswith("Connected") and by(out)["reserve_key_set"]["value"] is True


def test_router_server_checks_the_named_model_and_its_own_process():
    asked = []

    def answer(req):
        asked.append(str(req.url))
        if req.url.path == "/models":
            return httpx.Response(200, json={"data": [
                {"id": "other", "status": {"value": "unloaded", "args": ["llama-server", "--port", "1111"]}},
                {"id": "m1", "status": {"value": "loaded", "args": ["llama-server", "--port", "47965"]}}]})
        if req.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path == "/slots":
            return httpx.Response(200, json=[{"id": 0, "is_processing": False}])
        return httpx.Response(200, json={"model_path": "/m.gguf", "default_generation_settings": {"n_ctx": 32768}})
    ports = []

    def run(cmd):
        if cmd[0] == "ss":
            ports.append(cmd[-1])
            return "users:((\"llama-server\",pid=7,fd=3))"
        return commands()(cmd)
    out = go(http=httpx.Client(transport=httpx.MockTransport(answer)), run=run, model="m1")
    assert out["ok"], [c for c in out["checks"] if not c["ok"]]
    assert ports == ["sport = :47965"]
    assert any(u.endswith("/slots?model=m1") for u in asked) and any(u.endswith("/health") for u in asked)


def test_the_probe_never_reaches_the_reserve_search(monkeypatch):
    import types
    from investigator.__main__ import probe_searcher
    monkeypatch.setenv("EXA_API_KEY", "k" * 20)
    s = probe_searcher(types.SimpleNamespace(searx="http://127.0.0.1:9", engines="bing", search_reserve="reserve"))
    assert s.reserve is None
    s.http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"results": []})))
    out = pf.web_checks(commands(), s, True)
    probe = {c["name"]: c for c in out}["search_probe"]
    assert probe["ok"] is False and probe["value"]["hits"] == 0


def test_a_run_folder_never_holds_an_address_a_place_or_the_models_folder():
    def run(cmd):
        if cmd[0] == "mullvad":
            return "Connected\n    Relay: se-sto-wg-001\n    Visible location: Sweden, Stockholm. IPv4: 203.0.113.7\n"
        return commands()(cmd)
    def answer(req):
        if req.url.path == "/props":
            return httpx.Response(200, json={"model_path": "/srv/someone/models/m.gguf", "build_info": "b1", "default_generation_settings": {"n_ctx": 65536}})
        return server()._transport.handler(req)
    http = httpx.Client(transport=httpx.MockTransport(answer))
    strict = go(http=http, run=run, web=True)
    assert by(strict)["vpn_status"]["value"] == "Connected" and by(strict)["model_props"]["value"]["model_path"] == "m.gguf"
    soft = pf.run_checks(URL, held_by_run=True, try_lock=lambda: "", web=True, this_machine=False, http=http, run=run)
    assert "vpn_status" not in by(soft)
    for out in (strict, soft):
        assert "203.0.113.7" not in str(out) and "Stockholm" not in str(out) and "/srv/someone" not in str(out)
    assert pf.server_props(URL, http=http)["model_path"] == "m.gguf"


def test_each_failure_that_stops_a_run_says_what_to_do():
    def client(handler):
        return httpx.Client(transport=httpx.MockTransport(handler))
    def refuse(req):
        raise httpx.ConnectError("refused")
    lines = lambda http, model="": pf.advice(pf.run_checks(URL, model=model, held_by_run=True, try_lock=lambda: "", web=False, this_machine=False,
                                                           http=http, run=commands()), URL, model)
    assert lines(server()) == []
    assert "does not answer" in lines(client(refuse))[0]
    ollama = client(lambda req: httpx.Response(200, json={"models": []}) if req.url.path == "/api/tags" else httpx.Response(404))
    assert "Ollama" in lines(ollama)[0] and "llama.cpp only" in lines(ollama)[0]
    other = client(lambda req: httpx.Response(200, json={"data": []}) if req.url.path == "/v1/models" else httpx.Response(404))
    assert "not as a llama.cpp server" in lines(other)[0]
    assert "not ready" in lines(server(health="loading model"))[0]
    def router(req):
        if req.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "a"}, {"id": "b"}]})
        return httpx.Response(400, json={"error": {"message": "model 'x' not found"}})
    assert lines(client(router), "x") == ["the server has no model named 'x'; it has: a, b. Give one of them with --model-name."]
    def small(req):
        if req.url.path == "/props":
            return httpx.Response(200, json={"model_path": "/m.gguf", "default_generation_settings": {"n_ctx": 8192}})
        return server()._transport.handler(req)
    assert "8192 tokens" in lines(client(small))[0] and "--ctx-size" in lines(client(small))[0]

"""The live web door: the public-address guard,
redirects, size budgets, refused statuses and the raw-record door. Local servers only; nothing leaves the machine."""
from __future__ import annotations

import http.server
import threading

import httpcore
import pytest

from investigator import fetch, gather_rules
from investigator.fetch import Blocked, GuardedTransport, LiveWeb, PublicOnlyBackend, is_public
from investigator.transport import TransportError


@pytest.mark.parametrize("addr", [
    "10.0.0.1", "172.16.5.4", "192.168.1.1", "127.0.0.1", "127.8.8.8", "169.254.169.254", "0.0.0.0", "100.64.0.1",
    "192.0.2.1", "198.18.0.1", "224.0.0.1", "255.255.255.255", "::", "::1", "fe80::1", "fe80::1%eth0", "fc00::1",
    "fd12:3456::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "2002:7f00:1::",
    "2002:a00:1::", "64:ff9b::a00:1", "64:ff9b::7f00:1", "localhost", "", "not-an-ip"])
def test_not_public(addr):
    assert not is_public(addr)


@pytest.mark.parametrize("addr", ["8.8.8.8", "1.1.1.1", "93.184.216.34", "2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808",
                                  "2002:808:808::"])
def test_public(addr):
    assert is_public(addr)


class Inner(httpcore.NetworkBackend):
    """Records where it was asked to connect; the TLS step records the name it would present, then stops."""

    def __init__(self):
        self.connects, self.sni = [], []

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connects.append((host, port))
        inner = self

        class Stream(httpcore.NetworkStream):
            def start_tls(self, ssl_context, server_hostname=None, timeout=None):
                inner.sni.append(server_hostname)
                raise httpcore.ConnectError("stop after recording the TLS name")

            def read(self, max_bytes, timeout=None):
                raise httpcore.ReadError("no data")

            def write(self, buffer, timeout=None):
                pass

            def close(self):
                pass

        return Stream()

    def connect_unix_socket(self, *a, **k):
        raise AssertionError("never")

    def sleep(self, seconds):
        pass


def table(**names):
    def resolver(host, port):
        if host not in names:
            raise OSError("unknown host")
        return names[host]
    return resolver


def test_private_answer_is_refused_before_any_connection():
    inner = Inner()
    web = LiveWeb(backend=PublicOnlyBackend(table(**{"in.test": ["10.0.0.7"]}), inner=inner))
    page = web.fetch("http://in.test/")
    assert not page.success and page.error.startswith("Blocked:") and inner.connects == []


def test_one_private_address_among_public_ones_is_refused():
    inner = Inner()
    web = LiveWeb(backend=PublicOnlyBackend(table(**{"mix.test": ["93.184.216.34", "127.0.0.1"]}), inner=inner))
    assert web.fetch("http://mix.test/").error.startswith("Blocked:") and inner.connects == []


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
                                 "http://169.254.169.254/latest/meta-data/", "http://0.0.0.0:8081/"])
def test_literal_private_addresses_are_refused_without_a_lookup(url):
    inner = Inner()

    def resolver(host, port):
        raise AssertionError("a literal address needs no lookup")
    page = LiveWeb(backend=PublicOnlyBackend(resolver, inner=inner)).fetch(url)
    assert page.error.startswith("Blocked:") and inner.connects == []


def test_connects_to_the_checked_address_and_tls_still_names_the_host():
    inner = Inner()
    web = LiveWeb(backend=PublicOnlyBackend(table(**{"pub.test": ["93.184.216.34"]}), inner=inner))
    page = web.fetch("https://pub.test/a")
    assert not page.success
    assert inner.connects == [("93.184.216.34", 443)]
    assert inner.sni == ["pub.test"]


def test_the_next_checked_address_is_tried_when_one_is_down():
    class Down(Inner):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            if host == "93.184.216.34":
                self.connects.append((host, port))
                raise httpcore.ConnectError("down")
            return super().connect_tcp(host, port, timeout, local_address, socket_options)
    inner = Down()
    web = LiveWeb(backend=PublicOnlyBackend(table(**{"two.test": ["93.184.216.34", "8.8.8.8"]}), inner=inner))
    web.fetch("https://two.test/")
    assert inner.connects == [("93.184.216.34", 443), ("8.8.8.8", 443)] and inner.sni == ["two.test"]


def test_the_transport_really_uses_the_guard():
    t = GuardedTransport()
    assert isinstance(t._pool._network_backend, PublicOnlyBackend)


# ---------------------------------------------------------------------------------------------------------------------
# A local server, reached through the guard by letting 127.0.0.1 count as public for these tests only
# ---------------------------------------------------------------------------------------------------------------------
class Handler(http.server.BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Handler.seen.append((self.path, self.headers.get("Cookie"), self.headers.get("User-Agent")))
        port = self.server.server_address[1]
        p = self.path
        if p == "/hop":
            self._send(302, b"", {"Location": f"http://second.test:{port}/x", "Set-Cookie": "s=1"})
        elif p == "/cookie":
            self._send(302, b"", {"Location": "/cookie2", "Set-Cookie": "s=1"})
        elif p == "/cookie2":
            self._send(200, b"<main>" + b"x" * 700 + b"</main>", {"Content-Type": "text/html"})
        elif p.startswith("/loop"):
            self._send(302, b"", {"Location": f"/loop{len(p)}"})
        elif p == "/big":
            self._send(200, b"<main>" + b"y" * 5000 + b"</main>", {"Content-Type": "text/html"})
        elif p == "/declared":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(fetch.HARD_MAX_BYTES + 1))
            self.end_headers()
        elif p.startswith("/status"):
            self._send(int(p[7:]), b"<main>no</main>", {"Content-Type": "text/html"})
        elif p == "/page":
            self._send(200, b"<html><head><title>T</title></head><body><main>" + b"word " * 200 + b"</main></body></html>",
                       {"Content-Type": "text/html; charset=utf-8"})
        elif p == "/raw":
            self._send(200, b'{"ok": 1}', {"Content-Type": "application/json"})
        else:
            self._send(404, b"", {})

    def _send(self, code, body, headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def server():
    Handler.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv.server_address[1]
    srv.shutdown()


def local_web(sec_contact=""):
    names = table(**{"first.test": ["127.0.0.1"], "second.test": ["10.1.2.3"], "www.sec.gov": ["127.0.0.1"]})
    return LiveWeb(sec_contact=sec_contact, backend=PublicOnlyBackend(names, allowed=lambda a: a == "127.0.0.1"))


def test_a_redirect_to_a_private_address_is_refused_at_the_second_hop(server):
    page = local_web().fetch(f"http://first.test:{server}/hop")
    assert not page.success and page.error.startswith("Blocked:") and "10.1.2.3" in page.error
    assert [s[0] for s in Handler.seen] == ["/hop"]


def test_cookies_are_not_carried_across_hops(server):
    page = local_web().fetch(f"http://first.test:{server}/cookie")
    assert page.success and [s[1] for s in Handler.seen] == [None, None]


def test_more_than_five_redirects_stop(server):
    page = local_web().fetch(f"http://first.test:{server}/loop")
    assert not page.success and page.error == "NetworkError: Too many redirects"
    assert len(Handler.seen) == fetch.MAX_REDIRECTS + 1


def test_body_is_cut_at_the_budget(server):
    t = GuardedTransport(PublicOnlyBackend(table(**{"first.test": ["127.0.0.1"]}), allowed=lambda a: a == "127.0.0.1"))
    r = fetch.download(f"http://first.test:{server}/big", {}, 5, 100, t)
    assert r.truncated and len(r.body) == 100 and r.declared == 5000 + len("<main></main>")


def test_a_declared_body_over_the_ceiling_is_refused_unread(server):
    page = local_web().fetch(f"http://first.test:{server}/declared")
    assert not page.success and page.error.startswith("TooLarge:")


@pytest.mark.parametrize("code,refusal", [(401, True), (403, True), (404, False), (429, False), (500, False)])
def test_refused_statuses_read_as_the_earlier_ones(server, code, refusal):
    """403/401 read as refusals (the host waits)."""
    page = local_web().fetch(f"http://first.test:{server}/status{code}")
    assert not page.success and gather_rules.is_refusal(page.error) is refusal


def test_a_page_reads_with_the_earlier_request_headers(server):
    page = local_web().fetch(f"http://first.test:{server}/page")
    assert page.success and page.title == "T" and page.content.startswith("word word")
    assert Handler.seen[0][2] == fetch.PAGE_HEADERS["User-Agent"]


def test_raw_get_names_the_tool_and_the_sec_contact_only_to_sec(server):
    web = local_web(sec_contact="owner@example.org")
    assert web.get(f"http://first.test:{server}/raw") == b'{"ok": 1}'
    web.get(f"http://www.sec.gov:{server}/raw")
    assert Handler.seen[0][2] == fetch.RAW_UA
    assert Handler.seen[1][2] == f"{fetch.RAW_UA} owner@example.org"


def test_raw_get_raises_with_the_status(server):
    with pytest.raises(TransportError) as e:
        local_web().get(f"http://first.test:{server}/status403")
    assert e.value.status == 403


def test_raw_get_is_guarded_too():
    with pytest.raises(Blocked):
        LiveWeb(backend=PublicOnlyBackend(table(**{"in.test": ["192.168.0.2"]}), inner=Inner())).get("http://in.test/")


def test_a_finished_page_does_not_close_the_run_s_transport():
    """Pages are read in parallel through one transport: the first to end must not cut the others."""
    import httpx

    class Shared(httpx.BaseTransport):
        closed = 0

        def handle_request(self, request):
            return httpx.Response(200, text="ok")

        def close(self):
            self.closed += 1
    t = Shared()
    for _ in range(2):
        assert fetch.download("http://example.com/", {}, 5, 1000, t).text == "ok"
    assert t.closed == 0

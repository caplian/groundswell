"""The records door on synthetic tapes: SEC refusals and back-off, per-run state, no waiting in a replay, routing."""
import datetime
import hashlib
import json
import os

from investigator.context import Clock
from investigator.records import SEC_BACKOFF, Records, html_to_text
from investigator.transport import TapeTransport

DAY = datetime.date(2026, 12, 1)


def tape(tmp, entries):
    d = os.path.join(tmp, "tape-x")
    os.makedirs(os.path.join(d, "blobs"), exist_ok=True)
    rows = []
    for kind, key, meta, body in entries:
        h = ""
        if body is not None:
            h = hashlib.sha256(body).hexdigest()
            open(os.path.join(d, "blobs", h), "wb").write(body)
        rows.append({"kind": kind, "key": key, "t": 1.0, "meta": meta, "blob": h})
    with open(os.path.join(d, "index.jsonl"), "w") as fh:
        fh.write("\n".join(json.dumps(r) for r in rows) + "\n")
    return TapeTransport(os.path.join(d, "index.jsonl"), tmp)


A = "https://www.sec.gov/Archives/edgar/data/1/0001/a.htm"
B = "https://www.sec.gov/Archives/edgar/data/1/0002/b.htm"


def test_sec_refusal_backs_off_then_resumes(tmp_path):
    t = tape(str(tmp_path), [("get", A, {"error": "HTTPError: HTTP Error 403: Forbidden"}, None),
                             ("get", B, {}, b"<html><body><p>Filing B</p></body></html>")])
    clock = Clock(virtual=True)
    r = Records(t, "contact", DAY, clock)
    assert r.fetch_sec_text(A) == "" and r.sec_blocked == 1
    assert r.fetch_sec_text(B) == ""                       # inside the back-off: not even asked
    assert t.calls["get"] == 1
    clock.advance(SEC_BACKOFF + 1)
    assert r.fetch_sec_text(B) == "Filing B" and t.calls["get"] == 2


def test_no_contact_no_sec_call(tmp_path):
    t = tape(str(tmp_path), [("get", B, {}, b"<p>x</p>")])
    r = Records(t, "", DAY, Clock(virtual=True))
    assert r.fetch_sec_text(B) == "" and r.edgar("Acme") == [] and r.edgar_recent("Acme") == []
    assert r.read(B) is None and t.calls["get"] == 0


def test_runs_do_not_share_state(tmp_path):
    t = tape(str(tmp_path), [("get", A, {"error": "HTTPError: HTTP Error 429: Too Many"}, None)])
    one, two = Records(t, "c", DAY, Clock(virtual=True)), Records(t, "c", DAY, Clock(virtual=True))
    one.fetch_sec_text(A)
    one.fr_raw["u"] = "v"
    assert one.sec_blocked == 1 and two.sec_blocked == 0 and two.fr_raw == {}


def test_replay_never_waits(tmp_path):
    t = tape(str(tmp_path), [("get", A, {}, b"<p>a</p>"), ("get", B, {}, b"<p>b</p>")])
    waits = []
    r = Records(t, "c", DAY, Clock(virtual=True), live=False, sleep=waits.append)
    r.fetch_sec_text(A), r.fetch_sec_text(B)
    assert waits == []
    live = Records(t, "c", DAY, Clock(virtual=True), live=True, sleep=waits.append)
    live.fetch_sec_text(A), live.fetch_sec_text(B)
    assert waits and all(w > 0 for w in waits)             # a live run keeps the gap between SEC requests


def test_live_without_sleep_refused(tmp_path):
    import pytest
    t = tape(str(tmp_path), [])
    with pytest.raises(ValueError):
        Records(t, "c", DAY, Clock(virtual=True), live=True)


def test_read_routes_records_only(tmp_path):
    fr = "https://www.federalregister.gov/documents/2026/01/02/2026-1/order/"
    raw = "https://www.federalregister.gov/documents/full_text/text/2026/01/02/2026-1.txt"
    t = tape(str(tmp_path), [("get", raw, {}, b"<pre>Order naming Acme Ltd.</pre>")])
    r = Records(t, "c", DAY, Clock(virtual=True))
    assert r.read("https://news.example/x") is None and r.read(fr) is None    # not found through the API: no route
    r.fr_raw[fr] = raw
    page = r.read(fr, "Acme")
    assert page.success and "Acme Ltd" in page.content and page.retrieval == "record"


def test_hidden_text_is_not_text():
    html = ('<html><ix:header><p>XBRL</p></ix:header><div style="display: none">hidden</div>'
            '<script>x()</script><p>Visible <b>text</b></p></html>')
    assert html_to_text(html) == "Visible text"


def test_a_pdf_filing_is_read_as_its_text(monkeypatch):
    """A PDF filing is read as its text."""
    import datetime
    from investigator import records
    from investigator.context import Clock

    class Web:
        def get(self, url, timeout=None):
            return b"%PDF-1.7 \x00\x01" if url.endswith(".pdf") else b"<p>Plain filing</p>"

    monkeypatch.setattr(records, "pdf_text", lambda body, url="": "The annual report.")
    r = records.Records(Web(), "x@example.org", datetime.date(2026, 12, 15), Clock(virtual=True))
    assert r.read("https://www.sec.gov/a/b.pdf").content == "The annual report."
    assert "Plain filing" in r.read("https://www.sec.gov/a/b.htm").content

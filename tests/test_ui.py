"""The local page: who may use it, what it starts, what it shows. A real server on a free port, a made-up command instead of
an investigation; every question and title here is invented."""
import http.client
import json
import threading
import time
from urllib.parse import quote_plus

import pytest

from groundswell import ui


class Child:
    pid = 0

    def __init__(self, argv, **kw):
        self.argv, self.kw, self.done = argv, kw, False

    def poll(self):
        return 0 if self.done else None


@pytest.fixture
def page(tmp_path):
    started = []

    def spawn(argv, **kw):
        started.append(Child(argv, **kw))
        return started[-1]
    s = ui.server(str(tmp_path / "runs"), ["--model", "http://127.0.0.1:1", "--model-name", "m"], port=0, spawn=spawn)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.started, s.port = started, s.server_address[1]
    yield s
    s.shutdown()
    s.server_close()


def ask(s, method, path, body="", cookie=True, **headers):
    c = http.client.HTTPConnection("127.0.0.1", s.port, timeout=5)
    h = {"Host": f"127.0.0.1:{s.port}", **({"Cookie": f"{s.cookie}={s.session}"} if cookie else {}), **headers}
    if method == "POST":
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    c.request(method, path, body=body.encode() or None, headers=h)
    r = c.getresponse()
    out = (r.status, dict(r.getheaders()), r.read().decode())
    c.close()
    return out


def origin(s):
    return {"Origin": f"http://127.0.0.1:{s.port}"}


def test_the_printed_address_lets_one_browser_in_once(page):
    assert ask(page, "GET", "/", cookie=False)[0] == 403
    code = page.address.split("code=")[1]
    status, headers, _ = ask(page, "GET", "/?code=" + code, cookie=False)
    assert status == 303 and headers["Location"] == "/"
    assert headers["Set-Cookie"] == f"groundswell{page.port}={page.session}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800"
    assert ask(page, "GET", "/?code=" + code, cookie=False)[0] == 403          # used twice
    assert ask(page, "GET", "/?code=wrong", cookie=False)[0] == 403
    assert ask(page, "GET", "/")[0] == 200
    assert ask(page, "GET", "/", cookie=False, Cookie=f"{page.cookie}=guess")[0] == 403


def test_only_this_machines_own_address_is_answered(page):
    assert ask(page, "GET", "/", Host="evil.example")[0] == 403
    assert ask(page, "GET", "/", Host=f"127.0.0.1:{page.port + 1}")[0] == 403
    assert ask(page, "GET", "/?code=" + page.address.split("code=")[1], cookie=False, Host="evil.example")[0] == 403
    assert ask(page, "GET", "/", Host=f"localhost:{page.port}")[0] == 200


def test_a_run_starts_only_by_a_post_from_this_page(page):
    q = "question=Who+owns+it%3F"
    assert ask(page, "POST", "/start", q)[0] == 403                                             # no Origin
    assert ask(page, "POST", "/start", q, Origin=f"http://127.0.0.1:{page.port + 1}")[0] == 403  # another local page: the cookie comes along, the Origin gives it away
    assert ask(page, "POST", "/start", q, Origin="https://evil.example")[0] == 403
    assert ask(page, "POST", "/start", q, cookie=False, **origin(page))[0] == 403
    assert ask(page, "GET", "/start")[0] == 404 and page.started == []
    status, headers, _ = ask(page, "POST", "/start", q, **origin(page))
    assert status == 303 and headers["Location"].startswith("/run/") and len(page.started) == 1
    assert ask(page, "POST", "/start", q, **origin(page))[0] == 409                              # one at a time


def test_the_question_goes_to_the_command_as_one_argument_never_through_a_shell(page):
    hostile = "--out /tmp/x; shutdown now $(id) `id` \"quoted\""
    assert ask(page, "POST", "/start", "question=" + quote_plus(hostile), **origin(page))[0] == 303
    child = page.started[0]
    assert isinstance(child.argv, list) and child.argv[-2:] == ["--", hostile]
    assert child.argv[1:5] == ["-u", "-m", "groundswell", "report"] and "shell" not in child.kw
    assert child.argv[child.argv.index("--out") + 1].startswith(page.runs.root)
    assert "--exa-key-file" not in child.argv and child.argv[child.argv.index("--model-name") + 1] == "m"


def test_what_pages_and_people_wrote_is_shown_escaped_and_no_script_runs(page, tmp_path):
    run = tmp_path / "runs" / "20260101-000000-x"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps({"question": '<script>alert(1)</script> "q"', "status": "done"}))
    (run / "gather.json").write_text("{}")
    (tmp_path / "runs" / "20260101-000000-x.log").write_text("<img src=x onerror=alert(2)>\n")
    for path in ("/", "/run/20260101-000000-x"):
        status, headers, body = ask(page, "GET", path)
        assert status == 200 and "<script" not in body and "<img" not in body
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body
        assert headers["Content-Security-Policy"].startswith("default-src 'none'") and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert headers["Referrer-Policy"] == "same-origin" and headers["X-Content-Type-Options"] == "nosniff"
    assert "&lt;img src=x onerror=alert(2)&gt;" in ask(page, "GET", "/run/20260101-000000-x")[2]


def test_only_the_folders_of_this_page_are_reached(page, tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "report.html").write_text("secret")
    for path in ("/run/../secret/report", "/run/..%2Fsecret/report", "/run/.hidden", "/run/x/report", "/etc/passwd", "/run/" + "a" * 300):
        assert ask(page, "GET", path)[0] == 404, path


def test_the_writing_of_a_finished_gathering_goes_on_with_the_question_as_the_gathering_has_it(page, tmp_path):
    run = tmp_path / "runs" / "20260101-000000-x"
    run.mkdir(parents=True)
    (run / "record.json").write_text(json.dumps({"question": "Who  owns it?", "status": "done"}))
    (run / "gather.json").write_text("{}")
    assert "Write the report" in ask(page, "GET", "/run/20260101-000000-x")[2]
    assert ask(page, "POST", "/resume/20260101-000000-x", **origin(page))[0] == 303
    assert page.started[0].argv[-1] == "Who  owns it?" and page.started[0].argv[page.started[0].argv.index("--out") + 1] == str(run)
    (run / "report.html").write_text("<!doctype html><title>r</title>ready")
    page.started[0].done = True
    assert "Read the report" in ask(page, "GET", "/run/20260101-000000-x")[2]
    assert ask(page, "GET", "/run/20260101-000000-x/report")[2].endswith("ready")
    assert ask(page, "POST", "/resume/20260101-000000-x", **origin(page))[0] == 404      # nothing to go on with


def test_a_folders_name_is_plain():
    assert ui.folder_name("Quem é dono? <b>", time.gmtime(0)) == "19700101-000000-quem-dono-b"
    assert ui.NAME.fullmatch(ui.folder_name("../../etc", time.gmtime(0)))


def test_the_day_in_a_folders_name_is_shown_for_a_person():
    assert ui.when("20261222-101500-a-question") == "22 December 2026, 10:15" and ui.when("my-own-folder") == "my-own-folder"


def test_two_clicks_at_once_start_one_run(page):
    got = []
    threads = [threading.Thread(target=lambda: got.append(ask(page, "POST", "/start", "question=Who+owns+it%3F", **origin(page))[0])) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == [303, 409, 409, 409, 409, 409] and len(page.started) == 1


def test_stop_names_its_investigation(page, monkeypatch):
    killed = []
    monkeypatch.setattr(ui.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    _, headers, _ = ask(page, "POST", "/start", "question=Who+owns+it%3F", **origin(page))
    name = headers["Location"].split("/run/")[1]
    assert f'action="/stop/{name}"' in ask(page, "GET", "/run/" + name)[2]
    assert ask(page, "POST", "/stop/another-run", **origin(page))[0] == 409 and killed == []       # not the one that runs: nothing is stopped
    assert ask(page, "POST", "/stop/" + name)[0] == 403 and killed == []                            # not from this page
    assert ask(page, "POST", "/stop/" + name, **origin(page))[0] == 303 and killed == [(0, ui.signal.CTRL_BREAK_EVENT if ui.portable.WINDOWS else ui.signal.SIGINT)]


def test_a_run_that_never_started_says_so(page, tmp_path):
    _, headers, _ = ask(page, "POST", "/start", "question=Who+owns+it%3F", **origin(page))
    name = headers["Location"].split("/run/")[1]
    page.started[0].done = True
    (tmp_path / "runs" / (name + ".log")).write_text("not starting:\nthe model server does not answer at http://127.0.0.1:9\n")
    body = ask(page, "GET", "/run/" + name)[2]
    assert "did not start, and nothing was searched or paid" in body and "the model server does not answer" in body and "paid, again" not in body


def test_a_report_whose_writing_lacked_replies_says_so_and_can_be_written_again(page, tmp_path):
    run = tmp_path / "runs" / "20260101-000000-x"
    (run / "story").mkdir(parents=True)
    (run / "record.json").write_text(json.dumps({"question": "Who owns it?", "status": "done"}))
    (run / "gather.json").write_text("{}")
    (run / "report.html").write_text("<!doctype html><title>r</title>short")
    (run / "story" / "record.json").write_text(json.dumps({"no reply": ["plan", "write", "write"]}))
    body = ask(page, "GET", "/run/20260101-000000-x")[2]
    assert "Read the report" in body and "no usable reply to 3 of the requests" in body and "Write the report again" in body
    assert "parts may be missing" in ask(page, "GET", "/")[2]
    assert ask(page, "POST", "/resume/20260101-000000-x", **origin(page))[0] == 303 and page.started[0].argv[-1] == "Who owns it?"
    page.started[0].done = True
    (run / "story" / "record.json").write_text(json.dumps({"no reply": []}))
    assert "Write the report again" not in ask(page, "GET", "/run/20260101-000000-x")[2]
    assert ask(page, "POST", "/resume/20260101-000000-x", **origin(page))[0] == 404


def test_every_page_carries_its_own_icon_and_fetches_nothing_for_it():
    import base64, re
    page = ui._page("t", "<p>x</p>").decode("utf-8")
    href = re.search(r'<link rel="icon" href="([^"]+)">', page).group(1)
    assert href.startswith("data:image/svg+xml;base64,") and base64.b64decode(href.split(",", 1)[1]).startswith(b"<svg ")
    assert "http" not in page.replace(href, "")

"""A local page for the program: ask a question, watch the investigation, read the report. `groundswell ui` serves it on
127.0.0.1 only and starts the same `report` command a person would type, one investigation at a time.

Who may use it: the browser that opened the address printed in the terminal. That address carries a code that works once and
is exchanged for a cookie; every request must name this machine as its Host and carry the cookie; a request that changes
anything is a POST whose Origin is this page (cookies do not tell ports apart, so another local page could send one; the page's
referrer policy is same-origin, because under no-referrer a browser sends its own forms with the origin "null"). Nothing
a page said is shown unescaped, the page runs no script and loads nothing from outside, and the search key never passes
through it: the started command reads the key as it always does. It is made for a machine with one user."""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

from groundswell.quotes import ICON
from groundswell import portable, watch

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
           "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
STYLE = """
:root{color-scheme:light dark}
body{margin:0;font:16px/1.55 system-ui,sans-serif;background:#fbfaf7;color:#1c1b19}
main{max-width:44rem;margin:0 auto;padding:2.5rem 1.25rem 5rem}
h1{font-size:1.5rem;margin:0 0 1.5rem}
h2{font-size:1rem;margin:2.2rem 0 .7rem;color:#6b665c;font-weight:600}
textarea{width:100%;box-sizing:border-box;min-height:5.5rem;padding:.7rem .8rem;font:inherit;border:1px solid #c9c4b8;border-radius:.45rem;background:#fff;color:inherit}
button{font:inherit;font-weight:600;padding:.55rem 1.1rem;margin-top:.7rem;border:0;border-radius:.45rem;background:#1f4f8f;color:#fff;cursor:pointer}
button.quiet{background:none;color:#1f4f8f;padding:0;margin:0;font-weight:500}
a{color:#1f4f8f}
ul{list-style:none;padding:0;margin:0}
li{padding:.7rem 0;border-top:1px solid #e4e0d6}
.small{color:#6b665c;font-size:.85rem}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:.82rem/1.5 ui-monospace,monospace;background:#f1eee6;padding:.8rem;border-radius:.45rem}
.now{padding:.9rem 1rem;border-radius:.45rem;background:#eef3fa;margin-bottom:1rem}
form.inline{display:inline}
@media (prefers-color-scheme:dark){
body{background:#171614;color:#e8e4dc}textarea{background:#211f1c;border-color:#3a372f}h2,.small{color:#a39d90}
a,button.quiet{color:#8db7f0}li{border-top-color:#2c2a25}pre{background:#211f1c}.now{background:#1c2430}}
"""


def folder_name(question: str, now: Optional[time.struct_time] = None) -> str:
    """A new folder's name: the time, then the first words of the question in plain letters."""
    words = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:50].strip("-")
    return time.strftime("%Y%m%d-%H%M%S", now or time.localtime()) + ("-" + words if words else "")


def when(name: str) -> str:
    """The day and hour in a folder's name, for a person; the name's first letters when it has none."""
    try:
        return time.strftime("%d %B %Y, %H:%M", time.strptime(name[:15], "%Y%m%d-%H%M%S")).lstrip("0")
    except ValueError:
        return name[:15]


class Runs:
    """The investigations in one folder, and the one this page started."""

    def __init__(self, root: str, options: List[str], spawn: Callable = subprocess.Popen):
        self.root, self.options, self.spawn = os.path.abspath(root), list(options), spawn
        self.child, self.child_name = None, ""

    def path(self, name: str) -> str:
        """The folder of an investigation (it may not be made yet, a moment after its start), or "" when the name is not one of this folder's."""
        p = os.path.join(self.root, name)
        return p if NAME.fullmatch(name) and (os.path.isdir(p) or os.path.exists(p + ".question")) else ""

    def alive(self, name: str) -> bool:
        """Whether the command started for this investigation still runs: the one this page started, or one left running when the page was last closed."""
        if self.child is not None and self.child_name == name:
            return self.child.poll() is None
        try:
            with open(os.path.join(self.root, name + ".pid"), encoding="ascii") as fh:
                pid = int(fh.read())
            return portable.still_runs(pid, os.path.join(self.root, name))
        except (OSError, ValueError):
            return False

    def running(self) -> str:
        return next((n for n in ([self.child_name] if self.child_name else []) + self.names() if self.alive(n)), "")

    def record(self, name: str) -> dict:
        try:
            with open(os.path.join(self.root, name, "record.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def question(self, name: str) -> str:
        q = self.record(name).get("question")
        if not q:                           # before the gathering wrote its record: the question this page was given
            try:
                with open(os.path.join(self.root, name + ".question"), encoding="utf-8") as fh:
                    q = fh.read()
            except OSError:
                q = ""
        return " ".join(str(q or name).split())

    def state(self, name: str) -> str:
        if self.alive(name):
            return "running"
        if os.path.exists(os.path.join(self.root, name, "report.html")):
            return "report"
        rec = self.record(name)
        if rec.get("status") == "refused" or not os.path.isdir(os.path.join(self.root, name)):
            return "refused"                # it never searched: nothing was paid
        return "gathered" if rec.get("status") == "done" and os.path.exists(os.path.join(self.root, name, "gather.json")) else "stopped"

    def lacking(self, name: str) -> int:
        """How many requests of the writing got no usable reply from the model (the server stopped, or was busy): the report may lack parts."""
        try:
            with open(os.path.join(self.root, name, "story", "record.json"), encoding="utf-8") as fh:
                return len(json.load(fh).get("no reply") or [])
        except (OSError, ValueError, AttributeError):
            return 0

    def names(self) -> List[str]:
        try:
            found = [n for n in os.listdir(self.root) if NAME.fullmatch(n) and os.path.isdir(os.path.join(self.root, n))]
        except OSError:
            return []
        def changed(n):
            try:
                return os.path.getmtime(os.path.join(self.root, n))
            except OSError:                 # moved away since it was listed
                return 0.0
        return sorted(found, key=changed, reverse=True)

    def start(self, question: str, name: str = "") -> str:
        """Starts `report` for a new question, or again in the folder `name` (the writing of a finished gathering goes on)."""
        os.makedirs(self.root, mode=0o700, exist_ok=True)       # a new folder of investigations is its owner's alone
        name = name or folder_name(question)
        with open(os.path.join(self.root, name + ".question"), "w", encoding="utf-8") as fh:
            fh.write(question)
        # the arguments as a list, never a shell line; "--" keeps a question that starts with a dash a question
        # its own session: closing the page does not stop a run that took half an hour and paid for its searches
        with open(os.path.join(self.root, name + ".log"), "ab") as log:
            self.child = self.spawn([sys.executable, "-u", "-m", "groundswell", "report", "--out", os.path.join(self.root, name), *self.options, "--", question],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **portable.detached())
        self.child_name = name
        with open(os.path.join(self.root, name + ".pid"), "w", encoding="ascii") as fh:
            fh.write(str(getattr(self.child, "pid", 0)))
        return name

    def stop(self, name: str) -> None:
        """As Ctrl-C in the terminal: the run stops and records why. Only the investigation named, and only while it runs."""
        try:
            if name and self.alive(name):
                with open(os.path.join(self.root, name + ".pid"), encoding="ascii") as fh:
                    portable.interrupt(int(fh.read()))
        except (OSError, ValueError):
            pass

    def log(self, name: str, lines: int = 14) -> str:
        try:
            with open(os.path.join(self.root, name + ".log"), "rb") as fh:
                fh.seek(max(0, os.path.getsize(fh.name) - 6000))
                return "\n".join(fh.read().decode("utf-8", "replace").splitlines()[-lines:])
        except OSError:
            return ""


def _page(title: str, body: str, refresh: int = 0) -> bytes:
    return ("<!doctype html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            + f"<link rel=\"icon\" href=\"{ICON}\">\n"
            + (f"<meta http-equiv=\"refresh\" content=\"{refresh}\">\n" if refresh else "")
            + f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n{body}\n</main>\n</body>\n</html>\n").encode("utf-8")


def _post(action: str, label: str, quiet: bool = True) -> str:
    return f'<form class="inline" method="post" action="{html.escape(action, quote=True)}"><button{" class=quiet" if quiet else ""}>{html.escape(label)}</button></form>'


def index(runs: Runs) -> bytes:
    busy, e = runs.running(), html.escape
    top = (f'<div class="now">An investigation is running: <a href="/run/{e(busy)}">{e(runs.question(busy))}</a>. One runs at a time.</div>' if busy else
           '<form method="post" action="/start"><textarea name="question" maxlength="600" required placeholder="What should be investigated? '
           'For example: Investigate the collapse of Wirecard and what happened to its executives"></textarea>'
           '<button>Investigate</button> <span class="small">15 to 40 minutes</span></form>')
    words = {"running": "running", "report": "report", "gathered": "gathered, not written", "stopped": "stopped", "refused": "did not start"}
    rows = "".join(f'<li><a href="/run/{e(n)}">{e(runs.question(n))}</a><div class="small">{e(when(n))} · {words[runs.state(n)]}'
                   f'{", parts may be missing" if runs.state(n) == "report" and runs.lacking(n) else ""}</div></li>' for n in runs.names())
    return _page("Groundswell", f"<h1>Groundswell</h1>\n{top}\n" + (f"<h2>Investigations</h2>\n<ul>{rows}</ul>" if rows else ""), 20 if busy else 0)


def run_page(runs: Runs, name: str) -> bytes:
    state, e, folder = runs.state(name), html.escape, runs.path(name)
    parts = [f'<p class="small"><a href="/">All investigations</a></p>\n<h1>{e(runs.question(name))}</h1>']
    if state == "report":
        parts.append(f'<p><a href="/run/{e(name)}/report"><b>Read the report</b></a></p><p class="small">The files are in {e(folder)}: report.md and report.html.</p>')
        if runs.lacking(name):
            parts.append(f'<div class="now">The model server gave no usable reply to {runs.lacking(name)} of the requests of the writing, so this report may lack '
                         'parts. With the server running, the writing can go on: only what is missing is asked again.</div>'
                         + _post(f"/resume/{name}", "Write the report again", quiet=False))
    elif state == "running":
        writing = os.path.exists(os.path.join(folder, "gather.json")) and runs.record(name).get("status") == "done"
        parts.append(f'<div class="now">{e("writing the report" if writing else watch.line(folder))}</div>{_post(f"/stop/{name}", "Stop this investigation")}')
    elif state == "gathered":
        parts.append('<p>The gathering finished and the report was not written. The writing can go on from where it stopped.</p>'
                     + _post(f"/resume/{name}", "Write the report", quiet=False))
    elif state == "refused":
        parts.append('<p>This investigation did not start, and nothing was searched or paid. The lines below say what to fix; '
                     'then ask the question again.</p>')
    else:
        parts.append('<p>This investigation stopped before its gathering finished. A gathering is not resumed: ask the question again '
                     '(its searches are made, and paid, again).</p>')
    log = runs.log(name)
    if log and state != "report":
        parts.append(f"<h2>Last lines</h2>\n<pre>{e(log)}</pre>")
    return _page(runs.question(name), "\n".join(parts), 15 if state == "running" else 0)


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "groundswell", ""

    def log_message(self, *a):              # the terminal stays for the address and for errors
        pass

    def send(self, code: int, body: bytes = b"", kind: str = "text/html; charset=utf-8", extra: Optional[Dict[str, str]] = None):
        self.send_response(code)
        for k, v in {**HEADERS, "Content-Type": kind, "Content-Length": str(len(body)), **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def refuse(self, why: str, code: int = 403):
        self.send(code, _page("Groundswell", f"<h1>Groundswell</h1><p>{html.escape(why)}</p>"))

    def allowed(self) -> bool:
        """This machine as the Host, and the cookie this server gave."""
        s = self.server
        if self.headers.get("Host") not in s.hosts:
            self.refuse("This page answers only on this machine's own address.")
            return False
        cookies = dict(p.strip().split("=", 1) for p in (self.headers.get("Cookie") or "").split(";") if "=" in p)
        if not secrets.compare_digest(cookies.get(s.cookie, ""), s.session):
            self.refuse("Open the address that `groundswell ui` printed in the terminal: it lets this browser in. It works once; start the command again for a new one.")
            return False
        return True

    def do_GET(self):
        s, url = self.server, urlsplit(self.path)
        code = (parse_qs(url.query).get("code") or [""])[0]
        if url.path == "/" and code:        # the printed address: once, exchanged for the cookie and an address without the code
            if self.headers.get("Host") not in s.hosts or not s.code or not secrets.compare_digest(code, s.code):
                return self.refuse("This code was already used, or is not this server's. Start `groundswell ui` again for a new address.")
            s.code = ""
            return self.send(303, extra={"Location": "/", "Set-Cookie": f"{s.cookie}={s.session}; HttpOnly; SameSite=Strict; Path=/; Max-Age=604800"})
        if not self.allowed():
            return
        m = re.fullmatch(r"/run/([^/]+)(/report)?", url.path)
        if url.path == "/":
            return self.send(200, index(s.runs))
        if m and s.runs.path(m.group(1)):
            if not m.group(2):
                return self.send(200, run_page(s.runs, m.group(1)))
            try:
                with open(os.path.join(s.runs.path(m.group(1)), "report.html"), "rb") as fh:
                    return self.send(200, fh.read())
            except OSError:
                pass
        self.refuse("There is no such page.", 404)

    def do_POST(self):
        s, url = self.server, urlsplit(self.path)
        if not self.allowed():
            return
        if self.headers.get("Origin") not in s.origins:
            return self.refuse("This request did not come from this page.")
        try:
            form = parse_qs(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 20000)).decode("utf-8", "replace"))
        except ValueError:
            form = {}
        m = re.fullmatch(r"/(resume|stop)/([^/]+)", url.path)
        if m and m.group(1) == "stop" and s.runs.path(m.group(2)):
            s.runs.stop(m.group(2))
            return self.send(303, extra={"Location": "/run/" + m.group(2)})
        with s.starting:                    # two clicks, or two tabs: the second finds the first one's run
            if s.runs.running():
                return self.refuse("An investigation is running: one runs at a time.", 409)
            if url.path == "/start":
                question = " ".join((form.get("question") or [""])[0].split())[:600]
                if not question:
                    return self.refuse("Write a question first.", 400)
                return self.send(303, extra={"Location": "/run/" + s.runs.start(question)})
            if m and m.group(1) == "resume" and s.runs.path(m.group(2)) and (s.runs.state(m.group(2)) == "gathered" or s.runs.lacking(m.group(2))):
                asked = s.runs.record(m.group(2)).get("question") or s.runs.question(m.group(2))     # as the gathering has it, letter for letter
                return self.send(303, extra={"Location": "/run/" + s.runs.start(str(asked), m.group(2))})
        self.refuse("There is no such page.", 404)


def server(root: str, options: List[str], port: int = 8600, spawn: Callable = subprocess.Popen) -> ThreadingHTTPServer:
    s = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    port = s.server_address[1]
    s.runs, s.code, s.session = Runs(root, options, spawn), secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    s.cookie, s.starting = f"groundswell{port}", threading.Lock()      # a page on another port has its own cookie
    s.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    s.origins = {f"http://{h}" for h in s.hosts}
    s.address = f"http://127.0.0.1:{port}/?code={s.code}"
    return s


def main(root: str, options: List[str], port: int = 8600) -> int:
    try:
        s = server(root, options, port)
    except OSError as e:
        print(f"not starting: port {port} on this machine is in use ({e.strerror}); give another with --port", file=sys.stderr)
        return 1
    signal.signal(signal.SIGINT, signal.default_int_handler)       # also when started where Ctrl-C was turned off: a run it starts must be stoppable
    print(f"Open this address in your browser (it works once, for this browser):\n\n  {s.address}\n\nInvestigations are kept in {s.runs.root}. Ctrl-C stops the page.", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    if s.runs.running():
        print(f"the investigation {s.runs.running()} goes on without the page; its folder and log are in {s.runs.root}", flush=True)
    return 0

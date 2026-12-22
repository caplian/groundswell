"""The quotes behind a report, put where the reader is. After the writer: report.md gets a last section with the quote and the
address of every fact it cites, and report.html is the same report as one page with each [C12] a link to its quote.
No model is asked. The text above the new section is the writer's own, byte for byte; a second call replaces the section."""
from __future__ import annotations

import html
import json
import os
import re
from typing import Dict, List

HEAD = "## Quotes"
NOTE = ("A program wrote this report and it can be wrong. Each quote below is copied from the page at its address: "
        "read a sentence against the quotes it cites before relying on it.")
TOP = "A program wrote this report and it can be wrong. Read a sentence against the quotes it cites, at the end, before relying on it."
REFS = re.compile(r"\[(C\d+(?:, C\d+)*)\]")          # only a number in square brackets is a fact: "PMC10905009" is not
_num = lambda i: int(i[1:])
_flat = lambda t: " ".join(str(t or "").split())
_web = lambda u: str(u or "").startswith(("http://", "https://"))


def cited(text: str) -> List[str]:
    """The facts a report cites, in the order of their numbers."""
    return sorted({i for group in REFS.findall(text) for i in group.split(", ")}, key=_num)


def body(text: str) -> str:
    """The report as the writer left it: without the section this module adds."""
    return text.split("\n" + HEAD + "\n", 1)[0].rstrip("\n") + "\n"


def section(text: str, by: Dict[str, dict]) -> str:
    """The last section: one line a cited fact, its quote and the address of its page."""
    lines = []
    for i in cited(text):
        fact = by.get(i) or {}
        quote, url = _flat(fact.get("quote")), _flat(fact.get("url"))
        quote = quote.replace("<", "&lt;").replace("![", "!\\[")      # where the report is shown as Markdown, a quote is words: no tag, no image
        lines.append(f"- **{i}** " + (f"\u201c{quote}\u201d" if quote else "(no quote was stored for this fact)") + (f" <{url}>" if _web(url) else ""))
    return f"{HEAD}\n\n*{NOTE}*\n\n" + "\n".join(lines) + "\n"


def with_quotes(text: str, by: Dict[str, dict]) -> str:
    text = body(text)
    return text + "\n" + section(text, by)


# ---- the same report as one page

STYLE = """
:root{color-scheme:light dark}
body{margin:0;font:17px/1.6 Georgia,'Times New Roman',serif;background:#fbfaf7;color:#1c1b19}
main{max-width:44rem;margin:0 auto;padding:2.5rem 1.25rem 6rem}
h1{font-size:1.7rem;line-height:1.25;margin:0 0 .4rem}
h2{font-size:1.15rem;margin:2.4rem 0 .6rem;padding-top:.9rem;border-top:1px solid #d9d5cc;font-family:system-ui,sans-serif}
p{margin:0 0 1rem}
ul{padding-left:1.2rem;margin:0 0 1rem}
li{margin:0 0 .5rem}
.note{color:#6b665c;font-size:.9rem}
a{color:#1f4f8f;overflow-wrap:anywhere}
a.c{font:600 .72rem system-ui,sans-serif;text-decoration:none;vertical-align:.25em;padding:0 .15em}
.q{margin:0 0 .9rem;padding:.55rem .8rem;border-left:3px solid #d9d5cc;font-size:.95rem;scroll-margin-top:1rem}
.q b{font:600 .8rem system-ui,sans-serif;margin-right:.4rem}
.q:target{border-left-color:#c2410c;background:#fff3e6}
.q .at{display:block;font:.8rem system-ui,sans-serif;margin-top:.25rem}
@media (prefers-color-scheme:dark){
body{background:#171614;color:#e8e4dc}h2{border-top-color:#3a372f}.note{color:#a39d90}a{color:#8db7f0}
.q{border-left-color:#3a372f}.q:target{border-left-color:#fb923c;background:#2b2118}}
"""


def _inline(text: str) -> str:
    """One line of the report as HTML: everything escaped first; then bold, page addresses and fact numbers become elements."""
    parts = re.split(r"&lt;(https?://[^\s<>\"]+?)&gt;", html.escape(text, quote=True))      # text, address, text, address, ...
    for k, t in enumerate(parts):
        if k % 2:
            parts[k] = f'<a href="{t}" rel="noopener noreferrer">{_host(t)}</a>'
        else:
            t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            parts[k] = REFS.sub(lambda m: " ".join(f'<a class="c" href="#{i}">{i}</a>' for i in m.group(1).split(", ")), t)
    return "".join(parts)


def _host(escaped_url: str) -> str:
    return re.sub(r"^www\.", "", escaped_url.split("/")[2]) if escaped_url.count("/") >= 2 else escaped_url


def page(text: str, by: Dict[str, dict]) -> str:
    """report.html: the writer's report, then the quotes, each under the id of its fact. No script, nothing loaded from outside."""
    text, out, title = body(text), [], ""
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        if block.startswith("# "):
            title = block[2:].strip()
            out.append(f"<h1>{_inline(title)}</h1>\n<p class=\"note\">{html.escape(TOP)}</p>")       # the page says it before anything else
        elif block.startswith("## "):
            out.append(f"<h2>{_inline(lines[0][3:].strip())}</h2>")
            if len(lines) > 1:
                out.append(_block(lines[1:]))
        else:
            out.append(_block(lines))
    out.append(f"<h2>{html.escape(HEAD[3:])}</h2>\n<p class=\"note\">{html.escape(NOTE)}</p>")
    for i in cited(text):
        fact = by.get(i) or {}
        quote, url, name = _flat(fact.get("quote")), _flat(fact.get("url")), _flat(fact.get("title"))
        at = (f'<span class="at"><a href="{html.escape(url, quote=True)}" rel="noopener noreferrer">{html.escape(name or url)}</a></span>' if _web(url)
              else f'<span class="at">{html.escape(name)}</span>' if name else "")
        out.append(f'<div class="q" id="{i}"><b>{i}</b>' + (f"\u201c{html.escape(quote)}\u201d" if quote else "(no quote was stored for this fact)") + at + "</div>")
    return ("<!doctype html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            "<meta name=\"referrer\" content=\"no-referrer\">\n"
            f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n" + "\n".join(out) + "\n</main>\n</body>\n</html>\n")


def _block(lines: List[str]) -> str:
    if all(x.startswith("- ") for x in lines):
        return "<ul>\n" + "\n".join(f"<li>{_inline(x[2:])}</li>" for x in lines) + "\n</ul>"
    t = " ".join(lines)
    if len(t) > 2 and t.startswith("*") and t.endswith("*") and not t.startswith("**"):
        return f'<p class="note">{_inline(t[1:-1])}</p>'
    return f"<p>{_inline(t)}</p>"


def add(report_md: str, gather_json: str) -> int:
    """Adds the quotes to the report at `report_md` and writes report.html beside it; the number of facts cited."""
    with open(gather_json, encoding="utf-8") as fh:
        by = {c["id"]: c for c in json.load(fh).get("ledger") or [] if isinstance(c, dict) and c.get("id")}
    with open(report_md, encoding="utf-8") as fh:
        text = fh.read()
    with open(report_md, "w", encoding="utf-8") as fh:
        fh.write(with_quotes(text, by))
    with open(os.path.join(os.path.dirname(report_md), "report.html"), "w", encoding="utf-8") as fh:
        fh.write(page(text, by))
    return len(cited(body(text)))

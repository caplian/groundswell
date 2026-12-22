"""The quotes behind a report, put where the reader is. After the writer: report.md gets a last section with the quote and the
address of every fact it cites, and report.html is the same report as one page: each [C12] shows its quote where the
reader is (under the pointer, or when reached with the keyboard) and leads to it; each quote leads back to the sentences
that cite it, and its address opens the page at the quoted words where the browser can. No model is asked. The text above the new section is the writer's own, byte for byte; a second call replaces the section."""
from __future__ import annotations

import base64
import html
import json
import os
import re
import urllib.parse
from typing import Dict, List

HEAD = "## Quotes"
NOTE = ("A program wrote this report and it can be wrong. Each quote below is copied from the page at its address: "
        "read a sentence against the quotes it cites before relying on it.")
TOP = "A program wrote this report and it can be wrong. Read a sentence against the quotes it cites, at the end, before relying on it."
REFS = re.compile(r"\[(C\d+(?:, C\d+)*)\]")          # only a number in square brackets is a fact: "PMC10905009" is not
_num = lambda i: int(i[1:])
_flat = lambda t: " ".join(str(t or "").split())
_web = lambda u: str(u or "").startswith(("http://", "https://"))


MARK = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><rect width="256" height="256" rx="56"/>'
        '<g transform="translate(128 128) scale(.86) translate(-128 -159)" fill="#fbfaf7"><mask id="m" maskUnits="userSpaceOnUse" x="-50" y="-50" width="400" height="500">'
        '<rect x="-50" y="-50" width="400" height="500" fill="#fff"/><path d="M128 90C128 98.4 104 126 104 150A24 12 0 0 0 152 150C152 126 128 98.4 128 90Z" '
        'fill="#000" stroke="#000" stroke-width="12" stroke-linejoin="round"/></mask><path fill-rule="evenodd" mask="url(#m)" d="M32 150A96 48 0 0 1 224 150L217.76 228H38.24Z'
        'M80 150A48 24 0 1 0 176 150A48 24 0 1 0 80 150ZM92 150A36 18 0 1 0 164 150A36 18 0 1 0 92 150ZM56 150A72 36 0 1 0 200 150A72 36 0 1 0 56 150Z'
        'M68 150A60 30 0 1 0 188 150A60 30 0 1 0 68 150ZM44 150A84 42 0 1 0 212 150A84 42 0 1 0 44 150Z"/>'
        '<path d="M128 90C128 98.4 104 126 104 150A24 12 0 0 0 152 150C152 126 128 98.4 128 90Z"/></g></svg>')       # the program's mark: a drop and its rings
ICON = "data:image/svg+xml;base64," + base64.b64encode(MARK.encode("ascii")).decode("ascii")       # in the page itself: nothing is fetched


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
.q .bk{margin-left:.8rem}
p,li{position:relative}
a.c{scroll-margin-top:7rem}
a.c:target{background:#ffd9a8;border-radius:2px}
.r .p{display:none;position:absolute;left:0;right:0;margin-top:1.6em;z-index:2;max-height:14em;overflow:auto;padding:.6rem .8rem;background:#fff;color:#1c1b19;
border:1px solid #d9d5cc;border-left:3px solid #c2410c;box-shadow:0 6px 18px rgba(0,0,0,.18);font:.92rem/1.5 Georgia,'Times New Roman',serif}
.r .p i{display:block;font:.78rem system-ui,sans-serif;color:#6b665c;margin-top:.3rem}
.r:hover .p,.r:focus-within .p{display:block}
@media (prefers-color-scheme:dark){
body{background:#171614;color:#e8e4dc}h2{border-top-color:#3a372f}.note{color:#a39d90}a{color:#8db7f0}
.q{border-left-color:#3a372f}.q:target{border-left-color:#fb923c;background:#2b2118}
a.c:target{background:#6b3d12}.r .p{background:#24211d;color:#e8e4dc;border-color:#3a372f;border-left-color:#fb923c}.r .p i{color:#a39d90}}
"""


def _ref(i: str, by: Dict[str, dict], seen: Dict[str, int]) -> str:
    """One [C12] in the text: a link to its quote, with the quote beside it for the pointer and the keyboard. Each place a fact is
    cited has its own id, so that the quote can lead back to it."""
    seen[i] = seen.get(i, 0) + 1
    fact = by.get(i) or {}
    quote, url = _flat(fact.get("quote")), _flat(fact.get("url"))
    link = f'<a class="c" id="at-{i}-{seen[i]}" href="#{i}">{i}</a>'
    if not quote:
        return link
    where = f"<i>{html.escape(_host(url))}</i>" if _web(url) else ""
    return f'<span class="r">{link}<span class="p">\u201c{html.escape(quote)}\u201d{where}</span></span>'


def at_words(url: str, quote: str, words: int = 6) -> str:
    """The page's address with the first words of the quote, as browsers read it to open a page at those words and mark them
    (a text fragment)."""
    first = " ".join(quote.split()[:words]).strip("\u201c\u201d\u2018\u2019\"'\u00ab\u00bb()[] ")      # the page's own words between them stay as they are
    if "#" in url or len(first.split()) < 3:
        return url
    return url + "#:~:text=" + urllib.parse.quote(first, safe="").replace("-", "%2D")


def _inline(text: str, by: Dict[str, dict] = None, seen: Dict[str, int] = None) -> str:
    """One line of the report as HTML: everything escaped first; then bold, page addresses and fact numbers become elements."""
    by, seen = by or {}, seen if seen is not None else {}
    parts = re.split(r"&lt;(https?://[^\s<>\"]+?)&gt;", html.escape(text, quote=True))      # text, address, text, address, ...
    for k, t in enumerate(parts):
        if k % 2:
            parts[k] = f'<a href="{t}" rel="noopener noreferrer">{_host(t)}</a>'
        else:
            t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            parts[k] = REFS.sub(lambda m: " ".join(_ref(i, by, seen) for i in m.group(1).split(", ")), t)
    return "".join(parts)


def _host(escaped_url: str) -> str:
    return re.sub(r"^www\.", "", escaped_url.split("/")[2]) if escaped_url.count("/") >= 2 else escaped_url


def page(text: str, by: Dict[str, dict]) -> str:
    """report.html: the writer's report, then the quotes, each under the id of its fact. No script, nothing loaded from outside."""
    text, out, title, seen = body(text), [], "", {}
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.split("\n")
        if block.startswith("# "):
            title = block[2:].strip()
            out.append(f"<h1>{_inline(title, by, seen)}</h1>\n<p class=\"note\">{html.escape(TOP)}</p>")       # the page says it before anything else
        elif block.startswith("## "):
            out.append(f"<h2>{_inline(lines[0][3:].strip(), by, seen)}</h2>")
            if len(lines) > 1:
                out.append(_block(lines[1:], by, seen))
        else:
            out.append(_block(lines, by, seen))
    out.append(f"<h2>{html.escape(HEAD[3:])}</h2>\n<p class=\"note\">{html.escape(NOTE)}</p>")
    for i in cited(text):
        fact = by.get(i) or {}
        quote, url, name = _flat(fact.get("quote")), _flat(fact.get("url")), _flat(fact.get("title"))
        back = " ".join(f'<a href="#at-{i}-{n}">{n}</a>' for n in range(1, seen.get(i, 0) + 1))
        back = f'<span class="bk">back to the text: {back}</span>' if back else ""
        at = (f'<span class="at"><a href="{html.escape(at_words(url, quote), quote=True)}" rel="noopener noreferrer">{html.escape(name or url)}</a>{back}</span>' if _web(url)
              else f'<span class="at">{html.escape(name)}{back}</span>' if name or back else "")
        out.append(f'<div class="q" id="{i}"><b>{i}</b>' + (f"\u201c{html.escape(quote)}\u201d" if quote else "(no quote was stored for this fact)") + at + "</div>")
    return ("<!doctype html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n"
            "<meta name=\"referrer\" content=\"no-referrer\">\n"
            f"<link rel=\"icon\" href=\"{ICON}\">\n"
            f"<title>{html.escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n<main>\n" + "\n".join(out) + "\n</main>\n</body>\n</html>\n")


def _block(lines: List[str], by: Dict[str, dict] = None, seen: Dict[str, int] = None) -> str:
    if all(x.startswith("- ") for x in lines):
        return "<ul>\n" + "\n".join(f"<li>{_inline(x[2:], by, seen)}</li>" for x in lines) + "\n</ul>"
    t = " ".join(lines)
    if len(t) > 2 and t.startswith("*") and t.endswith("*") and not t.startswith("**"):
        return f'<p class="note">{_inline(t[1:-1], by, seen)}</p>'
    return f"<p>{_inline(t, by, seen)}</p>"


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

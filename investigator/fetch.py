"""The live web, for pages and raw records: download behind a guard that connects only to public addresses, then
the page text the run reads (HTML, PDF, plain text).

The guard sits in the connection itself (`PublicOnlyBackend.connect_tcp`): every hop of every redirect resolves its
host, refuses unless every address is public, and connects to the address it checked, so a second lookup cannot
change the answer. TLS still names the host (SNI and certificate checks are on the host name)."""
from __future__ import annotations

import copy
import io
import ipaddress
import logging
import os
import re
import socket
import urllib.parse
from typing import Callable, Iterable, List, Optional, Tuple

import httpcore
import httpx
from bs4 import BeautifulSoup

from investigator.transport import TransportError
from investigator.types import Page, SearchHit

log = logging.getLogger(__name__)

SOFT_MAX_BYTES = 2_000_000          # a page's download budget
HARD_MAX_BYTES = 20_000_000         # a PDF cut by the soft budget is fetched again up to this; never more
MAX_REDIRECTS = 5
PAGE_TIMEOUT = 15
RAW_MAX_BYTES = 8_000_000
PAGE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/148.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Connection": "keep-alive",
}
RAW_UA = "Investigator/0.1 (self-hosted research tool)"
REDIRECTS = (301, 302, 303, 307, 308)


class Blocked(TransportError):
    """A host that resolves to an address that is not public (private, loopback, link-local, reserved...)."""

    def __init__(self, url: str, reason: str):
        super().__init__(url, None, reason)


class TooLarge(TransportError):
    def __init__(self, url: str, declared: int):
        super().__init__(url, None, f"declared size {declared:,} bytes is over the {HARD_MAX_BYTES:,}-byte ceiling")
        self.declared = declared


# ---------------------------------------------------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------------------------------------------------
NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public(addr: str) -> bool:
    """A global unicast address. IPv4-mapped, 6to4, Teredo and NAT64 addresses are judged by the IPv4 inside."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is None and ip in NAT64:                    # a NAT64 network turns it into the IPv4 inside
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast


def resolve(host: str, port: int) -> List[str]:
    return list(dict.fromkeys(ai[4][0] for ai in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))


class PublicOnlyBackend(httpcore.NetworkBackend):
    """Connects only to public addresses, and to exactly the address it checked."""

    def __init__(self, resolver: Callable[[str, int], List[str]] = resolve,
                 allowed: Callable[[str], bool] = is_public, inner: Optional[httpcore.NetworkBackend] = None):
        self.resolver, self.allowed = resolver, allowed
        self.inner = inner or httpcore.SyncBackend()

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            addrs = [host] if _is_literal(host) else self.resolver(host, port)
        except OSError as e:
            raise httpcore.ConnectError(f"cannot resolve {host}: {e}") from e
        bad = [a for a in addrs if not self.allowed(a)]
        if not addrs or bad:
            raise Blocked(host, f"not a public address: {host} -> {', '.join(bad or ['nothing'])}")
        last: Optional[Exception] = None
        for addr in addrs:                       # every one already checked public; the next when one is down
            try:
                return self.inner.connect_tcp(addr, port, timeout=timeout, local_address=local_address,
                                              socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as e:
                last = e
        raise last

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise Blocked(path, "unix sockets are never used")

    def sleep(self, seconds: float) -> None:
        self.inner.sleep(seconds)


def _is_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]").split("%", 1)[0])
        return True
    except ValueError:
        return False


class _Shared(httpx.BaseTransport):
    """The run's one transport, lent to a client: the client closes what it was given when its page is done, and
    closing the shared pool would cut the pages other threads are still reading."""

    def __init__(self, transport: httpx.BaseTransport):
        self.transport = transport

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self.transport.handle_request(request)


class GuardedTransport(httpx.HTTPTransport):
    """httpx's transport with the connection pool built on `PublicOnlyBackend`. No proxies from the environment."""

    def __init__(self, backend: Optional[httpcore.NetworkBackend] = None):
        super().__init__(trust_env=False)
        ssl_context = self._pool._ssl_context
        self._pool = httpcore.ConnectionPool(ssl_context=ssl_context, network_backend=backend or PublicOnlyBackend(),
                                             max_connections=100, max_keepalive_connections=20, keepalive_expiry=5.0,
                                             http1=True, http2=False)


# ---------------------------------------------------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------------------------------------------------
class Response:
    """One finished download: what the text extraction reads."""

    def __init__(self, status: int, headers: httpx.Headers, body: bytes, url: str, truncated: bool = False,
                 declared: Optional[int] = None, encoding: Optional[str] = None):
        self.status, self.headers, self.body, self.url = status, headers, body, url
        self.truncated, self.declared, self.encoding = truncated, declared, encoding

    @property
    def text(self) -> str:
        return self.body.decode(self.encoding or "utf-8", errors="replace")


def download(url: str, headers: dict, timeout: float, cap: int, transport: httpx.BaseTransport) -> Response:
    """GET with redirects followed by hand (each hop a fresh request without cookies, through the guard) and the
    decoded body cut at `cap`."""
    cap = min(cap, HARD_MAX_BYTES)
    current = url
    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=False, transport=_Shared(transport),
                      trust_env=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            client.cookies.clear()
            with client.stream("GET", current) as r:
                if r.status_code in REDIRECTS:
                    loc = r.headers.get("location")
                    if not loc:
                        return Response(r.status_code, r.headers, b"", str(r.url), encoding=r.encoding)
                    current = urllib.parse.urljoin(str(r.url), loc)
                    continue
                enc = (r.headers.get("content-encoding") or "").strip().lower()
                raw_len = r.headers.get("content-length") or ""
                declared = int(raw_len) if raw_len.isdigit() else None
                if (not enc or enc == "identity") and declared is not None and declared > HARD_MAX_BYTES:
                    raise TooLarge(current, declared)
                chunks, read, truncated = [], 0, False
                for chunk in r.iter_bytes():
                    read += len(chunk)
                    if read > cap:
                        keep = cap - (read - len(chunk))
                        if keep > 0:
                            chunks.append(chunk[:keep])
                        truncated = True
                        break
                    chunks.append(chunk)
                return Response(r.status_code, r.headers, b"".join(chunks), str(r.url), truncated, declared,
                                r.encoding)
    raise httpx.RequestError("Too many redirects", request=httpx.Request("GET", current))


# ---------------------------------------------------------------------------------------------------------------------
# Page text
# ---------------------------------------------------------------------------------------------------------------------
def is_pdf(url: str, resp: Response) -> bool:
    return "application/pdf" in resp.headers.get("Content-Type", "").lower() or url.lower().endswith(".pdf")


def pdf_text(body: bytes, url: str = "") -> str:
    """Layout-mode text with a "[Page n]" line before each page that has text; plain pdfminer text when that gives
    nothing (a file the layout reader cannot open)."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(body))
        pages = []
        for n, page in enumerate(reader.pages, 1):
            try:
                try:
                    text = page.extract_text(extraction_mode="layout") or ""
                except TypeError:
                    text = page.extract_text() or ""
            except Exception as e:
                log.warning("pdf page %d of %s: %s", n, url, e)
                text = ""
            if text.strip():
                pages.append(f"[Page {n}]\n{text.strip()}")
        if pages:
            return "\n\n".join(pages)
    except Exception as e:
        log.warning("pdf %s: %s", url, e)
    try:
        from pdfminer.high_level import extract_text
        text = extract_text(io.BytesIO(body)) or ""
        if text.strip():
            return text
    except Exception as e:
        log.warning("pdf (second reader) %s: %s", url, e)
    return ""


def pdf_plain_pages(body: bytes, url: str = "") -> Tuple[Tuple[int, str], ...]:
    """Plain-mode text per page number (pages with text only): quote checks only, never shown to the model."""
    from pypdf import PdfReader
    out = []
    try:
        reader = PdfReader(io.BytesIO(body))
        for n, page in enumerate(reader.pages, 1):
            try:
                text = page.extract_text() or ""
            except Exception as e:
                log.warning("pdf plain page %d of %s: %s", n, url, e)
                text = ""
            if text.strip():
                out.append((n, text))
    except Exception as e:
        log.warning("pdf plain %s: %s", url, e)
    return tuple(out)


NOISE = ('script, style, noscript, template, nav, footer, aside, [role="navigation"], [role="banner"], '
         '[role="contentinfo"]')
CONTENT_CLASS = re.compile("content|main|body|article|post|entry|text", re.I)
THIN_CHARS = 600
CHALLENGE_TITLES = {"client challenge", "just a moment", "security verification", "verify you are human"}
CHALLENGE_TEXT = re.compile(r"required part of this site|verify (?:that )?you are human|checking your browser|"
                            r"enable javascript|security verification|performing security", re.I)
CHALLENGE_ERROR = ("Page access challenge: article content was not retrieved. Try private_browser or another "
                   "authoritative source; do not treat the challenge page as evidence.")


def html_text(html: str) -> Tuple[str, str, str]:
    """(title, main text, error). The main text: the page's <main> (or its one substantial <article>), else its
    articles, else blocks whose class says content; nested matches once; body text when that is thin."""
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("title")
    title = tag.get_text(strip=True) if tag else ""
    doc = copy.copy(soup)
    for noise in doc.select(NOISE):
        noise.extract()
    main = doc.find("main") or doc.find(attrs={"role": "main"})
    articles = main.find_all("article") if main else doc.find_all("article")
    if main and len(articles) == 1 and len(articles[0].get_text(strip=True)) >= 200:
        areas = articles
    else:
        areas = [main] if main else articles
    if not areas:
        areas = doc.find_all(["section", "div"], class_=CONTENT_CLASS)
    ids = {id(a) for a in areas}
    areas = [a for a in areas if not any(id(p) in ids for p in a.parents)]
    text = "".join(a.get_text(separator=" ", strip=True) + " " for a in areas)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) < THIN_CHARS and not main:
        body = doc.find("body")
        if body:
            body = copy.copy(body)
            for noise in body.find_all(["script", "style", "noscript", "template", "nav", "header", "footer", "aside"]):
                noise.extract()
            body_text = re.sub(r"\s+", " ", body.get_text(separator=" ", strip=True)).strip()
            if len(body_text) > len(text):
                text = body_text
    if (title.strip().lower().rstrip(".!") in CHALLENGE_TITLES and len(text) < 2000
            and CHALLENGE_TEXT.search(text)):
        return title, "", CHALLENGE_ERROR
    return title, text, ""


def page_from(url: str, resp: Response, pdf_alt: bool = True) -> Page:
    """The page a run reads from one finished download. `pdf_alt`: add plain per-page PDF text."""
    if resp.status == 429:
        return Page(url=url, success=False, error=f"Rate limit hit for {url} (attempt 0)")
    if resp.status >= 400:
        return Page(url=url, success=False, error=f"HTTP {resp.status}: HTTP {resp.status} for {resp.url}")
    ctype = resp.headers.get("Content-Type", "").lower()
    if is_pdf(url, resp):
        if resp.truncated:
            return Page(url=url, success=False, error=f"TooLarge: PDF body exceeded the fetch budget")
        text = pdf_text(resp.body, url)
        alt = pdf_plain_pages(resp.body, url) if text and pdf_alt else ()
        text = text.strip()
        return Page(url=url, success=bool(text), content=text, title=os.path.basename(url),
                    error="" if text else "Failed to extract PDF text", alt_pages=alt)
    path = url.lower().split("?", 1)[0].split("#", 1)[0]
    is_html = "html" in ctype
    textlike = ctype.startswith("text/") or "json" in ctype or "xml" in ctype or \
        path.endswith((".md", ".markdown", ".txt", ".text", ".json", ".jsonl"))
    if not is_html and textlike:
        text = (resp.text or "").strip()
        return Page(url=url, success=bool(text), content=text, title=os.path.basename(path) or url,
                    error="" if text else "Empty response body")
    try:
        title, text, error = html_text(resp.text)
    except Exception as e:
        return Page(url=url, success=False, error=f"ParseError: {e}")
    if error:
        return Page(url=url, success=False, title=title, error=error)
    return Page(url=url, success=bool(text), content=text, title=title)


# ---------------------------------------------------------------------------------------------------------------------
# The live web door: Transport.fetch and Transport.get (search is search.py's)
# ---------------------------------------------------------------------------------------------------------------------
class LiveWeb:
    """`fetch` reads a page as the run's reader sees it; `get` returns a record's raw bytes (APIs, filings).
    `sec_contact`: appended to the User-Agent for SEC hosts, which refuse clients without one. `searcher`: the run's
    search (search.Searxng, local, so not behind the public-address guard); `search` and `last_search` are its own."""

    def __init__(self, sec_contact: str = "", backend: Optional[httpcore.NetworkBackend] = None,
                 pdf_alt: bool = True, timeout: float = PAGE_TIMEOUT, searcher=None):
        self.sec_contact, self.pdf_alt, self.timeout = sec_contact.strip(), pdf_alt, timeout
        self.transport = GuardedTransport(backend)
        self.searcher = searcher

    def search(self, query: str, count: int = 10) -> List[SearchHit]:
        if self.searcher is None:
            raise TransportError(query, None, "no searcher configured")
        return self.searcher.search(query, count)

    @property
    def has_official(self) -> bool:
        return bool(getattr(self.searcher, "has_official", False))

    def official(self, query: str, hosts, count: int = 8) -> List[Page]:
        return self.searcher.official(query, hosts, count)

    @property
    def has_copy(self) -> bool:
        return bool(getattr(self.searcher, "has_copy", False))

    def copy(self, url: str) -> Page:
        return self.searcher.copy(url)

    def health(self):
        """The search note's view of the run's search (None without a searcher)."""
        return self.searcher.health.note_health() if self.searcher is not None else None

    def search_health(self):
        """The run record's view of the run's search."""
        if self.searcher is None:
            return None
        settings = getattr(self.searcher, "settings", None)
        return {**self.searcher.health.summary(), **({"settings": settings()} if settings else {})}

    @property
    def last_search(self) -> dict:
        return getattr(self.searcher, "last_search", {}) if self.searcher is not None else {}

    def fetch(self, url: str) -> Page:
        try:
            resp = download(url, PAGE_HEADERS, self.timeout, SOFT_MAX_BYTES, self.transport)
            if is_pdf(url, resp) and resp.truncated and (resp.declared is None or resp.declared <= HARD_MAX_BYTES):
                try:
                    resp = download(url, PAGE_HEADERS, self.timeout, HARD_MAX_BYTES, self.transport)
                except TooLarge as e:
                    return Page(url=url, success=False, error=f"TooLarge: {e.reason}")
                except (httpx.HTTPError, TransportError) as e:
                    log.warning("full-budget PDF read of %s: %s", url, e)
        except TooLarge as e:
            return Page(url=url, success=False, error=f"TooLarge: {e.reason}")
        except Blocked as e:
            return Page(url=url, success=False, error=f"Blocked: {e.reason}")
        except httpx.RequestError as e:
            return Page(url=url, success=False, error=f"NetworkError: {e}")
        except httpcore.ConnectError as e:
            return Page(url=url, success=False, error=f"NetworkError: {e}")
        return page_from(url, resp, self.pdf_alt)

    def user_agent(self, url: str) -> str:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        if self.sec_contact and (host == "sec.gov" or host.endswith(".sec.gov")):
            return f"{RAW_UA} {self.sec_contact}"
        return RAW_UA

    def get(self, url: str, timeout: float = 25, max_bytes: int = RAW_MAX_BYTES) -> bytes:
        headers = {"User-Agent": self.user_agent(url), "Accept-Encoding": "identity", "Accept": "*/*"}
        try:
            resp = download(url, headers, timeout, max_bytes, self.transport)
        except TransportError:
            raise
        except (httpx.HTTPError, httpcore.ConnectError) as e:
            raise TransportError(url, None, f"{type(e).__name__}: {e}") from e
        if resp.status >= 300:
            raise TransportError(url, resp.status, f"HTTP {resp.status}")
        return resp.body

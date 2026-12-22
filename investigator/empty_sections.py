"""Sections with no claim of their own (own == [])."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from investigator.analysis_rules import _GENERIC_NAMES
from investigator.names import _LEGAL_FORMS, _norm

RECORDS_ITEM = re.compile(r"Official records? (?:on|of)\b")
_RECORDS_TARGET = re.compile(r"Official records? (?:on|of)\s+(?:the\s+)?([^:]+)")
_NAME_DESCRIPTORS = {"international", "national", "association", "global", "technologies", "technology", "systems",
                     "services", "listing", "record", "records", "private", "public"}
NOT_INVESTIGATED = ("**Not investigated.** The time budget ran out before this sub-question was reached; it is a gap, "
                    "not a finding.")
NOT_FOUND = "**Not found.** No verified claim answers this sub-question from the sources reached."
# claims were found for the question, but none about the matter of the request
BEYOND = "Nothing about the matter itself was found; what the sources say more generally is under Background."
ASIDE = "Nothing about the matter itself was found."
BORROWED_ROWS_MAX = 20


def record_target(subq: str) -> str:
    """The organisation a records lead is about ("Official records on X: ..." -> "X"; "... listing of X." -> "X")."""
    m = _RECORDS_TARGET.search(subq or "")
    if not m:
        return ""
    name = m.group(1).strip()
    listed = re.search(r"\blisting of\s+(?:the\s+)?(.+)$", name, re.I)
    return (listed.group(1) if listed else name).strip().rstrip(".").strip()


def names_target(claim, name: str, parties=(), unnamed: bool = True) -> bool:
    """The claim or its subject names the organisation: every distinctive word of its name (before the first comma,
    without a bracketed part; legal forms, generic words and the case's own parties' words left out unless nothing
    else is left). `unnamed`: the answer when the name has no distinctive word at all."""
    toks = [w for w in _norm(re.sub(r"\([^)]*\)", " ", str(name or "")).split(",")[0]).split()
            if len(w) > 1 and w not in _LEGAL_FORMS and w not in _GENERIC_NAMES and w not in _NAME_DESCRIPTORS]
    party = {w for p in parties or () for w in _norm(p).split()}
    toks = [w for w in toks if w not in party] or toks
    if not toks:
        return unnamed
    words = set(_norm(f"{claim.claim} {claim.subject}").split())
    return all(w in words for w in toks)


def short_name(name: str) -> str:
    """The words a claim is matched on, as written: no bracketed part, nothing after the first comma, no legal form
    as names_target does ("Megaspeed (Thailand) Co., Ltd." -> "Megaspeed")."""
    words = re.sub(r"\([^)]*\)", " ", str(name or "")).split(",")[0].split()
    kept = [w for w in words if _norm(w) and _norm(w) not in _LEGAL_FORMS and _norm(w) not in _GENERIC_NAMES and _norm(w) not in _NAME_DESCRIPTORS]
    return " ".join(kept) or str(name or "").strip()


def records_open_line(subq: str, named: list) -> str:
    head, _, rest = (subq or "").partition(":")
    line = f"- **{head.strip()}:** not read before the time budget ran out"
    if rest.strip():
        line += f"; still to check: {rest.strip().rstrip('.')}"
    if named:
        line += "; named in " + ", ".join(f"[{c.id}]" for c in named[:5])
    return line + "."


def add_open_leads(text: str, lines: List[str]) -> str:
    """The lines appended to the "## Open leads" section (a new section at the end when there is none)."""
    if not lines:
        return text
    m = re.search(r"^## Open leads[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return text.rstrip() + "\n\n## Open leads for a human reporter\n\n" + "\n".join(lines)
    body = m.group(1).rstrip()
    bullets = re.findall(r"^([*-])(\s+)", body, re.M)
    if bullets:                       # one list: the lines take the bullet the section's own items use
        mark = "".join(bullets[-1])
        lines = [mark + ln[2:] if ln.startswith("- ") else ln for ln in lines]
    return text[:m.start(1)] + (body + "\n" if body else "\n") + "\n".join(lines) + "\n\n" + text[m.end(1):].lstrip("\n")


def label(idx: int, premise: bool, n_base: int) -> str:
    """How the report names scope item idx ("where established")."""
    if premise and idx == 0:
        return "Premise check"
    if idx < n_base:
        return f"section {idx + (0 if premise else 1)}"
    return "the leads"


@dataclass
class Empty:
    kind: str                       # "records_open" | "records_not_found" | "not_investigated" | "not_found" | "borrowed"
    text: str = ""                  # the section body ("" for records_open and, until written, for borrowed)
    open_line: str = ""             # records_open: the Open-leads line
    borrowed: list = field(default_factory=list)
    why: str = ""                   # borrowed: the line above the summary


def decide(idx: int, subq: str, case: list, reached: set, n_base: int, parties=(), aside: bool = False, beyond: bool = False) -> Empty:
    """The case of a section with no claim of its own. `case`: the ledger's case claims (with `also`).
    `aside`: claims were found for it and set aside as beside the matter, so it never reads as if none were; `beyond`:
    some of them are printed under Background."""
    borrowed = [c for c in case if idx in (c.also or [])]
    if idx >= n_base and RECORDS_ITEM.match(subq):
        borrowed = [c for c in borrowed if names_target(c, record_target(subq), parties)]
        if idx not in reached:
            named = borrowed + [c for c in case if c not in borrowed and names_target(c, record_target(subq), parties)]
            return Empty("records_open", open_line=records_open_line(subq, named))
    if not borrowed:
        return Empty("not_investigated", NOT_INVESTIGATED) if idx not in reached else Empty("not_found", (BEYOND if beyond else ASIDE) if aside else NOT_FOUND)
    why = ("Not searched directly (the time budget ran out)" if idx not in reached
           else "Searched, but nothing about the matter itself was found" if aside
           else "Searched, but no claim of its own was found")
    if idx >= n_base and RECORDS_ITEM.match(subq):
        none = ASIDE if aside else "**Not found.** The records read for this lead gave no claim of their own."
        return Empty("records_not_found", f"*{why}.*\n\n{none} Claims about it established elsewhere in this report: "
                     + ", ".join(f"[{c.id}]" for c in borrowed[:BORROWED_ROWS_MAX]) + ".", borrowed=borrowed, why=why)
    return Empty("borrowed", borrowed=borrowed, why=why)


def borrowed_rows(borrowed: list, premise: bool, n_base: int, claim_text) -> str:
    """The rows the borrowed summary is written from: id | subject | status (attribution) | where established |
    claim."""
    return "\n".join(f"{c.id} | {c.subject or '-'} | {c.status}{f' ({c.attribution})' if c.attribution else ''}"
                     f" | {label(c.subq, premise, n_base)} | {claim_text(c)}" for c in borrowed[:BORROWED_ROWS_MAX])


def heading_line(why: str) -> str:
    return f"*{why}; from evidence established elsewhere in this report.*"


def subject_words(subject: str) -> set:
    """The distinctive words of a claim's subject (no bracketed part, legal forms, generic words or descriptors)."""
    return {w for w in _norm(re.sub(r"\([^)]*\)", " ", subject or "")).split()
            if len(w) > 2 and w not in _LEGAL_FORMS and w not in _GENERIC_NAMES and w not in _NAME_DESCRIPTORS}


def open_leads_with(cross_text: str, lines: List[str]) -> str:
    """The cross part with the unread records leads' lines in its Open leads ("None found." taken out first: it would contradict them)."""
    if not lines:
        return cross_text
    if cross_text:
        cross_text = re.sub(r"(^## Open leads[^\n]*\n\n)None found\.(?:\n|\Z)", r"\1", cross_text, flags=re.M)
    return add_open_leads(cross_text, lines)

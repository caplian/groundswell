"""One report section by the structured writer: prompt -> JSON -> data validators -> (retry with reasons) -> render -> code wording (render_rules) -> detectors -> after the last retry."""
from __future__ import annotations

import dataclasses
import json
from typing import Dict, List, Optional

from investigator import render as rd, sentences as sx, verify as vf
from investigator import structured as st
from investigator.io014 import Claim
from investigator.ledger_view import ledger_text

RETRY_KEYS = vf.RETRY_KEYS


@dataclasses.dataclass
class Budget:
    """Retries left for the whole run (the per-section cap is apart)."""
    run_retries: int = 30


@dataclasses.dataclass
class SectionResult:
    text: str
    attempts: List[dict]
    withdrawn: List[dict]
    fallback_edits: Dict[str, list]
    render_edits: Dict[str, list]


def _detect(text: str, claims: Dict[str, Claim], day) -> Dict[str, list]:
    out, ch = rd.final_pass(text, claims, day)
    return {k: v for k, v in ch.items() if v and k in RETRY_KEYS}


def _item_text(item) -> str:
    """A detector's change entry as readable text (entries are strings, or tuples whose first string is the sentence)."""
    if isinstance(item, (list, tuple)):
        item = next((x for x in item if isinstance(x, str)), " ".join(map(str, item)))
    return str(item).replace("\n", " ")[:200]


def _feedback(problems: List[st.Problem]) -> str:
    lines = [f'- [{p.check}] {p.reason}' + (f': "{p.sentence[:160]}"' if p.sentence else "") for p in problems[:12]]
    return ("Your reply has these problems. Return the whole JSON again with them fixed, and change nothing else:\n"
            + "\n".join(lines))


def write_section(client, heading: str, subq: str, own: List[Claim], claims: Dict[str, Claim], day=None,
                  language: str = "the language of the request", max_retries: int = 2,
                  budget: Optional[Budget] = None, max_tokens: int = 4096) -> SectionResult:
    """heading: the section's markdown heading line; own: the section's claims; claims: the whole ledger by id.
    Pass one Budget per run. Model errors (HTTP, timeouts) are raised: the runner records the section as failed."""
    prompt = st.SECTION_PROMPT_JSON.format(subq=subq, ledger=ledger_text(own), language=language)
    return _write(client, "section", f"{heading}\n", prompt, [c.id for c in own], claims, day, max_retries,
                  budget or Budget(), max_tokens)


def write_borrowed(client, heading: str, subq: str, rows: str, borrowed: List[Claim], why_line: str,
                   claims: Dict[str, Claim], day=None, language: str = "the language of the request",
                   max_retries: int = 2, budget: Optional[Budget] = None, max_tokens: int = 1536) -> SectionResult:
    """A section with no claim of its own summarised from claims established elsewhere (empty_sections case
    "borrowed"): the same loop as write_section, the borrowed prompt (rows: empty_sections.borrowed_rows), the
    subject check as a retry reason, rendered under `why_line` with no Documented / Reported labels."""
    prompt = st.BORROWED_PROMPT_JSON.format(subq=subq, rows=rows, language=language)
    return _write(client, "borrowed", f"{heading}\n{why_line}\n\n", prompt, [c.id for c in borrowed], claims, day,
                  max_retries, budget or Budget(), max_tokens, labels=False, subject_check=True)


RETRY_ONLY = {"subject_swap", "order_not_in_claims"}       # retry reasons that never withdraw a sentence


def _write(client, kind: str, head: str, prompt: str, ids: List[str], claims: Dict[str, Claim], day, max_retries: int,
           budget: Budget, max_tokens: int, labels: bool = True, subject_check: bool = False) -> SectionResult:
    messages = [{"role": "user", "content": prompt}]
    attempts: List[dict] = []
    sentences: List[st.Sentence] = []
    problems: List[st.Problem] = []
    for attempt in range(max_retries + 1):
        reply = client.chat(kind, messages, schema=st.SECTION_SCHEMA, max_tokens=max_tokens)
        try:
            data = json.loads(reply)
        except ValueError:
            data = None
        cut = getattr(client, "last_finish", "") == "length"
        sentences, problems = st.parse(data) if data is not None else (
            [], [st.Problem(-1, "schema", "reply cut off at the length limit: write fewer, shorter sentences" if cut
                            else "not valid JSON")])
        sentences, kinds_set = st.settle_kinds(sentences, claims)
        problems += st.validate(sentences, ids, claims)
        if subject_check:
            problems += st.subject_problems(sentences, claims, ids)
        if not attempt:
            problems += st.order_problems(sentences, claims)
        rendered, render_edits = st.render_rules(head + st.render_section(sentences, claims, labels), claims, day)
        found = _detect(rendered, claims, day) if not problems else {}
        problems += [st.Problem(-1, k, f"the report check {k} would change this", _item_text(v[0])) for k, v in found.items()]
        attempts.append({"reply": reply, "problems": [dataclasses.asdict(p) for p in problems], "text": rendered,
                         "kinds_set": kinds_set, "finish": getattr(client, "last_finish", "")})
        if not problems or attempt == max_retries or budget.run_retries <= 0:
            break
        budget.run_retries -= 1
        messages = messages + [{"role": "assistant", "content": reply}, {"role": "user", "content": _feedback(problems)}]
    bad = {p.index for p in problems if p.index >= 0 and p.check not in RETRY_KEYS and p.check not in RETRY_ONLY
           and p.check != "schema"}
    withdrawn = [{"sentence": s.text, "reasons": [p.check for p in problems if p.index == i]}
                 for i, s in enumerate(sentences) if i in bad]
    kept = [s for i, s in enumerate(sentences) if i not in bad]
    raw = head + st.render_section(kept, claims, labels)
    text, render_edits = st.render_rules(raw, claims, day)
    fallback = _detect(text, claims, day)
    if fallback:
        text, _ = rd.final_pass(raw, claims, day)
    if withdrawn:
        text = text.rstrip("\n") + "\n\n" + (f"*{len(withdrawn)} sentence(s) withdrawn by the checks: "
                                             + "; ".join(sorted({r for w in withdrawn for r in w['reasons']})) + ".*\n")
    return SectionResult(text=text, attempts=attempts, withdrawn=withdrawn, fallback_edits=fallback,
                         render_edits={k: v for k, v in render_edits.items() if v})

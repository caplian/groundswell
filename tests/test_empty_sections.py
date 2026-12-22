"""Sections with no claim of their own: the deterministic cases on a synthetic ledger, and the borrowed summary by the
structured writer (no labels, its why line, only the given claims, the subject check retried but never withdrawn)."""
import dataclasses
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from investigator import empty_sections as ES
from sender_client import client_for
from investigator.section_writer import write_borrowed
from investigator.ledger_view import _claim_text
from test_section_writer import Stub
from test_structured import CLAIMS

DAY = datetime.date(2026, 3, 10)
C1 = dataclasses.replace(CLAIMS["C2"], id="C1", subject="Acme", claim="Acme closed the plant in Ohio.", subq=1, also=[2])
C2 = dataclasses.replace(CLAIMS["C2"], id="C2", subject="Beta Corp", claim="Beta Corp sued its auditor.", subq=1,
                         also=[2])
LEDGER = {"C1": C1, "C2": C2}
WHY = ES.heading_line("Searched, but no claim of its own was found")


def borrowed(stub):
    rows = ES.borrowed_rows([C1, C2], False, 3, _claim_text)
    client = client_for(stub)
    return write_borrowed(client, "## 3. Who decided?", "Who decided?", rows, [C1, C2], WHY, LEDGER, DAY)


def test_rows_carry_subject_status_and_place():
    assert ES.borrowed_rows([C1], False, 3, _claim_text).startswith("C1 | Acme | reported (Reuters) | section 2 | ")
    assert ES.label(0, True, 3) == "Premise check" and ES.label(5, True, 3) == "the leads"


def test_deterministic_cases():
    case = [C1, C2]
    assert ES.decide(2, "Who decided?", case, {2}, 3, []).kind == "borrowed"
    assert ES.decide(0, "Q", case, set(), 3, []).text == ES.NOT_INVESTIGATED
    assert ES.decide(0, "Q", case, {0}, 3, []).text == ES.NOT_FOUND
    lead = "Official records on Beta Corp: filings"
    case2 = [dataclasses.replace(C2, also=[3])]
    assert ES.decide(3, lead, case2, set(), 3, []).open_line.endswith("named in [C2].")
    assert ES.decide(3, lead, case2, {3}, 3, []).kind == "records_not_found"
    assert ES.decide(3, "Official records on Gamma: filings", case2, {3}, 3, []).kind == "not_found"   # filtered


def test_borrowed_summary_has_no_labels_and_its_why_line():
    r = borrowed(Stub({"sentences": [{"text": "Acme closed the plant in Ohio, Acme says.", "claims": ["C1"],
                                      "kind": "reported"}, {"text": "Who decided it stays unknown.", "claims": [], "kind": "gap"}]}))
    assert r.text.startswith("## 3. Who decided?\n" + WHY + "\n\n")
    assert "**Documented**" not in r.text and "**Reported or alleged**" not in r.text and "[C1]" in r.text
    assert r.attempts[0]["finish"] == "stop"                  # the server's finish reason, as the client reports it


def test_a_claim_not_given_is_refused():
    stub = Stub({"sentences": [{"text": "Acme paid a fine.", "claims": ["C9"], "kind": "reported"}]},
                {"sentences": [{"text": "Acme closed the plant in Ohio, Acme says.", "claims": ["C1"], "kind": "reported"}, {"text": "Who decided it stays unknown.", "claims": [], "kind": "gap"}]})
    r = borrowed(stub)
    assert len(r.attempts) == 2 and "[C9]" not in r.text


def test_subject_swap_is_retried_never_withdrawn():
    swap = {"sentences": [{"text": "Beta Corp closed the plant in Ohio.", "claims": ["C1"], "kind": "reported"}, {"text": "Who decided it stays unknown.", "claims": [], "kind": "gap"}]}
    r = borrowed(Stub(swap))
    assert [c for a in r.attempts for c in (p["check"] for p in a["problems"])].count("subject_swap") == 3
    assert not r.withdrawn and "Beta Corp closed the plant" in r.text
    assert "its own subject" in json.dumps(r.attempts[0]["problems"])
    ok = borrowed(Stub({"sentences": [{"text": "Acme closed the plant in Ohio, Beta Corp says nothing of it.",
                                       "claims": ["C1"], "kind": "reported"}, {"text": "Who decided it stays unknown.", "claims": [], "kind": "gap"}]}))
    assert not any(p["check"] == "subject_swap" for p in ok.attempts[0]["problems"])


def test_open_lines_take_the_sections_bullet():
    line = "- **Official records on Acme:** not read before the time budget ran out."
    star = "## Open leads for a human reporter\n\n*   Ask the regulator [C1].\n"
    out = ES.open_leads_with(star, [line])
    assert "*   **Official records on Acme:** not read" in out and "\n- **" not in out
    dash = "## Open leads for a human reporter\n\n- Ask the regulator [C1].\n"
    assert line in ES.open_leads_with(dash, [line])
    assert line in ES.open_leads_with("", [line])


def test_a_question_whose_claims_were_set_aside_never_reads_as_if_none_were_found():
    c = dataclasses.replace(C2, also=[3])
    lead = "Official records on Beta Corp: filings"
    texts = [ES.decide(3, q, case, {3}, n, [], aside=True, beyond=b) for q, case, n, b in
             (("Who owns it?", [], 9, False), ("Who owns it?", [], 9, True), ("Who owns it?", [c], 9, False), (lead, [c], 3, False))]
    assert [e.kind for e in texts] == ["not_found", "not_found", "borrowed", "records_not_found"]
    assert not any("no claim of" in f"{e.text} {e.why}" or "Not found" in e.text for e in texts)
    assert texts[0].text == ES.ASIDE and texts[1].text == ES.BEYOND

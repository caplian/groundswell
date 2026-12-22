"""The report checks on synthetic reports: they change what they should, and a second pass changes nothing."""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from investigator import render as rd, sentences as sx, verify as vf
from investigator.io014 import Claim


def claim(i, text, **kw):
    base = dict(id=i, subq=1, claim=text, subject="Acme", quote=text, url="https://example.org/a", title="T", tier=1,
                status="documented", attribution="", date="2026-03-02", originator="Acme", origins=[], repeats=1,
                corroborated_by=1, also=[], found_at=1.0)
    base.update(kw)
    return Claim(**base)


CLAIMS = {"C1": claim("C1", "Acme paid a fine of $5 million on 2 March 2026."),
          "C2": claim("C2", "Acme closed the plant.")}
DAY = datetime.date(2026, 3, 10)


def run(text):
    return rd.final_pass(text, CLAIMS, DAY)


def test_ledger_words_in_a_section_are_reworded():
    text = "## 1. What happened\n**Not found**\nThe ledger does not show who approved the payment [C1].\n"
    out, ch = run(text)
    assert ch["section_scope_reworded"] and "The claims found for this question do not" in out
    assert "ledger" not in out.split("\n")[2].lower()


def test_writer_aside_is_cut():
    text = "## 1. What happened\n**Documented**\n- Acme paid the fine [C1]. *Note: the amount may differ.*\n"
    out, ch = run(text)
    assert ch["writer_notes_cut"] and "Note:" not in out and "Acme paid the fine [C1]." in out


def test_number_not_in_cited_claim_is_listed_text_unchanged():
    text = "## 1. What happened\n**Documented**\nAcme paid a fine of $9 million [C1].\n"
    out, ch = run(text)
    assert ch["numbers_not_in_cited_claims"] and out == text      # a flag only: the sentence stays as written


def test_clean_text_unchanged_and_idempotent():
    text = "## 1. What happened\n**Documented**\nAcme paid a fine of $5 million on 2 March 2026 [C1].\n"
    out, ch = run(text)
    assert out == text and not any(ch[k] for k in ch if k != "other_matters")
    out2, _ = run(out)
    assert out2 == out


def test_record_verb_with_named_source_is_attributed_once():
    """"Acme documented that ..." names its source; no second attribution is added."""
    c = {"C3": claim("C3", "Acme said the plant met every rule.", tier=2, attribution="Acme")}
    out, found, _ = rd.check_sentences("Acme documented that the plant met every rule [C3].", c)
    assert "(according to" not in out and not found
    out, found, _ = rd.check_sentences("The regulator requested documents from Acme about the plant rules [C3].", c)
    assert "(according to Acme)" in out and found == ["C3"]
    out, found, _ = rd.check_sentences("The plant met every rule, Acme documents show [C3].", c)
    assert "(according to Acme)" in out
    out, found, _ = rd.check_sentences("A review at Acme's request found that the plant met every rule [C3].", c)
    assert "(according to Acme)" in out          # Acme is not the subject of "found"


def test_renderer_and_checks_share_the_attribution_rule():
    from investigator import structured as st
    for who, body in (("Acme", "Acme documented that it paid"), ("Acme", "Acme said it paid"),
                      ("Acme", "Acme requested documents"), ("Danske Bank", "Investigations into Danske Bank's branch concluded that it failed")):
        assert st._attributed(who, body) == sx.source_attributed(st._who_words(who), body)
    assert not st._attributed("Danske Bank", "Investigations into Danske Bank's branch concluded that it failed")
    assert st._attributed("Danish FSA Report", "The Danish FSA Report documents that the systems failed")


def test_network_rows_alleged_rule():
    cl = {"C1": claim("C1", "Prosecutors allege Acme smuggled chips to Beta.", status="alleged", tier=2),
          "C2": claim("C2", "Acme owns Beta.", status="documented")}
    rows = [{"a": "Acme", "rel": "smuggled chips to", "b": "Beta", "ids": ["C1"], "tier": 2},
            {"a": "Acme", "rel": "owns", "b": "Beta", "ids": ["C2"], "tier": 1},
            {"a": "Acme", "rel": "smuggled chips to", "b": "Gamma", "ids": ["C1", "C2"], "tier": 1}]
    out, changed = rd.network_alleged(rows, cl)
    assert [r["rel"] for r in out] == ["smuggled chips to (alleged)", "owns", "smuggled chips to"]
    assert changed == ["| Acme | smuggled chips to | Beta | C1 | T2 |"]
    assert rd.network_table(out, ["Acme (3)"]).endswith("| Acme | smuggled chips to (alleged) | Beta | C1 | T2 |\n"
                                                         "| Acme | owns | Beta | C2 | T1 |\n"
                                                         "| Acme | smuggled chips to | Gamma | C1, C2 | T1 |\n\n"
                                                         "Most connected: Acme (3).")


def test_cause_note_and_code_notes_are_not_doubled():
    cl = {"C1": claim("C1", "Sales fell 10%.", status="reported", tier=2, attribution="Reuters"),
          "C2": claim("C2", "Acme said sales fell.", status="reported", tier=2, attribution="Reuters")}
    text = ("## 1. Q\n\nThe recall caused the sales drop (no cited source states this cause) [C1].\n"
            "Sales fell (as of 2026-01; superseded by [C2]) [C1].\n\n## Open leads for a human reporter\n\n"
            "- **Official records on Acme:** not read before the time budget ran out; named in [C1], [C2].")
    once, _ = rd.final_pass(text, cl, datetime.date(2026, 3, 2))
    assert once.count("(no cited source states this cause)") == 1
    assert "superseded by [C2]" in once and "named in [C1], [C2]." in once
    assert rd.final_pass(once, cl, datetime.date(2026, 3, 2))[0] == once

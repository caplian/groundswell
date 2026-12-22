"""Structured section writing on synthetic claims."""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from investigator import render as rd, sentences as sx, verify as vf
from investigator import structured as st
from investigator.io014 import Claim


def claim(i, text, status="documented", tier=1, attribution="", subject="Acme", **kw):
    base = dict(id=i, subq=1, claim=text, subject=subject, quote=text, url="https://example.org/" + i, title="T",
                tier=tier, status=status, attribution=attribution, date="2026-03-02", originator="", origins=[],
                repeats=1, corroborated_by=1, also=[], found_at=1.0)
    base.update(kw)
    return Claim(**base)


CLAIMS = {
    "C1": claim("C1", "Acme paid a fine of $5 million on 2 March 2026."),
    "C2": claim("C2", "Acme closed the plant in Ohio.", status="reported", tier=2, attribution="Reuters"),
    "C3": claim("C3", "Regulators allege that Acme hid the defect.", status="alleged", tier=2, attribution="the SEC"),
    "C4": claim("C4", "The evidence suggests Acme knew of the defect.", tier=1),
}
IDS = list(CLAIMS)
GAP = st.Sentence("The claims found for this question do not say who approved the payment.", [], "gap")


def checks(sents):
    return {p.check for p in st.validate(sents, IDS, CLAIMS)}


def test_parse_shapes():
    ok, probs = st.parse({"sentences": [{"text": "A.", "claims": ["C1"], "kind": "fact"}]})
    assert ok == [st.Sentence("A.", ["C1"], "fact")] and not probs
    assert st.parse([])[1][0].check == "schema"
    assert st.parse({"sentences": [{"text": "A.", "claims": "C1", "kind": "fact"}]})[1][0].check == "schema"
    assert st.parse({"sentences": [{"text": "A.", "claims": [], "kind": "opinion"}]})[1][0].check == "schema"


def test_clean_section_has_no_problems():
    good = [st.Sentence("Acme paid a fine of $5 million on 2 March 2026.", ["C1"], "fact"),
            st.Sentence("Reuters reported that Acme closed the plant in Ohio.", ["C2"], "reported"), GAP]
    assert st.validate(good, IDS, CLAIMS) == []


def test_each_validator_fires():
    assert "claim_ids" in checks([st.Sentence("Acme paid.", ["C9"], "reported"), GAP])
    assert "claim_ids" in checks([st.Sentence("Acme paid.", [], "reported"), GAP])
    assert "writer_notes" in checks([st.Sentence("Acme paid the fine [C1].", ["C1"], "fact"), GAP])
    assert "writer_notes" in checks([st.Sentence("Note: the amount may differ.", ["C1"], "fact"), GAP])
    assert "ledger_statements" in checks([st.Sentence("The ledger does not show who paid.", [], "gap")])
    assert "numbers_not_in_cited_claims" in checks([st.Sentence("Acme paid a fine of $9 million.", ["C1"], "fact"), GAP])
    assert "cause_wording_without_support" in checks(
        [st.Sentence("Acme closed the plant in Ohio because it paid the fine.", ["C2", "C1"], "reported"), GAP])
    assert "kind" in checks([st.Sentence("Acme closed the plant in Ohio.", ["C2"], "fact"), GAP])
    assert "hedge" in checks([st.Sentence("Acme knew of the defect.", ["C4"], "fact"), GAP])
    why = [p.reason for p in st.validate([st.Sentence("Acme knew of the defect.", ["C4"], "fact"), GAP], IDS, CLAIMS)
           if p.check == "hedge"]
    assert why and "label the sentence reported and keep the hedge word" in why[0]     # actionable
    assert "hedge" not in checks([st.Sentence("Acme may have known of the defect.", ["C4"], "reported"), GAP])
    assert "not_found" in checks([st.Sentence("Acme paid a fine of $5 million on 2 March 2026.", ["C1"], "fact")])


def test_render_labels_citations_attribution():
    sents = [st.Sentence("Acme paid a fine of $5 million on 2 March 2026.", ["C1"], "fact"),
             st.Sentence("Acme closed the plant in Ohio", ["C2"], "reported"),
             st.Sentence("Acme hid the defect.", ["C3"], "alleged"), GAP]
    out = st.render_section(sents, CLAIMS)
    lines = out.split("\n")
    assert lines[0] == "**Documented**" and lines[1] == "Acme paid a fine of $5 million on 2 March 2026 [C1]."
    assert lines[3] == "**Reported or alleged**"
    assert "Acme closed the plant in Ohio (according to Reuters) [C2]." in lines[4]
    assert "Acme hid the defect (according to the SEC) [C3]." in lines[4]
    assert lines[6] == "**Not found**" and lines[7] == GAP.text


def test_no_label_without_sentences_and_no_invented_text():
    out = st.render_section([GAP], CLAIMS)
    assert out == "**Not found**\n" + GAP.text + "\n"


def test_rule_following_section_passes_earlier_checks_unchanged():
    day = datetime.date(2026, 3, 10)
    sents = [st.Sentence("Acme paid a fine of $5 million on 2 March 2026.", ["C1"], "fact"),
             st.Sentence("Reuters reported that Acme closed the plant in Ohio.", ["C2"], "reported"), GAP]
    text, _ = st.render_rules("## 1. What happened\n" + st.render_section(sents, CLAIMS), CLAIMS, day)
    out, ch = rd.final_pass(text, CLAIMS, day)
    assert out == text
    out2, _ = rd.final_pass(out, CLAIMS, day)
    assert out2 == out


def test_gap_numbers_must_come_from_section_claims():
    assert "numbers_not_in_cited_claims" in checks([st.Sentence("The claims found for this question do not say why "
                                                                "the 2019 fine was $7 million.", [], "gap")])
    assert st.validate([st.Sentence("The claims found for this question do not say who approved the $5 million fine.",
                                    [], "gap")], IDS, CLAIMS) == []


def test_empty_section_is_refused():
    assert {p.check for p in st.validate([], IDS, CLAIMS)} == {"not_found"}
    assert st.parse({"sentences": []}) == ([], [])


def test_malformed_item_problem_points_at_no_kept_sentence():
    sents, probs = st.parse({"sentences": [{"text": "bad"}, {"text": "ok.", "claims": ["C1"], "kind": "reported"}]})
    assert [s.text for s in sents] == ["ok."] and probs[0].index == -1 and "sentence 1" in probs[0].reason


def test_title_abbreviation_is_no_sentence_end_and_no_double_source():
    from investigator import render as rd, sentences as sx, verify as vf
    assert sx.SENT_SPLIT.split("Acme said that Mr. Huang left [C1]. Next.") == ["Acme said that Mr. Huang left [C1].", "Next."]
    assert sx.SENT_SPLIT.split("Acme said Colette M. Kress left [C1]. Next.") == ["Acme said Colette M. Kress left [C1].", "Next."]


def test_reported_sentence_without_its_source_gets_one():
    from investigator.io014 import Claim
    c = Claim(id="C1", subq=1, claim="Shares fell 4%.", subject="Acme", quote="q", url="https://www.bbc.com/x", title="T",
              tier=2, status="documented", attribution="", date="2026-01-01", originator="BBC", origins=[], repeats=0,
              corroborated_by=0, also=[], found_at=1.0)
    r = st.render_sentence(st.Sentence(text="Shares fell 4%, it was later reported.", claims=["C1"], kind="reported"), {"C1": c})
    assert r == "Shares fell 4%, it was later reported (according to BBC) [C1]."      # a cue word alone names nobody
    r = st.render_sentence(st.Sentence(text="BBC reported that shares fell 4%.", claims=["C1"], kind="reported"), {"C1": c})
    assert r == "BBC reported that shares fell 4% [C1]."


def test_paragraphs_and_one_source_note_per_paragraph():
    from investigator.io014 import Claim

    def c(i, org):
        return Claim(id=i, subq=1, claim="x", subject="Acme", quote="q", url="https://ex.org/a", title="T", tier=2,
                     status="reported", attribution="", date="2026-01-01", originator=org, origins=[], repeats=0,
                     corroborated_by=0, also=[], found_at=1.0)
    cl = {"C1": c("C1", "BBC"), "C2": c("C2", "BBC"), "C3": c("C3", "BBC"), "C4": c("C4", "BBC"), "C5": c("C5", "Reuters")}
    sents = [st.Sentence(text=f"Acme did thing {n}.", claims=[i], kind="reported") for n, i in enumerate(cl, 1)]
    body = st.render_section(sents, cl)
    paras = body.split("\n", 1)[1].strip().split("\n\n")
    assert [p.count("[C") for p in paras] == [3, 2]       # 3 at most; a source change ends a paragraph only after 2
    assert paras[0].count("(according to BBC)") == 1                  # once per source per paragraph
    assert "(according to BBC)" in paras[1] and "(according to Reuters)" in paras[1]


def test_splitter_known_costs_pinned():
    from investigator import render as rd, sentences as sx, verify as vf
    # X" in the 130 saved reports, mostly mid-sentence); new cost: a sentence ending in a single capital merges (0 cases in the saved reports)
    assert sx.SENT_SPLIT.split("Sales fell in the U.S. The board met.") == ["Sales fell in the U.S. The board met."]
    assert sx.SENT_SPLIT.split("They chose Plan B. The board met.") == ["They chose Plan B. The board met."]


def test_record_verb_names_the_source():
    from investigator.io014 import Claim
    c = Claim(id="C1", subq=1, claim="x", subject="Boeing", quote="q", url="https://ntsb.gov/a", title="T", tier=2,
              status="reported", attribution="NTSB investigators", date="2024-01-01", originator="", origins=[],
              repeats=0, corroborated_by=0, also=[], found_at=1.0)
    r = st.render_sentence(st.Sentence(text="NTSB investigators documented that four bolts were missing.", claims=["C1"],
                                       kind="reported"), {"C1": c})
    assert "(according to" not in r


def test_whether_clause_states_no_cause():
    from investigator import render as rd, sentences as sx, verify as vf
    assert sx.whether_cause("Whether Boeing's culture directly caused the failures is not established.")
    assert not sx.whether_cause("Pressure caused the failures, whether or not the board knew.")      # cause before
    assert not sx.whether_cause("It is unclear whether pressure caused delays, and it caused the crash.")  # two
    assert not sx.whether_cause("Pressure caused the failures.")
    assert not sx.whether_cause("Whether the board met, the vote caused the split.")              # comma: not the clause


def test_digits_of_the_cited_claims_own_source_name_are_no_numbers():
    """Digits in a cited site's own name ("s2.q4cdn.com") are not the sentence's numbers."""
    cdn = claim("C5", "Boeing had about 172,000 employees.", tier=2, date="", url="https://s2.q4cdn.com/661678649/files/a.pdf")
    other = claim("C6", "Boeing has 4 segments.", tier=2, date="", url="https://www.reuters.com/x")
    cl = {"C5": cdn, "C6": other}
    def nums(text, ids):
        return [p for p in st.validate([st.Sentence(text, ids, "reported"), GAP], ["C5", "C6"], cl)
                if p.check == "numbers_not_in_cited_claims"]
    assert nums("According to s2.q4cdn.com, Boeing had about 172,000 employees.", ["C5"]) == []
    assert nums("S2.q4cdn.com reports that Boeing had about 172,000 employees.", ["C5"]) == []
    # a digit outside the name is still checked, even one equal to a digit of the name
    assert nums("According to s2.q4cdn.com, Boeing has 4 segments.", ["C5"])
    # a name of a claim the sentence does not cite is not taken out
    assert nums("According to s2.q4cdn.com, Boeing has 4 segments.", ["C6"])
    # a part of a name is not the name
    assert nums("According to q4cdn.com, Boeing had about 172,000 employees in 2 sites.", ["C5"])


def test_final_abbreviation_keeps_its_dot_before_the_citation():
    c = {"C1": claim("C1", "x")}
    def r(text):
        return st.render_sentence(st.Sentence(text, ["C1"], "fact"), c)
    assert r("Most staff work outside the U.S.") == "Most staff work outside the U.S. [C1]."
    assert r("The filing was signed by John A.") == "The filing was signed by John A. [C1]."
    assert r("The plant is owned by Acme Inc.") == "The plant is owned by Acme Inc. [C1]."
    assert r("Acme closed the plant.") == "Acme closed the plant [C1]."
    assert r("Acme sold it to IBM.") == "Acme sold it to IBM [C1]."
    assert r("Acme was fined in 2024.") == "Acme was fined in 2024 [C1]."


def test_a_hyphenated_letter_is_no_initial():
    c = {"C1": claim("C1", "x")}
    assert st.render_sentence(st.Sentence("It is in the NVIDIA 10-K.", ["C1"], "fact"), c) == "It is in the NVIDIA 10-K [C1]."


def test_the_claims_rows_decide_the_label_not_the_writer():
    """The label follows the cited claims, not the writer's choice."""
    cl = {"P": claim("P", "Acme is paying $1 billion to Beta.", status="reported", tier=1, attribution="Acme"),
          "A": claim("A", "Acme hid the defect.", status="alleged", tier=2, attribution="the SEC"),
          "D": claim("D", "Acme paid a fine of $5 million.", tier=1),
          "H": claim("H", "Acme may have hid the defect.", status="reported", tier=2, attribution="Reuters")}
    sents = [st.Sentence("Acme is paying $1 billion to Beta.", ["P"], "fact"),
             st.Sentence("Acme hid the defect.", ["A"], "fact"),
             st.Sentence("Acme paid a fine of $5 million.", ["D"], "fact"),
             st.Sentence("Acme hid the defect.", ["H"], "fact"), GAP]
    out, n = st.settle_kinds(sents, cl)
    assert [s.kind for s in out] == ["reported", "alleged", "fact", "fact", "gap"] and n == 2
    assert st.render_sentence(out[0], cl) == "Acme is paying $1 billion to Beta (according to Acme) [P]."
    probs = {(p.index, p.check) for p in st.validate(out, list(cl), cl)}
    assert (3, "kind") in probs and (3, "hedge") in probs and not any(i in (0, 1, 2) for i, _ in probs)
    assert st.label_of(out[0], cl) == 1 and st.label_of(out[2], cl) == 0


def test_a_sentence_labelled_by_code_names_its_source_even_late_in_a_paragraph():
    cl = {"P": claim("P", "Acme is paying $1 billion to Beta.", status="reported", tier=1, attribution="Acme"),
          "Q": claim("Q", "Acme hired 300 staff.", status="reported", tier=1, attribution="Acme")}
    first = st.Sentence("Acme said it is paying $1 billion to Beta.", ["P"], "reported")
    late, _ = st.settle_kinds([st.Sentence("Acme hired 300 staff.", ["Q"], "fact")], cl)
    named = set()
    st.render_sentence(first, cl, named)
    assert st.render_sentence(late[0], cl, named) == "Acme hired 300 staff (according to Acme) [Q]."
    assert st.render_sentence(st.Sentence("Acme hired 300 staff.", ["Q"], "reported"), cl, named) == "Acme hired 300 staff [Q]."


def test_a_code_labelled_sentence_needs_its_source_as_the_speaker():
    cl = {"B": claim("B", "Boeing was reluctant to admit a flaw.", status="reported", tier=1, attribution="Boeing")}
    def r(text):
        out, _ = st.settle_kinds([st.Sentence(text, ["B"], "fact")], cl)
        return st.render_sentence(out[0], cl)
    assert r("Boeing was reluctant to admit a flaw.") == "Boeing was reluctant to admit a flaw (according to Boeing) [B]."
    assert r("Boeing stated that it was reluctant to admit a flaw.") == "Boeing stated that it was reluctant to admit a flaw [B]."
    assert r("According to Boeing, it was reluctant to admit a flaw.") == "According to Boeing, it was reluctant to admit a flaw [B]."
    assert r("Boeing documented that it was reluctant.") == "Boeing documented that it was reluctant [B]."
    assert r("Boeing was reported to be reluctant.") == "Boeing was reported to be reluctant (according to Boeing) [B]."


def test_a_source_with_a_title_said_it():
    cl = {"Y": claim("Y", "Foxconn uses a global network.", status="reported", tier=1,
                     attribution="Young Liu, chairman of Foxconn")}
    out, _ = st.settle_kinds([st.Sentence("Young Liu, chairman of Foxconn, reported that Foxconn uses a global network.",
                                          ["Y"], "fact")], cl)
    assert st.render_sentence(out[0], cl) == "Young Liu, chairman of Foxconn, reported that Foxconn uses a global network [Y]."


def test_a_day_of_the_week_the_calendar_denies_goes_back():
    c = {"C1": claim("C1", "The disclosure covered holdings as of Sunday.", date="2026-12-03")}
    said = lambda t, **k: [p.check for p in st.validate([st.Sentence(t, ["C1"], "fact")], ["C1"], {**c, **k})]
    assert "weekday" in said("The disclosure covered holdings as of Sunday, December 3, 2026.")
    assert "weekday" not in said("The disclosure covered holdings as of Thursday, December 3, 2026.")
    assert "weekday" in said("The disclosure covered holdings as of Sunday, 3 December 2026.")
    why = st.weekday_reason("Sunday, December 3, 2026", "Thursday", [c["C1"].claim])           # the source's word is "Sunday"
    assert "Leave out both" in why and "December 3, 2026" in why
    assert "without the day of the week" in st.weekday_reason("Sunday, December 3, 2026", "Thursday", ["It was filed."])
    own = claim("C1", "It was filed on Sunday, December 3, 2026.", date="2026-12-03")      # the source's own slip is the source's
    assert "weekday" not in said("It was filed on Sunday, December 3, 2026.", C1=own)


def test_an_order_no_claim_states_is_asked_about():
    c = {"C1": claim("C1", "Acme took a charge of $4 million in the quarter.", date="2026-04-27"),
         "C2": claim("C2", "Officials said the licence was part of trade talks.", date="by 2026-07"),
         "C3": claim("C3", "The board met after the charge.", date="2026-05-02")}
    ask = lambda t, ids, kind="fact": [p.check for p in st.order_problems([st.Sentence(t, ids, kind)], c)]
    assert ask("Acme took a charge, following reports that the licence was part of trade talks.", ["C1", "C2"]) == ["order_not_in_claims"]
    assert not ask("Acme took a charge, following reports of talks.", ["C1"])                       # one claim: nothing is joined
    assert not ask("The board met after Acme took a charge.", ["C1", "C3"])                         # a claim states the order
    assert not ask("The board met 11 days after the charge, and after four years of talks.", ["C1", "C2"])
    assert ask("Acme took a charge, following reports last year that a licence was near.", ["C1", "C2"])       # "year" here is no span
    assert not ask("Whether the charge came after the talks is not established.", ["C1", "C2"], "gap")

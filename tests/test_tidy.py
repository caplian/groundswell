"""The tidied report: told once, nothing dropped unseen, what is about something else in an annex (zero GPU)."""
from __future__ import annotations

import dataclasses

from investigator import relevance, tidy
from investigator.io014 import Claim
from investigator.model import StubModel


def claim(n, text, status="reported", who="Daily"):
    return Claim(id=f"C{n}", subq=0, claim=text, subject="Acme", quote=text, url=f"https://n{n}.example/a", title="t", tier=2,
                 status=status, attribution=who, date="2026-01-01", originator="", origins=[], repeats=1, corroborated_by=1,
                 also=[], found_at=0.0)


CLAIMS = {c.id: c for c in [claim(1, "Acme paid a bribe."), claim(2, "A court fined Acme."), claim(3, "Acme denied the bribe."),
                            claim(4, "Clowns visit hospitals."), claim(5, "Acme paid monthly."), claim(6, "The fine was $5 million."),
                            claim(7, "The appeals court upheld the sentence of Acme."), claim(8, "A court sentenced Acme.")]}
REPORT = """# Investigation: Acme

Method.

## Premise check
*Acme paid bribes.*
**Reported or alleged**
Daily reported that Acme paid a bribe [C1]. Daily reported that Acme denied the bribe [C3].

**Not found**
The claims found for this question do not say when.

## 1. What happened?
**Reported or alleged**
The Daily reported that Acme paid a bribe (according to Daily) [C1]. A court fined Acme [C2].

## 2. Who is fined?
**Reported or alleged**
A court fined Acme [C2]. A court fined Acme $5 million [C2] [C6].

**Not found**
The claims found for this question do not name the judge.

## 3. Any sanctions?
**Reported or alleged**
Clowns visit hospitals [C4].

## Competing explanations

**Explanation 1: Bribery.**
*   **For:** Acme paid monthly [C5].
*   **Against:** None.

## Contradictions

*   **Sentence:** A court sentenced Acme [C8] against The appeals court upheld the sentence of Acme [C7].

## Timeline

*   **2026-01-01:** A court sentences Acme [C8], upheld later [C7].

## What the evidence does not establish

*   Who ordered it.

## Network of relationships
table [C1]
"""


def main_text(t):
    return t[:t.index("## Network")]


def test_each_claim_is_told_once_and_none_is_lost():
    text, done = tidy.tidy(REPORT, CLAIMS, {"C4"})
    main = main_text(text)
    assert main.count("paid a bribe") == 1 and "(according to Daily) [C1]" not in main      # told once, its source named once
    assert "A court fined Acme [C2]." in main and "fined Acme $5 million [C2] [C6]" in main and done["repeats"] == 2
    assert "## Also reported\n\nDaily reported that Acme denied the bribe [C3]." in main
    assert done["printed_as_stated"] == ["C5"] and "Acme paid monthly (according to Daily) [C5]." in main
    assert set(tidy._ID.findall(REPORT)) == set(tidy._ID.findall(text))


def test_only_a_section_wholly_about_something_else_moves():
    text, _ = tidy.tidy(REPORT, CLAIMS, {"C4"})
    assert "Clowns" not in main_text(text) and "### Any sanctions?\n\nClowns visit hospitals [C4]." in text
    assert "## 2. Who is fined?" in text and "## 3." not in text
    assert "Clowns visit" in main_text(tidy.tidy(REPORT, CLAIMS, {"C2"})[0])              # no answer about C4: it stays
    assert "fined Acme $5 million" in main_text(tidy.tidy(REPORT, CLAIMS, {"C2"})[0])      # one claim of two: it stays


def test_gap_lines_keep_their_words_under_their_question():
    text, _ = tidy.tidy(REPORT, CLAIMS)
    assert "do not name the judge" not in main_text(text)
    assert "*   **Who is fined?** The claims found for this question do not name the judge." in text
    assert "Who ordered it." in main_text(text)


def test_explanations_contradictions_and_answers():
    text, _ = tidy.tidy(REPORT, CLAIMS)
    assert "Competing" not in text and "## Contradictions" not in text
    assert "## What the accused answer\n\n*   Acme denied the bribe (according to Daily) [C3]." in text
    two = REPORT.replace("*   **Against:** None.", "*   **Against:** Acme denied it [C3].\n\n**Explanation 2: Error.**\n*   **For:** x [C2].\n*   **Against:** y [C1].")
    real = two.replace("A court sentenced Acme [C8] against The appeals court upheld the sentence of Acme [C7]", "The agency says a bird [C1] against The bureau says a fault [C2]")
    text, _ = tidy.tidy(real, CLAIMS)
    assert "**Explanation 2: Error.**" in text and "The agency says a bird" in text


def test_a_failed_or_silent_judge_moves_nothing():
    class Down:
        def chat(self, *a, **k):
            raise RuntimeError("down")
    some = list(CLAIMS.values())
    assert relevance.set_aside(Down(), "Acme", some) == (set(), "RuntimeError: down")
    assert relevance.set_aside(StubModel(), "Acme", some) == (set(), "")
    words = StubModel({"relevance": lambda m, s: {i: p["enum"][-1] for i, p in s["properties"].items() if i != "C1"}})
    assert relevance.set_aside(words, "Acme", some) == ({c.id for c in some} - {"C1"}, "")       # an id left out is kept
    assert words.calls == ["relevance", "relevance"]
    assert relevance.set_aside(StubModel(), "Acme", some, stop=lambda: True) == (set(), "stopping")


def test_two_rulings_that_merely_differ_stay():
    old = "A court sentenced Acme [C8] against The appeals court upheld the sentence of Acme [C7]"
    for pair in ("The court sentenced Ana to four years in June 2024 [C8] against The court sentenced Ana to four years and eight months in June 2024 [C7]",
                 "The court upheld the sentence of four years [C8] against The court upheld the sentence of four years and eight months [C7]",
                 "A US court convicted Acme [C8] against A Swiss court acquitted Acme [C7]"):
        text, done = tidy.tidy(REPORT.replace(old, pair), CLAIMS)
        assert pair in main_text(text) and done["left_out"]["Contradictions"] == 0
    assert tidy.tidy(REPORT, CLAIMS)[1]["left_out"] == {"Competing": 1, "Contradictions": 1}


def test_only_the_accused_side_answers():
    def said(text, subject, who):
        c = claim(9, text, who=who)
        c.subject = subject
        return tidy._answers(c)
    assert not said("Manuel Pinho was sentenced to 10 years in prison plus a penalty, and his appeal was denied in April 2025.", "Manuel Pinho", "")
    assert not said("Amnesty International and Greenpeace conclude that Trafigura’s claim that the dumping was not its fault lacks credibility.",
                    "Trafigura's liability", "Amnesty International and Greenpeace Netherlands")
    assert not said("The Office of the Attorney General rejects Trafigura's arguments.", "Trafigura", "Office of the Attorney General")
    assert not said("A spokesperson for the prosecutors denied the delay.", "Trafigura", "prosecutors' spokesperson")
    assert said("Trafigura denied that any of its executives had been involved.", "Trafigura Group", "Bloomberg")
    assert said("The Brazilian civil case is being vigorously contested.", "Brazilian civil case", "Trafigura spokesperson")
    assert said("Former Trafigura Chief Operating Officer Mike Wainwright rejects the charges against him.", "Mike Wainwright", "Trafigura")


def test_a_source_goes_only_when_the_sentence_gives_it_as_the_speaker():
    keep = ["Trafigura is alleged to have paid bribes (according to Trafigura) [C1].", "It is reported that Ana took a bribe [C1]."]
    assert [tidy.one_source(s) for s in keep] == keep
    assert tidy.one_source("The Department of Justice stated that Acme paid (according to DOJ) [C1].") == "The Department of Justice stated that Acme paid [C1]."
    assert tidy.one_source("It is documented that Acme paid [C1].") == "Acme paid [C1]."


def test_a_claim_the_writer_withdrew_is_recorded():
    assert tidy.tidy(REPORT.replace(" [C6]", ""), CLAIMS)[1]["not_in_report"] == ["C6"]


def test_a_claim_of_the_case_the_writer_left_out_is_printed():
    report = REPORT.replace(" [C6]", "")
    text, done = tidy.tidy(report, CLAIMS, set(), set(CLAIMS))
    assert done["omitted_by_writer"] == ["C6"] and done["not_in_report"] == []
    assert "*   The fine was $5 million (according to Daily) [C6]." in main_text(text)
    for aside, case in (({"C6"}, set(CLAIMS)), (set(), {"C1"})):             # about something else, or from a page off the case
        text, done = tidy.tidy(report, CLAIMS, aside, case)
        assert "[C6]" not in text and done["not_in_report"] == ["C6"]


def test_the_newest_weeks_come_first_and_spread():
    import datetime
    from investigator import gather_rules as G
    day, read = datetime.date(2026, 12, 17), {}
    c = lambda n, date, title="Acme news": G.Cand(2, 0, n, f"https://s{n}.example/a", title, (), "", date)
    cands = [c(1, "2026-11-12"), c(2, "2026-11-12"), c(3, "2026-12-16"), c(4, "2026-12-15"), c(5, "2026-11-23"), c(6, "2026-12-16", "Other firm"),
             c(7, ""), c(8, "2024-01-01"), c(9, "2026-12-30")]
    pick = lambda seen=(): [u[9] for u, _ in G.newest_weeks(cands, day, read, ["Acme Inc"], set(seen))]
    assert pick() == ["3", "5"]                                              # the newest week, then another week, not the same one twice
    assert pick({"https://s3.example/a", "https://s5.example/a"}) == ["1", "4"]      # the week nobody read, then the newest again
    assert G.newest_weeks([c(1, "2026-12-16")._replace(url="https://www.reuters.com/a")], day, {}, ["Acme"], set()) == []
    sec = [c(1, "2026-12-16")._replace(url="https://www.sec.gov/a")]
    assert G.newest_weeks(sec, day, {}, ["Acme"], set()) == []                       # no contact: the SEC refuses us
    assert [u for u, _ in G.newest_weeks(sec, day, {}, ["Acme"], set(), allow=("sec.gov",))] == ["https://www.sec.gov/a"]


def test_a_reversal_is_one_only_when_the_claim_says_it_was_done():
    from investigator import proceedings as P
    done = lambda text: P.undone(claim(1, text))
    assert done("The board voted unanimously to reinstate Roe.") and done("The board reinstated Roe, who would lead the firm.")
    assert done("At the request of investors the board reinstated Roe.") and done("The inquiry moves forward even after the board brought Roe back as chief executive.")
    for text in ("The board declined to reinstate Roe.", "It refused to reinstate Roe.", "Investors urged the board to reinstate Roe.", "The board plans to reinstate Roe.",
                 "The board failed to reinstate Roe.", "The board will reinstate Roe.", "The board hasn't reinstated Roe.", "The court rejected a motion to reinstate Roe.",
                 "The reinstatement of Roe was rejected.", "A petition to reinstate Roe has 170,000 signatures.", "The board is not considering bringing Roe back, nor whether to reinstate Roe."):
        assert not done(text), text
    given = [claim(1, "The board accepted the resignation of Roe."), claim(2, "The board voted to reinstate Roe.")]
    say = lambda *ids: [("Roe", [P.st.Sentence("x", list(ids), "reported")])]
    assert [c.id for c in P.unused_reversal(say("C1"), given)] == ["C2"] and P.unused_reversal(say("C2"), given) == []


def matter(sents, claims, page_dates=None):
    import json
    from investigator import proceedings as P
    said = lambda t, *ids: {"text": t, "claims": list(ids), "kind": "reported"}
    seen = []
    class Model:
        def chat(self, kind, messages, **k):
            seen.append(messages)
            return json.dumps({"proceedings": [{"name": "Acme", "steps": [said(*s) for s in sents[:-1]], "now": said(*sents[-1])}]})
    return P.write_matter(Model(), "Acme", claims, {c.id: c for c in claims}, page_dates=page_dates), seen


def dated(n, text, date):
    c = claim(n, text)
    c.date = date
    return c


def test_a_now_that_fails_is_left_out():
    rows = [dated(1, "The board accepted the resignation of Roe.", "2026-11-12"), dated(2, "The board reinstated Roe.", ""), dated(3, "Roe left a post.", "2022")]
    res, _ = matter([("Roe left a post.", "C3"), ("The board accepted the resignation of Roe.", "C1"), ("The board reinstated Roe.", "C2"), ("Roe left a post.", "C3")], rows)
    assert "**Now:**" not in res.text and "The board reinstated Roe [C2].\n\n*1 sentence(s) withdrawn" in res.text
    none = [dated(n, f"Acme is the owner of plant {w}.", "") for n, w in ((1, "North"), (2, "South"), (3, "East"))]
    res, _ = matter([("Acme is the owner of plant North.", "C1"), ("Acme is the owner of plant South.", "C2")], none)
    assert "**Now:**" not in res.text                                       # nothing dates it


def test_now_after_a_reversal_cites_it_or_something_later():
    rows = [dated(1, "The board accepted the resignation of Roe.", "2026-11-12"), dated(2, "The board reinstated Roe.", "2026-11-22"), dated(3, "Roe is no longer chief executive.", "")]
    days = {rows[2].url: "2026-12-05"}
    steps = [("The board accepted the resignation of Roe.", "C1"), ("The board reinstated Roe.", "C2")]
    res, _ = matter(steps + [("Roe is no longer chief executive.", "C3")], rows, days)
    assert "**Now:**" not in res.text
    rows.append(dated(4, "The inquiry moves forward even after the board brought Roe back as chief executive.", ""))      # tells the reversal itself
    res, _ = matter(steps + [(rows[3].claim, "C4")], rows, {rows[3].url: "2026-12-16"})
    assert "**Now:** The inquiry moves forward" in res.text and "(page published 2026-12-16)" in res.text
    res, _ = matter(steps + [(rows[3].claim, "C4")], rows, {rows[3].url: "2026-11-15"})
    assert "**Now:**" not in res.text                                       # its page is older than the reinstatement
    rows.append(dated(5, "A court overturned a fine on Acme.", "2021-03-02"))      # an old undoing of something else opens no door
    res, _ = matter(steps + [("Roe is no longer chief executive.", "C3", "C5")], rows, days)
    assert "**Now:**" not in res.text
    res, _ = matter(steps + [("The board reinstated Roe.", "C2")], rows, days)
    assert "**Now:** The board reinstated Roe" in res.text


def test_a_page_day_is_shown_as_that_and_never_replaces_a_date():
    rows = [dated(1, "Acme paid monthly.", "2005-2009"), dated(2, "Acme is under review.", ""), dated(3, "Acme was fined.", "2026-01-02")]
    res, seen = matter([("Acme was fined.", "C3"), ("Acme is under review.", "C2")], rows, {c.url: "2026-12-16" for c in rows})
    prompt = seen[0][0]["content"]
    assert "C1 | 2005-2009 |" in prompt and "C2 | undated, page published 2026-12-16 |" in prompt
    assert "Acme is under review" in res.text.split("**Now:**")[1] and "(page published 2026-12-16)" in res.text and rows[1].date == ""


def test_printed_omissions_credit_the_page_and_never_a_present_nobody_can_date():
    report = REPORT.replace(" [C6]", "")
    rows = dict(CLAIMS)
    rows["C6"] = dated(6, "Roe admitted to an affair with an alleged spy.", "")
    rows["C6"].subject = rows["C6"].attribution = "Roe"
    text, _ = tidy.tidy(report, rows, set(), set(rows), {rows["C6"].url: "2026-11-12"})
    assert "with an alleged spy (according to n6.example) [C6] (page published 2026-11-12)." in text
    rows["C6"] = dated(6, "Roe is subject to home detention.", "")
    text, done = tidy.tidy(report, rows, set(), set(rows))
    assert "home detention" not in text and done["not_in_report"] == ["C6"]


def test_a_bare_list_of_ids_does_not_count_as_told():
    lead = ("### Lead: Official records on Beta Corp: filings\n*Searched, but no claim of its own was found.*\n\n**Not found.** The records read "
            "for this lead gave no claim of their own. Claims about it established elsewhere in this report: [C6].\n\n")
    report = REPORT.replace(" [C6]", "").replace("## Contradictions", lead + "## Contradictions") if "## Contradictions" in REPORT else None
    assert report and "[C6]" in report
    text, done = tidy.tidy(report, CLAIMS, set(), set(CLAIMS))
    assert done["omitted_by_writer"] == ["C6"] and "*   The fine was $5 million (according to Daily) [C6]." in main_text(text)
    assert "Claims that name Beta: C6 (each told where it is stated)." in text


def test_the_opening_keeps_reversals_and_the_newest_and_records_the_rest():
    from investigator import proceedings as P
    many = [dated(n, f"Acme took step {n}.", f"2026-01-{n % 28 + 1:02d}") for n in range(1, P.MAX_CLAIMS + 11)]
    for c in many:
        c.subq = 1
    many[0].claim = "The board reinstated Roe."
    given, left = P.matter_claims(many, {})
    assert len(given) == P.MAX_CLAIMS and "C1" in {c.id for c in given} and len(left) == 10
    assert not set(left) & {c.id for c in given} and sorted(left + [c.id for c in given]) == sorted(c.id for c in many)


def test_a_claim_named_only_in_an_open_lead_is_printed_as_left_out():
    lead = "\n- **Official records on Beta Corp:** not read before the time budget ran out; named in [C6].\n"
    report = REPORT.replace(" [C6]", "")
    report = re.sub(r"(## Open leads[^\n]*\n)", lambda m: m[1] + lead, report) if "## Open leads" in report else report + "\n## Open leads for a human reporter\n" + lead
    text, done = tidy.tidy(report, CLAIMS, set(), set(CLAIMS))
    assert done["omitted_by_writer"] == ["C6"] and "named in C6." in text


def test_an_intention_and_a_later_act_are_a_change_of_position():
    """An intention and a later act are printed as a change of position, not as a contradiction."""
    from investigator import proceedings as P
    c = {"C1": dated(1, "The board does not intend to reinstate Roe as CEO.", "2026-11-18"),
         "C2": dated(2, "The board voted to reinstate Roe as CEO.", "2026-11-23"),
         "C3": dated(3, "The fine was $5 million.", "2026-11-20"),
         "C4": dated(4, "The fine was $7 million.", "2026-11-20"),
         "C5": dated(5, "The board will not reinstate Roe.", "2026-11-25")}
    when = lambda x: P.day_of(x)
    sec = ("\n*   **Intent:** The board does not intend to reinstate Roe [C1] against The board voted to reinstate Roe [C2].\n"
           "*   **Fine:** The fine was $5 million [C3] against The fine was $7 million [C4].\n"
           "*   **Later word:** The board voted to reinstate Roe [C2] against The board will not reinstate Roe [C5].\n")
    out = tidy._contradictions(sec, c, when)
    listed, note = out.split("*Changes of position", 1)
    assert "[C3]" in listed and "[C5]" in listed and "[C1]" not in listed
    assert "[C1]. Later: The board voted" in note
    gone = tidy._contradictions("\n*   **Intent:** says [C1] against did [C2].\n", c, when)
    assert gone.startswith("## Contradictions\n\nNone found.") and "[C1]" in gone
    assert tidy._contradictions(sec, c) .count("*   ") == 3            # no dates given: nothing moves


def test_a_state_a_later_reversal_ended_is_marked_as_of_its_day():
    """A state that a later reversal ended gets "(as of DAY; later undone [C#])"."""
    from investigator import proceedings as P
    c = {"C1": dated(1, "Kress is serving as interim CEO.", "2026-11-18"),
         "C2": dated(2, "The board is initiating a search for a permanent Chief Executive Officer.", "2026-11-12"),
         "C3": dated(3, "The board voted to reinstate Roe as CEO.", "2026-11-23"),
         "C4": dated(4, "Kress served as interim CEO before Roe was reinstated.", "2026-11-24"),
         "C5": dated(5, "Lee is serving as interim CFO.", "2026-11-30"),
         "C6": dated(6, "Roe was reinstated as CEO.", "2026-12-09")}
    text = ("## 1. What happened\n\nKress is serving as interim CEO [C1]. The board is searching for a new CEO [C2]. "
            "Kress served as interim CEO before that [C4]. Lee is interim CFO [C5].\n\n"
            "## Timeline\n\n*   2026-11-18: Kress interim CEO [C1].\n")
    out, marked = tidy.mark_ended(text, c, P.day_of)
    assert "interim CEO (as of 2026-11-18; later undone [C3]) [C1]" in out
    assert "new CEO (as of 2026-11-12; later undone [C3]) [C2]" in out
    assert "before that [C4]" in out and "interim CFO [C5]" in out
    assert "*   2026-11-18: Kress interim CEO [C1]." in out
    assert marked == ["C2 -> C3", "C1 -> C3"] or sorted(marked) == ["C1 -> C3", "C2 -> C3"]
    assert tidy.mark_ended(out, c, P.day_of)[0] == out                  # applied twice changes nothing


def test_change_of_position_and_ended_states_hold_on_the_edges():
    """Order of dates, sides of a pair, and titles at the edges of the rule."""
    from investigator import proceedings as P
    c = {"C1": dated(1, "The board does not intend to reinstate Roe as CEO.", "2026-11-18"),
         "C2": dated(2, "The board voted to reinstate Roe as CEO.", "2026-11-23"),
         "C3": dated(3, "The fine will not exceed $5 million.", "2026-11-18"),
         "C4": dated(4, "The fine was $7 million.", "2026-11-20"),
         "C5": dated(5, "The board does not intend to reinstate Roe.", "2026-11"),
         "C6": dated(6, "Lee is serving as interim CEO of AMD.", "2026-11-10"),
         "C7": dated(7, "Kress is serving as interim CEO.", "2026-11"),
         "C8": dated(8, "Kress is serving as interim CEO.", "2026-11-12"),
         "C9": dated(9, "Ray is serving as interim CEO of Intel.", "2026-11-12")}
    sec = ("\n*   **A:** The board voted to reinstate Roe [C2] against The board does not intend to reinstate Roe [C1].\n"
           "*   **B:** The fine will not exceed $5 million [C3] against The fine was $7 million [C4].\n"
           "*   **C:** Does not intend [C5] against voted [C2].\n")
    out = tidy._contradictions(sec, c, P.day_of)
    listed, note = out.split("*Changes of position", 1)
    assert "**A:** The board does not intend to reinstate Roe [C1]. Later: The board voted to reinstate Roe [C2]." in note
    assert "[C3]" in listed and "[C5]" in listed                       # a real conflict; a month is not before its days
    text = ("## 1. X\n\nLee is interim CEO of AMD [C6]. Kress is interim CEO [C7].\n\n## Also reported\n\n"
            "*   Kress is serving as interim CEO [C8]. Ray is serving as interim CEO of Intel [C9].\n")
    marked = tidy.mark_ended(text, c, P.day_of)[1]
    assert marked == ["C8 -> C2"]


def test_a_bound_stays_a_bound_in_the_text_and_the_timeline():
    """A bound stays a bound in the text and is sorted at its day in the timeline."""
    c = {"C1": dated(1, "The board voted to reinstate Roe.", "by 2026-11-23"),
         "C2": dated(2, "Roe resigned on November 11, 2026.", "2026-11-11"),
         "C3": dated(3, "The SEC opened a probe.", "by 2026-11-17")}
    text = ("## 1. X\n\nOn November 23, 2026, the board voted to reinstate Roe [C1]. On November 11, 2026, Roe resigned [C2]. "
            "TechCrunch reports the SEC opened a probe, with a date by 2026-11-17 [C3].\n\n## Timeline\n\n"
            "*   **2026-11-11:** Roe resigned [C2].\n*   **2026-12-08:** Charges [C2].\n*   **by 2026-11-23:** Reinstated [C1].\n\n## Next\n")
    out, n = tidy.bounds_told(text, c)
    assert "By November 23, 2026, the board voted to reinstate Roe [C1]. On November 11, 2026, Roe resigned [C2]." in out
    assert "opened a probe (by 2026-11-17) [C3]." in out and n == 1
    assert "*   **2026-11-11:** Roe resigned [C2].\n*   **by 2026-11-23:** Reinstated [C1].\n*   **2026-12-08:** Charges [C2]." in out
    assert tidy.bounds_told(out, c) == (out, 0)


def test_bounds_in_text_read_the_cites_after_the_date_and_keep_entries_whole():
    """A stated and a bound claim together keep "On"; a continuation line stays with its entry."""
    c = {"C1": dated(1, "The board voted.", "by 2026-11-23"),
         "C2": dated(2, "The board voted on November 23, 2026.", "2026-11-23"),
         "C3": dated(3, "Charges.", "before 2026-11-20"),
         "C4": dated(4, "Probe.", "2026-11-20")}
    text = ("## 1. X\n\nOn November 23, 2026, Roe was back [C1]. On November 23, 2026, the board met. Roe left [C1]. On November 23, 2026, the board voted [C1] [C2].\n\n## Timeline\n\n"
            "*   **2026-11-23:** Z first [C2].\n    detail [C2]\n*   **before 2026-11-20:** Charges [C3].\n*   **2026-11-20:** Probe [C4].\n"
            "*   **2026-11-23:** Z second [C2].\n")
    out, _ = tidy.bounds_told(text, c)
    assert "By November 23, 2026, Roe was back [C1]. On November 23, 2026, the board met. Roe left [C1]. On November 23, 2026, the board voted [C1] [C2]." in out
    assert ("*   **2026-11-20:** Probe [C4].\n*   **before 2026-11-20:** Charges [C3].\n*   **2026-11-23:** Z first [C2].\n"
            "    detail [C2]\n*   **2026-11-23:** Z second [C2].") in out


def test_set_aside_claims_that_answer_a_question_are_background():
    mk = lambda i, text, tier=2, date="2026-03-02", subject="Acme", subq=1: dataclasses.replace(claim(int(i[1:]), text), tier=tier, date=date, subject=subject, subq=subq)
    cs = [mk("C1", "Roe holds 3.58% of Acme.", tier=1), mk("C2", "Acme was incorporated in Delaware.", date="2026-05-01"), mk("C3", "Raytheon was fined $200 million.", subject="Raytheon"),
          mk("C4", "The page of Acme was updated."), mk("C5", "Portugal amended its customs law.", subject="Portugal"), mk("C6", "Acme has a plant in Spain.", subq=2)]
    model = StubModel({"relevance": lambda m, s: {i: "no" if i == "C4" else "yes" for i in s["properties"]}})
    got, why = relevance.background(model, "Acme", ["", "Who owns Acme?", "Where is Acme?"], cs, ["Acme", "Portugal"])
    assert {k: [c.id for c in v] for k, v in got.items()} == {1: ["C1", "C2"], 2: ["C6"]} and why == ""      # records first; another firm, a country and a formality out
    many = [mk(f"C{i}", f"Acme owns firm {i}.") for i in range(1, 19)]
    assert len(relevance.background(model, "Acme", ["", "Who owns Acme?"], many, ["Acme"])[0][1]) == relevance.BACKGROUND_MAX

    class Down:
        def chat(self, *a, **k):
            raise RuntimeError("down")
    assert relevance.background(Down(), "Acme", ["", "Who owns Acme?"], cs, ["Acme"]) == ({}, "RuntimeError: down")


def test_background_is_printed_after_the_findings_and_never_twice():
    extra = {"C20": dataclasses.replace(claim(20, "Roe holds 3.58% of Acme."), tier=1), "C1": CLAIMS["C1"]}
    text, done = tidy.tidy(REPORT, {**CLAIMS, **extra}, {"C20"}, background=[("Who owns Acme?", [extra["C20"], CLAIMS["C1"]])])
    part = text.split("## Background")[1]
    assert "**Who owns Acme?**" in part and "3.58% of Acme" in part and "[C20]" in part
    assert "[C1]" not in part.split("\n## ")[0] and "C20" not in done["not_in_report"]
    assert "## Background" not in tidy.tidy(REPORT, CLAIMS, {"C4"})[0]


def test_background_tells_each_fact_once():
    same = [claim(1, "Jen-Hsun Huang beneficially owned 870,604,104 shares of NVIDIA as of March 23, 2026."),
            claim(2, "Jensen Huang holds 870,604,104 shares of NVIDIA, representing 3.58% of outstanding shares, as of March 23, 2026."),
            claim(3, "NVIDIA International, Inc. is a subsidiary of NVIDIA Corporation."), claim(4, "NVIDIA Singapore Pte Ltd is a subsidiary of NVIDIA Corporation."),
            claim(5, "ASML, located in the Netherlands, is a key supplier of equipment for Nvidia's supply chain."),
            claim(6, "Carl Zeiss SMT and Trumpf, located in Germany, are key suppliers of equipment for Nvidia's supply chain.")]
    assert [c.id for c in relevance._once(same)] == ["C2", "C3", "C4", "C5", "C6"]
    apart = [claim(1, "Roe was convicted of fraud by the court."), claim(2, "Roe was acquitted of all fraud by the court."), claim(3, "Acme was fined."),
             claim(4, "Acme was not fined."), claim(5, "Acme paid the fine of $5,000,000."), claim(6, "Acme never paid the fine of $5,000,000 set by the court.")]
    assert relevance._once(apart) == apart


def test_questions_that_weigh_the_matter_have_no_background():
    cs = [dataclasses.replace(claim(1, "The court found Acme unaware of the fraud."), subq=1)]
    model = StubModel({"relevance": lambda m, s: {i: "yes" for i in s["properties"]}})
    for q in ("Are there alternative explanations for the events?", "Who gains and who loses from this?", "What reasons were officially given?",
              "What are the official reasons given by Acme?", "Investigate Acme: what has happened since the first reports, up to May?"):
        assert relevance.background(model, "Acme", ["", q], cs, ["Acme"]) == ({}, "")
    assert relevance.background(model, "Acme", ["", "Who owns Acme?"], cs, ["Acme"])[0]


def test_an_abbreviation_keeps_its_stop():
    assert "Delaware, U.S. (" in tidy._as_stated(claim(1, "Acme is a firm of Delaware, U.S."))
    assert "fined Acme (" in tidy._as_stated(claim(2, "A court fined Acme."))


def test_a_pointer_to_background_needs_something_there():
    from investigator import empty_sections as ES
    report = REPORT.replace("## 1. What happened?", f"## 1. Who owns Acme?\n{ES.BEYOND}\n\n## 2. What happened?")
    c = claim(20, "Roe holds 3.58% of Acme.")
    assert ES.BEYOND in tidy.tidy(report, {**CLAIMS, "C20": c}, {"C20"}, background=[("Who owns Acme?", [c])])[0]
    text = tidy.tidy(report, CLAIMS, set(), background=[("Who owns Acme?", [CLAIMS["C1"]])])[0]          # told elsewhere already
    assert ES.BEYOND not in text and ES.ASIDE in text


def test_a_line_that_calls_unknown_what_the_report_tells_goes_only_with_claims_printed_there():
    report = ("# R\n\nAcme was fined [C2].\n\n" + relevance.GAPS_HEADING + "\n\n*Written question by question.*\n\n*   **Fined?** Not known whether Acme was fined.\n"
              "*   **Owner?** Not known who owns Acme.\n*   **Paid?** Not known whether it paid.\n")
    said = {"S1": {"answered": "yes", "claims": ["[C2]"]}, "S2": {"answered": "yes", "claims": ["C6"]}, "S3": {"answered": "part", "claims": ["C2"]}}
    two = lambda first, sure="yes": StubModel({"relevance": lambda m, s: {k: sure for k in s["properties"]} if "Below are" not in m[0]["content"] else first})
    text, gone, why = relevance.drop_answered(two(said), report, CLAIMS)
    assert "Fined?" not in text and "Owner?" in text and "Paid?" in text and why == ""       # C6 is not printed above
    assert [g["claims"] for g in gone] == [["C2"]] and "Acme was fined [C2]." in text
    text, gone, _ = relevance.drop_answered(two({k: said["S1"] for k in said}), report, CLAIMS)
    assert len(gone) == 3 and relevance.GAPS_HEADING not in text
    text, gone, _ = relevance.drop_answered(two({k: said["S1"] for k in said}, "no"), report, CLAIMS)
    assert text == report and gone == []                                                     # the second look disagrees
    joined = report.replace("Not known whether Acme was fined.", "Not known whether Acme was fined. Not known who told the press.")
    parts = {"S1": said["S1"], "S2": {"answered": "no", "claims": []}, "S3": {"answered": "no", "claims": []}, "S4": {"answered": "no", "claims": []}}
    text, gone, _ = relevance.drop_answered(two(parts), joined, CLAIMS)
    assert "*   **Fined?** Not known who told the press.\n" in text and len(gone) == 1        # its neighbour stays
    aside = report.replace(relevance.GAPS_HEADING, "## Annex: set aside\n\nAcme [C6].\n\n" + relevance.GAPS_HEADING)
    text, gone, _ = relevance.drop_answered(two(said), aside, CLAIMS)
    assert "Owner?" in text                                                                  # told only in an annex
    text, gone, why = relevance.drop_answered(StubModel({"relevance": lambda m, s: {}}), report, CLAIMS)
    assert text == report and gone == [] and why


def test_an_explanation_with_nothing_cited_against_it_stays_and_one_with_no_claim_for_it_goes():
    part = lambda n, f, a: f"**Explanation {n}: Reason {n}.**\n*   **For:** {f}\n*   **Against:** {a}\n\n"
    head = "## Competing explanations\n\n"
    text = tidy._explanations(head + part(1, "It paid [C1].", "None.") + part(2, "Talk of the town.", "None.") + part(3, "It was fined [C2].", "It denies it [C3]."))
    assert "**Against:** No claim against it is cited here." in text and "It denies it [C3]." in text
    assert "Talk of the town" not in text and "**Explanation 2: Reason 3.**" in text
    assert tidy._explanations(head + part(1, "It paid [C1].", "None.") + part(2, "Talk.", "None.")) == ""

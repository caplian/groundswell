"""report.md holds the findings only: process notes go to run_notes.md, a detector catches new ones."""
import glob
import json
import os

from investigator import runfmt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METHOD = ("**Method and limits.** Every claim below comes from a ledger of statements whose quotes were checked against "
          "the page text. 12 claims kept from 4 pages; 1 claims dropped because their quote was not found on the page. "
          "By source tier: 3 primary record, 9 reporting. " + runfmt.LEGAL)
BODY = ("# Investigation: Did Acme pay a fine?\n\n" + METHOD + "\n\n**Search health.** 6 searches; results came from: exa 40.\n\n"
        "*Starting point of the request: Acme was fined.*\n\n## What happened\nAcme paid $5 million on 2 March 2026 [C1].\n\n"
        "*1 sentence(s) withdrawn by the checks: now_is_old.*\n\n## 1. Q\n\nThe regulator confirmed it [C2].\n\n"
        "*2 claims could not be checked against the question \"Q\": it may have an answer elsewhere in this report.*\n"
        "*Left out: 3 claims from pages that name neither the case nor anyone in it (kept in claims.json).*\n\n"
        "*Withdrawn by the checks: timeline item 2.*\n\n*Sentence check: 1 sentence(s) give a number or date ...*\n\n"
        "## Sources\n| C1 | x |\n\n*Citation check: 1 citation(s) did not match any ledger claim and were removed.*\n")


def test_every_process_note_leaves_and_the_findings_stay_byte_for_byte():
    report, notes = runfmt.split_notes(BODY)
    assert len(notes) == 8 and runfmt.process_lines(report) == []
    assert report == ("# Investigation: Did Acme pay a fine?\n\n" + runfmt.LEGAL + "\n\n"
                      "*Starting point of the request: Acme was fined.*\n\n## What happened\nAcme paid $5 million on 2 March 2026 [C1].\n\n"
                      "## 1. Q\n\nThe regulator confirmed it [C2].\n\n## Sources\n| C1 | x |\n")


def test_the_detector_catches_what_the_split_does_not_know():
    for line in ("*7 claims were dropped by a new filter.*", "Searching took 14 minutes to gather.",
                 "*3 pages skipped by the screen.*", "**Search health.** reworded"):
        assert runfmt.process_lines(line) == [line], line
    for line in ("The court fined 3 companies and 2 banks over 10 years [C4].",
                 "Prosecutors read out 40 pages of the indictment [C9].", "| C3 | 12 claims kept | table row |"):
        assert runfmt.process_lines(line) == [], line


def test_a_report_with_no_notes_is_unchanged():
    text = "# Investigation: X\n\n## 1. Q\n\nAcme sold it [C1].\n"
    assert runfmt.split_notes(text) == (text, [])


def test_saved_reports_split_clean():
    """Every saved report in data/live: after the split nothing reads as process data (counts only: no text shown)."""
    paths = glob.glob(os.path.join(ROOT, "data", "live", "*", "report.md"))
    for p in paths:
        report, notes = runfmt.split_notes(open(p, encoding="utf-8").read())
        assert not runfmt.process_lines(report), os.path.basename(os.path.dirname(p))
        assert all(runfmt._PROCESS.search(n) for n in notes)        # the detector would have caught each known note


def test_a_run_writes_findings_and_notes_apart(tmp_path):
    import test_run_investigation as T
    r = T.go(tmp_path, "r", T.FakeWeb(), "live")
    report = open(os.path.join(r.out, "report.md")).read()
    notes = open(os.path.join(r.out, "run_notes.md")).read()
    assert "Method and limits" not in report and "Method and limits" in notes and runfmt.LEGAL in report
    rep = json.load(open(os.path.join(r.out, "report.json")))
    assert rep["process_lines_left"] == [] and rep["process_notes"]

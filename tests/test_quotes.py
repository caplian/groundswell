"""The quotes added after the writer. Every claim, quote, title and address here is invented."""
import json

from investigator import quotes

REPORT = """# What happened at Example Corp

*2026-01-02. An accusation is given with who makes it.*

## In short

The court fined Example Corp 5 million euros. (court.example, 2025-03-01) [C2] [C10] A study, PMC10905009, was withdrawn. [C3]

## Timeline

- **2025-03-01** The court fined the company. (court.example, 2025-03-01) [C2]

## Sources

- The ruling <https://court.example/ruling?a=1&b=2> [C2, C10]
- A study <https://journal.example/s> [C3]
"""
BY = {"C2": {"id": "C2", "quote": "The court  fined\nExample Corp.", "url": "https://court.example/ruling?a=1&b=2", "title": "The ruling"},
      "C3": {"id": "C3", "quote": '<script>alert("x")</script> withdrawn', "url": "javascript:alert(1)", "title": "<b>A study</b>"},
      "C10": {"id": "C10", "quote": "5 million euros", "url": "http://court.example/b", "title": ""},
      "C99": {"id": "C99", "quote": "not cited", "url": "https://other.example/"}}


def test_only_a_number_in_square_brackets_is_a_fact():
    assert quotes.cited(REPORT) == ["C2", "C3", "C10"]


def test_the_report_above_the_section_is_untouched_and_a_second_call_replaces_the_section():
    once = quotes.with_quotes(REPORT, BY)
    assert once.startswith(REPORT) and quotes.body(once) == REPORT
    assert quotes.with_quotes(once, BY) == once
    tail = once[len(REPORT):]
    assert "- **C2** \u201cThe court fined Example Corp.\u201d <https://court.example/ruling?a=1&b=2>" in tail
    assert "C99" not in tail and "not cited" not in tail


def test_an_address_that_is_not_http_is_never_a_link():
    assert "javascript:" not in quotes.with_quotes(REPORT, BY).split(quotes.HEAD)[1]
    page = quotes.page(REPORT, BY)
    assert 'href="javascript' not in page and "javascript:alert(1)" not in page


def test_the_page_escapes_what_pages_said_and_gives_each_fact_its_quote():
    page = quotes.page(REPORT, BY)
    assert "<script" not in page and "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page
    assert "<b>A study</b>" not in page and "&lt;b&gt;A study&lt;/b&gt;" in page
    for i in ("C2", "C3", "C10"):
        assert f'<div class="q" id="{i}">' in page and f'href="#{i}"' in page
    assert 'id="C99"' not in page
    assert 'href="https://court.example/ruling?a=1&amp;b=2"' in page
    assert "PMC10905009" in page and 'href="#C10905009"' not in page


def test_a_fact_with_no_stored_quote_says_so():
    text = quotes.with_quotes(REPORT, {})
    assert text.count("(no quote was stored for this fact)") == 3


def test_add_writes_both_files(tmp_path):
    (tmp_path / "report.md").write_text(REPORT, encoding="utf-8")
    (tmp_path / "gather.json").write_text(json.dumps({"ledger": list(BY.values())}), encoding="utf-8")
    assert quotes.add(str(tmp_path / "report.md"), str(tmp_path / "gather.json")) == 3
    assert (tmp_path / "report.md").read_text(encoding="utf-8").startswith(REPORT)
    assert (tmp_path / "report.html").read_text(encoding="utf-8").startswith("<!doctype html>")
    assert quotes.add(str(tmp_path / "report.md"), str(tmp_path / "gather.json")) == 3
    assert (tmp_path / "report.md").read_text(encoding="utf-8").count(quotes.HEAD) == 1


def test_a_quote_is_words_where_the_report_is_shown_as_markdown():
    by = {"C1": {"quote": 'See ![x](https://tracker.example/p.png) and <img src="https://tracker.example/q.png"> here', "url": "https://example.org/a"}}
    text = quotes.with_quotes("# T\n\nA sentence. [C1]\n", by)
    assert "![x]" not in text and "<img" not in text and "!\\[x](https://tracker.example/p.png)" in text and "&lt;img" in text
    page = quotes.page(text, by)
    assert "<img" not in page and "&lt;img src=" in page and "&amp;lt;" not in page


def test_the_page_says_first_that_a_program_wrote_it():
    page = quotes.page("# T\n\n*2026-01-01. A note.*\n\n## In short\n\nA sentence. [C1]\n", {"C1": {"quote": "q", "url": "https://example.org/a"}})
    assert page.index("<h1>T</h1>") < page.index("A program wrote this report and it can be wrong.") < page.index("A note.")

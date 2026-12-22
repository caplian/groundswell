"""The analysis stage on a synthetic run: the code-built parts do not depend on the wall clock, the gate does not trust
a model that marks too much, routing keeps only valid items, and a network edge stands only on claims that name both
parties."""
import dataclasses
import datetime
import json
import time
import types

from investigator import analysis as AN
from investigator.io014 import Claim


def claim(cid, subq, text, subject="Acme Widget Ltd", quote=None, url="https://gov.example/a", tier=1, date=""):
    return Claim(id=cid, subq=subq, claim=text, subject=subject, quote=quote or text, url=url, title="", tier=tier,
                 status="documented", attribution="", date=date, originator="", origins=[], repeats=1,
                 corroborated_by=1, also=[], found_at=0.0)


LEDGER = [claim("C1", 0, "Acme Widget Ltd shipped 40 units to Ruritania."),
          claim("C2", 1, "The ministry fined Acme Widget Ltd 2 million euros.", url="https://news.example/b", tier=2),
          claim("C3", 1, "Beta Corp owns Acme Widget Ltd, the filing says.", url="https://gov.example/c"),
          claim("C4", 1, "Rovers FC won the league.", subject="Rovers FC", url="https://news.example/d",
                tier=2)]


class Replies:
    def __init__(self, **by_kind):
        self.by_kind = by_kind

    def chat(self, kind, messages, schema=None, **fields):
        return json.dumps(self.by_kind.get(kind, {}))


def gathered():
    return types.SimpleNamespace(question="Investigate the Acme Widget export case", premise="Acme exported.",
                                 parties=["Acme Widget Ltd"], scope=["Acme exported.", "Was Acme fined?", "Who owns it?"],
                                 ledger=list(LEDGER), screened={}, looked_up=[], kinds={},
                                 counters={"pages_read": 4, "dropped_quotes": 1})


MODEL = Replies(other_matters={"other": {"C4": "league football", "C1": "names the request: kept"}},
                route={"routes": {"C3": [2, True, "1", 99], "C2": [0]}},
                network={"edges": [{"a": "Beta Corp", "relation": "owns", "b": "Acme Widget Ltd", "claims": ["C3"]},
                                   {"a": "Gamma Ltd", "relation": "owns", "b": "Acme Widget Ltd", "claims": ["C3"]},
                                   {"a": "the company", "relation": "fined", "b": "Acme Widget Ltd",
                                    "claims": ["C2"]}]})


def test_analysis_on_a_synthetic_run():
    an = AN.analyse(MODEL, gathered(), day=datetime.date(2024, 4, 25))
    assert an.off == {"C4": "league football"}                  # a claim naming the request is never set apart
    assert an.also == {"C3": [2], "C2": [0]}                    # bools, strings and unknown items dropped
    from investigator import render as rd
    assert an.network == [{"a": "Beta Corp", "rel": "owns", "b": "Acme Widget Ltd", "ids": ["C3"], "tier": 1}]
    rows = [l for l in rd.network_table(an.network, an.network_top).split("\n") if l.startswith(("| Beta", "| Gamma"))]
    assert rows == ["| Beta Corp | owns | Acme Widget Ltd | C3 | T1 |"]   # Gamma is not in C3; "the company" unnamed
    assert an.network_left_out == ["the company | fined | Acme Widget Ltd"]
    assert "4 claims kept from 4 pages; 1 claims dropped" in an.method
    assert an.other.startswith("## Other matters in the sources") and "[C4]" in an.other
    assert an.search == ""                                      # a replayed tape keeps no engine health


def test_a_model_marking_too_much_is_not_trusted():
    g = gathered()
    letters = "BCDFGHJ"
    g.ledger = LEDGER + [claim(f"C{i}", 1, f"Zorro{letters[i - 5]} Ltd opened a shop.", subject=f"Zorro{letters[i - 5]} Ltd",
                               url=f"https://x.example/{i}") for i in range(5, 12)]
    model = Replies(other_matters={"other": {c.id: "elsewhere" for c in g.ledger}})
    off, proposed = AN.other_matters(model, g.question, g.ledger, g.parties)
    assert off == {} and len(proposed) > 0.4 * len(g.ledger)
    assert len(AN.A.removable_off(proposed, g.ledger, g.question, g.parties)) > 0.4 * len(g.ledger)   # the limit decided


def test_no_wall_clock(monkeypatch):
    """The same run analysed on two other dates (wall clock and calendar year) gives byte-identical parts."""
    def at(stamp):
        monkeypatch.setattr(time, "time", lambda: stamp)
        monkeypatch.setattr(time, "gmtime", lambda *a: time.struct_time(time.localtime(stamp)[:9]))
        return json.dumps(AN.analyse(MODEL, gathered(), day=datetime.date(2024, 4, 25)).__dict__, sort_keys=True,
                          default=str)
    assert at(1_700_000_000) == at(2_000_000_000)


def test_report_frame_puts_each_lead_round_under_its_header():
    from investigator import pipeline
    from investigator import render as rd
    an = AN.Analysis(off={}, off_proposed={}, also={}, network=[], network_top=[], network_nodes=[], network_left_out=[], screened={},
                     lists="", method="**Method and limits.** x\n", search="", other="", sources="## Sources")
    secs = [{"item": 0, "text": "## Premise check\nP [C1]"}, {"item": 1, "text": "## 1. Q\nA [C2]"},
            {"item": 3, "text": "### Lead: L1\nB [C3]"}, {"item": 4, "text": "### Lead: L2\nC [C3]"},
            {"item": 6, "text": "### Lead: L3\nD [C9]"}]
    md, _ = rd.render_report("Q?", LEDGER, an, secs, "", {2: 1, 5: 2}, datetime.date(2024, 4, 25))
    heads = [l for l in md.split("\n") if l.startswith("#")]
    assert heads == ["# Investigation: Q?", "## Premise check", "## 1. Q", "## Leads followed from the evidence (round 1)",
                     "### Lead: L1", "### Lead: L2", "## Leads followed from the evidence (round 2)", "### Lead: L3",
                     "## Sources"]
    assert "[unknown citation]" in md and "*Citation check: 1 citation(s)" in md     # C9 is not in the ledger


class Judge:
    """Answers "yes" for the claims whose text has `word`; a call over more than `cut` claims comes back cut off."""
    def __init__(self, word, cut=99):
        self.word, self.cut, self.calls = word, cut, []

    def chat(self, kind, messages, schema=None, **fields):
        ids = schema["required"]
        self.calls.append(len(ids))
        if len(ids) > self.cut:
            return '{"C1": "y'
        rows = dict(l.split(" | ", 1) for l in messages[0]["content"].split("\n") if l.startswith("C") and " | " in l)
        return json.dumps({i: "yes" if self.word in rows[i] else "no" for i in ids})


def test_each_claim_gets_one_answer_and_nothing_goes_to_the_premise():
    case = [claim(f"C{i}", 1 if i % 2 else 2, f"Acme paid fine {i}." if i < 5 else f"Beta Corp filed report {i}.", url=f"https://x.example/{i}")
            for i in range(1, 9)]
    scope = ["Acme exported.", "Was Acme fined?", "Who owns it?", "What did regulators say?", "Official records on Beta Corp: filings",
             "Official records on Holdings Ltd: filings"]
    also, unjudged = AN.route_each(Judge("fine"), scope, case, True, 4, ["Acme Widget Ltd"], lambda: False)
    assert all(0 not in v for v in also.values())                            # the premise takes nothing
    assert {k for k, v in also.items() if 3 in v} == {"C1", "C2", "C3", "C4"}  # the model's yes, claim by claim
    assert {k for k, v in also.items() if 4 in v} == {"C5", "C6", "C7", "C8"}  # a records lead: the claims naming it
    assert not any(5 in v for v in also.values()) and unjudged == {}          # no distinctive word: none
    model = Judge("fine", cut=5)
    also, unjudged = AN.route_each(model, scope[:4], case, True, 4, [], lambda: False)
    assert model.calls == [8, 4, 4] and {k for k, v in also.items() if 3 in v} == {"C1", "C2", "C3", "C4"}   # asked again in halves
    also, unjudged = AN.route_each(Judge("fine", cut=1), scope[:4], case, True, 4, [], lambda: False)
    assert also == {} and unjudged == {"What did regulators say?": [c.id for c in case]}
    assert "8 claims could not be checked against the question" in AN.unrouted_note(unjudged)


def test_a_question_told_only_by_the_press_is_shown_the_official_claims_found_elsewhere():
    from investigator import pipeline
    official = dataclasses.replace(claim("C1", 0, "The reason was fine print."), tier=1, date="2026-01-02")
    other = dataclasses.replace(claim("C2", 0, "The board met."), tier=1)
    press = dataclasses.replace(claim("C3", 1, "The Daily says it was a fine mess."), tier=2)
    elsewhere = dataclasses.replace(claim("C4", 2, "Another fine story."), tier=2)
    recorded = dataclasses.replace(claim("C5", 2, "The filing names the owner."), tier=1)
    case = [official, other, press, elsewhere, recorded]
    model = Judge("fine")
    also, _ = AN.route_each(model, ["Acme.", "What reasons were officially given?", "Who owns it?"], case, True, 3, [], lambda: False)
    assert also == {"C1": [1]} and model.calls == [3]                 # only official claims are judged; question 2 has its own
    case = [dataclasses.replace(c, also=also.get(c.id, [])) for c in case]
    assert [c.id for c in pipeline.with_official([case[2]], case, 1)] == ["C1", "C3"]      # the record first
    assert pipeline.with_official([case[4]], case, 2) == [case[4]] and pipeline.with_official([], case, 1) == []

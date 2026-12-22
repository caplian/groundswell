"""The cross part on synthetic claims: validators, code's undated split, the date rule (year-only claim), render
layout, retries that ask only for the failing part, item-level withdrawal."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from investigator import cross
from sender_client import client_for
from test_structured import claim

CLAIMS = {
    "C1": claim("C1", "Acme paid a fine of $5 million on 2 March 2026.", date="2026-03-02"),
    "C2": claim("C2", "Acme paid a fine of $6 million.", status="reported", tier=2, attribution="Reuters", date="2026-03-02"),
    "C3": claim("C3", "Acme was founded in 1990.", date="1990"),
    "C4": claim("C4", "Acme restructured its board.", date=""),
}
IDS = list(CLAIMS)
DAY = datetime.date(2026, 3, 10)
GOOD = {"explanations": [{"title": "A penalty for the conduct", "for": [{"text": "Acme paid a fine of $5 million.", "claims": ["C1"]}],
                          "against": [], "confirm": "A regulator's order.", "refute": "A refund of the fine.", "missing": "Who decided it."}],
        "contradictions": [{"a": "C1", "b": "C2", "what": "The amount of the fine", "measure": "fine amount"}],
        "timeline": [{"date": "2026-03-02", "claims": ["C1"], "event": "Acme paid the fine."},
                     {"date": "", "claims": ["C4"], "event": "Acme restructured its board."}],
        "gaps": [{"text": "Who approved the payment is not established.", "claims": []}],
        "leads": [{"text": "Request the regulator's order."}]}


def checks(parts):
    return {p.check for p in cross.validate(parts, IDS, CLAIMS)}


def with_(part, value):
    d = json.loads(json.dumps(GOOD))
    d[part] = value
    return d


def test_good_parts_have_no_problems():
    assert cross.validate(GOOD, IDS, CLAIMS) == []


def test_validators():
    assert "claim_ids:explanations" in checks(with_("explanations", [dict(GOOD["explanations"][0], **{"for": []})]))
    assert "pair:contradictions" in checks(with_("contradictions", [{"a": "C1", "b": "C1", "what": "x", "measure": "y"}]))
    dup = [GOOD["contradictions"][0], {"a": "C2", "b": "C1", "what": "The amount", "measure": "fine amount"}]
    assert "pair:contradictions" in checks(with_("contradictions", dup))
    assert "numbers_not_in_cited_claims:contradictions" in checks(
        with_("contradictions", [{"a": "C1", "b": "C2", "what": "$9 million or $5 million", "measure": "fine"}]))
    assert "numbers_not_in_cited_claims:explanations" in checks(
        with_("explanations", [dict(GOOD["explanations"][0], missing="Whether the 2019 audit found it.")]))
    assert "numbers_not_in_cited_claims:leads" in checks(with_("leads", [{"text": "Request the 2031 filing."}]))
    assert "ledger_statements:gaps" in checks(with_("gaps", [{"text": "The ledger does not say who paid.", "claims": []}]))
    assert "influence:explanations" in checks(
        with_("explanations", [dict(GOOD["explanations"][0], title="Acme paid at the request of the government")]))


def test_date_rule_year_only_claim():
    assert "date:timeline" in checks(with_("timeline", [{"date": "1990-05", "claims": ["C3"], "event": "Acme was founded."}]))
    assert "date:timeline" not in checks(with_("timeline", [{"date": "1990", "claims": ["C3"], "event": "Acme was founded."}]))
    assert "date:timeline" not in checks(with_("timeline", [{"date": "2026", "claims": ["C1"], "event": "Acme paid the fine."}]))
    assert "date:timeline" in checks(with_("timeline", [{"date": "2026-03-05", "claims": ["C1"], "event": "Acme paid the fine."}]))


def test_undated_decided_by_code_and_layout():
    text = cross.render(GOOD, CLAIMS)
    assert "**Explanation 1: A penalty for the conduct.**" in text and "*   **For:** Acme paid a fine of $5 million [C1]." in text
    assert "*   **Against:** None." in text
    assert ("*   **The amount of the fine:** Acme paid a fine of $5 million on 2 March 2026 [C1] against "
            "Acme paid a fine of $6 million [C2].") in text
    tl = text[text.index("## Timeline"):text.index("## What the evidence")]
    assert "*   **2026-03-02:** Acme paid the fine [C1]." in tl and tl.index("**Undated**") < tl.index("restructured")
    moved = cross.render(with_("timeline", [{"date": "2025", "claims": ["C4"], "event": "Acme restructured its board."}]), CLAIMS)
    assert "**Undated**" in moved and "**2025:**" not in moved          # the writer's date is ignored when claims give none
    assert cross.render(with_("contradictions", []), CLAIMS).count("None found.") == 1


class Stub:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, body):
        self.bodies.append(body)
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return json.dumps(r)


def test_retry_asks_only_for_failing_part():
    bad = with_("leads", [{"text": "Request the 2031 filing."}])
    stub = Stub(bad, {"leads": [{"text": "Request the regulator's order."}]})
    r = cross.write_cross(client_for(stub), "Investigate Acme", list(CLAIMS.values()), CLAIMS, DAY)
    assert len(r.attempts) == 2 and r.attempts[1]["parts"] == ["leads"] and not r.dropped_parts
    assert list(stub.bodies[1]["response_format"]["json_schema"]["schema"]["properties"]) == ["leads"]
    assert "Request the regulator's order." in r.text and "2031" not in r.text and "Acme paid the fine [C1]" in r.text


def test_item_still_failing_is_withdrawn_alone():
    bad = with_("timeline", GOOD["timeline"] + [{"date": "2026-04-01", "claims": ["C1"], "event": "Acme appealed."}])
    r = cross.write_cross(client_for(Stub(bad)), "Investigate Acme", list(CLAIMS.values()), CLAIMS, DAY)
    assert r.dropped_parts == ["timeline item 3"] and "Acme appealed" not in r.text and "Acme paid the fine [C1]" in r.text
    assert "*Withdrawn by the checks: timeline item 3.*" in r.text


def test_stale_part_not_kept_when_retry_breaks_it():
    bad = with_("leads", [{"text": "Request the 2031 filing."}])
    stub = Stub(bad, {"leads": "not a list"}, {"leads": [{"text": "Request the order."}]})
    r = cross.write_cross(client_for(stub), "Investigate Acme", list(CLAIMS.values()), CLAIMS, DAY)
    assert len(r.attempts) == 3 and r.attempts[1]["problems"][0]["check"] == "schema:leads" and "2031" not in r.text


def test_empty_parts_never_leave_an_empty_heading():
    from investigator import cross as cx
    text = cx.render({"explanations": [], "contradictions": [], "timeline": [], "gaps": [], "leads": []}, {})
    for h in ("## Contradictions", "## Timeline", "## What the evidence does not establish",
              "## Open leads for a human reporter"):
        assert h + "\n\nNone found." in text
    assert "\n\n\n" not in text


def test_title_cause_feedback_names_the_factor():
    from investigator import cross as cx, sentences as sx
    got = {t: cx._factor_of(t, sx.CAUSE_ANY.search(t)) for t in (
        "Resignation driven by personal conduct and policy violations", "MCAS caused the crashes",
        "The crashes were caused by MCAS reacting to erroneous AOA sensor data")}
    assert got == {"Resignation driven by personal conduct and policy violations": "Personal conduct and policy violations",
                   "MCAS caused the crashes": "MCAS",
                   "The crashes were caused by MCAS reacting to erroneous AOA sensor data": "MCAS reacting to erroneous AOA sensor data"}


def test_evidence_names_its_source_and_lists_are_capped():
    """A line resting on a claim that is not a documented T1 record names who says it; each list keeps six items."""
    item = {"text": "Acme paid a fine of $6 million.", "claims": ["C2"]}
    parts = with_("explanations", [dict(GOOD["explanations"][0], **{"for": [item] * 8, "against": [item]})])
    parts["timeline"] = [{"date": "2026-03-02", "claims": ["C2"], "event": "Acme paid the fine."}]
    text = cross.render(parts, CLAIMS)
    line = next(l for l in text.splitlines() if l.startswith("*   **For:**"))
    assert line.count("(according to Reuters) [C2].") == 6
    assert "*   **Against:** Acme paid a fine of $6 million (according to Reuters) [C2]." in text
    assert "*   **2026-03-02:** Acme paid the fine (according to Reuters) [C2]." in text
    said = with_("explanations", [dict(GOOD["explanations"][0], **{"for": [
        {"text": "Reuters reported that Acme paid a fine of $6 million.", "claims": ["C2"]}]})])
    assert "*   **For:** Reuters reported that Acme paid a fine of $6 million [C2]." in cross.render(said, CLAIMS)
    assert "*   **For:** Acme paid a fine of $5 million [C1]." in cross.render(GOOD, CLAIMS)
    assert "too_many:explanations" in checks(parts)
    assert cross.PART_SCHEMAS["explanations"]["items"]["properties"]["for"]["maxItems"] == 6

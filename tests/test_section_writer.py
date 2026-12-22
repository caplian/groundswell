"""The section writer with a scripted stub model (no network, no GPU): retries with named reasons, withdrawal with a
visible note, run retry budget, invalid JSON, call store."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from investigator import llm
from sender_client import client_for
from investigator.section_writer import Budget, write_section
from test_structured import CLAIMS

DAY = datetime.date(2026, 3, 10)
GOOD = {"sentences": [{"text": "Acme paid a fine of $5 million on 2 March 2026.", "claims": ["C1"], "kind": "fact"},
                      {"text": "The claims found for this question do not say who approved it.", "claims": [], "kind": "gap"}]}
BAD = {"sentences": [{"text": "Acme paid a fine of $9 million.", "claims": ["C1"], "kind": "fact"},
                     {"text": "The claims found for this question do not say who approved it.", "claims": [], "kind": "gap"}]}


class Stub:
    def __init__(self, *replies):
        self.replies, self.bodies = list(replies), []

    def __call__(self, body):
        self.bodies.append(body)
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return r if isinstance(r, str) else json.dumps(r)


def run(stub, tmp=None, budget=None):
    store = llm.CallStore(str(tmp / "calls.jsonl")) if tmp else None
    client = client_for(stub, store)
    own = [CLAIMS["C1"], CLAIMS["C2"]]
    return write_section(client, "## 1. What happened", "What happened?", own, CLAIMS, DAY, budget=budget)


def test_good_first_time(tmp_path):
    stub = Stub(GOOD)
    r = run(stub, tmp_path)
    assert len(r.attempts) == 1 and not r.withdrawn and not r.fallback_edits
    assert r.text.startswith("## 1. What happened\n**Documented**\nAcme paid a fine of $5 million on 2 March 2026 [C1].")
    body = stub.bodies[0]
    assert body["response_format"]["type"] == "json_schema" and "C1 | documented" in body["messages"][0]["content"]
    rows = [json.loads(l) for l in open(tmp_path / "calls.jsonl")]
    assert len(rows) == 1 and rows[0]["kind"] == "section" and rows[0]["reply"] == json.dumps(GOOD)


def test_retry_names_check_and_sentence():
    stub = Stub(BAD, GOOD)
    r = run(stub)
    assert len(r.attempts) == 2 and not r.withdrawn
    fb = stub.bodies[1]["messages"][-1]["content"]
    assert "[numbers_not_in_cited_claims]" in fb and '"Acme paid a fine of $9 million."' in fb
    assert stub.bodies[1]["messages"][-2] == {"role": "assistant", "content": json.dumps(BAD)}


def test_still_bad_after_retries_is_withdrawn_with_note():
    r = run(Stub(BAD))
    assert len(r.attempts) == 3 and len(r.withdrawn) == 1
    assert "$9 million" not in r.text and "*1 sentence(s) withdrawn by the checks: numbers_not_in_cited_claims.*" in r.text


def test_run_budget_stops_retries():
    b = Budget(run_retries=1)
    r1, r2 = run(Stub(BAD), budget=b), run(Stub(BAD), budget=b)
    assert len(r1.attempts) == 2 and len(r2.attempts) == 1 and b.run_retries == 0


def test_invalid_json_is_a_schema_problem_then_retried():
    stub = Stub("not json", GOOD)
    r = run(stub)
    assert len(r.attempts) == 2 and r.attempts[0]["problems"][0]["check"] == "schema" and not r.withdrawn


def test_store_keeps_errors_scrubbed(tmp_path):
    store = llm.CallStore(str(tmp_path / "c.jsonl"))
    store.add("section", [{"role": "user", "content": "x"}], {}, "", 0.1, "RuntimeError: HTTP 401 api_key=abcdefghijkl123")
    row = json.loads(open(tmp_path / "c.jsonl").read())
    assert "abcdefghijkl123" not in row["error"] and "[redacted]" in row["error"]


def test_cut_off_reply_is_named():
    def send(body, n=[0]):
        n[0] += 1
        return {"content": '{"sentences": [{"text": "Acme', "finish_reason": "length"} if n[0] == 1 else \
            {"content": json.dumps(GOOD), "finish_reason": "stop"}
    client = client_for(send)
    r = write_section(client, "## 1. X", "X?", [CLAIMS["C1"]], CLAIMS, DAY)
    assert "cut off" in r.attempts[0]["problems"][0]["reason"] and len(r.attempts) == 2 and client.last_finish == "stop"


def test_detector_reason_is_readable():
    from investigator.section_writer import _item_text
    assert _item_text(("Acme paid.", ["C1"], ["9"])) == "Acme paid." and _item_text("x\ny") == "x y"


def test_malformed_item_never_withdraws_a_valid_sentence():
    mixed = {"sentences": [{"text": "broken"}] + GOOD["sentences"]}
    r = run(Stub(mixed))
    assert len(r.attempts) == 3 and not r.withdrawn and "Acme paid a fine of $5 million on 2 March 2026 [C1]." in r.text


def test_store_redacts_known_secrets_and_params_keeps_prompts(tmp_path):
    store = llm.CallStore(str(tmp_path / "c.jsonl"), secrets=["sekret-token-123"])
    store.add("x", [{"role": "user", "content": "bearer securities and a token governance vote; sekret-token-123"}],
              {"model": "m", "Authorization": "Bearer abcdefghijklmnop"}, "reply mentions sekret-token-123", 0.1)
    row = json.loads(open(tmp_path / "c.jsonl").read())
    raw = json.dumps(row)
    assert "sekret-token-123" not in raw and "abcdefghijklmnop" not in raw
    assert "bearer securities and a token governance vote" in row["messages"][0]["content"]   # claim text kept as sent
    assert row["redactions"] == 3


def test_an_unstated_order_is_asked_once_and_never_withdrawn():
    joined = {"sentences": [{"text": "Acme paid a fine of $5 million following the second event.", "claims": ["C1", "C2"], "kind": "reported"}, GOOD["sentences"][1]]}
    stub = Stub(joined)
    r = run(stub)
    asked = [[p["check"] for p in a["problems"]].count("order_not_in_claims") for a in r.attempts]
    assert asked[0] == 1 and not any(asked[1:])
    assert not any("order_not_in_claims" in w["reasons"] for w in r.withdrawn)

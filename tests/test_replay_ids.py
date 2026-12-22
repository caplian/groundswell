"""A replay's recorded analysis answers name claims by the run's ids; ours can differ after a claim our rules drop."""
import types

from investigator import replay


import pytest


def c(i, url, quote, claim=""):
    return types.SimpleNamespace(id=i, url=url, quote=quote, claim=claim or f"claim of {quote}")


def test_ids_follow_page_quote_and_claim():
    theirs = [c("C1", "u1", "a  b"), c("C2", "u1", "dropped"), c("C3", "u2", "x")]
    ours = [c("C1", "u1", "a b"), c("C2", "u2", "x")]
    assert replay.id_map(theirs, ours) == {"C1": "C1", "C3": "C2"}


def test_two_claims_from_one_quote_keep_their_own_ids():
    theirs = [c("C1", "u", "q", "Acme paid $5m."), c("C2", "u", "q", "Acme admitted fraud."), c("C3", "u", "q", "Beta.")]
    ours = [c("C1", "u", "q", "Acme admitted fraud."), c("C2", "u", "q", "Beta.")]
    assert replay.id_map(theirs, ours) == {"C2": "C1", "C3": "C2"}


def test_an_ambiguous_match_stops():
    with pytest.raises(replay.AmbiguousIds):
        replay.id_map([c("C1", "u", "q", "A.")], [c("C1", "u", "q", "A."), c("C2", "u", "q", "A.")])
    with pytest.raises(replay.AmbiguousIds):
        replay.id_map([c("C1", "u", "q", "A."), c("C2", "u", "q", "A.")], [c("C1", "u", "q", "A.")])


def test_recorded_answers_are_mapped():
    rec = {"sentence_check": {"other_matters": {"C3": "Other thing", "C2": "Gone"}},
           "ledger": [{"id": "C3", "also": [1]}],
           "result": "| Acme | owns | Beta | C1, C2, C3 | T1 |\n"}
    ans = replay.recorded_analysis(rec, lambda: {"C1": "C1", "C3": "C2"})
    assert ans["other_matters"]([], None) == {"other": {"C2": "Other thing"}}
    assert ans["route"]([], None) == {"routes": {"C2": [1]}}
    assert ans["network"]([], None)["edges"][0]["claims"] == ["C1", "C2"]
    assert replay.recorded_analysis(rec)["other_matters"]([], None) == {"other": {"C3": "Other thing", "C2": "Gone"}}

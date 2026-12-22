"""Where each proceeding stands: which claims the section gets, and that "now" is never an older or an undated state."""
from __future__ import annotations

import json

from investigator import proceedings as P
from investigator.claims import by_id
from investigator.model import StubModel
from investigator.io014 import Claim

Q = "Investigate the Acme bribery case"


def claim(n, text, date="", status="documented", subq=1):
    return Claim(id=f"C{n}", subq=subq, claim=text, subject="Roe", quote=text, url="https://news.example/a", title="Acme", tier=2,
                 status=status, attribution="the court", date=date, originator="", origins=[], repeats=1, corroborated_by=1,
                 also=[], found_at=0.0, date_note="")


LEDGER = [claim(1, "The court sentenced John Roe to 10 years in prison.", "2024-06-06"),
          claim(2, "The Supreme Court reduced John Roe's sentence to 8 years.", "2026-10-15"),
          claim(3, "Jane Doe was accused of active corruption.", "2024-10-28", "alleged"),
          claim(4, "Jane Doe's case is in the trial phase with a pending verdict."),
          claim(5, "Acme has 400 shareholders.", "2025-01-01")]


def step(text, *ids, kind="reported"):
    return {"text": text, "claims": list(ids), "kind": kind}


def answer(*now):
    return {"proceedings": [
        {"name": "John Roe: bribes paid by Acme", "steps": [step("The court sentenced John Roe to 10 years in prison.", "C1")], "now": now[0]},
        {"name": "Jane Doe: active corruption", "steps": [step("Jane Doe was accused of active corruption.", "C3", kind="alleged")],
         "now": now[1]}]}


def write(*replies):
    left = list(replies)
    model = StubModel({"proceedings": lambda m, s: left.pop(0) if len(left) > 1 else left[0]})
    given = P.steps(LEDGER)
    return P.write(model, Q, given, by_id(LEDGER)), model


def test_the_claims_given_are_dated_legal_steps_and_no_undated_state():
    assert [c.id for c in P.steps(LEDGER)] == ["C1", "C3", "C2"]      # oldest first; C4 says "is pending" with no date
    assert P.steps(LEDGER[4:]) == []                                  # nothing legal: no section
    assert "C5" in [c.id for c in P.steps(LEDGER, also=(1,))]


def test_each_proceeding_ends_with_its_newest_step():
    good = answer(step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2"), step("Jane Doe was accused of active corruption.", "C3", kind="alleged"))
    r, model = write(good)
    assert len(r.attempts) == 1 and not r.withdrawn
    assert r.text.startswith(P.HEADING) and "**John Roe: bribes paid by Acme**" in r.text
    assert r.text.count("**Now:**") == 2 and "8 years (according to the court) [C2]" in r.text


def test_an_old_state_is_sent_back_then_replaced_by_the_last_date():
    old = {"proceedings": [{"name": "John Roe: bribes", "steps": [step("The court sentenced John Roe to 10 years in prison.", "C1"),
                            step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2")],
                            "now": step("John Roe is sentenced to 10 years in prison.", "C1")}]}
    r, _ = write(old)
    assert len(r.attempts) == 3 and [w["reasons"] for w in r.withdrawn] == [["now_is_old"]]
    assert "**Now:** The Supreme Court reduced John Roe's sentence to 8 years (2026-10-15) (according to the court) [C2]." in r.text
    assert "John Roe is sentenced" not in r.text


def test_now_may_not_name_a_phase_no_cited_claim_states():
    r, _ = write(answer(step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2"), step("Jane Doe is on trial.", "C3")))
    assert ["not_in_cited_claims"] in [w["reasons"] for w in r.withdrawn] and "on trial" not in r.text


def test_the_newest_step_left_out_is_asked_for():
    r, _ = write(answer(step("The court sentenced John Roe to 10 years in prison.", "C1"), step("Jane Doe was accused of active corruption.", "C3")))
    assert any(p["check"] == "newest_unused" for p in r.attempts[0]["problems"]) and not r.withdrawn


def test_an_outcome_is_never_credited_to_another_person():
    roe, doe = step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2"), step("Jane Doe was accused of active corruption.", "C3", kind="alleged")
    for wrong in (step("The Supreme Court reduced Jane Doe's sentence to 8 years.", "C2"), step("Jane Doe was convicted.", "C3"),
                  step("Jane Doe was found guilty.", "C3"), step("John Roe and Jane Doe were sentenced to 10 years in prison.", "C1", "C3")):
        r, _ = write(answer(roe, wrong))
        assert any(w["sentence"] == wrong["text"] for w in r.withdrawn), wrong["text"]
        assert "**Now:** Jane Doe was accused of active corruption (2024-10-28)" in r.text
    assert not write(answer(roe, doe))[0].withdrawn


def test_a_withdrawn_now_still_gives_its_newest_claim_and_an_unplaced_step_is_told():
    r, _ = write(answer(step("The Supreme Court's final ruling reduced John Roe's sentence to 8 years.", "C2"), step("Jane Doe was accused of active corruption.", "C3")))
    assert "**Now:** The Supreme Court reduced John Roe's sentence to 8 years (2026-10-15)" in r.text
    r, _ = write(answer(step("The court sentenced John Roe to 10 years in prison.", "C1"), step("Jane Doe was accused of active corruption.", "C3")))
    assert "**Newer, not placed above:** The Supreme Court reduced John Roe's sentence to 8 years (2026-10-15)" in r.text


def test_nothing_usable_means_no_section():
    assert write({"proceedings": []})[0] is None


MORE = LEDGER + [claim(6, "The prosecutor requested that John Roe be sentenced to 12 years in prison.", "2024-05-01"),
                 claim(7, "Mary Roe was sentenced to four years in prison, suspended.", "2024-06-06")]


def problems(name, *steps_then_now):
    sents = [P.st.Sentence(s["text"], s["claims"], s["kind"]) for s in steps_then_now]
    return {p.check for _, p in P.check([(name, sents)], [c.id for c in MORE], by_id(MORE))}


def test_requests_shared_surnames_headings_and_other_words_for_an_outcome():
    ok = step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2")
    assert problems("John Roe: bribery", ok) == set()
    assert "wrong_person" in problems("John Roe: bribery", step("John Roe was sentenced to 12 years in prison.", "C6"), ok)
    assert problems("John Roe: bribery", step("The prosecutor requested that John Roe be sentenced to 12 years in prison.", "C6"), ok) == set()
    assert "wrong_person" in problems("Roe: bribery", step("John Roe was sentenced to four years in prison.", "C7"), ok)
    doe = step("Jane Doe was accused of active corruption.", "C3", kind="alleged")
    assert problems("Jane Doe: active corruption", doe) == set()
    assert "wrong_person" in problems("Jane Doe: convicted of corruption", doe)
    for said in ("Jane Doe was jailed.", "Jane Doe foi condenada.", "Jane Doe foi absolvida.", "Jane Doe was cleared."):
        assert "wrong_person" in problems("Jane Doe: active corruption", step(said, "C3")), said


def test_a_failed_now_never_takes_the_outcome_of_another_case():
    roe = step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2")
    for now in (step("Jane Doe was convicted and the verdict is final.", "C3", "C2"), step("Jane Doe awaits a verdict.", "C3", "C2")):
        text = write(answer(roe, now))[0].text
        assert "8 years" not in text.split("**Jane Doe: active corruption**")[1], now["text"]


def test_a_short_and_a_long_form_of_a_name_are_one_person():
    two = [claim(1, "João Manso Neto was accused."), claim(2, "Manso Neto was charged."), claim(3, "Mary Roe and John Roe met.")]
    assert P.full_names(two) == {"neto": {"manso neto"}, "roe": {"mary roe", "john roe"}}


def test_a_bare_shared_surname_a_prison_term_and_a_penalty_as_requested():
    roe = step("The Supreme Court reduced John Roe's sentence to 8 years.", "C2")
    for bad in (step("Roe was sentenced to four years in prison, suspended.", "C7"),
                step("John Roe was sentenced to 12 years, as the prosecutor requested.", "C6")):
        assert "wrong_person" in problems("John Roe: bribery", bad, roe), bad["text"]
    for bad in (step("Jane Doe received a prison sentence.", "C3"), step("Jane Doe lost and is in prison.", "C3")):
        assert "wrong_person" in problems("Jane Doe: active corruption", bad), bad["text"]


def test_a_bare_shared_surname_is_written_in_full_when_the_claims_name_one_person():
    known, by = P.full_names(MORE), by_id(MORE)
    say = lambda text, *ids: P.spell_out(P.st.Sentence(text, list(ids), "reported"), known, by).text
    assert say("The ruling changed nothing for Roe.", "C2") == "The ruling changed nothing for John Roe."
    assert say("The ruling kept Roe's house.", "C2") == "The ruling kept Roe's house."
    assert say("The ruling changed nothing for Jane Roe.", "C2") == "The ruling changed nothing for Jane Roe."
    assert say("Roe was sentenced to four years.", "C7") == "Roe was sentenced to four years."      # an outcome: sent back for the name
    both = by_id(MORE + [claim(9, "Roe was sentenced to 10 years and his wife, Mary Roe, to four years.")])
    alone = P.spell_out(P.st.Sentence("The case began when Roe left office.", ["C9"], "reported"), P.full_names(list(both.values())), both)
    assert alone.text == "The case began when Roe left office."
    assert say("John Roe was sentenced.", "C2") == "John Roe was sentenced."


def test_the_length_of_a_sentence_is_the_one_the_cited_claims_give():
    assert P.terms("four years and eight months") == P.terms("quatro anos e oito meses") == P.terms("4 years and 8 months") == {56}
    assert P.terms("a ten-year sentence, then 18 months") == {120, 18}
    assert P.terms("twenty-five years") == P.terms("vinte e cinco anos") == P.terms("25 years") == {300}
    assert P.terms("thirty years") == {360} and P.terms("six years, three months") == {75} and P.terms("8.5 years") == {102}
    by = by_id([claim(1, "Mary Roe was convicted to four years and eight months of suspended sentence.")])
    say = lambda text: P._wrong_person(P.st.Sentence(text, ["C1"], "reported"), P.full_names(list(by.values())), by)[0]
    assert say("Mary Roe received a four-year suspended sentence.") == "not_in_cited_claims"
    assert say("Mary Roe was sentenced to 4 years and 8 months, suspended.") == ""


def test_a_date_the_quote_does_not_give_is_a_bound():
    """A date that only repeats the page's day is a bound ("by DAY"), not the day of the event."""
    from investigator import claim_rules as R
    pages = {"https://news.example/a": "2026-11-18"}
    cs = [claim(1, "Roe resigned as CEO.", "2026-11-18"),
          claim(2, "The Justice Department has served Acme subpoenas in recent weeks and months.", "2026-11"),
          claim(3, "In December 2025, the US Attorney served Acme with a grand jury subpoena.", "2025-12"),
          claim(4, "The board said on Thursday it had formed a committee.", "2026-11-13"),
          claim(5, "That saga began 27 days ago when the news broke.", "2026-10-22"),
          claim(6, "The board voted to reinstate Roe.", "2026-11-10"),
          claim(7, "Its market value fell 12 percent recently.", "2026-11-18"),
          claim(8, "Roe, who previously led the firm, spoke to staff.", "2026-11-18"),
          claim(9, "Roe spoke.", "")]
    new, n = R.bound_dates(cs, pages)
    assert [c.date for c in new] == ["by 2026-11-18", "before 2026-11", "2025-12", "2026-11-13", "2026-10-22", "2026-11-10",
                                     "before 2026-11-18", "by 2026-11-18", ""]
    assert n == 4 and "dated 2026-11-18 by the extraction" in new[0].date_note
    assert R.bound_dates(new, pages) == (new, 0)
    assert [c.date for c in R.bound_dates(cs[:2], {})[0]] == ["2026-11-18", "before 2026-11"]     # no page day known
    assert R.bound_dates([claim(10, "Roe resigned.", "2026-11")], pages)[0][0].date == "by 2026-11"   # never more precise


def test_shared_date_readers_read_a_bound_at_its_day():
    """"by 2026-11-23" is read at its day."""
    import datetime
    from investigator import gather_rules as G, verify as V, render as RD
    assert G._claim_day("by 2026-11-23") == datetime.date(2026, 11, 23)
    assert V._full_day(claim(1, "x", "by 2026-11-23")) == datetime.date(2026, 11, 23)
    assert RD._date_span("before 2026-11")[0] == datetime.date(2026, 11, 1)


def test_how_the_case_stood_in_the_last_year_reaches_the_section():
    """Test how the case stood in the last year reaches the section."""
    case = [claim(1, "Roe was arrested.", "2023-11-07"), claim(2, "Roe was charged.", "2023-11-09"), claim(3, "The prosecutor accused Acme.", "2024-04-26"),
            claim(4, "The case is segmented into four investigations.", "2026-11"), claim(5, "The inquiry began with searches.", "2023-11"),
            claim(6, "Acme opened an office.", "2026-11"), claim(7, "The investigation is ongoing.")]
    ids = lambda cs: [c.id for c in P.steps(cs, day="2026-12-15")]
    assert ids(case) == ["C1", "C2", "C3", "C4"]
    assert P.unused_newest([("x", [P.st.Sentence("t", ["C3"], "reported")])], P.steps(case, day="2026-12-15"), by_id(case)).id == "C4"
    assert ids(case + [claim(8, "A bank settled a lawsuit.", "2026-12-09")]) == ["C1", "C2", "C3", "C4", "C8"]    # a later step of another matter
    many = [claim(10 + i, f"The inquiry heard witness {i}.", f"2026-10-{i + 1:02d}") for i in range(15)]
    assert len(ids(case[:3] + many)) == 3 + P.CASE_MAX


def test_a_list_of_the_parties_is_not_how_the_case_stands():
    case = [claim(6, "Roe was arrested.", "2026-01-12"), claim(1, "Roe was charged.", "2026-02-09"), claim(5, "Acme settled a lawsuit.", "2026-03-16"),
            claim(2, "The defendants in the case are Acme and its former officers Roe and Doe.", "2026-07-20"),
            claim(3, "Lead plaintiffs in the case are two pension funds.", "2026-07-20"),
            claim(4, "There are nine defendants in the case.", "2026-06")]
    got = [c.id for c in P.steps(case, day="2026-12-15")]
    assert got == ["C6", "C1", "C5", "C4"]


def test_a_failed_now_is_replaced_by_the_newest_state_of_the_case():
    claims = [claim(1, "Roe was arrested.", "2023-11-07"), claim(2, "Roe was charged.", "2023-11-09"), claim(3, "Roe was indicted.", "2024-04-26"),
              claim(4, "The case is segmented into four investigations.", "2026-11")]
    bad = json.dumps({"proceedings": [{"name": "The case of Roe", "steps": [step("Roe was arrested on 7 November 2023.", "C1"), step("The case is segmented into four investigations.", "C4")],
                                       "now": step("Roe was convicted.", "C4")}]})
    got = P.write(Says(bad), "Investigate Roe", P.steps(claims, day="2026-12-15"), by_id(claims), day="2026-12-15")
    assert "**Now:** The case is segmented into four investigations" in got.text


class Says:
    def __init__(self, reply):
        self.reply, self.last_finish = reply, "stop"

    def chat(self, *a, **k):
        return self.reply


def test_a_state_more_than_a_year_old_is_headed_as_the_last_step_found():
    claims = by_id([claim(1, "Roe was fined.", "2006"), claim(2, "Roe appealed.", "2026-06-18"), claim(3, "Roe was tried.", "2025-12")])
    said = lambda i, **kw: P.render([("Roe", [P.st.Sentence("It was told.", [i], "reported")])], claims, day="2026-12-15", **kw)
    assert "**Last step found:**" in said("C1") and "**Now:**" not in said("C1")
    assert "**Now:**" in said("C2") and "**Now:**" in said("C3")
    assert "**Now:**" in said("C1", heading=P.MATTER)
    assert not P._too_long_ago(["2025", "2025-03"], "2026-12-15") and P._too_long_ago(["2025-03"], "2026-12-15")

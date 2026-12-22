"""Which pages belong to the case: they name it, or someone its pages name."""
from investigator import analysis, case_link as K

Q = "Investigate Portugal's Operação Moinho case"
CLAIMS = {"a": ["Operação Moinho led to the arrest of Rui Falcão Teles."], "b": ["The case has nine suspects."],
          "c": ["Searches took place in Lisbon."], "d": ["Rui Falcão Teles denied meeting Vento Norte Energia."],
          "e": ["Vento Norte Energia won the licence."], "f": ["The charity visits 24 hospitals in Portugal."],
          "g": ["The Supreme Court of Brazil opened an inquiry."]}
TEXTS = {"a": "A Operação Moinho ...", "b": "Operacao Moinho: nove arguidos", "c": "Buscas na Operação Moinho",
         "d": "Rui Falcão Teles falou ontem.", "e": "A Vento Norte Energia ganhou a licença.",
         "f": "Operação nariz: hospitais de Portugal, Lisboa", "g": "Supreme Court, Public Prosecutor, Portugal"}


def test_the_case_name_is_the_operation_not_the_country():
    assert K.case_names(Q, ["Portugal"]) == {"operation moinho"}
    assert K.case_names("Investigate the Boeing 737 MAX crashes", ["Boeing"]) == {"boeing 737 max", "boeing"}


def test_links_are_followed_and_the_rest_is_out():
    assert K.unlinked(Q, ["Portugal"], CLAIMS, TEXTS) == ["f", "g"]       # e is linked through d's claim


def test_a_surname_or_an_institution_links_nothing():
    texts = dict(TEXTS, f="Teles, o palhaço do hospital", g="Public Prosecutor's Office and the Supreme Court")
    assert K.unlinked(Q, [], CLAIMS, texts) == ["f", "g"]


def test_in_doubt_nothing_leaves():
    assert K.unlinked(Q, [], {k: CLAIMS[k] for k in "aefg"}, TEXTS) == []             # one page names the case
    assert K.unlinked("who was paid?", [], CLAIMS, TEXTS) == []                       # no case name in the question
    assert K.unlinked(Q, [], CLAIMS, {k: v for k, v in TEXTS.items() if k != "f"}) == ["g"]   # f's text not kept


def test_the_report_says_how_many_were_left_out():
    note = analysis.other_matters_note({"C1": analysis.UNLINKED, "C2": analysis.UNLINKED, "C3": "Another fine"})
    assert "Another fine [C3]" in note and "2 claims from pages" in note and "[C1]" not in note


def test_another_spelling_of_the_case_or_a_shorter_name_still_links():
    texts = dict(TEXTS, f="Operation Moinho: the minister resigned", g="Falcão Teles foi libertado")
    assert K.unlinked(Q, [], CLAIMS, texts) == []


def test_a_claim_that_names_the_case_links_a_page_in_another_alphabet():
    from tests.test_gatherer import NoRecords, OnePlan, Web
    import dataclasses
    from investigator import claims as C
    from investigator.context import Clock, Config, Progress, RunContext
    from investigator.gatherer import Gatherer, LiveTiming
    from investigator.types import SearchHit
    pages = {f"https://s{i}.example/p": t for i, t in enumerate(
        ["Trafigura paid a fine in Brazil.", "Trafigura sold a mine in Peru.", "Trafigura hired a lawyer in Geneva.",
         "Трафигура оштрафована судом.", "A clown visits a hospital."])}

    class Read:
        def extract(self, url, title, item, subq, content, page):
            said = {"Трафигура оштрафована судом.": "Trafigura was fined by a court."}.get(content, content)
            cand = C.extract_page({"claims": [{"claim": content, "quote": content, "status": "reported", "originator": url}]},
                                  url, title, item, content, page)
            for c in cand.candidates:
                c.claim = said
            return cand

    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), search_concurrency=1), clock=clock, progress=Progress(None, clock))
    g = Gatherer(ctx, Web(pages, [SearchHit(url=u, title="") for u in pages]), NoRecords(), OnePlan(), Read(), LiveTiming(clock))
    got = g.run("Investigate Trafigura")
    assert len(got.ledger) == 5 and got.unlinked == ["https://s4.example/p"]


def test_a_request_in_another_language_names_the_case_not_its_first_word():
    assert K.case_names("Investiga o cartel da banca em Portugal", ["cartel da banca", "Portugal"]) == {"cartel da banca"}
    assert K.case_names("Investiga a Operação Influencer", ["Portugal"]) == {"operation influencer"}
    assert K.case_names("Enquête sur l'affaire Bygmalion", ["Bygmalion"]) == {"bygmalion"}
    assert K.names_case("Investiga o cartel da banca em Portugal", ["cartel da banca"], "Relação anula coimas no chamado cartel da banca")
    assert not K.names_case("Investiga o cartel da banca em Portugal", ["cartel da banca"], "A polícia investiga um assalto em Lisboa")


def test_the_first_word_stays_when_nothing_else_names_the_case():
    assert K.case_names("Wirecard collapse", []) == {"wirecard"}
    assert K.case_names("Investigate the Trafigura bribery cases", ["Trafigura"]) == {"trafigura"}


def test_the_first_word_goes_only_when_the_parties_name_the_case_without_it():
    assert K.case_names("Siemens bribery in Greece", ["Siemens", "Greece"]) == {"siemens", "greece"}
    assert K.case_names("Petrobras e a Lava Jato", ["Petrobras", "Lava Jato"]) == {"petrobras", "lava jato"}
    assert K.case_names("Wirecard and EY audit failures", ["Wirecard", "EY"]) == {"wirecard", "ey"}
    assert K.case_names("Investigate the Trafigura bribery cases", ["regulators", "investors"]) == {"trafigura"}

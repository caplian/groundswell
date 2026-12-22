"""The item that asks how each case ended: whom it asks about, which pages it reads, and that it stays off unless asked for."""
import dataclasses
import datetime
import json

from investigator import outcomes as O
from investigator.search import Exa
from investigator.types import Page
from test_gatherer import Count, Web, gatherer
from test_proceedings import claim

Q = "Investigate the Acme Bank Freedonia bribery case"


def C(claim, date="", quote="the bank and the court were in the case"):
    return {"claim": claim, "date": date, "quote": quote}


def P(url, title, text="", n=600, day=""):
    return Page(url=url, success=True, title=title, content=(text + " Acme Bank Freedonia. ").ljust(n, "x"), retrieval="search copy", published=day)


def test_nothing_is_asked_when_nobody_is_charged_or_sued():
    assert O.queries(Q, [C("Acme Bank opened a branch in 2007."), C("Acme Bank charged a fee for each transfer."),
                         C("The board is charged with overseeing safety."), C("The agency is charged by Congress with inquiries.")]) == []


def test_people_charged_are_asked_about_newest_first_and_a_victim_is_not():
    led = [C("Prosecutors charged John Alder with bribery.", "2019"), C("Mary Birch was convicted of fraud.", "2023-05"),
           C("An officer was charged with murder in the killing of Alan Poe.", "2024")]
    assert O.people(led, Q) == ["Mary Birch", "John Alder"]


def test_every_name_of_a_joint_indictment_is_taken():
    led = [C('The indictment charging Ann "Annie" Stone, Ben Ford, and Carl Reed with smuggling was unsealed.', "2026")]
    assert O.people(led, Q) == ['Ann "Annie" Stone', "Ben Ford", "Carl Reed"]


def test_two_groups_without_names_are_two_questions():
    led = [C("Freedonia's prosecutor charged six former executives in Acme Bank with bribery.", "2023"),
           C("Sylvanian prosecutors have charged 10 former Acme Bank managers over the bribery.", "2019")]
    assert len(O.groups(led, Q, [])) == 2


def test_the_case_is_also_asked_in_its_own_language():
    led = [C("Three people were arrested.", quote="os três arguidos foram detidos no âmbito do processo da operação")] * 4
    q = [a for a, _ in O.queries(Q, led)]
    assert any("arquivada" in x for x in q) and any("charges dropped" in x for x in q)


def test_pages_are_taken_in_turn_and_one_piece_of_news_once():
    a = [P("https://a.example/1", "Prosecutors drop charges against Acme chief", day="2021-04-29"), P("https://b.example/2", "Acme chief: prosecutors drop charges", day="2021-04-30"),
         P("https://c.example/3", "Acme Bank ends its probation", day="2025-12-15")]
    b = [P("https://d.example/4", "Trial of six Acme managers opens")]
    got = [p.url for p in O.pick(Q, [], [("x", ""), ("y", "")], [a, b])]
    assert got == ["https://a.example/1", "https://d.example/4", "https://c.example/3"]


def test_two_steps_told_in_like_words_months_apart_are_both_read():
    a = [P("https://a.example/1", "Prosecutors drop charges against Acme managers", day="2021-01-07"), P("https://a.example/2", "Prosecutors drop charges against Acme chief", day="2021-04-29")]
    assert len(O.pick(Q, [], [("x", "")], [a])) == 2


def test_one_cleared_and_another_convicted_on_one_day_are_two_news():
    a = [P("https://a.example/1", "John Alder acquitted in Acme bribery trial", day="2024-05-02"), P("https://a.example/2", "Mary Birch convicted in Acme bribery trial", day="2024-05-02"),
         P("https://a.example/3", "Acme bribery trial: John Alder is acquitted", day="2024-05-02")]
    assert [p.url[-1] for p in O.pick(Q, [], [("x", "")], [a])] == ["1", "2"]


def test_a_surname_alone_or_inside_a_word_is_not_the_person():
    assert not O.names_person("Steven Chang", "The exchange changed its fees.") and not O.names_person("Steven Chang", "Robert Chang was convicted.")
    assert O.names_person('Ruei-Tsang "Steven" Chang', "Steven Chang is a fugitive.") and O.names_person("Xi Jinping", "Xi Jinping spoke.")


def test_the_accused_and_no_one_beside_them():
    who = lambda t: O.people([C(t)], Q)
    assert who("John Alder, represented by lawyer Peter Holt, pleaded not guilty.") == ["John Alder"]
    assert who("John Alder testified that Mary Birch was charged.") == ["Mary Birch"]
    assert who("Alan Poe's killer was sentenced to life.") == who("John Alder has not been charged.") == who("John Alder was never charged with a crime.") == []
    assert who("Four people were charged, including John Alder and Mary Birch.") == ["John Alder", "Mary Birch"]
    assert who("The indictment states that Diogo Lacerda Machado exerted influence on ministers.") == ["Diogo Lacerda Machado"]
    assert who("Łukasz Żak was arrested.") == ["Łukasz Żak"] and who("Şahin Çelik was charged.") == ["Şahin Çelik"]
    assert O.people([C("John Alder was charged."), C("Paul Alder was charged."), C("Former chief John Alder was indicted.")], Q) == ["John Alder", "Paul Alder"]


def test_charging_stations_trials_of_drugs_and_fees_are_no_case():
    for a, b in (("Acme opened 200 charging stations.", "Acme was charging customers more."), ("The phase 3 trial enrolled 300 patients.", "The clinical trial missed its endpoint."),
                 ("Acme charged customers $5 a month.", "Acme charged 3% per transfer.")):
        assert O.queries(Q, [C(a), C(b)]) == []


def test_a_page_kept_up_to_date_has_no_day_of_publication():
    day = lambda text: O.day_told(P("https://a.example/1", "t", text, day="2022-03-14"), datetime.date(2026, 12, 21))
    assert day("The court ruled on June 18, 2026.") == "" and day("Copyright 2026.") == day("The trial opens on 3 May 2027.") == day("Filed on 15 March 2022.") == "2022-03-14"


def test_a_page_that_names_neither_the_case_nor_the_person_is_not_read():
    stray = Page(url="https://e.example/5", success=True, title="Weather", content="rain " * 200, retrieval="search copy")
    person = Page(url="https://e.example/6", success=True, title="Birch cleared", content="Mary Birch was cleared. " * 40, retrieval="search copy")
    assert [p.url for p in O.pick(Q, [], [("x", "Mary Birch")], [[stray, person]])] == ["https://e.example/6"]


def test_the_text_read_is_bounded_and_read_pages_are_not_read_again():
    a = [P(f"https://a.example/{k}", f"title number{k} words{k}", n=O.CHARS) for k in range(8)]
    got = O.pick(Q, [], [("x", "")], [a], {"https://a.example/0"})
    assert sum(len(p.content) for p in got) <= O.TEXT and "https://a.example/0" not in [p.url for p in got]


def test_a_search_with_no_host_list_takes_any_host_and_gives_the_day_beside_the_text():
    ex, sent = Exa("key"), []
    ex._ask = lambda body: (sent.append(body) or [{"url": "https://n.example/1", "title": "t", "text": "Charges dropped.", "publishedDate": "2021-04-29T00:00:00Z"}], "ok", 0.0)
    (page,), _, _ = ex.official("q", (), 8, 1000)
    assert "includeDomains" not in sent[0] and page.published == "2021-04-29" and page.content == "Charges dropped."
    assert ex.official("q", ("other.example",), 8, 1000)[0] == [] and sent[1]["includeDomains"] == ["other.example"]


class Paid(Web):
    has_official = True

    def __init__(self, pages, hits, copies):
        super().__init__(pages, hits)
        self.copies, self.asked = copies, []

    def official(self, q, hosts, count=8):
        self.asked.append((q, tuple(hosts)))
        return [] if hosts else list(self.copies)


class Charged(Count):
    """Every page read gives two claims of a charge."""


def test_the_item_is_off_unless_asked_for():
    web = Paid({}, [], [P("https://z.example/9", "Charges dropped")])
    g = gatherer(web)
    g._outcomes(Q, [], 0.0)
    assert web.asked == [] and g._outcome_queries(Q) == []


def test_the_item_reads_the_pages_that_came_with_the_search():
    web = Paid({}, [], [P("https://z.example/9", "Charges against Acme managers dropped", "Prosecutors dropped the charges.", day="2021-04-29")])

    class Told(Count):
        def extract(self, url, title, item, subq, content, page, head=""):
            assert head.startswith("This page was published on 2021-04-29.") and "published on" not in content + page.content
            return super().extract(url, title, item, subq, content, page)
    ex = Told()
    g = gatherer(web, ex)
    g.cfg = dataclasses.replace(g.cfg, outcomes=True)
    g._begin(Q)
    for k, t in enumerate(("Prosecutors charged John Alder with bribery.", "John Alder was indicted.")):
        g.ledger.append(dataclasses.replace(claim(k + 1, t, "2019"), url="https://old.example/1"))
    scope = ["base"]
    g._outcomes(Q, scope, 0.0)
    assert scope[-1] == O.QUESTION and ex.urls == ["https://z.example/9"] and web.fetched == []
    assert all(h == () for _, h in web.asked) and g.page_dates["https://z.example/9"] == "2021-04-29"
    assert g.counters["outcome_copies"] == 1 and "search_copies" not in g.counters


def test_searches_that_hang_stop_at_the_reports_time():
    web = Paid({}, [], [])
    g = gatherer(web)
    web.official = lambda q, hosts, count=8: web.asked.append(q) or g.timing.clock.advance(15) or []
    g.cfg = dataclasses.replace(g.cfg, outcomes=True)
    g.ledger.extend(dataclasses.replace(claim(k, t, "2019"), url="https://old.example/1") for k, t in enumerate(("John Alder was charged.", "Mary Birch was charged."), 1))
    g.timing.clock.set_at_least(g.cfg.max_time - 540 - 61)
    g._outcomes(Q, ["base"], 540.0)
    assert len(web.asked) == 1


def test_a_replay_asks_the_saved_runs_searches_and_reads_its_pages(tmp_path):
    from investigator import claims as K
    from investigator.gatherer import LiveTiming, ScheduleTiming
    from investigator.pipeline import void_reasons
    from investigator.tape import RecordingTransport, TapeWriter
    from investigator.transport import TapeTransport
    from investigator.types import SearchHit
    from test_gatherer import NoRecords, OnePlan
    from investigator.context import Clock, Config, Progress, RunContext
    from investigator.gatherer import Gatherer
    lines = ["Acme Bank Freedonia: John Alder was charged with bribery.", "Acme Bank Freedonia: Carl Reed was charged with bribery."]
    news = {"https://n1.example/p": "\n".join(lines), "https://n2.example/p": "Acme Bank Freedonia: Mary Birch was indicted."}

    class Site(Paid):
        def official(self, q, hosts, count=8):
            self.asked.append(q)
            return [] if hosts else [P(f"https://z.example/{len(self.asked)}", f"News {'abcdef'[len(self.asked)] * 6}", f"Charges dropped, report {len(self.asked)}.", day="2021-04-29")]

    class Read:
        def __init__(self, line):
            self.line = line

        def extract(self, url, title, item, subq, content, page, head=""):
            text = content.split("\n")[self.line if "n1." in url else 0].split(" Acme Bank Freedonia. x")[0]
            return K.extract_page({"claims": [{"claim": text, "quote": text, "status": "reported", "originator": url}]}, url, title, item, content, page)

    def run(web, timing_of, line=0, slow=0.0):
        clock = Clock(virtual=True)
        clock.set_at_least(slow)
        ctx = RunContext(config=dataclasses.replace(Config(), search_concurrency=1, outcomes=True), clock=clock, progress=Progress(None, clock))
        return Gatherer(ctx, web, NoRecords(), OnePlan(), Read(line), timing_of(clock)).run(Q)
    saved = run(RecordingTransport(Site(news, [SearchHit(url=u, title="") for u in news], []), TapeWriter(str(tmp_path / "tape"))), LiveTiming)
    assert saved.scope[-1] == O.QUESTION and any(o["urls"] for o in saved.official)
    record = json.loads(json.dumps({"pages": saved.pages, "step_log": saved.step_log, "lead_rounds": saved.lead_rounds, "official": saved.official, "plan_log": {"leads": [], "queries": []}}))
    for line, slow in ((0, 0.0), (1, 0.0), (0, 5000.0)):           # as saved; another person read; our clock is past it
        tape = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
        again = run(tape, lambda clock: ScheduleTiming(record, saved.ledger, clock), line, slow)
        assert again.scope == saved.scope and again.pages == saved.pages and again.page_dates == saved.page_dates
        assert void_reasons({"tape": tape.summary()}, 0.05) == []

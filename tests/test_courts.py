"""The official searches: which countries are asked, what is read, and that old tapes never ask."""
import dataclasses
import json

import httpx

from investigator import courts, search
from investigator import claims as C
from investigator.context import Clock, Config, Progress, RunContext
from investigator.gatherer import Gatherer, LiveTiming
from investigator.paid_store import PaidStore
from investigator.tape import RecordingTransport, TapeWriter
from investigator.transport import TapeTransport
from investigator.types import Page, SearchHit
from tests.test_gatherer import NoRecords, OnePlan, Web

Q = "Investigate Portugal's Operação Moinho case"


def test_countries_come_from_proceedings_in_the_evidence():
    us = ["The company pleaded guilty in the United States.", "The U.S. court fined the company $10 million."]
    assert courts.countries("Investigate Acme", us) == ["United States"]
    assert courts.countries("Investigate Acme", us[:1]) == []                      # one claim is not enough
    assert courts.countries("Investigate Acme", ["Acme opened an office in Portugal."] * 5) == []
    assert courts.countries("Investigate Acme", ["A trial will show us the facts."] * 5) == []
    assert courts.countries(Q, ["The Lisbon court heard five suspects."]) == ["Portugal"]


def test_the_query_is_the_case_and_outcome_words():
    assert courts.query(Q, "Portugal") == "Portugal Operação Moinho recurso decisão tribunal acusação arquivamento"
    assert courts.query("Investigate the Acme bribery cases", "United States").startswith("Acme bribery guilty plea")


class Courts(Web):
    has_official = True
    asked = ()

    def official(self, query, hosts, count=8):
        self.asked += ((query, tuple(hosts)),)
        return [Page(url="https://ministeriopublico.pt/nota", success=True, title="Nota", retrieval="search copy",
                     content="Operação Moinho: o recurso foi julgado improcedente em 2026."),
                Page(url="https://ministeriopublico.pt/outra", success=True, title="Nota", retrieval="search copy",
                     content="Operação Vento: o recurso foi julgado procedente em 2026.")]


class Read:
    def extract(self, url, title, item, subq, content, page):
        return C.extract_page({"claims": [{"claim": content, "quote": content, "status": "reported", "originator": url}]},
                              url, title, item, content, page)


def gather(web):
    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), search_concurrency=1), clock=clock, progress=Progress(None, clock))
    return Gatherer(ctx, web, NoRecords(), OnePlan(), Read(), LiveTiming(clock)).run(Q)


def test_only_pages_that_name_the_case_are_read_and_the_tape_replays_it(tmp_path):
    news = {f"https://n{i}.example/p": f"Operação Moinho: the Lisbon court heard suspect number {i + 2}." for i in range(3)}
    web = Courts(news, [SearchHit(url=u, title="") for u in news])
    got = gather(RecordingTransport(web, TapeWriter(str(tmp_path / "tape"))))
    assert len(web.asked) == 1 and web.asked[0][1] == courts.hosts("Portugal")
    assert got.scope[-1] == courts.QUESTION and got.lead_rounds == [] and got.counters["search_copies"] == 1
    assert [c.url for c in got.ledger if c.subq == len(got.scope) - 1] == ["https://ministeriopublico.pt/nota"]
    again = gather(TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path)))
    assert [(c.id, c.claim) for c in again.ledger] == [(c.id, c.claim) for c in got.ledger]


def test_a_transport_without_official_search_adds_nothing(tmp_path):
    news = {f"https://n{i}.example/p": f"Operação Moinho: the Lisbon court heard suspect number {i + 2}." for i in range(3)}
    web = Web(news, [SearchHit(url=u, title="") for u in news])
    got = gather(RecordingTransport(web, TapeWriter(str(tmp_path / "tape"))))
    assert courts.QUESTION not in got.scope
    tape = TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
    assert courts.QUESTION not in gather(tape).scope and sum(tape.misses.values()) == 0


def test_the_paid_request_is_limited_to_the_hosts_counted_and_kept(tmp_path):
    sent = []

    def answer(request):
        import json
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"costDollars": {"total": 0.007}, "results": [
            {"url": "https://www.justice.gov/a", "title": "Plea", "text": "Acme pleaded guilty."},
            {"url": "https://justice.gov.example.com/b", "title": "x", "text": "not the court"}]})
    s = search.build(Config(search_reserve="first"), "http://127.0.0.1:1", reserve_key="k",
                     reserve_transport=httpx.MockTransport(answer), store=PaidStore(str(tmp_path / "paid.jsonl")))
    pages = s.official("Acme plea", ("justice.gov",))
    assert [p.url for p in pages] == ["https://www.justice.gov/a"] and pages[0].retrieval == "search copy"
    assert sent[0]["includeDomains"] == ["justice.gov"] and sent[0]["contents"]["text"]["maxCharacters"] == 15000
    assert s.official("Acme plea", ("justice.gov",)) == pages and len(sent) == 1    # the second one is from the store
    assert abs(PaidStore(str(tmp_path / "paid.jsonl")).month_spent() - 0.007) < 1e-9


def test_a_scheduled_replay_keeps_the_courts_item_and_the_leads_after_it(tmp_path):
    """The saved run decides the item, its searches and its pages; the lead round after it still runs."""
    from investigator.gatherer import ScheduleTiming
    from investigator.plan import Leads
    news = {f"https://n{i}.example/p": f"Operação Moinho: the Lisbon court heard suspect number {i + 2}." for i in range(3)}
    lead = "https://lead.example/p"

    class Plan(OnePlan):
        def queries(self, subq, n, have="", premise="", used=()):
            return [subq] if n == 1 else []

        def leads(self, question, covered, *a, **k):
            return Leads(questions=["Who owned the mill?"] if "Who owned the mill?" not in covered else [])

    class Site(Courts):
        def search(self, q, count=10):
            return [SearchHit(url=lead, title="")] if "owned" in q else [SearchHit(url=u, title="") for u in news]

    def run(web, timing_of, slow=0.0):
        clock = Clock(virtual=True)
        clock.set_at_least(slow)
        ctx = RunContext(config=dataclasses.replace(Config(), search_concurrency=1), clock=clock, progress=Progress(None, clock))
        g = Gatherer(ctx, web, NoRecords(), Plan(), Read(), timing_of(clock))
        return g.run(Q)
    pages = {**news, lead: "Operação Moinho: the mill was owned by the Moinho company."}
    saved = run(RecordingTransport(Site(pages, []), TapeWriter(str(tmp_path / "tape"))), LiveTiming)
    assert saved.scope[1:] == [courts.QUESTION, "Who owned the mill?"] and lead in saved.pages
    assert saved.official[0]["urls"] == ["https://ministeriopublico.pt/nota"]
    record = {"pages": saved.pages, "step_log": saved.step_log, "lead_rounds": saved.lead_rounds, "official": saved.official,
              "plan_log": {"leads": [{"n": 1}], "queries": []}}
    tape = lambda: TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path))
    again = run(tape(), lambda clock: ScheduleTiming(record, saved.ledger, clock), slow=5000.0)      # our clock is past it
    assert again.scope == saved.scope and again.pages == saved.pages
    assert [(c.id, c.claim) for c in again.ledger] == [(c.id, c.claim) for c in saved.ledger]
    without = run(tape(), lambda clock: ScheduleTiming({**record, "official": []}, saved.ledger, clock))
    assert courts.QUESTION not in without.scope


def test_an_official_search_is_no_sign_of_a_weak_search(tmp_path):
    answer = lambda r: httpx.Response(200, json={"costDollars": {"total": 0.007}, "results": [
        {"url": "https://www.justice.gov/a", "title": "Plea", "text": "Acme pleaded guilty."}]})
    for mode in ("first", "reserve"):
        s = search.build(Config(search_reserve=mode), "http://127.0.0.1:1", reserve_key="k",
                         reserve_transport=httpx.MockTransport(answer), store=PaidStore(str(tmp_path / f"{mode}.jsonl")))
        s.official("Acme plea", ("justice.gov",))
        assert s.health.warnings() == [] and s.health.note_health()["queries"] == 0
        assert s.health.summary()["official"] == {"searches": 1, "pages": 1, "answers": {"answered": 1}, "cost_usd": 0.007}
        assert s.health.cost() == 0.007


def test_a_prosecutors_page_documents_steps_not_accusations():
    url = "https://www.justice.gov/opa/pr/x"
    said = lambda claim, u=url: courts.status_on_page(u, claim, "documented", "")
    assert said("The domains were purchased by individuals working under the direction of the government.")[0] == "reported"
    assert said("Acme paid bribes to officials.") == ("reported", "the prosecutors")
    assert said("Acme pleaded guilty to paying bribes.") == ("documented", "")
    assert said("Acme paid bribes to officials.", "https://news.example/x") == ("documented", "")
    assert said("Acme paid bribes.", "https://justice.gov.example.com/x") == ("documented", "")
    for claim in ("John Roe, a trader, agreed to pay bribes to Petrobras officials.", "Acme executives paid bribes to a judge.",
                  "Roe filed false reports to hide the bribes."):
        assert said(claim) == ("reported", "the prosecutors"), claim
    for claim in ("Acme agreed to plead guilty.", "The judge rejected the plea agreement.", "The case was archived.",
                  "Prosecutors filed a motion to dismiss the charge.", "The Court's December decision rejected the deal."):
        assert said(claim)[0] == "documented", claim
    assert said("Acme misled investors.", "https://www.sec.gov/litigation/litreleases/lr1")[0] == "reported"
    assert said("Acme sold 12 aircraft.", "https://www.sec.gov/Archives/edgar/data/1/a.htm")[0] == "documented"


def test_the_models_claims_from_a_prosecutors_page_go_through_the_rule():
    from investigator.gatherer import ModelExtractor
    text = "Acme paid bribes to officials. Acme pleaded guilty to one count."

    class Model:
        def chat(self, kind, messages, schema=None, **kw):
            rows = [{"claim": s, "quote": s, "subject": "Acme", "status": "documented"}
                    for s in ("Acme paid bribes to officials.", "Acme pleaded guilty to one count.")]
            return json.dumps({"claims": rows})
    url = "https://www.justice.gov/opa/pr/x"
    out = ModelExtractor(Model(), 5).extract(url, "Acme", 0, "q", text, Page(url=url, title="Acme", content=text, success=True))
    assert [(c.status, c.attribution) for c in out.candidates] == [("reported", "the prosecutors"), ("documented", "")]
    assert out.counters["prosecutor_says"] == 1

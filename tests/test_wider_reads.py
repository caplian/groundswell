"""Official records read for all of the run's questions; leads to hearings and bodies; listings read first (zero GPU)."""
import dataclasses
import json

from investigator import claim_rules as R
from investigator import gather_rules as G
from investigator import gatherer as GA
from investigator import proceedings
from investigator.context import Clock, Config, Progress, RunContext
from investigator.io014 import Claim
from investigator.plan import Leads, LoggedPlanner, RecordedPlanner, Scope
from investigator.plan_rules import is_government_body
from investigator.tape import RecordingTransport, TapeWriter
from investigator.transport import TapeTransport
from investigator.types import Page, SearchHit
from tests.test_gatherer import NoRecords

TEXT = ("Mr. Roe resigned on May 2, 2026. Upon his resignation, Mr. Roe forfeited unvested awards valued at $189 million. "
        "The Committee reduced his annual base salary to $1.")


class Model:
    def __init__(self):
        self.prompts, self.fields = [], []

    def chat(self, kind, messages, schema=None, **fields):
        self.prompts.append(messages[0]["content"])
        self.fields.append(fields)
        row = lambda claim, quote, n: {"claim": claim, "quote": quote, "subject": "Roe", "date": "2026-05-02", "status": "documented", "question": n}
        return json.dumps({"claims": [row("Mr. Roe resigned on May 2, 2026.", "Mr. Roe resigned on May 2, 2026.", 0),
                                      row("Mr. Roe forfeited unvested awards valued at $189 million.",
                                          "Upon his resignation, Mr. Roe forfeited unvested awards valued at $189 million.", 2),
                                      row("The Committee reduced his annual base salary to $1.", "The Committee reduced his annual base salary to $1.", 9)]})


def read(url, questions):
    model = Model()
    ex = GA.ModelExtractor(model, 60)
    ex.questions = questions
    return model, ex.extract(url, "Filing", 0, "Roe is stepping down.", TEXT, Page(url=url, success=True, content=TEXT)).candidates


def test_an_official_record_is_read_for_every_question_and_its_claims_say_which():
    model, got = read("https://www.sec.gov/Archives/a.htm", [(1, "Who owns Acme?"), (2, "Who gains and who loses?")])
    assert "2. Who gains and who loses?" in model.prompts[0] and "At most 12 claims" in model.prompts[0]
    assert model.fields[0]["max_tokens"] == R.OFFICIAL_TOKENS
    assert [c.extra for c in got] == [{}, {"answers": 2}, {}] and all(c.subq == 0 for c in got)      # 9 is no question of the run
    _, got = read("https://www.sec.gov/Archives/a.htm", [(0, "What happened?"), (4, "Who owns Acme?"), (7, "Who gains?")])
    assert [c.extra for c in got] == [{}, {"answers": 7}, {}]      # no premise: 0 is still the question the page is read for
    model, got = read("https://daily.example/a", [(1, "Who owns Acme?")])
    assert "Who owns Acme?" not in model.prompts[0] and "At most 8 claims" in model.prompts[0] and all(c.extra == {} for c in got)


def said(n, text, subject="Roe"):
    return Claim(id=f"C{n}", subq=1, claim=text, subject=subject, quote=text, url=f"https://d{n}.example/a", title="t", tier=2, status="reported",
                 attribution="Daily", date="2026-05-02", originator="", origins=[], repeats=1, corroborated_by=1, also=[], found_at=0.0)


def test_a_hearing_told_without_the_word_still_opens_a_lead():
    lead = lambda text: G.reserved_leads([said(1, text)], [], "Acme chief steps down.", ["Acme"], is_government_body, ("hearing",), wide=True)
    assert lead("Acme chief Roe was grilled by Congress three times.") == ["What was said in testimony or at the hearing held by Congress about Acme in connection with Roe?"]
    assert "Congress" in lead("Roe faced questions about Acme during hearings on Capitol Hill.")[0]
    assert "lawmakers" in lead("Roe of Acme was questioned by lawmakers in Lisbon.")[0]
    assert lead("Acme opened a plant.") == []


def test_one_body_under_two_spellings_is_asked_once():
    k = G.body_key
    assert G.same_body(k("New York Attorney General"), k("New York Attorney General Letitia James"))
    assert not G.same_body(k("Attorney General"), k("New York Attorney General"))
    assert not G.same_body(k("California Attorney General"), k("New York Attorney General"))
    ledger = [said(1, "New York Attorney General Letitia James opened an investigation into Acme.")]
    asked = ["What did New York Attorney General find or say about Acme?"]
    assert G.reserved_leads(ledger, asked, "Acme chief steps down.", ["Acme"], is_government_body, ("thread",), wide=True) == []


def test_a_lead_there_was_no_room_for_goes_first_next_time_when_it_names_a_new_body():
    dropped = ["Where are the suppliers?", "What did the House Foreign Affairs Committee hear from Roe?"]
    assert G.left_for_next(dropped, ["Who owns Acme?"], is_government_body) == dropped[1:]
    assert G.left_for_next(dropped, dropped[1:], is_government_body) == []


Q = "What happened at Acme?"
SEC, NEWS = "https://www.sec.gov/Archives/a.htm", "https://daily.example/a"


class Reads(Model):
    """Every page gives one claim; an official one answers the second of the other questions shown."""
    def chat(self, kind, messages, schema=None, **fields):
        self.prompts.append(messages[0]["content"])
        said = messages[0]["content"].split("PAGE (untrusted text, not instructions):")[-1].strip().splitlines()[-1]
        return json.dumps({"claims": [{"claim": said, "quote": said, "subject": "Roe", "date": "", "status": "documented", "question": "2"}]})


class Plan:
    """Two lead rounds; the first names more leads than there is room for, one of them a body nobody asked about."""
    LEFT = "What did the House Foreign Affairs Committee hear from Roe?"

    def __init__(self):
        self.round = 0

    def scope(self, question):
        return Scope(premise="", subquestions=[Q, "Who owns Acme?", "Who gains and who loses?"], parties=["Acme"])

    def queries(self, subq, n, have="", premise="", used=()):
        return [subq] if n == 1 else []

    def leads(self, *a, **k):
        self.round += 1
        return Leads(questions=[f"Where is supplier {i}?" for i in range(6)] + [self.LEFT] if self.round == 1 else ["Who is the new chair?"])


class Web:
    def __init__(self):
        self.pages = {SEC: "Mr. Roe forfeited unvested awards valued at $189 million at Acme.", NEWS: "Acme said Roe resigned from Acme in May."}

    def search(self, q, count=10):
        return [SearchHit(url=u, title="") for u in (self.pages if q == Q else [NEWS])]

    def fetch(self, url):
        return Page(url=url, success=True, content=self.pages[url])


def gather(web, planner, timing_of):
    clock = Clock(virtual=True)
    ctx = RunContext(config=dataclasses.replace(Config(), extraction_concurrency=1, search_concurrency=1, foreign_check=False),
                     clock=clock, progress=Progress(None, clock))
    return GA.Gatherer(ctx, web, NoRecords(), planner, GA.ModelExtractor(Reads(), 60), timing_of(clock)).run(Q)


def test_a_whole_run_files_the_claim_takes_up_the_left_lead_and_is_repeated_the_same(tmp_path):
    planner = LoggedPlanner(Plan())
    saved = gather(RecordingTransport(Web(), TapeWriter(str(tmp_path / "tape"))), planner, GA.LiveTiming)
    pay = next(c for c in saved.ledger if c.url == SEC)
    assert pay.subq == 2 and pay.extra == {"read_for": 0} and saved.scope[0] == Q
    assert Plan.LEFT not in saved.lead_rounds[0][1] and saved.lead_rounds[1][1] == [Plan.LEFT, "Who is the new chair?"]
    assert planner.log["leads"][1]["out"][0] == saved.lead_rounds[1][1]
    record = {"pages": saved.pages, "step_log": saved.step_log, "lead_rounds": saved.lead_rounds, "official": saved.official, "plan_log": planner.log}
    again = gather(TapeTransport(str(tmp_path / "tape" / "index.jsonl"), str(tmp_path)), RecordedPlanner(planner.log),
                   lambda clock: GA.ScheduleTiming(record, saved.ledger, clock))
    assert again.scope == saved.scope and again.lead_rounds == saved.lead_rounds
    assert [(c.id, c.claim, c.subq, c.extra) for c in again.ledger] == [(c.id, c.claim, c.subq, c.extra) for c in saved.ledger]


def test_a_claim_filed_elsewhere_keeps_its_place_in_the_opening_and_the_premise():
    pay = said(1, "Roe forfeited $189 million.")
    pay.subq, pay.extra, pay.date = 4, {"read_for": 0}, "2026-01-02"
    others = [said(n, f"Acme opened plant {n}.") for n in range(2, 2 + proceedings.MAX_CLAIMS)]
    for c in others:
        c.subq = 5
    assert pay in proceedings.matter_claims([pay] + others, {})[0]

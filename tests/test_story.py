"""The report writer (story.py): what a stored day is, by the fact's own quote; the timeline it prints; the words around a quote.
Every claim, quote and address here is invented."""
import datetime
import json
import re

import httpx

from groundswell import __main__ as cli
from groundswell import story, story_context, story_fields

DAY = datetime.date(2021, 4, 1)
ROWS = [  # id, stored day, day of its page, quote, claim
    ("C1", "2021-03-03", "2021-03-05", "On March 3, 2021, the board of Acme removed Ana Costa as chief executive.", "The board of Acme removed Ana Costa as chief executive."),
    ("C2", "2021-03-05", "2021-03-05", "The board voted to appoint Rui Lopes in her place.", "The board of Acme appointed Rui Lopes as chief executive."),
    ("C3", "2021-03-04", "2021-03-06", "The minister said on March 4 that the regulator had opened an inquiry into Acme.", "The regulator opened an inquiry into Acme."),
    ("C4", "2021-03-08", "2021-03-08", "March 8, 2021 (PRNewswire) -- Acme announced today that Ana Costa has resigned from the board.", "Ana Costa resigned from the board of Acme."),
    ("C5", "2021-03-10", "2021-03-20", "Directors met the regulator between March 10 and March 14 to answer its questions.", "Directors of Acme met the regulator to answer its questions."),
    ("C6", "2021-03-15", "2021-03-16", "Prosecutors charged Rui Lopes on Monday with hiding the losses.", "Prosecutors charged Rui Lopes with hiding the losses."),
    ("C7", "2021-02", "2021-03-05", "In February 2021 the regulator fined Acme 2 million euros.", "The regulator fined Acme 2 million euros."),
    ("C8", "2021-01", "2021-03-05", "She had been warned the month before.", "Ana Costa had been warned."),
    ("C9", "2021-03-22", "2021-03-25", "The court said it had previously concluded, in a ruling of 22 March 2021, that the fine stands.", "The court concluded that the fine stands."),
]


def facts(tmp_path):
    ledger = [{"id": i, "url": f"https://news{n}.example/{i.lower()}", "title": "Acme", "claim": claim, "quote": quote, "date": day, "status": "reported",
               "attribution": "", "tier": 2} for n, (i, day, _, quote, claim) in enumerate(ROWS)]
    g = {"question": "Investigate the removal of the chief executive of Acme", "parties": ["Acme"], "ledger": ledger,
         "page_dates": {c["url"]: r[2] for c, r in zip(ledger, ROWS)}}
    (tmp_path / "gather.json").write_text(json.dumps(g), encoding="utf-8")
    f = story.Facts(str(tmp_path), DAY)
    f.event = {r[0]: r[1] for r in ROWS}                   # the stored days as they are: the rule under test is what each one is
    f.kind = {i: f._kind(i) for i in f.by}
    f.labels = list(story.LABELS)
    return f


def test_a_day_is_the_acts_only_when_the_quote_gives_it_to_the_act(tmp_path):
    f = facts(tmp_path)
    assert f.kind == {"C1": "act",            # the quote writes the day
                      "C2": "told",           # the day of the page, which the quote does not write
                      "C3": "told",           # "said on March 4": the day of the saying
                      "C4": "told",           # a release's dateline, "announced today"
                      "C5": "span",           # "between March 10 and March 14"
                      "C6": "act",            # "on Monday", the weekday of the stored day, a day before its page
                      "C7": "act",            # the month, written with its year
                      "C8": "other",          # a month the quote does not write
                      "C9": "told"}           # "had previously concluded": written, but as told


def test_a_day_is_told_only_when_the_telling_is_of_that_day():
    kind = lambda quote, day, page: facts_of(quote, day, page)._kind("X")
    assert kind("Acme, the state said on March 3, 2024, paid the fine on March 1, 2024.", "2024-03-01", "2024-03-05") == "act"      # the saying is of another day
    assert kind("Acme said Tuesday it will close the plant.", "2024-03-05", "2024-03-06") == "told"
    assert kind("Acme on Tuesday said it had removed its chief executive.", "2024-03-05", "2024-03-06") == "told"
    assert kind("Acme announced March 5, 2024 that it will close the plant.", "2024-03-05", "2024-03-06") == "told"
    assert kind("In a statement released March 5, the company said the plant will close.", "2024-03-05", "2024-03-06") == "told"
    assert kind("LISBON, March 5, 2024 /PRNewswire/ -- Acme today announced that Ana Costa has resigned.", "2024-03-05", "2024-03-05") == "told"
    assert kind("Rui Lopes Published: 5:28pm, 5 Mar 2024 The regulator is leading an inquiry into Acme.", "2024-03-05", "2024-03-05") == "told"
    assert kind("The court sentenced Rui Lopes to two years, according to a ruling posted Tuesday.", "2024-03-05", "2024-03-05") == "told"
    assert kind("On March 5, 2024, the prosecutor's office announced that it charged six former executives.", "2024-03-05", "2024-03-06") == "told"
    assert kind("On March 5, 2024, the board removed Ana Costa, the company said.", "2024-03-05", "2024-03-06") == "act"
    assert kind("On March 5, 2024, following media reports, the board opened an inquiry.", "2024-03-05", "2024-03-06") == "act"
    assert kind("In its letter of 5 March 2024 the regulator informed Acme of a second inspection.", "2024-03-05", "2024-06-01") == "act"       # a letter's day is the day of what it does
    assert kind("Prosecutors charged Rui Lopes on Tuesday with hiding the losses.", "2024-03-05", "2024-03-06") == "act"
    assert kind("Agencies say they opened the inquiry in 2023. Published Tue, Mar 5 2024", "2023", "2024-03-05") == "act"            # the page's day is not the year's


def facts_of(quote, day, page):
    f = story.Facts.__new__(story.Facts)
    f.event, f.by, f.page = {"X": day}, {"X": {"quote": quote, "claim": "", "url": "https://news.example/x"}}, {"X": page}
    return f


def test_the_card_gives_a_day_only_when_it_is_the_acts(tmp_path):
    f = facts(tmp_path)
    assert f.card("C1").split(" | ")[1] == "3 March 2021"
    assert all(f.card(i).split(" | ")[1] == "day not given" for i in ("C2", "C3", "C4", "C5", "C8", "C9"))
    assert "page of 5 March 2021" in f.card("C2")           # the day of the page stays, as that


class Scripted:
    """Stands for the model: tells each fact in its claim's words, keeps every sentence, gives one timeline line for each id asked."""
    def __init__(self, f):
        self.f, self.failed, self.kinds = f, [], []

    def ask(self, kind, prompt, **fields):
        self.kinds.append(kind)
        say = lambda i: {"text": self.f.by[i]["claim"], "claims": [i]}
        if kind == "write":
            rows = prompt.split("Facts of this section")[1].split("\n\n")[0]
            return {"paragraphs": [[say(i) for i in dict.fromkeys(re.findall(r"^(C\d+) \|", rows, re.M))]]}
        if kind == "check":
            return {"items": [{"n": n, "reason": "", "verdict": "keep"} for n in range(1, fields["items"]["minItems"] + 1)]}
        if kind == "opening":
            asked = re.search(r"which is printed before it: ([C\d, ]+)\.", prompt)[1].split(", ")
            return {"events": {k: [] for k in story.EVENTS}, "opening": [say(i) for i in ("C1", "C2", "C6")], "timeline": [say(i) for i in asked], "unknown": []}
        return {"items": []}


def test_the_timeline_prints_a_day_of_telling_as_reported_and_no_line_for_a_span(tmp_path):
    f = facts(tmp_path)
    opening, body, lines, unknown = story.write(Scripted(f), f, [("What happened", [r[0] for r in ROWS])], ["C1"])
    days = [d for d, _ in lines]
    assert days == ["2021-02", "2021-03-03", "2021-03-04, reported", "2021-03-05, reported", "2021-03-08, reported", "2021-03-15", "2021-03-22, reported"]
    assert not any(set(s["claims"]) & {"C5", "C8"} for _, s in lines)          # a span, and a day from elsewhere
    text = story.report(f, opening, body, lines, unknown)
    assert "- **2021-03-03** The board of Acme removed Ana Costa as chief executive." in text
    assert "- **2021-03-08, reported** Ana Costa resigned from the board of Acme." in text
    assert "[C5]" in text.split("## Timeline")[0]           # the span is still told in its section


def test_the_words_around_a_quote_come_from_the_tape(tmp_path):
    f = facts(tmp_path)
    url, tape = f.by["C1"]["url"], tmp_path / "tape"
    (tape / "blobs").mkdir(parents=True)
    page = "Lisbon, 5 March 2021. " + "Earlier text. " * 5 + ROWS[0][3] + " She had led the company since 2015."
    (tape / "blobs" / "b1").write_text(page, encoding="utf-8")
    (tape / "index.jsonl").write_text(json.dumps({"kind": "fetch", "key": url, "blob": "b1"}) + "\n", encoding="utf-8")
    assert story_context.save(str(tmp_path), [str(tape)]) == (len(ROWS), 1, 1)
    saved = json.loads((tmp_path / "context.json").read_text(encoding="utf-8"))
    assert "she had led the company since 2015" in saved["around"]["C1"] and saved["page_dates_all"][url] == ["2021-03-03", "2021-03-05"]
    assert story_context.around("nothing of it here", ROWS[0][3]) == ""


def test_the_write_command_reads_the_tape_then_writes(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(story_context, "save", lambda run, tapes: seen.append(("context", run, tapes)) or (0, 0, 0))
    monkeypatch.setattr(story, "main", lambda *a: seen.append(("write", *a)))
    assert cli.main(["write", "RUN", "OUT", "--model", "http://m", "--model-name", "n", "--tape", "T1", "--tape", "T2", "--date", "2021-04-01"]) == 0
    assert seen == [("context", "RUN", ["T1", "T2"]), ("write", "RUN", "OUT", "http://m", "n", "2021-04-01")]


def test_the_command_writes_on_the_gatherings_own_day_and_says_why_it_stopped(tmp_path, monkeypatch, capsys):
    seen = []
    (tmp_path / "record.json").write_text(json.dumps({"day": "2021-04-01"}), encoding="utf-8")
    monkeypatch.setattr(story, "main", lambda run, out, url, model, day=None: seen.append((url, day)))
    assert cli.main(["write", str(tmp_path), str(tmp_path / "o"), "--model", "http://m.example/v1/", "--model-name", "m"]) == 0
    assert cli.main(["write", str(tmp_path), str(tmp_path / "o"), "--model", "http://m.example", "--model-name", "m", "--date", "2021-05-02"]) == 0
    assert seen == [("http://m.example", "2021-04-01"), ("http://m.example", "2021-05-02")]        # the address without its version part

    def stops(*a, **k):
        raise story_fields.Stopped("no usable claim about the request: no report written")
    monkeypatch.setattr(story, "main", stops)
    assert cli.main(["write", str(tmp_path), str(tmp_path / "o"), "--model", "http://m.example", "--model-name", "m"]) == 1
    assert "no usable claim" in capsys.readouterr().err


def test_the_model_address_is_taken_with_or_without_its_version_part(tmp_path, monkeypatch):
    facts(tmp_path)
    monkeypatch.setattr(story, "choose", lambda m, f: [])
    for given in ("http://m.example", "http://m.example/", "http://m.example/v1", "http://m.example/v1/chat/completions"):
        try:
            story.main(str(tmp_path), str(tmp_path / "o"), given, "m", "2021-04-01")
        except story_fields.Stopped:
            pass
        assert story.URL == "http://m.example/v1/chat/completions"


def test_a_site_written_by_a_model_is_never_a_source(tmp_path):
    g = json.loads((facts(tmp_path) and (tmp_path / "gather.json")).read_text(encoding="utf-8"))
    g["ledger"][0]["url"] = "https://grokipedia.com/page/Acme"
    (tmp_path / "gather.json").write_text(json.dumps(g), encoding="utf-8")
    assert "C1" not in story.Facts(str(tmp_path), DAY).by and "C2" in story.Facts(str(tmp_path), DAY).by


def test_the_writers_request_to_llama_cpp_is_the_measured_one_and_another_server_gets_one_field_more(monkeypatch, tmp_path):
    sent = []
    def post(url, **kw):
        sent.append(kw["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}}]}, request=httpx.Request("POST", url))
    monkeypatch.setattr(story.httpx, "post", post)
    monkeypatch.setattr(story, "URL", "http://h:1/v1/chat/completions"); monkeypatch.setattr(story, "MODEL", "m")
    assert story.MORE == 12                                    # the facts the second look may add: not a request field
    story.Model(str(tmp_path)).ask("x", "p", a={"type": "integer"})
    monkeypatch.setattr(story, "TO_SERVER", {"reasoning_effort": "none"})
    story.Model(str(tmp_path / "..")).ask("x", "another", a={"type": "integer"})
    assert sorted(sent[0]) == ["chat_template_kwargs", "max_tokens", "messages", "min_p", "model", "presence_penalty", "response_format", "temperature", "top_k", "top_p"]
    assert set(sent[1]) - set(sent[0]) == {"reasoning_effort"} and {k: v for k, v in sent[1].items() if k in sent[0] and k != "messages"} == {k: v for k, v in sent[0].items() if k != "messages"}

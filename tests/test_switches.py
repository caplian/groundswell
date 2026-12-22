"""The optional switches: what each one keeps and what it must not."""
from investigator import claim_rules as R
from investigator import claims, replies
from investigator import foreign_terms as F
from investigator.context import Config
from investigator.types import Page


def keep(claim, quote, cognates):
    page = Page(url="https://news.example/a", success=True, title="Notícia", content=f"Texto. {quote} Fim.")
    r = claims.extract_page({"claims": [{"claim": claim, "quote": quote, "subject": "", "date": "", "attribution": "",
                                         "status": "reported", "originator": ""}]}, page.url, page.title, 0,
                            page.content, page, cognates=cognates)
    return [c.claim for c in r.candidates]


def test_switch_defaults():
    c = Config()
    assert (c.cognates, c.repair_replies, c.results_used) == (False, True, 8)


def test_cognates_keep_a_body_named_in_the_quote_s_language():
    claim = "The new port contract led to complaints to the European Commission in 2019."
    quote = "O novo contrato do porto levou a queixas à Comissão Europeia, em 2019."
    assert keep(claim, quote, cognates=False) == []
    assert keep(claim, quote, cognates=True) == [claim]


def test_cognates_read_the_quote_s_numbers():
    claim = "Rui Costa received monthly payments of 12,345.67 euros."
    quote = "Rui Costa passou a receber uma quantia mensal de 12 345,67 euros paga pela empresa."
    assert keep(claim, quote, cognates=True) == [claim]
    claim = "The adviser was paid 7,000 euros per month."
    quote = "O assessor foi contratado com um salário de sete mil euros por mês."
    assert keep(claim, quote, cognates=True) == [claim]


def test_false_friends_and_missing_content_still_drop():
    for word, quote in (("investigation", "o investimento foi feito"), ("actual", "o valor atual"),
                        ("pretend", "ele pretende sair"), ("sensible", "um dado sensível"),
                        ("parents", "os parentes dele"), ("assist", "vai assistir")):
        assert not F._cognate(word, quote)
    claim = "The prosecutors dropped suspicions regarding 18 of the 20 permits investigated."
    quote = "Das licenças que os magistrados investigaram, só ficaram suspeitas sobre duas."
    assert keep(claim, quote, cognates=True) == []


def test_english_quotes_are_not_touched():
    gap = ["Commission"]
    assert F.still_missing(gap, "The Commission fined it.", "The regulator fined the firm on Monday.", cognates=True) == gap


def test_reply_missing_a_brace_is_read_only_with_repair():
    bad = '{"claims": [{"claim": "A", "quote": "a"},\n  "claim": "B", "quote": "b"}]}'
    assert replies.json_object(bad) is None
    assert [c["claim"] for c in replies.json_object(bad, repair=True)["claims"]] == ["A", "B"]
    assert replies.json_object('{"a": 1}', repair=True) == {"a": 1}


def test_read_claims_counts_and_recovers():
    whole = '{"claims": [{"claim": "A", "quote": "a"}]}'
    assert replies.read_claims(whole) == ({"claims": [{"claim": "A", "quote": "a"}]}, {})
    brace = '{"claims": [{"claim": "A", "quote": "a"},\n  "claim": "B", "quote": "b"}]}'
    assert replies.read_claims(brace) == (None, {"replies_unparsed": 1, "replies_lost": 1})
    data, info = replies.read_claims(brace, repair=True)
    assert [c["claim"] for c in data["claims"]] == ["A", "B"] and info == {"replies_unparsed": 1, "replies_repaired": 1}
    cut = '{"claims": [{"claim": "A", "quote": "a"}, {"claim": "B", "quo'
    assert replies.read_claims(cut) == (None, {"replies_unparsed": 1, "replies_cut": 1, "replies_lost": 1})
    data, info = replies.read_claims(cut, repair=True)
    assert data == {"claims": [{"claim": "A", "quote": "a"}]} and info["claims_salvaged"] == 1 and info["replies_cut"] == 1


def test_repair_never_invents_an_object_from_valid_nested_json():
    nested = '{"x": [{"a": {"b": 1}, "c": 2}], oops'
    assert replies.json_object(nested, repair=True) is None
    assert replies.read_claims(nested, repair=True)[0] is None


def _run_with_extract_reply(tmp_path, name, reply, cfg):
    import datetime
    from investigator import pipeline
    from investigator.model import StubModel
    import test_run_investigation as T

    class Broken(StubModel):
        def chat(self, kind, messages, schema=None, **fields):
            if kind == "extract":
                self.calls.append(kind)
                return reply
            return super().chat(kind, messages, schema, **fields)
    base = T.scripted()
    model = Broken(dict(base.answers))
    r = pipeline.run_investigation(T.SUBQ, cfg, out=str(tmp_path / name), model=model, web=T.FakeWeb(),
                                   tape_mode="live", day=T.DAY, live_records=False, require_clean=False, gpu_lock=False)
    import json, os
    return json.load(open(os.path.join(r.out, "claims.json")))["counters"]


def test_lost_and_recovered_replies_reach_the_run_counters(tmp_path):
    brace = '{"claims": [{"claim": "Acme paid", "quote": "Acme paid a fine"},\n "claim": "B", "quote": "b"}]}'
    c = _run_with_extract_reply(tmp_path, "a", brace, Config(max_time=600))
    assert c.get("replies_unparsed", 0) >= 1 and c.get("replies_repaired") == c["replies_unparsed"] and not c.get("replies_lost")
    c = _run_with_extract_reply(tmp_path, "b", "no json at all", Config(max_time=600))
    assert c.get("replies_lost", 0) >= 1 and c["replies_lost"] == c["replies_unparsed"]
    c = _run_with_extract_reply(tmp_path, "c", brace, Config(max_time=600, repair_replies=False))
    assert c.get("replies_lost", 0) >= 1


PT_CLAIM = "The Lisbon Court of Appeal confirmed the fine of 3 million euros."
PT_QUOTE = "O Tribunal da Relação de Lisboa confirmou a coima de três milhões de euros aplicada à empresa."
EN_QUOTE = "The company said the fine was unfair and that it would appeal."


class _Checker:
    def __init__(self, reply, context_reply=None):
        self.reply, self.context_reply, self.calls = reply, context_reply, []

    def chat(self, kind, messages, schema=None, **fields):
        prompt = messages[0]["content"]
        self.calls.append((kind, fields.get("temperature"), prompt))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.context_reply if ("CONTEXT:" in prompt and self.context_reply) else self.reply


def _page(quote, before="Texto."):
    return Page(url="https://news.example/a", success=True, title="Notícia", content=f"{before} {quote} Fim.")


def _checked(claim, quote, reply, on=True, n=1, context_reply=None, before="Texto."):
    from investigator.gatherer import ModelExtractor
    model = _Checker(reply, context_reply)
    ex = ModelExtractor(model, 60, foreign_check=on)
    tally = {}
    page = _page(quote, before)
    data = {"claims": [{"claim": claim, "quote": quote, "subject": "", "date": "", "attribution": "",
                        "status": "reported", "originator": ""}] * n}
    out = claims.extract_page(data, page.url, page.title, 0, page.content, page,
                              foreign_ok=ex._checker(tally) if on else None)
    for k, v in tally.items():
        out.bump(k, v)
    return out, model, ex


def test_switch_default_foreign_check_off():
    assert Config().foreign_check is True
    assert keep(PT_CLAIM, PT_QUOTE, cognates=False) == []          # today's rule drops it


def test_foreign_claim_kept_only_when_the_check_says_supported():
    out, model, _ = _checked(PT_CLAIM, PT_QUOTE, '{"supported": true, "unsupported": []}')
    assert [c.claim for c in out.candidates] == [PT_CLAIM]
    assert out.counters["foreign_checked"] == out.counters["foreign_kept"] == 1 and not out.counters.get("dropped_unsupported")
    assert out.samples["foreign_kept"][0]["claim"] == PT_CLAIM and len(model.calls) == 1
    kind, temp, prompt = model.calls[0]
    assert kind == "support_check" and temp == 0.0 and PT_QUOTE in prompt and PT_CLAIM in prompt and "CONTEXT:" not in prompt
    out, model, _ = _checked(PT_CLAIM, PT_QUOTE, '{"supported": false, "unsupported": ["3 million"]}', before="")
    assert out.candidates == [] and out.counters["foreign_checked"] == 1 and out.counters["dropped_unsupported"] == 1


CTX = "O Tribunal da Relação de Lisboa decidiu ontem o recurso da empresa."


def test_unparsed_or_odd_verdicts_stay_dropped():
    for reply in ("not json", '{"supported": "yes"}', '{"unsupported": []}'):
        out, model, _ = _checked(PT_CLAIM, PT_QUOTE, reply, before=CTX)
        assert out.candidates == [] and out.counters["dropped_unsupported"] == 1 and len(model.calls) == 1
        assert out.counters["foreign_unparsed"] == 1


def test_a_failed_call_drops_only_that_claim():
    out, _, _ = _checked(PT_CLAIM, PT_QUOTE, TimeoutError("slow"))
    assert out.candidates == [] and out.counters["foreign_error"] == 1 and out.counters["dropped_unsupported"] == 1


def test_english_quote_and_flag_off_never_ask_the_model():
    out, model, _ = _checked("Acme lost its appeal in 2024 in Paris.", EN_QUOTE, '{"supported": true}')
    assert model.calls == [] and out.candidates == [] and "foreign_checked" not in out.counters
    out, model, _ = _checked(PT_CLAIM, PT_QUOTE, '{"supported": true}', on=False)
    assert model.calls == [] and out.candidates == []


def test_checks_are_capped_per_run():
    from investigator.gatherer import ModelExtractor
    _, model, ex = _checked(PT_CLAIM, PT_QUOTE, '{"supported": true}')
    ex.checks = ModelExtractor.FOREIGN_CHECKS - 1
    tally = {}
    page = _page(PT_QUOTE)
    claims.extract_page({"claims": [{"claim": PT_CLAIM, "quote": PT_QUOTE}] * 3}, page.url, page.title, 0,
                        page.content, page, foreign_ok=ex._checker(tally))
    assert ex.checks == ModelExtractor.FOREIGN_CHECKS and tally["foreign_capped"] == 2


GARBLED = "A empresa garbled pagou a coima de três milhões de euros ao regulador."


def test_counts_stay_with_their_page_across_threads():
    import concurrent.futures, threading, time
    from investigator.gatherer import ModelExtractor
    gate = threading.Barrier(2)

    class Slow:
        def chat(self, kind, messages, schema=None, **fields):
            if kind == "extract":
                q = GARBLED if "garbled" in messages[0]["content"] else PT_QUOTE
                return '{"claims": [{"claim": "%s", "quote": "%s"}]}' % (PT_CLAIM, q)
            gate.wait(5)                      # both pages are inside a check at once
            return "garbled" if "garbled" in messages[0]["content"] else '{"supported": true}'
    ex = ModelExtractor(Slow(), 60, foreign_check=True)
    pages = [_page(PT_QUOTE), Page(url="https://news.example/b", success=True, title="b",
                                   content=f"Texto garbled. {GARBLED} Fim.")]
    def run(p):
        return ex.extract(p.url, p.title, 0, "q", p.content, p)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a, b = list(pool.map(run, pages))
    assert a.counters.get("foreign_kept") == 1 and not a.counters.get("foreign_unparsed")
    assert b.counters.get("foreign_unparsed") == 1 and not b.counters.get("foreign_kept") and not b.candidates
    assert ex.checks == 2


def test_unknown_language_is_counted():
    out, model, _ = _checked("The ministry fined Acme 3 million.", "Het ministerie legde het bedrijf vorige week een boete op.", '{"supported": true}')
    assert out.counters.get("dropped_unknown_language") == 1 and model.calls == []
    out, model, _ = _checked("The ministry fined Acme 3 million.", "Το υπουργείο επέβαλε πρόστιμο στην εταιρεία.", '{"supported": false}', before="")
    assert model.calls and not out.counters.get("dropped_unknown_language")   # another script: is_foreign, so checked


def test_support_check_reaches_the_run_counters(tmp_path, monkeypatch):
    import datetime, json, os
    from investigator import pipeline
    from investigator.model import StubModel
    import test_run_investigation as T

    class Foreign(StubModel):
        def chat(self, kind, messages, schema=None, **fields):
            if kind == "extract":
                self.calls.append(kind)
                return json.dumps({"claims": [{"claim": PT_CLAIM, "quote": PT_QUOTE}]})
            if kind == "support_check":
                self.calls.append(kind)
                return '{"supported": true, "unsupported": []}'
            return super().chat(kind, messages, schema, **fields)

    base = T.scripted()
    monkeypatch.setattr(T, "QUOTE", T.QUOTE + " " + PT_QUOTE)     # the fake pages also carry the Portuguese sentence
    for on in (False, True):
        model = Foreign(dict(base.answers))
        r = pipeline.run_investigation(T.SUBQ, Config(max_time=600, foreign_check=on), out=str(tmp_path / str(on)),
                                       model=model, web=T.FakeWeb(), tape_mode="live", day=T.DAY, live_records=False,
                                       require_clean=False, gpu_lock=False)
        c = json.load(open(os.path.join(r.out, "claims.json")))["counters"]
        if on:
            assert c.get("foreign_kept", 0) >= 1 and c["foreign_kept"] == c["foreign_checked"]
        else:
            assert "support_check" not in model.calls and not c.get("foreign_checked")


def test_a_run_saved_before_the_check_replays_without_it(tmp_path, monkeypatch, capsys):
    """Replays take foreign_check from the saved run's config; a record without the key asks nothing."""
    import json
    from investigator import __main__ as cli, gpulock, pipeline
    from investigator.tape import RecordingTransport, TapeWriter
    import test_run_investigation as T
    T.go(tmp_path, "rec", RecordingTransport(T.FakeWeb(), TapeWriter(str(tmp_path / "tape"))), "record")
    path = tmp_path / "rec" / "record.json"
    rec = json.load(open(path))
    assert rec["config"]["foreign_check"] is True and pipeline.saved_run(str(tmp_path / "rec"))["foreign_check"] is True
    del rec["config"]["foreign_check"]
    json.dump(rec, open(path, "w"))
    assert pipeline.saved_run(str(tmp_path / "rec"))["foreign_check"] is False
    asked = []

    def client(url, name, **kw):
        model = T.scripted()
        model.context, model.progress = 65536, None
        chat = model.chat
        model.chat = lambda kind, *a, **k: asked.append(kind) or chat(kind, *a, **k)
        return model
    monkeypatch.setattr(cli, "LLMClient", client)
    monkeypatch.setattr(gpulock, "PATH", str(tmp_path / "gpu.lock"))
    monkeypatch.setattr(gpulock, "user_path", lambda: str(tmp_path / "user.lock"))
    monkeypatch.setattr(T, "QUOTE", T.QUOTE + " " + PT_QUOTE)
    out = tmp_path / "dec"
    args = ["investigate", "--plan-from", str(tmp_path / "rec"), "--tape-mode", "replay", "--tape", str(tmp_path / "tape"),
            "--out", str(out), "--model", "http://127.0.0.1:9", "--model-name", "m", "--lists", str(tmp_path / "none"),
            "--skip-preflight", "--allow-dirty"]
    assert cli.main(args) == 0, capsys.readouterr().err
    assert json.load(open(out / "record.json"))["config"]["foreign_check"] is False and "support_check" not in asked


def test_short_reads_turn_the_long_reads_off_and_nothing_else():
    import argparse
    from investigator.__main__ import run_config
    a = lambda **k: argparse.Namespace(**{"search_reserve": "off", "search_month_usd": 5.0, "max_time": 0, "continuation_windows": None,
                                          "model_reads": False, "short_reads": False, **k})
    on, off = run_config(a()), run_config(a(short_reads=True))
    assert on.model_reads and not off.model_reads
    assert {k: v for k, v in vars(on).items() if k != "model_reads"} == {k: v for k, v in vars(off).items() if k != "model_reads"}
    assert run_config(a(search_reserve="both")).results_used == 2 * on.results_used


# ---- the quote by line numbers

LONG = ("The court fined the bank 5 million euros on 3 March 2020. " * 3 + "The bank said it would appeal the ruling. " * 3).strip()


def test_page_lines_are_short_and_keep_table_rows_apart():
    lines = R.page_lines("Title of the page\n\n" + LONG + "\n\n  spaced   out  ")
    assert lines[0] == "Title of the page" and lines[-1] == "spaced out"
    assert lines[1] == "The court fined the bank 5 million euros on 3 March 2020." and len(lines) == 8
    table = "\n".join(f"Row {n}: bank {n} was fined {n} million euros by the authority in that year" for n in range(1, 9))
    rows = R.page_lines(table)
    assert len(rows) == 8 and rows[2].startswith("Row 3:")
    long = R.page_lines("word " * 300)
    assert max(map(len, long)) <= R.LINE_CHARS and " ".join(long) == ("word " * 300).strip()


def test_line_prompt_keeps_the_rules_and_asks_for_numbers():
    old = R.claim_prompt("Was the bank fined?")
    new = R.line_prompt(old)
    assert '"l": [' in new and '"quote"' not in new and "Sub-question: Was the bank fined?" in new and "Rules: dates:" in new
    assert "Copy the quote exactly" not in new and '"originator"' in new and "the day the event itself happened" in new
    wide = R.line_prompt(R.official_prompt("Was the bank fined?", ["Who appealed?"]))
    assert "Who appealed?" in wide and '"l": [' in wide
    assert set(R.line_schema(8)["properties"]["claims"]["items"]["required"]) == {"l", "claim", "subject", "date", "status", "attribution", "originator"}


def test_outcome_rules_are_added_only_when_asked():
    assert R._RULE_DISPOSITION not in R.claim_prompt("q", 1) and Config().outcome_rules is False
    assert R._RULE_DISPOSITION in R.claim_prompt("q", 2, True) and R._RULE_MILESTONES not in R.claim_prompt("q", 2, True)
    assert R._RULE_MILESTONES in R.official_prompt("q", ["other"], True)


def test_quotes_from_lines_takes_lines_next_to_each_other_only():
    lines = ["a one.", "b two.", "c three.", "d four."]
    data = {"claims": [{"l": [3, 2], "claim": "x"}, {"l": [9], "claim": "y"}, {"l": "2", "claim": "z"}, {"l": [1, 4], "claim": "w"}]}
    assert R.quotes_from_lines(data, lines) == {"line_numbers_off_page": 2, "line_numbers_apart": 1}
    assert [c["quote"] for c in data["claims"]] == ["b two. c three.", "", "", "a one."] and "l" not in data["claims"][0]


def test_extractor_with_line_quotes_sends_numbered_lines_and_keeps_the_claim():
    from investigator.gatherer import ModelExtractor
    content = "Banco multado\n\n" + LONG
    one = '"subject":"the bank","status":"reported","attribution":"","originator":"Lusa"}'
    reply = ('{"claims":[{"l":[2],"claim":"The court fined the bank 5 million euros on 3 March 2020.","date":"2020-03-03",' + one
             + ',{"l":[40],"claim":"The bank closed.","date":"",' + one
             + ',{"l":[5],"claim":"The bank said it would appeal the ruling.","date":"",' + one + ']}')

    class _M:
        def chat(self, kind, messages, schema=None, **fields):
            self.seen = (kind, messages[0]["content"], schema)
            return reply
    m = _M()
    page = Page(url="https://news.example/a", success=True, title="Banco multado", content=content)
    out = ModelExtractor(m, 60, line_quotes=True).extract(page.url, page.title, 1, "Was the bank fined?", content, page)
    kind, prompt, schema = m.seen
    assert kind == "extract" and "[2] The court fined the bank 5 million euros on 3 March 2020." in prompt and schema["properties"]["claims"]["maxItems"] == 8
    assert [c.quote for c in out.candidates] == ["The court fined the bank 5 million euros on 3 March 2020.", "The bank said it would appeal the ruling."]
    assert out.counters["line_numbers_off_page"] == 1 and out.counters["dropped_quotes"] == 1
    first, second = out.candidates
    assert first.date == "2020-03-03" and first.originator == "Lusa" and second.date == ""
    off = ModelExtractor(m, 60).extract(page.url, page.title, 1, "Was the bank fined?", content, page)
    assert m.seen[2] is None and "[2] " not in m.seen[1] and R._RULE_DISPOSITION not in m.seen[1]
    ModelExtractor(m, 60, outcome_rules=True).extract(page.url, page.title, 1, "Was the bank fined?", content, page)
    assert R._RULE_DISPOSITION in m.seen[1]


def test_line_quotes_is_off_by_default():
    assert Config().line_quotes is False

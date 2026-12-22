"""The model's choice of passages in long documents (passages.py): pool, parse, fallback, composition."""
from investigator import passages as PS


class Fake:
    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def chat(self, kind, messages, schema=None, **kw):
        self.asked.append((kind, schema))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_rerank_tells_none_from_a_failed_reply():
    assert PS.rerank(Fake('{"ids": []}'), "q", "doc", ["a", "b"]) == []
    assert PS.rerank(Fake("not json"), "q", "doc", ["a", "b"]) is None
    assert PS.rerank(Fake(TimeoutError()), "q", "doc", ["a", "b"]) is None
    assert PS.rerank(Fake('{"ids": [2, 2, 9, 1]}'), "q", "doc", ["a", "b"]) == [1, 0]   # model order, in range, once


def test_rerank_and_terms_ask_with_a_schema():
    f = Fake('{"ids": [1]}')
    PS.rerank(f, "q", "doc", ["a"])
    assert f.asked[0] == ("rerank", PS.PICK_SCHEMA)
    g = Fake('{"terms": ["export licence", "China"]}')
    assert PS.terms(g, "q", "p", ["Acme"]) == ["export licence", "China"] and g.asked[0][1] == PS.TERMS_SCHEMA


def test_pool_keeps_the_second_and_third_windows_and_compose_reads_first_passage_then_picks():
    text = "".join(f"Sentence {i:05d} about nothing in particular here. " for i in range(3000))
    spans, pooled, previews = PS.pool(text, "Acme export licence", [], "", [], [])
    near = [k for k, (a, z) in enumerate(spans) if a >= PS.POSITION_CHARS[0] and z <= PS.POSITION_CHARS[1]]
    assert set(near) <= set(pooled) and len(previews) == len(pooled)
    out = PS.compose(text, spans, [pooled[3], pooled[1]], 3000)
    assert out.startswith(text[spans[0][0]:spans[0][1]].strip()[:40])
    assert out.index(text[spans[pooled[3]][0]:spans[pooled[3]][1]].strip()[:40]) < out.index(text[spans[pooled[1]][0]:spans[pooled[1]][1]].strip()[:40])
    assert len(out) <= 3000 + 20


def test_docmap_maps_shuffled_ids_back_and_tells_none_from_failure():
    qs, pv = ["q0", "q1", "q2"], [["a"], ["b"], ["c"]]
    f = Fake('{"ids": [1, 2, 3, 3]}')
    got = PS.docmap(f, "doc", qs, pv, "seed-x")
    assert len(got) == PS.DOC_PICKS and len(set(got)) == len(got) and set(got) <= {0, 1, 2}
    assert PS.docmap(Fake('{"ids": []}'), "doc", qs, pv, "s") == []
    assert PS.docmap(Fake("oops"), "doc", qs, pv, "s") is None
    assert PS.docmap(Fake('{"ids": [1]}'), "doc", qs, pv, "same") == PS.docmap(Fake('{"ids": [1]}'), "doc", qs, pv, "same")


def test_items_about_mentions_are_not_offered():
    assert PS.NOT_FACT_ITEM.match("Filings that mention Harvey C. Jones (Chair)")
    assert PS.NOT_FACT_ITEM.match("Official records on CoreWeave, Inc.: ownership")
    assert not PS.NOT_FACT_ITEM.match("Are there any sanctions, export control, or trade-control issues?")


def cross_run(monkeypatch, by_schedule, seconds=0.0, fail_first=False):
    """_cross over two long filings; each extraction takes `seconds`."""
    from types import SimpleNamespace
    from test_gatherer import Web, gatherer
    from investigator import claims as C
    from investigator.gatherer import Gatherer
    read, clock = [], [0.0]

    class Extractor:
        model = object()

        def extract(self, url, title, item, subq, content, page, head=""):
            read.append((url, item, content))
            clock[0] += seconds
            if fail_first and len(read) == 1:
                raise TimeoutError
            return C.PageResult(url=url, item=item)

    g = gatherer(Web({}, []), Extractor())
    g.timing = SimpleNamespace(by_schedule=by_schedule, now=lambda: clock[0])
    g.reached = {0, 1, 2, 3}
    g._terms = {i: [] for i in range(4)}
    g._long_records = {"https://sec.gov/q": ["10-Q", "quarter " * 3000, {0}], "https://sec.gov/k": ["10-K", "annual " * 3000, {1}]}
    answers = {"https://sec.gov/q": [1, 2], "https://sec.gov/k": [2, 0]}        # places among that filing's open items
    monkeypatch.setattr(PS, "docmap", lambda model, doc, qs, pv, url: answers[url])
    monkeypatch.setattr(Gatherer, "_choose", lambda self, text, i, *a, **k: [("chosen", [[0, 5]]), ("more", [[0, 5], [6, 9]])])
    g._cross(["q0", "q1", "q2", "q3"])
    return g, read


def test_cross_reads_take_every_filings_first_item_before_any_second(monkeypatch):
    """Each filing gets its first item before any filing gets a second."""
    g, read = cross_run(monkeypatch, by_schedule=True)
    assert read == [("https://sec.gov/q", 2, "chosen"), ("https://sec.gov/q", 2, "more"),
                    ("https://sec.gov/k", 3, "chosen"), ("https://sec.gov/k", 3, "more")]
    assert g.more_spans["https://sec.gov/q"] == [[0, 5], [6, 9]]                # the shared first passage once
    assert g.counters["cross_docs_asked"] == 2 and g.counters["cross_reads"] == 2


def test_cross_reads_stop_at_their_own_time_also_after_a_failed_part(monkeypatch):
    g, read = cross_run(monkeypatch, by_schedule=False, seconds=200.0, fail_first=True)
    assert len(read) == 1 and g.counters["cross_not_started"] >= 1 and g.counters["cross_reads"] == 0


def test_choose_never_spends_a_part_on_the_first_passage_alone(monkeypatch):
    from test_gatherer import Web, gatherer
    g = gatherer(Web({}, []))
    g.extractor.model, g._terms = object(), {1: []}
    text = "".join(f"Sentence {i:05d} about nothing in particular here. " for i in range(800))
    spans, pooled, _ = g._pool(text, 1, "Acme")
    ids = [pooled.index(0)] + [n for n, k in enumerate(pooled) if k][:3]
    monkeypatch.setattr(PS, "rerank", lambda *a: ids)
    (out, read), = g._choose(text, 1, "Acme", "u", "t")
    assert read == [list(spans[0])] + [list(spans[pooled[n]]) for n in ids[1:]]


def test_cross_reads_leave_out_periodic_reports_outside_the_date_window(monkeypatch):
    """A periodic report outside the date window is not offered."""
    from investigator.gatherer import Gatherer
    monkeypatch.setattr(Gatherer, "_too_old", lambda self, url, text, subq, title="": url.endswith("/k") and subq == "")
    g, read = cross_run(monkeypatch, by_schedule=True)
    assert {u for u, _, _ in read} == {"https://sec.gov/q"} and g.counters["cross_docs_asked"] == 1


def test_model_reads_on_in_a_fresh_run_and_as_saved_in_a_replay(tmp_path):
    import json
    from investigator import pipeline
    from investigator.context import Config
    assert Config().model_reads is True
    for saved, want in (({"model_reads": True}, True), ({}, False)):
        d = tmp_path / str(want)
        d.mkdir()
        (d / "record.json").write_text(json.dumps({"format_version": 1, "status": "done", "question": "q", "day": "2026-12-15", "config": saved}))
        (d / "gather.json").write_text(json.dumps({"format_version": 1, "pages": [], "step_log": [], "lead_rounds": [], "ledger": []}))
        assert pipeline.saved_run(str(d), need_plan=False)["model_reads"] is want


def test_a_filings_scale_is_read_from_its_headings_and_amounts_without_it_are_caught():
    assert PS.scale("(Dollars in millions) a (In billions) b (In millions, except per share data) " * 5) == "millions"
    assert PS.scale("(in millions) " * 3 + "audit fees $ 10,166,400") == ""                    # a proxy: whole dollars
    assert PS.scale("We work in millions of homes.") == ""
    q = "Boeing released from escrow $ 689 for payments required by the Agreement."
    assert PS.unscaled("Boeing released $689 from escrow.", q)
    assert not PS.unscaled("Boeing released $689 million from escrow.", q)
    assert not PS.unscaled("The total was $265,000.", "The total was approximately $265,000.")       # whole dollars
    assert not PS.unscaled("The debt was $125,000,000.", "Debt face amount $ 125,000,000")
    assert not PS.unscaled("It paid $ 1.50 per share.", "a dividend of $ 1.50 per share")
    assert not PS.unscaled("The charge was $445 million.", "charges of $ 0 and $ 445 related to agreements")
    assert not PS.unscaled("Diluted earnings per share were $4.90.", "diluted earnings per share $ 4.90")


def test_standing_risk_wording_is_not_a_fact():
    assert PS.risk_boilerplate("Such proceedings involve or could involve claims by the U.S. or foreign governments for fines.")
    assert PS.risk_boilerplate("In addition, we are subject to inquiries from which civil proceedings could result.")
    assert not PS.risk_boilerplate("We received inquiries from Congress on whether our chief executive may have been a target.")
    assert not PS.risk_boilerplate("The fine could reach $ 500 under the agreement.")
    assert not PS.risk_boilerplate("Certain legal actions are still pending.")

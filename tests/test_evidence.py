"""The typed evidence record, derived by code (invented claims): speaker, kind, source kind, date kind, unknowns."""
import json
import os

from investigator import evidence as E


def rec(**kw):
    base = {"claim": "", "attribution": "", "originator": "", "url": "https://news.example/a", "title": "", "quote": "",
            "tier": 2, "status": "reported", "date": ""}
    return E.record({**base, **kw}, {"https://news.example/a": "2026-05-04"}, ["Acme"])


def test_speaker_comes_from_attribution_then_originator_then_outlet():
    assert (rec(attribution="Lisbon prosecutors")["speaker"], rec(attribution="Lisbon prosecutors")["speaker_from"]) == ("Lisbon prosecutors", "attribution")
    assert rec(originator="Daily Planet")["speaker_from"] == "originator"
    r = rec()
    assert (r["speaker"], r["speaker_from"], r["speaker_kind"], r["page_date"]) == ("news.example", "outlet", "outlet", "2026-05-04")


def test_speaker_kinds_and_party_precedence():
    k = E.speaker_kind
    assert k("Ministério Público") == "prosecutor" and k("PGR (via a newspaper)") == "prosecutor"
    assert k("U.S. Department of Justice") == "prosecutor" and k("Federal Court of Justice") == "court"
    assert k("Acme", ["Acme"]) == "party" and k("Acme Holdings", ["Acme"]) == "party"
    assert k("Banco de Acme regulator", ["Acme"]) == "regulator"          # an official kind keeps its kind
    assert k("Green Valley Consultores") == "company" and k("Associação Amigos") == "ngo"
    assert k("Maria Silva") == "person" and k("") == E.UNKNOWN


def test_source_kind_reads_content_not_host_alone():
    assert E.source_kind("https://pmc.ncbi.nlm.nih.gov/articles/PMC1/", "A cohort study", "", 1) == "journal"
    assert E.source_kind("https://arxiv.org/abs/2601.00001", "", "", 3) == "journal"
    assert E.source_kind("https://www.court.example/x", "Judgment", "", 2, ["Acme"]) == "press"
    assert E.source_kind("https://www.acme.com/press/2026", "Statement", "", 1, ["Acme"]) == "company"
    assert E.source_kind("https://www.sec.gov/Archives/edgar/data/1/x.htm", "8-K", "", 1) == "record"


def test_date_kind():
    d = E.date_kind
    assert d("Acme paid the fine.", "by 2026-03-02") == "before" and d("x", "since 2019") == "after"
    assert d("Acme is under investigation.", "2026-05") == "as of"
    assert d("Acme paid the fine before March 2026.", "2026-03") == "before"
    assert d("Acme paid the fine.", "2026-03-02") == "on" and d("Acme paid.", "") == E.UNKNOWN
    assert d("Acme was formed by the merger of two firms.", "2001") == "on"        # "by" without a date is no bound


def test_unknowns_are_counted_never_defaulted():
    rs = [rec(), rec(date="2026-01-02", attribution="Maria Silva")]
    c = E.unknown_counts(rs)
    assert c["ev_unknown_stated_date"] == 1 and c["ev_unknown_date_kind"] == 1 and c["ev_unknown_speaker"] == 0


def test_a_run_writes_evidence_and_counts(tmp_path):
    import test_run_investigation as T
    r = T.go(tmp_path, "r", T.FakeWeb(), "live")
    ev = json.load(open(os.path.join(r.out, "evidence.json")))["records"]
    assert ev and all(set(v) >= {"speaker", "speaker_from", "speaker_kind", "stance", "source_kind", "date_kind"} for v in ev.values())
    assert r.record["evidence"]["ev_records"] == len(ev)


def test_range_and_stance():
    assert E.date_kind("Acme paid bribes between August 2009 and July 2011.", "2011-07") == "range"
    assert E.date_kind("Acme bought shares from Beta to fund research.", "2026") == "on"
    assert E.stance("documented", "press") == "reported" and E.stance("documented", "record") == "documented"
    assert E.stance("alleged", "record") == "alleged" and E.stance("", "press") == E.UNKNOWN


def test_writer_reads_the_stance_and_the_table_says_what_a_link_rests_on():
    from investigator.io014 import Claim
    from investigator import render
    mk = lambda i, status, url, tier: Claim(id=i, claim="x", quote="x", url=url, tier=tier, status=status, subq=0,
                                            subject="", title="", attribution="", date="", originator="", origins=[],
                                            repeats=0, corroborated_by=[], also=[], found_at="")
    press = mk("C1", "documented", "https://news.example/a", 2)     # the extraction called a press claim documented
    filing = mk("C2", "documented", "https://www.sec.gov/Archives/edgar/data/1/x.htm", 1)
    alleged = mk("C3", "alleged", "https://news.example/a", 2)
    disputed = mk("C4", "disputed", "https://news.example/a", 2)
    release = mk("C5", "documented", "https://investor.acme.com/news/1", 1)
    allc = (press, filing, alleged, disputed, release)
    ev = {c.id: E.record(c, {}, ["Acme"]) for c in allc}
    ev["C3"] = {**ev["C3"], "stance": "reported"}                  # even so, an alleged claim stays alleged
    out = {c.id: c.status for c in E.with_stance(list(allc), ev)}
    assert out == {"C1": "reported", "C2": "documented", "C3": "alleged", "C4": "disputed", "C5": "reported"}
    b = E.basis(ev, {c.id: c for c in allc}, ["Acme"])
    assert b == {"C1": "reported by news.example", "C2": "record", "C3": "alleged by news.example",
                 "C4": "disputed by news.example", "C5": "reported by Acme"}
    rows = [{"a": "A", "rel": "owns", "b": "B", "ids": ["C1"], "tier": 2},
            {"a": "A", "rel": "filed", "b": "SEC", "ids": ["C1", "C2"], "tier": 1}]
    table = render.network_table(rows, [], b)
    assert "| Basis |" in table and "| C1 | reported by news.example |" in table and "| C1, C2 | record |" in table
    assert "| Best source |" in render.network_table(rows, [])                       # the old table without a basis


def test_network_rows_name_what_the_claims_name_and_outcomes_are_not_alleged():
    from investigator.io014 import Claim
    from investigator import render
    c = Claim(id="C11", claim="Switzerland's top criminal court convicted Trafigura of bribery linked to Angola.",
              quote="convicted Trafigura", url="https://apnews.example/a", tier=2, status="reported", subq=0, subject="",
              title="", attribution="", date="", originator="", origins=[], repeats=0, corroborated_by=[], also=[], found_at="")
    rows = [{"a": "Trafigura PTE Ltd", "rel": "convicted for bribery linked to contracts in (alleged)", "b": "Angola",
             "ids": ["C11"], "tier": 2}]
    out = render.network_as_cited(rows, {"C11": c})[0]
    assert out["a"] == "Trafigura" and out["rel"] == "convicted for bribery linked to contracts in" and out["b"] == "Angola"


def test_a_party_site_claim_is_attributed_to_the_party():
    from investigator.io014 import Claim
    c = Claim(id="C38", claim="Kress will serve as interim CEO.", quote="x", url="https://investor.nvidia.com/news/1", tier=1,
              status="reported", subq=0, subject="", title="", attribution="", date="", originator="", origins=[], repeats=0,
              corroborated_by=[], also=[], found_at="")
    assert E.with_party_names([c], ["NVIDIA"])[0].originator == "NVIDIA"
    assert E.with_party_names([c], ["Acme"])[0].originator == ""


def test_network_rows_lose_set_aside_claims_and_rows_left_unnamed():
    from types import SimpleNamespace as N
    from investigator import pipeline as P
    byid = {"C1": N(claim="Trafigura paid ConsultCo.", quote=""), "C2": N(claim="Iran shipping network sanctioned.", quote=""),
            "C3": N(claim="ConsultCo was registered in the UAE.", quote="")}
    rows = [{"a": "Trafigura", "rel": "paid", "b": "ConsultCo", "ids": ["C1", "C2"], "tier": 2},
            {"a": "Trafigura", "rel": "linked to", "b": "ConsultCo", "ids": ["C2", "C3"], "tier": 2}]
    out = P._network_without(rows, {"C2"}, byid)
    assert out == [{**rows[0], "ids": ["C1"]}]

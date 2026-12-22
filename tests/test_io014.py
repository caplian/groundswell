"""Readers of saved run JSON and web tapes, on synthetic files only."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from groundswell import io014 as io

CLAIM = {"id": "C1", "subq": 1, "claim": "A said B.", "subject": "A", "quote": "B", "url": "https://example.org/a",
         "title": "T", "tier": 2, "status": "quoted", "attribution": "A", "date": "2026-01-02", "originator": "A",
         "origins": [], "repeats": 0, "corroborated_by": 0, "also": [], "found_at": 1.5}


def write_run(tmp, n, query, ledger=None, **more):
    d = {"query": query, "result": "## Research Summary\nx", "ledger": ledger if ledger is not None else [CLAIM],
         "stats": {"Claims": 1}, "pages": ["https://example.org/a"], "screening": {}, **more}
    p = tmp / f"investigation-run{n}-20260101.json"
    p.write_text(json.dumps(d))
    return p


def test_load_run_keeps_every_field(tmp_path):
    c = dict(CLAIM, date_note="unstated", new_field=7)
    r = io.load_run(str(write_run(tmp_path, 5, "Investigate Boeing", [c], plan_log={"q": 1})))
    assert r.number == 5 and r.report.startswith("## Research Summary") and r.pages == ["https://example.org/a"]
    cl = r.ledger[0]
    assert cl.id == "C1" and cl.date_note == "unstated" and cl.extra == {"new_field": 7}
    assert r.extra == {"plan_log": {"q": 1}}


def test_date_note_optional_other_fields_required(tmp_path):
    assert io.load_run(str(write_run(tmp_path, 6, "Boeing"))).ledger[0].date_note is None
    bad = {k: v for k, v in CLAIM.items() if k != "quote"}
    with pytest.raises(ValueError, match="quote"):
        io.load_run(str(write_run(tmp_path, 7, "Boeing", [bad])))


def test_run_files_exact_names_only(tmp_path):
    for n in (3, 19, 44, 50):
        write_run(tmp_path, n, "Boeing")
    for name in ("investigation-run19-20260101.record.json", "investigation-run19-20260101.preflight.json",
                 "investigation-run19-20260101-support.json", "investigation-run10q-20260101.json"):
        (tmp_path / name).write_text("{}")
    got = [os.path.basename(p) for p in io.run_files(str(tmp_path), 19, 45)]
    assert got == ["investigation-run19-20260101.json", "investigation-run44-20260101.json"]
    with pytest.raises(ValueError):
        io.load_run(str(tmp_path / "investigation-run19-20260101.record.json"))


@pytest.mark.parametrize("q,case", [("Investigate the Danske Bank Estonia money laundering case", "danske"),
                                    ("Investigate the NVIDIA CEO stepping down", "nvidia"),
                                    ("Investigate the Boeing 737 MAX crashes", "boeing"),
                                    ("Investigate the Trafigura bribery cases", "trafigura"),
                                    ("Investigate Portugal's Operação Influencer case", "influencer")])
def test_case_of(q, case):
    assert io.case_of(q) == case


@pytest.mark.parametrize("q", ["Investigate Glencore", "NVIDIA and Boeing compared", "nvidia lower case"])
def test_case_of_fails_loud(q):
    with pytest.raises(ValueError):
        io.case_of(q)


def make_tape(folder, rows, blobs):
    (folder / "blobs").mkdir(parents=True)
    for name, data in blobs.items():
        (folder / "blobs" / name).write_bytes(data)
    (folder / "index.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_tapes_flat_and_nested(tmp_path):
    make_tape(tmp_path / "tape-run1", [{"kind": "fetch", "key": "https://a", "t": 1.0, "meta": {"url": "https://a"},
                                        "blob": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}, {"kind": "search", "key": "q", "meta": {"error": ""}}],
              {"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa": b"page text"})
    make_tape(tmp_path / "tape-run2" / "tape2", [{"kind": "get", "key": "https://b", "blob": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}], {"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb": b"{}"})
    idx = io.tape_indexes(str(tmp_path))
    assert [os.path.relpath(i, tmp_path).replace(os.sep, "/") for i in idx] == ["tape-run1/index.jsonl", "tape-run2/tape2/index.jsonl"]
    e = [x for i in idx for x in io.load_tape(i, str(tmp_path))]
    assert [(x.tape, x.kind) for x in e] == [("tape-run1", "fetch"), ("tape-run1", "search"), ("tape-run2/tape2", "get")]
    assert e[0].content() == b"page text" and e[1].content() is None and e[2].content() == b"{}"


def test_tape_missing_blob_and_bad_line_fail(tmp_path):
    make_tape(tmp_path / "tape-run1", [{"kind": "fetch", "key": "https://a", "blob": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"}], {})
    with pytest.raises(FileNotFoundError):
        list(io.load_tape(str(tmp_path / "tape-run1" / "index.jsonl"), str(tmp_path)))
    (tmp_path / "tape-run1" / "index.jsonl").write_text("{broken\n")
    with pytest.raises(ValueError):
        list(io.load_tape(str(tmp_path / "tape-run1" / "index.jsonl"), str(tmp_path)))


@pytest.mark.parametrize("blob", ["/etc/passwd", "../../secret", "a/b", "ABC", 5])
def test_tape_blob_must_be_a_hash(tmp_path, blob):
    (tmp_path / "tape-run1" / "blobs").mkdir(parents=True)
    (tmp_path / "tape-run1" / "index.jsonl").write_text(json.dumps({"kind": "fetch", "key": "https://a", "blob": blob}) + "\n")
    with pytest.raises(ValueError, match="content hash"):
        list(io.load_tape(str(tmp_path / "tape-run1" / "index.jsonl"), str(tmp_path)))


def test_empty_blob_name_means_no_content(tmp_path):
    make_tape(tmp_path / "tape-run1", [{"kind": "search", "key": "q", "blob": ""}], {})
    e = list(io.load_tape(str(tmp_path / "tape-run1" / "index.jsonl"), str(tmp_path)))
    assert e[0].blob is None and e[0].content() is None


def test_run_day_prefers_run_date_and_rewrite_checks_source(tmp_path):
    src = io.load_run(str(write_run(tmp_path, 8, "Investigate Boeing", started_at=1765000000.0)))
    rw = tmp_path / "replayX-run8-1.json"
    rw.write_text(json.dumps({"query": "Investigate Boeing", "result": "x", "ledger": [CLAIM], "run_date": "2025-12-06",
                              "started_at": 1999999999.0, "replay_of": "/tmp/replay-in-8.json"}))
    r = io.load_rewrite(str(rw), src)
    assert str(io.run_day(r)) == "2025-12-06" and r.number == 8
    rw.write_text(json.dumps({"query": "Investigate Boeing", "result": "x", "ledger": [dict(CLAIM, id="C9")],
                              "run_date": "2025-12-06"}))
    with pytest.raises(ValueError, match="claim ids"):
        io.load_rewrite(str(rw), src)
    rw.write_text(json.dumps({"query": "Investigate Boeing", "result": "x", "ledger": [CLAIM]}))
    with pytest.raises(ValueError, match="run_date"):
        io.load_rewrite(str(rw), src)

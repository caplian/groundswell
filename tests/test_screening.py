"""Screening on synthetic list snapshots: pinned versions and checksums, load order, the import's all-or-nothing copy,
the run-day birth-year fallback, and no network or clock in the module."""
import datetime
import hashlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from investigator import screening
from investigator.lists import ListMissing, ListStore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEAD = "id,schema,name,aliases,birth_date,countries,addresses,identifiers,sanctions,phones,emails,program_ids,dataset,first_seen,last_seen,last_change\n"


def snapshot(base, ds, ver, rows):
    d = os.path.join(base, ds, ver)
    os.makedirs(d)
    body = (HEAD + "".join(rows)).encode()
    open(os.path.join(d, "targets.simple.csv"), "wb").write(body)
    sha = hashlib.sha256(body).hexdigest()
    json.dump({"dataset": ds, "version": ver, "sha256": sha}, open(os.path.join(d, "provenance.json"), "w"))
    return sha


def two_lists(base):
    csl = snapshot(base, "us_trade_csl", "V1", ["E1,Organization,ACME TRADING,,,cn,,,,,,US-BIS-EL,,2020-01-01,,\n"])
    sdn = snapshot(base, "us_ofac_sdn", "V2", ["E1,Organization,Acme Trading,,,cn,,,,,,IRAN,,2019-01-01,,\n"])
    return {"us_trade_csl": csl, "us_ofac_sdn": sdn}


def test_pinned_checks_presence_and_checksum(tmp_path):
    sums = two_lists(str(tmp_path))
    st = ListStore(str(tmp_path))
    assert len(st.pinned("us_ofac_sdn:V2+us_trade_csl:V1", sums)) == 2
    with pytest.raises(ListMissing):
        st.pinned("us_ofac_sdn:V9+us_trade_csl:V1", sums)
    with pytest.raises(ListMissing):
        st.pinned("us_ofac_sdn:V2+us_trade_csl:V1", dict(sums, us_ofac_sdn="0" * 64))


def test_load_order_is_the_live_order(tmp_path):
    """An entry on both lists takes its name and first instrument from the list loaded first; a replay pins in the
    same order as a live run whatever order the version string gives."""
    two_lists(str(tmp_path))
    st = ListStore(str(tmp_path))
    pinned = screening.load(st.pinned("us_ofac_sdn:V2+us_trade_csl:V1"))
    live = screening.load(st.latest())
    assert pinned.entries["E1"].name == live.entries["E1"].name == "ACME TRADING"
    assert pinned.version == "us_ofac_sdn:V2+us_trade_csl:V1"
    assert st.describe(st.pinned(pinned.version))["list_version"] == pinned.version


def test_import_is_all_or_nothing(tmp_path):
    src, base = str(tmp_path / "src"), str(tmp_path / "store")
    sums = two_lists(src)
    rec = tmp_path / "run.json"
    rec.write_text(json.dumps({"screening": {"list_version": "us_ofac_sdn:V2+us_trade_csl:V1",
                                             "lists": {"us_ofac_sdn": {"sha256": sums["us_ofac_sdn"]},
                                                       "us_trade_csl": {"sha256": "f" * 64}}}}))
    tool = [sys.executable, os.path.join(ROOT, "scripts", "import_lists.py"), "--from-record", str(rec),
            "--source", src, "--base", base]
    out = subprocess.run(tool, capture_output=True, text=True)
    assert out.returncode != 0 and "differs from the run record" in (out.stdout + out.stderr)
    assert ListStore(base).versions("us_trade_csl") == []                 # nothing entered for the bad one
    assert os.listdir(os.path.join(base, "rejected"))
    rec.write_text(rec.read_text().replace("f" * 64, sums["us_trade_csl"]))
    assert subprocess.run(tool, capture_output=True, text=True).returncode == 0
    assert ListStore(base).versions("us_trade_csl") == ["V1"]


def test_birth_year_fallback_is_the_run_day():
    c = SimpleNamespace(id="C1", claim="Jane Roe, 61, chairs the board.", subject="Acme", quote="Jane Roe, 61, chairs",
                        date="", tier=2, url="https://x.example/")
    assert screening.birth_years("Jane Roe", [c], datetime.date(2030, 6, 1)) == \
        screening.birth_years_in("Jane Roe, 61, chairs the board. Jane Roe, 61, chairs", "Jane Roe", 2030)
    assert screening.birth_years("Jane Roe", [c], datetime.date(2030, 6, 1)) != \
        screening.birth_years("Jane Roe", [c], datetime.date(2020, 6, 1))


def test_module_is_pure():
    src = open(screening.__file__).read() + open(os.path.join(ROOT, "investigator", "lists.py")).read()
    for bad in ("urllib.request", "time.time(", "gmtime(", "os.environ", "getenv(", "opensanctions.org/datasets"):
        assert bad not in src, bad

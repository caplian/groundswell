"""Every report check and every key final_pass returns has a row in verify.CHECK_ROLES."""
import os
import re

from investigator.verify import CHECK_ROLES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = {"rows": [dict(zip(("step", "key", "layer", "kind", "p3_fate"), r)) for r in CHECK_ROLES]}
SRC = "".join(open(os.path.join(ROOT, "investigator", f), encoding="utf-8").read() for f in ("verify.py", "render.py"))
LAYERS = {"data_validator", "detector_retry", "render_rule", "table_renderer"}


def test_every_check_function_has_a_row():
    steps = {r["step"] for r in MAP["rows"]}
    checks = set(re.findall(r"^def (check_\w+)\(", SRC, re.M))
    assert checks - {"check_network_alleged"} <= steps and "check_network_alleged" in steps


def test_every_report_checks_key_has_a_row():
    body = SRC[SRC.index("def final_pass("):]
    keys = set(re.findall(r"'(\w+)': \w+", body)) | set(re.findall(r"info\['(\w+)'\]", body))
    assert keys <= {r["key"] for r in MAP["rows"]}, keys - {r["key"] for r in MAP["rows"]}


def test_rows_are_well_formed():
    for r in MAP["rows"]:
        assert r["layer"] in LAYERS and r["kind"] in {"edit", "list", "input"} and r["p3_fate"]

"""The run folder: one JSON file per stage checkpoint, the run record and the progress log. Every JSON file carries
`format_version`; a reader refuses a newer version rather than guessing at fields it does not know. Every write is
atomic (a temporary file in the same folder, then `os.replace`), so an interrupted run never leaves a half-written
checkpoint that a resumed run would trust."""
from __future__ import annotations

import json
import os
import tempfile
from typing import Any, Dict

FORMAT_VERSION = 2          # 2: analysis.json's network is typed rows plus network_top
STAGES = ("plan", "gather", "claims", "analysis", "report")   # in run order; each one's checkpoint is <stage>.json


class FormatError(RuntimeError):
    """A run file this program cannot read safely (newer format, missing version, not an object)."""


def path(run_dir: str, name: str) -> str:
    return os.path.join(run_dir, name if name.endswith((".json", ".jsonl", ".md")) else name + ".json")


def write_text(run_dir: str, name: str, text: str) -> str:
    os.makedirs(run_dir, exist_ok=True)
    target = path(run_dir, name)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(target) + ".", suffix=".tmp", dir=run_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return target


def write_json(run_dir: str, name: str, data: Dict[str, Any]) -> str:
    """Writes `data` with `format_version` first; keys sorted so equal inputs give byte-identical files."""
    if not isinstance(data, dict):
        raise TypeError("a run file holds a JSON object")
    body = {"format_version": FORMAT_VERSION, **{k: v for k, v in data.items() if k != "format_version"}}
    return write_text(run_dir, name, json.dumps(body, ensure_ascii=False, sort_keys=True, indent=1) + "\n")


def read_json(run_dir: str, name: str) -> Dict[str, Any]:
    p = path(run_dir, name)
    with open(p, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise FormatError(f"{p}: not a JSON object")
    v = data.get("format_version")
    if not isinstance(v, int):
        raise FormatError(f"{p}: no format_version")
    if v > FORMAT_VERSION:
        raise FormatError(f"{p}: format_version {v} is newer than this program reads ({FORMAT_VERSION}); "
                          "use a newer investigator")
    return data


def has(run_dir: str, name: str) -> bool:
    return os.path.isfile(path(run_dir, name))


# ---- report.md holds the findings only ------------------------------------------------------------- The run's process notes (counts, search health, checks, sentences withdrawn) move to run_notes.md; report.json and the record keep everything. Split once here, at the write point, so the producers are unchanged.
import re as _re

LEGAL = ("A documented relationship between people or companies is not evidence of wrongdoing. "
         "Allegations are attributed to whoever makes them.")
_METHOD = _re.compile(r"^\*\*Method and limits\.\*\* ")
_NOTES = [_re.compile(p) for p in (
    r"^\*\*Search health\.\*\* ",
    r"^\*\d+ claims could not be checked against the question ",
    r"^\*\d+ sentence\(s\) withdrawn by the checks: .*\*$",
    r"^\*Withdrawn by the checks: .*\*$",
    r"^\*Left out: \d+ claims from pages ",
    r"^\*Sentence check: \d+ sentence",
    r"^\*Citation check: \d+ citation",
    r"^\*\*Duration:\*\*",
)]
# anything that still reads as a run's own accounting: a count beside the run's nouns and verbs, or a duration
_PROCESS = _re.compile(
    r"\b\d+\s+(?:claims?|pages?|sentence\(s\)|sentences|citations?|searches|queries|engines?|results|filing request\(s\))\b"
    r"[^.\n]{0,80}\b(?:dropped|withdrawn|kept|checked|removed|refused|failed|came from|read|skipped|left out)\b"
    r"|\b\d+(?:\.\d+)?\s*(?:seconds|secs?|minutes|mins?)\b(?=[^\n]{0,40}\b(?:run|gather|took|writ))"
    r"|\bby the checks\b|\b(?:search health|method and limits|citation check|sentence check)\b", _re.I)


def split_notes(markdown: str):
    """(report, notes): whole lines that are process notes leave the report; the Method line's legal sentences stay."""
    kept, notes = [], []
    for line in markdown.split("\n"):
        if _METHOD.match(line):
            notes.append(line)
            kept.append(LEGAL if LEGAL in line else "")
            if not kept[-1]:
                kept.pop()
                if kept and kept[-1] == "":
                    kept.pop()
        elif any(p.match(line) for p in _NOTES):
            notes.append(line)
            if kept and kept[-1] == "":
                kept.pop()
        else:
            kept.append(line)
    return "\n".join(kept), notes


def process_lines(report: str):
    """Lines of a split report that still read as process data (a note this split does not know yet)."""
    return [ln for ln in report.split("\n") if _PROCESS.search(ln) and not ln.startswith("|")]

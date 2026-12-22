"""The settings a person gives once: the model server, the model's name, the search. `groundswell check` tests them, says in
one line each what to fix, and saves them here; `report`, `write` and `ui` read them. An option on the command line comes
first, and EXA_API_KEY in the environment comes before a key file. The file holds addresses and the path of the key file,
never the key."""
from __future__ import annotations

import json
import os
import sys
import tomllib
from typing import Dict, List

NAMES = ("model", "model_name", "searx", "exa_key_file", "engines")


def path() -> str:
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "groundswell", "config.toml")


def load() -> Dict[str, str]:
    try:
        with open(path(), "rb") as fh:
            d = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    return {k: v for k, v in d.items() if k in NAMES and isinstance(v, str) and v}


def save(values: Dict[str, str]) -> str:
    """Writes the settings that have a value; the file is the owner's alone."""
    p = path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write("# written by `groundswell check`; an option on the command line comes first\n")
        for k in NAMES:
            if values.get(k):
                fh.write(f"{k} = {json.dumps(str(values[k]), ensure_ascii=False)}\n")      # a JSON string is a TOML basic string
    return p


def fill(a) -> List[str]:
    """Gives the command's missing options their saved values; the names of those it must have and still lacks."""
    saved = load()
    for k in NAMES:
        if hasattr(a, k) and not getattr(a, k):
            setattr(a, k, saved.get(k, ""))
    return [k for k in ("model", "model_name") if hasattr(a, k) and not getattr(a, k)]


def missing_line(names: List[str]) -> str:
    return ("not starting: no " + " and no ".join("--" + n.replace("_", "-") for n in names) + ". Give them here, or once with "
            "`groundswell check --model URL --model-name NAME [--exa-key-file FILE]`, which saves them.")


def read_by_others(file: str) -> bool:
    """Whether another user of the machine can read the key file."""
    if sys.platform == "win32":           # Windows keeps who may read a file elsewhere, and a user's own folder is theirs alone
        return False
    try:
        return bool(os.stat(file).st_mode & 0o077)
    except OSError:
        return False

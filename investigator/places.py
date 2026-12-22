"""Country names as the name and screening rules read them: COUNTRIES2 is the country table with "russia", the ASCII
form of every accented name, "u k" / "u s a" (as a normalised "U.K." / "U.S.A." reads), "north korean", and names two
codes share split apart (bare "korea" is South Korea's; the British and US Virgin Islands only by their full names)."""
from __future__ import annotations

import unicodedata
from typing import Dict, FrozenSet, List

from investigator.countries import COUNTRIES


def _countries2() -> Dict[str, List[str]]:
    out = {code: list(names) for code, names in COUNTRIES.items()}
    out["ru"].append("russia")
    out["gb"].append("u k")
    out["us"].append("u s a")
    out["kp"] = ["north korea", "north korean"]
    out["vg"] = ["british virgin islands", "bvi"]
    out["vi"] = ["us virgin islands", "u s virgin islands", "usvi"]
    for names in out.values():
        for n in list(names):
            folded = "".join(ch for ch in unicodedata.normalize("NFKD", n) if not unicodedata.combining(ch))
            if folded != n and folded not in names:
                names.append(folded)
    return out


COUNTRIES2: Dict[str, List[str]] = _countries2()

# one-word country names and demonyms, and continents: an immutable table derived once from COUNTRIES2
PLACE_WORDS: FrozenSet[str] = frozenset({n for names in COUNTRIES2.values() for n in names if " " not in n}
                                        | {"europe", "asia", "africa", "americas", "emea", "apac"})

# territories and the country they belong to (both directions count as related)
TERRITORIES = {
    "hk": ("cn",), "mo": ("cn",),
    "gg": ("gb",), "je": ("gb",), "im": ("gb",),
    "pr": ("us",), "gu": ("us",), "vi": ("us",), "as": ("us",), "mp": ("us",),
    "aw": ("nl",), "cw": ("nl",), "sx": ("nl",), "bq": ("nl",),
    "fo": ("dk",), "gl": ("dk",), "ax": ("fi",), "sj": ("no",),
    "gp": ("fr",), "mq": ("fr",), "re": ("fr",), "yt": ("fr",), "gf": ("fr",), "pm": ("fr",), "nc": ("fr",),
    "pf": ("fr",), "wf": ("fr",), "bl": ("fr",), "mf": ("fr",),
    "ua-cri": ("ua", "ru"),                                  # Crimea: Ukraine's, held by Russia
}


def related(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a == b or b in TERRITORIES.get(a, ()) or a in TERRITORIES.get(b, ())


def country_state(party, listed) -> str:
    """"match" when a country of the party is, or is related to, one the entry has; "mismatch" when both sides have
    countries and none is related; "unknown" when either side has none."""
    party, listed = [c for c in party if c], [c for c in listed if c]
    if not party or not listed:
        return "unknown"
    return "match" if any(related(a, b) for a in party for b in listed) else "mismatch"

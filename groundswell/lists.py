"""The screening-list store: snapshot folders `<base>/<dataset>/<version>/`,
put there by `scripts/import_lists.py` only."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, List, Optional, Tuple

from groundswell.screening import DATASETS, ScreeningList, load

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "opensanctions")


class ListMissing(LookupError):
    """A pinned list version is not in the store, or its file is not the one the run used."""


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def parse_version(list_version: str) -> List[Tuple[str, str]]:
    """"us_ofac_sdn:V1+us_trade_csl:V2" -> [("us_ofac_sdn", "V1"), ("us_trade_csl", "V2")]."""
    return [tuple(p.split(":", 1)) for p in str(list_version or "").split("+") if p]


class ListStore:
    def __init__(self, base: str = BASE):
        self.base = base

    def versions(self, dataset: str) -> List[str]:
        d = os.path.join(self.base, dataset)
        if not os.path.isdir(d):
            return []
        return sorted(v for v in os.listdir(d) if os.path.isfile(os.path.join(d, v, "provenance.json")))

    def latest(self) -> List[str]:
        """The newest imported snapshot of each dataset (a live run); datasets with none are left out."""
        return [os.path.join(self.base, ds, vs[-1]) for ds in DATASETS for vs in [self.versions(ds)] if vs]

    def pinned(self, list_version: str, sha256s: Optional[Dict[str, str]] = None) -> List[str]:
        """The exact snapshots a run used (a replay). Each must be in the store and, where the run gave its sha256,
        have that checksum; otherwise ListMissing."""
        out = []
        order = {ds: i for i, ds in enumerate(DATASETS)}
        # load order is DATASETS order, as the live path: an entry on both lists keeps the first list's name and
        # instrument order, so the version string's (alphabetical) order would change the matches
        for ds, ver in sorted(parse_version(list_version), key=lambda dv: order.get(dv[0], len(order))):
            folder = os.path.join(self.base, ds, ver)
            csv = os.path.join(folder, "targets.simple.csv")
            if not os.path.isfile(csv):
                raise ListMissing(f"{ds}:{ver} is not in the list store; import it with scripts/import_lists.py")
            want = (sha256s or {}).get(ds)
            if want and _sha256(csv) != want:
                raise ListMissing(f"{ds}:{ver} in the store is not the file the run used (sha256 differs)")
            out.append(folder)
        return out

    def load_pinned(self, screening_record: dict) -> ScreeningList:
        """The list a run screened against, from its record's `screening` block."""
        sums = {ds: (v or {}).get("sha256") for ds, v in (screening_record.get("lists") or {}).items()}
        return load(self.pinned(screening_record.get("list_version", ""), sums))

    def describe(self, paths: List[str]) -> dict:
        """The record's `screening` list block for the snapshots used: list_version and per-list sha256."""
        lists = {}
        for p in paths:
            prov = json.load(open(os.path.join(p, "provenance.json"), encoding="utf-8"))
            lists[prov.get("dataset") or os.path.basename(os.path.dirname(p))] = {
                "version": prov.get("version"), "sha256": prov.get("sha256")}
        return {"list_version": "+".join(f"{ds}:{v['version']}" for ds, v in sorted(lists.items())),   # as ScreeningList.version
                "lists": lists}

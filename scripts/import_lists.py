"""Import the screening-list snapshots a saved run used into this repository's list store.

    python scripts/import_lists.py --from-record RUN_JSON [--source DIR] [--base DIR]

The run record's `screening.list_version` ("dataset:version+dataset:version") names the snapshots and
`screening.lists[dataset].sha256` their checksums. On
any mismatch the temporary folder is moved aside under the store's `rejected/` folder and nothing enters the store. A snapshot already in the store is checked the same way and left as it is."""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "opensanctions")
FILES = ("targets.simple.csv", "provenance.json", "index.json")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def wanted(record: dict):
    """(dataset, version, sha256) for every list the run record names."""
    scr = record.get("screening") or {}
    out = []
    for part in str(scr.get("list_version") or "").split("+"):
        if not part:
            continue
        ds, ver = part.split(":", 1)
        out.append((ds, ver, ((scr.get("lists") or {}).get(ds) or {}).get("sha256")))
    return out


def check(folder: str, ds: str, ver: str, want: str) -> str:
    """'' when the folder is the named snapshot with the run's checksum, else why not."""
    csv = os.path.join(folder, "targets.simple.csv")
    if not os.path.isfile(csv):
        return "targets.simple.csv missing"
    prov = json.load(open(os.path.join(folder, "provenance.json")))
    got = sha256(csv)
    if prov.get("version") != ver or prov.get("dataset", ds) != ds:
        return f"provenance names {prov.get('dataset')}:{prov.get('version')}"
    if prov.get("sha256") != got:
        return "sha256 differs from provenance.json"
    if not want:
        return "the run record gives no sha256"
    if want != got:
        return "sha256 differs from the run record"
    return ""


def import_one(ds: str, ver: str, want: str, source: str, base: str) -> str:
    dest = os.path.join(base, ds, ver)
    if os.path.isdir(dest):
        why = check(dest, ds, ver, want)
        if why:
            raise SystemExit(f"{ds}:{ver} already in the store but {why}; not touched")
        return "present"
    src = os.path.join(source, ds, ver)
    if not os.path.isdir(src):
        raise SystemExit(f"{ds}:{ver} not in {source}")
    tmp = os.path.join(base, ".incoming", f"{ds}-{ver}-{os.getpid()}")
    os.makedirs(tmp)
    for f in FILES:
        if os.path.isfile(os.path.join(src, f)):
            shutil.copyfile(os.path.join(src, f), os.path.join(tmp, f))
    why = check(tmp, ds, ver, want)
    if why:
        rej = os.path.join(base, "rejected", f"{ds}-{ver}-{time.strftime('%Y%m%d-%H%M%S')}")
        os.makedirs(os.path.dirname(rej), exist_ok=True)
        os.rename(tmp, rej)
        raise SystemExit(f"{ds}:{ver}: {why}; moved aside to {rej}, nothing imported")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    os.rename(tmp, dest)
    return "imported"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from-record", required=True)
    ap.add_argument("--source", required=True, help="the folder of downloaded list snapshots to import")
    ap.add_argument("--base", default=BASE)
    a = ap.parse_args(argv)
    rec = json.load(open(a.from_record))
    todo = wanted(rec)
    if not todo:
        print("the run record names no screening lists")
        return 1
    for ds, ver, want in todo:
        print(f"{ds}:{ver} {import_one(ds, ver, want, a.source, a.base)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

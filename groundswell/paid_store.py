"""What the paid search cost and answered, on this machine: one JSON line per paid call ({at, body, cost, results};
results null: a call that may have been charged but gave no answer).
Two uses: the same request is answered from here while it is younger than `cache_days` (never paid twice), and the
month's spending is known before the next call, across runs. Queries can name people: the file stays outside git."""
from __future__ import annotations

import datetime
import json
import os
from typing import List, Optional

from groundswell import portable


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class PaidStore:
    def __init__(self, path: str, cache_days: float = 7.0, torn_cost: float = 0.01, now=_now):
        self.path, self.cache_days, self.torn_cost, self.now = path, cache_days, torn_cost, now

    def _rows(self) -> List[dict]:
        if not os.path.exists(self.path):
            return []
        rows = []
        with open(self.path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                    rows.append({"at": datetime.datetime.fromisoformat(r["at"]), "body": r["body"],
                                 "cost": float(r["cost"]), "results": r["results"]})
                except (ValueError, KeyError, TypeError):      # a torn line was a paid call: counted, this month
                    rows.append({"at": self.now(), "body": None, "cost": self.torn_cost, "results": None})
        return rows

    def month_spent(self) -> float:
        n = self.now()
        return sum(r["cost"] for r in self._rows() if (r["at"].year, r["at"].month) == (n.year, n.month))

    def get(self, body: dict) -> Optional[List[dict]]:
        oldest = self.now() - datetime.timedelta(days=self.cache_days)
        for r in reversed(self._rows()):
            if r["body"] == body and r["results"] is not None and r["at"] > oldest:
                return r["results"]
        return None

    def _append(self):
        """Opened for appending, readable by this user only; OSError when it cannot be."""
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        return os.fdopen(os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="ascii")

    def check_writable(self) -> None:
        self._append().close()

    def put(self, body: dict, results: Optional[List[dict]], cost: float) -> None:
        with self._append() as fh:
            portable.lock(fh)
            if os.path.getsize(self.path):
                with open(self.path, "rb") as back:            # a torn last line must not swallow this one
                    back.seek(-1, os.SEEK_END)
                    if back.read(1) != b"\n":
                        fh.write("\n")
            fh.write(json.dumps({"at": self.now().isoformat(), "body": body, "cost": cost, "results": results})
                     + "\n")          # ASCII escapes: page text may hold half an emoji

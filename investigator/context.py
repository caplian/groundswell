"""What every stage is given instead of reading globals, the environment or the wall clock: the run's `Config`, a
`Clock`, the `Progress` log and a cancellation flag (`RunContext`). Stage code never reads the wall clock and never
reads `os.environ`; the command line builds the context once."""
from __future__ import annotations

import dataclasses
import json
import os
import threading
import time
from typing import Any, Dict, Optional


@dataclasses.dataclass(frozen=True)
class Config:
    """The settings of a run."""
    max_time: int = 1800                  # whole-run clock, seconds
    max_sources_per_subq: int = 5
    spare_pages: int = 3
    max_content_chars: int = 15000
    outcomes: bool = False                # after the leads, one item asks how each case ended (outcomes.py)
    model_reads: bool = True
    continuation_windows: int = 0
    extraction_concurrency: int = 3       # page workers (fetch + read); NOT model calls in flight
    model_concurrency: int = 1
    search_concurrency: int = 2
    max_report_tokens: int = 4096
    extraction_timeout: int = 90
    planning_timeout: int = 90
    query_timeout: int = 90
    model_attempts: int = 3               # on 429/502/503/504 and timeouts
    tape_miss_limit: float = 0.05         # share of tape keys of one kind; above it a decision run is void
    search_floor: float = 0.8
    search_dead: float = 0.5              # first `search_dead_after` searches at or below this share: stop early
    search_dead_after: int = 10           # (at 10 searches one empty query moves the share by 0.1)
    search_reserve: str = "off"           # "off" | "reserve" (Exa after SearXNG) | "first" | "both" (Exa and Brave news, in turn); set by the live command
    search_reserve_max_calls: int = 80    # per run
    search_reserve_max_usd: float = 1.0   # per run; spending past the free credit is the user's decision
    search_reserve_max_month_usd: float = 5.0   # over all runs of a calendar month (paid_store.py)
    results_used: int = 8                 # of each search's results
    aside_first: bool = True
                                          # opening, network) before writing, not only after; no "most connected" ranking
    stance_status: bool = True
    foreign_check: bool = True
    outcome_rules: bool = False           # extraction states each decision's outcome as a claim of its own, and a primary record's dated milestones
    line_quotes: bool = False             # the model cites the page's numbered lines instead of copying a quote
    provider_copies: bool = True          # a page its site refuses is read in the paid search's own copy, marked as a copy
    cognates: bool = False                # C5: a non-English quote supports the same word spelled its own way, and its numbers
    repair_replies: bool = True

    def as_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


class Clock:
    """Seconds since the run started. `virtual` advances only when told to (replays, tests); `real` follows the
    monotonic clock."""

    def __init__(self, virtual: bool = False):
        self.virtual = virtual
        self._t0 = time.monotonic()
        self._now = 0.0

    def now(self) -> float:
        return self._now if self.virtual else time.monotonic() - self._t0

    def set_at_least(self, t: float) -> None:
        """Virtual clock only: move to `t` seconds unless already past it (a virtual clock never runs backwards)."""
        if not self.virtual:
            raise RuntimeError("only a virtual clock can be set")
        self._now = max(self._now, float(t))

    def advance(self, seconds: float) -> None:
        if not self.virtual:
            raise RuntimeError("only a virtual clock can be advanced")
        self._now += max(0.0, float(seconds))


class Progress:
    """One JSON line per event, written and flushed as it happens, so a run can be watched while it runs."""

    def __init__(self, path: Optional[str], clock: Clock):
        self.path, self.clock = path, clock
        self._lock = threading.Lock()
        self.events = 0
        self.log: list = []                 # the events of this process, for the tripwires
        self.listeners: list = []           # fn(event), called under the log's lock in the log's order (the run's
                                            # tripwires); a listener must not emit (the lock is not re-entrant)
        if path:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def emit(self, event: str, **fields: Any) -> None:
        line = json.dumps({"t": round(self.clock.now(), 3), "event": event, **fields}, ensure_ascii=False,
                          sort_keys=True)
        with self._lock:
            event = json.loads(line)
            self.events += 1
            self.log.append(event)
            if self.path:
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
                    fh.flush()
            for fn in self.listeners:      # same lock as the append: every listener sees every event once, in order
                fn(event)


@dataclasses.dataclass
class RunContext:
    config: Config
    clock: Clock
    progress: Progress
    cancelled: bool = False
    stopped: list = dataclasses.field(default_factory=list)    # reasons a tripwire gave (first one stops the run)

    def stop(self, reason: str) -> None:
        """Stops the run at the next check (between pages, items and stages); the reason goes in the run record."""
        if reason not in self.stopped:
            self.stopped.append(reason)
        self.cancelled = True

    def time_left(self) -> float:
        return self.config.max_time - self.clock.now()

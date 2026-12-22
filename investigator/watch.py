"""Reading a run's progress log while it runs: the pace so far and the tripwires that apply. Tripwires: no search hits on the first item that searched; tape misses above the limit for
any kind of key; model errors or empty replies on 3 consecutive calls; zero claims from the first 6 pages read
(pages the tape served, in a replay); a dead search (at most `search_dead` of the first `search_dead_after` searches
with hits). A slow item is only an alert. `attach` makes them stop the run in process (RunContext.stop: the gatherer
checks between pages and items, the pipeline between stages); `watch` reports them from the log."""
from __future__ import annotations

import json
import os
from collections import Counter
from typing import List

from investigator.context import Config


def events(run_dir: str) -> List[dict]:
    path = os.path.join(run_dir, "progress.jsonl")
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    break                   # a line being written right now: read it next time
    return out


def tripwires(ev: List[dict], config: Config) -> List[str]:
    out = []
    by_item: dict = {}
    for e in ev:
        if e["event"] == "search":
            by_item.setdefault(e["item"], []).append(e["hits"])
    if by_item:
        first = min(by_item)
        if sum(by_item[first]) == 0:
            out.append(f"no search hits on the first item that searched (item {first})")
    searches = [e for e in ev if e["event"] == "search"]
    head = searches[:config.search_dead_after]
    if len(head) == config.search_dead_after and \
            sum(1 for e in head if e.get("hits")) / len(head) <= config.search_dead:
        out.append(f"dead search: {sum(1 for e in head if e.get('hits'))} of the first {len(head)} searches had hits")
    read6 = [e for e in ev if e["event"] == "extracted" and e.get("read", True)][:6]   # pages really read, in the
    if len(read6) == 6 and sum(e.get("claims") or 0 for e in read6) == 0:            # order their reading ended
        out.append("zero claims kept from the first 6 pages read")
    streak = 0
    for e in ev:
        if e["event"] == "model":
            streak = streak + 1 if (e.get("error") or not e.get("chars")) else 0
            if streak >= 3:
                out.append("3 model errors or empty replies in a row")
                break
    misses, calls = Counter(), Counter()
    for e in ev:
        if e["event"] == "page":
            calls["fetch"] += 1
            misses["fetch"] += e.get("error") == "not on the web tape"
    for k in calls:
        if calls[k] and misses[k] / calls[k] > config.tape_miss_limit:
            out.append(f"tape misses {misses[k]}/{calls[k]} on {k} (limit {config.tape_miss_limit:.0%})")
    return out


WATCHED = {"search", "page", "extracted", "model"}


class Live:
    """The same tripwires as `tripwires`, kept up event by event (constant work per event, so a long run's check
    never grows with its log)."""

    def __init__(self, config: Config):
        self.cfg = config
        self.first_item, self.first_hits = None, 0
        self.head: List[int] = []                       # hits of the first `search_dead_after` searches
        self.read6: List[int] = []                      # claims of the first 6 pages really read
        self.streak = self.worst_streak = 0
        self.calls = self.misses = 0
        self.fired: List[str] = []

    def add(self, e: dict) -> List[str]:
        kind, out = e["event"], []
        if kind == "search":
            if self.first_item is None or e["item"] < self.first_item:
                self.first_item, self.first_hits = e["item"], 0
            if e["item"] == self.first_item:
                self.first_hits += e.get("hits") or 0
            if len(self.head) < self.cfg.search_dead_after:
                self.head.append(e.get("hits") or 0)
        elif kind == "page":
            self.calls += 1
            self.misses += e.get("error") == "not on the web tape"

        elif kind == "extracted":
            if e.get("read", True) and len(self.read6) < 6:      # skipped or failed pages do not fill a place
                self.read6.append(e.get("claims") or 0)
        elif kind == "model":
            self.streak = self.streak + 1 if (e.get("error") or not e.get("chars")) else 0
            self.worst_streak = max(self.worst_streak, self.streak)
        return [r for r in self.current() if r not in self.fired]

    def current(self) -> List[str]:
        out = []
        if self.first_item is not None and self.first_hits == 0:
            out.append(f"no search hits on the first item that searched (item {self.first_item})")
        if len(self.head) == self.cfg.search_dead_after and \
                sum(1 for h in self.head if h) / len(self.head) <= self.cfg.search_dead:
            out.append(f"dead search: {sum(1 for h in self.head if h)} of the first {len(self.head)} searches had hits")
        if len(self.read6) == 6 and sum(self.read6) == 0:
            out.append("zero claims kept from the first 6 pages read")
        if self.worst_streak >= 3:
            out.append("3 model errors or empty replies in a row")
        if self.calls and self.misses / self.calls > self.cfg.tape_miss_limit:
            out.append(f"tape misses {self.misses}/{self.calls} on fetch (limit {self.cfg.tape_miss_limit:.0%})")
        return out


def attach(ctx) -> None:
    """Every tripwire stops the run that `ctx` belongs to, with its reason, as soon as its event is written."""
    live = Live(ctx.config)

    def check(event):
        for reason in live.add(event):
            live.fired.append(reason)
            ctx.stop(reason)
    ctx.progress.listeners.append(check)


def search_floor(ev: List[dict], config: Config):
    """(share of searches with hits, ok) over the whole log; ok when there were no searches."""
    s = [e for e in ev if e["event"] == "search"]
    share = sum(1 for e in s if e.get("hits")) / len(s) if s else 1.0
    return round(share, 3), share >= config.search_floor


def report(run_dir: str, config: Config) -> str:
    ev = events(run_dir)
    if not ev:
        return f"{run_dir}: no progress yet"
    c = Counter(e["event"] for e in ev)
    items = [e for e in ev if e["event"] == "item_end"]
    claims = sum(e["claims"] for e in items)
    stage = next((e["stage"] for e in reversed(ev) if e["event"] in ("stage_start", "stage_end")), "?")
    lines = [f"{run_dir}: t={ev[-1]['t']:.0f}s stage={stage} items done={len(items)} searches={c['search']} "
             f"pages={c['page']} claims={claims}"]
    for e in items[-5:]:
        lines.append(f"  item {e['item']}: {e['pages']} pages, {e['claims']} claims")
    trips = tripwires(ev, config)
    lines += [f"  TRIPWIRE: {t}" for t in trips] or ["  tripwires: none"]
    return "\n".join(lines)


def line(run_dir: str) -> str:
    """One line for a person waiting: how far the gathering is."""
    ev = events(run_dir)
    if not ev:
        return "starting"
    started = [e for e in ev if e["event"] == "item_start"]
    pages = sum(1 for e in ev if e["event"] == "page" and e.get("ok"))
    claims = sum(e.get("claims") or 0 for e in ev if e["event"] == "extracted")
    doing = f', on question {started[-1]["item"] + 1}: {" ".join(str(started[-1].get("question") or "").split())[:70]}' if started else ""
    return f"{ev[-1]['t'] / 60:4.0f} min  gathering: {pages} pages read, {claims} claims{doing}"

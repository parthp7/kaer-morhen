"""Scheduling, last-good-value bookkeeping and atomic output.

One loop with a 1 s tick hands due sources to a small thread pool, so a slow or
hanging API delays only its own card. A source that fails keeps its last good
`values`, with `ok: false` and a one-line `error` beside them: the page shows
the number greyed out with the reason, never a blank card (proposal 014 §4).

Output: <out>/<section>.json, written to a temp file and renamed, the same
atomic pattern as OliveTin's collect.sh, so the page never reads half a file.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import tempfile
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Dict, List
from urllib.parse import urlencode

from . import http
from .config import Config
from .sources import Source
from .util import iso, now

PUSH_EVERY = 60  # seconds between Kuma heartbeats (monitor interval: 180 s, §8)


def short_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return text[:200]


def log(msg: str) -> None:
    print(f"{iso(now())} {msg}", flush=True)


class State:
    """Latest entry per source, plus the per-source memory that survives runs."""

    def __init__(self, sources: List[Source]):
        self.sources = {s.name: s for s in sources}
        self.entries: Dict[str, dict] = {}
        self.mem: Dict[str, dict] = {s.name: {} for s in sources}
        self.lock = threading.Lock()

    def record_ok(self, src: Source, values: dict) -> bool:
        values = dict(values)
        updated = values.pop("_updated", None) or iso(now())
        entry = {"ok": True, "updated": updated, "checked": iso(now()),
                 "stale_after": src.stale_after, "error": None, "values": values}
        with self.lock:
            was_ok = self.entries.get(src.name, {}).get("ok", True)
            self.entries[src.name] = entry
        if not was_ok:
            log(f"{src.name}: recovered")
        return True

    def record_error(self, src: Source, exc: BaseException) -> bool:
        err = short_error(exc)
        with self.lock:
            prev = self.entries.get(src.name)
            entry = {"ok": False,
                     "updated": prev.get("updated") if prev else None,
                     "checked": iso(now()),
                     "stale_after": src.stale_after,
                     "error": err,
                     "values": prev.get("values") if prev else None}
            changed = not prev or prev.get("ok") or prev.get("error") != err
            self.entries[src.name] = entry
        if changed:
            log(f"{src.name}: {err}")
        return True

    def snapshot(self, section: str) -> dict:
        with self.lock:
            entries = {n: self.entries[n] for n, s in self.sources.items()
                       if s.section == section and n in self.entries}
        return {"generated": iso(now()), "sources": entries}


def run_source(cfg: Config, state: State, src: Source) -> None:
    try:
        values = src.collect(cfg, state.mem[src.name])
    except Exception as exc:  # every failure becomes data, never a crash
        state.record_error(src, exc)
    else:
        state.record_ok(src, values)


def write_json(path: str, data: dict) -> None:
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_sections(cfg: Config, state: State) -> None:
    for section in sorted({s.section for s in state.sources.values()}):
        write_json(os.path.join(cfg.out_dir, f"{section}.json"), state.snapshot(section))


def push_kuma(cfg: Config, state: State) -> None:
    if not cfg.kuma_push_url:
        return
    with state.lock:
        failing = sorted(n for n, e in state.entries.items() if not e["ok"])
    msg = "ok" if not failing else "failing: " + ", ".join(failing)
    # The collector being alive is what this monitor watches: always "up".
    # Per-source failures ride along in the message and show on the page.
    url =cfg.kuma_push_url.split("?")[0] + "?" + urlencode({"status": "up", "msg": msg[:200], "ping": ""})
    try:
        http.request("GET", url, timeout=5)
    except Exception as exc:
        log(f"kuma push: {short_error(exc)}")


def run_forever(cfg: Config, sources: List[Source], tick: float = 1.0) -> None:
    state = State(sources)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    next_run = {s.name: 0.0 for s in sources}
    running: Dict[str, Future] = {}
    last_push = 0.0
    log(f"collector up: {len(sources)} sources → {cfg.out_dir}")
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="src") as pool:
        while not stop.is_set():
            t = time.monotonic()
            dirty = False
            for name, fut in list(running.items()):
                if fut.done():
                    del running[name]
                    dirty = True
            for s in sources:
                if s.name not in running and t >= next_run[s.name]:
                    next_run[s.name] = t + s.interval
                    running[s.name] = pool.submit(run_source, cfg, state, s)
            if dirty:
                try:
                    write_sections(cfg, state)
                except OSError as exc:
                    log(f"write failed: {short_error(exc)}")
            if t - last_push >= PUSH_EVERY and state.entries:
                last_push = t
                push_kuma(cfg, state)
            stop.wait(tick)
        log("stopping")
    for s in sources:
        if s.close:
            s.close(cfg, state.mem[s.name])


def check(cfg: Config, sources: List[Source], out=sys.stdout) -> int:
    """Run every source once, in order, and print one line each (proposal 014 §7)."""
    state = State(sources)
    failures = 0
    for s in sources:
        run_source(cfg, state, s)
        e = state.entries[s.name]
        if e["ok"]:
            v = e["values"]
            summary = ", ".join(f"{k}={v[k]}" for k in list(v)[:4] if not isinstance(v[k], (dict, list)))
            print(f"ok    {s.name:<14} {summary}", file=out)
        else:
            failures += 1
            print(f"FAIL  {s.name:<14} {e['error']}", file=out)
    for s in sources:
        if s.close:
            s.close(cfg, state.mem[s.name])
    print(f"{len(sources) - failures}/{len(sources)} sources ok", file=out)
    return 1 if failures else 0

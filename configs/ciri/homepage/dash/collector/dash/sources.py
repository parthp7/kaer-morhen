"""Every source: a pure normaliser (raw API response → our fixed shape) plus a
thin `collect_*` that fetches and calls it.

The page only ever sees the normalised shape (proposal 014 §4), so when an app
changes its API, the fix goes in one normaliser here and is proven by
tests/test_normalise.py against a recorded response.

`collect_*(cfg, mem)` signature: `mem` is a dict private to that source that
survives between runs (Pi-hole's session, ciri's previous CPU sample). A value
under the key "_updated" (ISO text) replaces the entry's `updated` time; file
sources use it so staleness follows the file's own timestamp, not ours.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from . import http
from .config import Config, PveNode
from .util import SchemaError, iso, iso_from_ts, level, now, parse_iso, pct, req, worst

# ---------------------------------------------------------------------------
# Proxmox VE nodes
# ---------------------------------------------------------------------------


def norm_pve(status: dict, resources: dict, node: str) -> dict:
    s = req(status, "data")
    cpu = round(100.0 * float(req(s, "cpu")), 1)
    mem_used, mem_total = req(s, "memory", "used"), req(s, "memory", "total")
    disk_used, disk_total = req(s, "rootfs", "used"), req(s, "rootfs", "total")
    guests = {"qemu": [0, 0], "lxc": [0, 0]}
    for r in req(resources, "data"):
        t = r.get("type")
        if t in guests and r.get("node", node) == node:
            guests[t][1] += 1
            if r.get("status") == "running":
                guests[t][0] += 1
    mem_pct, disk_pct = pct(mem_used, mem_total), pct(disk_used, disk_total)
    levels = {"cpu": level("cpu", cpu), "mem": level("mem", mem_pct), "disk": level("disk", disk_pct)}
    return {
        "cpu_pct": cpu,
        "mem_used": mem_used, "mem_total": mem_total, "mem_pct": mem_pct,
        "disk_used": disk_used, "disk_total": disk_total, "disk_pct": disk_pct,
        "uptime_s": int(req(s, "uptime")),
        "vms": {"running": guests["qemu"][0], "total": guests["qemu"][1]},
        "lxc": {"running": guests["lxc"][0], "total": guests["lxc"][1]},
        "version": str(s.get("pveversion", "")).split("/")[1] if "/" in str(s.get("pveversion", "")) else "",
        "levels": levels,
        "level": worst(*levels.values()),
    }


def collect_pve(node: PveNode) -> Callable[[Config, dict], dict]:
    def collect(cfg: Config, mem: dict) -> dict:
        hdr = {"Authorization": f"PVEAPIToken={node.token}"}
        status = http.get_json(f"{node.url}/api2/json/nodes/{node.name}/status", hdr, node.tls, cfg.timeout)
        resources = http.get_json(f"{node.url}/api2/json/cluster/resources", hdr, node.tls, cfg.timeout)
        return norm_pve(status, resources, node.name)
    return collect


# ---------------------------------------------------------------------------
# ciri itself (the Docker VM the collector runs on)
# ---------------------------------------------------------------------------


def parse_cpu_line(proc_stat: str) -> Tuple[int, int]:
    """(idle, total) jiffies from the aggregate `cpu ` line of /proc/stat."""
    for line in proc_stat.splitlines():
        if line.startswith("cpu "):
            f = [int(x) for x in line.split()[1:]]
            idle = f[3] + (f[4] if len(f) > 4 else 0)       # idle + iowait
            total = sum(f[:8])                               # guest time is already in user/nice
            return idle, total
    raise SchemaError("missing cpu line in /proc/stat")


def cpu_pct_between(prev: Tuple[int, int], cur: Tuple[int, int]) -> Optional[float]:
    d_idle, d_total = cur[0] - prev[0], cur[1] - prev[1]
    if d_total <= 0:
        return None
    return round(100.0 * (d_total - d_idle) / d_total, 1)


def parse_meminfo(text: str) -> Tuple[int, int]:
    """(used, total) bytes; used = MemTotal − MemAvailable, the same figure `free` reports."""
    vals = {}
    for line in text.splitlines():
        m = re.match(r"(\w+):\s+(\d+)\s*kB", line)
        if m:
            vals[m.group(1)] = int(m.group(2)) * 1024
    try:
        return vals["MemTotal"] - vals["MemAvailable"], vals["MemTotal"]
    except KeyError as e:
        raise SchemaError(f"missing {e.args[0]} in /proc/meminfo") from None


def disk_usage(blocks: int, bfree: int, bavail: int, frsize: int) -> Tuple[int, int, float]:
    """(used, size, pct) the way df computes them: pct = used / (used + avail)."""
    used = (blocks - bfree) * frsize
    avail = bavail * frsize
    return used, blocks * frsize, pct(used, used + avail)


def norm_ciri(cpu: Optional[float], mem: Tuple[int, int], uptime_s: float,
              disks: List[Tuple[str, Tuple[int, int, float]]]) -> dict:
    mem_used, mem_total = mem
    mem_pct = pct(mem_used, mem_total)
    disk_list = [{"label": label, "used": u, "total": t, "pct": p, "level": level("disk", p)}
                 for label, (u, t, p) in disks]
    levels = {"cpu": level("cpu", cpu) if cpu is not None else "good", "mem": level("mem", mem_pct)}
    return {
        "cpu_pct": cpu,
        "mem_used": mem_used, "mem_total": mem_total, "mem_pct": mem_pct,
        "uptime_s": int(uptime_s),
        "disks": disk_list,
        "levels": levels,
        "level": worst(*levels.values(), *(d["level"] for d in disk_list)),
    }


def collect_ciri(cfg: Config, mem: dict) -> dict:
    def read(name: str) -> str:
        with open(os.path.join(cfg.host_proc, name)) as f:
            return f.read()

    cur = parse_cpu_line(read("stat"))
    prev = mem.get("cpu")
    if prev is None:
        # First run: take a short second sample so the card has a CPU figure at once.
        time.sleep(1.0)
        prev, cur = cur, parse_cpu_line(read("stat"))
    mem["cpu"] = cur
    disks = []
    for label, path in cfg.disks:
        st = os.statvfs(path)
        disks.append((label, disk_usage(st.f_blocks, st.f_bfree, st.f_bavail, st.f_frsize)))
    return norm_ciri(cpu_pct_between(prev, cur), parse_meminfo(read("meminfo")),
                     float(read("uptime").split()[0]), disks)


# ---------------------------------------------------------------------------
# Proxmox Backup Server
# ---------------------------------------------------------------------------


def norm_pbs_datastore(raw: dict) -> dict:
    stores = req(raw, "data")
    if not stores:
        raise SchemaError("missing data[0] (no datastore)")
    s = stores[0]
    used, total = req(s, "used"), req(s, "total")
    p = pct(used, total)
    return {"store": req(s, "store"), "used": used, "total": total, "avail": s.get("avail"),
            "pct": p, "level": level("store", p)}


def norm_pbs_backups(raw: dict, now_ts: float) -> dict:
    """Backups in the last 24 h (the tasks query is already limited to that window).

    A task's status is "OK", "WARNINGS: n" or an error text; running tasks have
    no status yet and are ignored. No backup in the window means the nightly
    job didn't run: that's a warning, failures are bad.
    """
    tasks = req(raw, "data")
    backups = [t for t in tasks if t.get("worker_type") == "backup" and t.get("status")]
    failed = [t for t in tasks if t.get("status") and t["status"] != "OK"
              and not str(t["status"]).startswith("WARNINGS")]
    warned = [t for t in tasks if str(t.get("status", "")).startswith("WARNINGS")]
    last = max(backups, key=lambda t: t.get("endtime", 0), default=None)
    lvl = "bad" if failed else ("warn" if (not backups or warned) else "good")
    return {
        "last_backup": iso_from_ts(last["endtime"]) if last and last.get("endtime") else None,
        "last_status": last.get("status") if last else None,
        "backups_24h": len(backups),
        "failed_24h": len(failed),
        "warnings_24h": len(warned),
        "level": lvl,
    }


def _pbs_get(cfg: Config, path: str, query: str = ""):
    url = f"{cfg.pbs_url}/api2/json/{path}" + (f"?{query}" if query else "")
    return http.get_json(url, {"Authorization": f"PBSAPIToken={cfg.pbs_token}"}, cfg.pbs_tls, cfg.timeout)


def collect_pbs_datastore(cfg: Config, mem: dict) -> dict:
    return norm_pbs_datastore(_pbs_get(cfg, "status/datastore-usage"))


def collect_pbs_backups(cfg: Config, mem: dict) -> dict:
    t = time.time()
    return norm_pbs_backups(_pbs_get(cfg, "nodes/localhost/tasks", f"since={int(t - 86400)}&limit=200"), t)


# ---------------------------------------------------------------------------
# Uptime Kuma (public status page — no credential)
# ---------------------------------------------------------------------------

KUMA_STATUS = {0: "down", 1: "up", 2: "pending", 3: "maintenance"}


def norm_kuma(page: dict, heartbeat: dict) -> dict:
    names = {}
    for group in req(page, "publicGroupList"):
        for m in req(group, "monitorList"):
            names[str(req(m, "id"))] = m.get("name", str(m["id"]))
    beats = req(heartbeat, "heartbeatList")
    counts = {"up": 0, "down": 0, "pending": 0, "maintenance": 0, "unknown": 0}
    down = []
    for mid, name in names.items():
        hist = beats.get(mid) or []
        state = KUMA_STATUS.get(hist[-1].get("status"), "unknown") if hist else "unknown"
        counts[state] += 1
        if state == "down":
            down.append(name)
    lvl = "bad" if counts["down"] else ("warn" if counts["pending"] else "good")
    return {"total": len(names), **counts, "down_names": sorted(down), "level": lvl}


def collect_kuma(cfg: Config, mem: dict) -> dict:
    page = http.get_json(f"{cfg.kuma_url}/api/status-page/{cfg.kuma_slug}", timeout=cfg.timeout)
    beats = http.get_json(f"{cfg.kuma_url}/api/status-page/heartbeat/{cfg.kuma_slug}", timeout=cfg.timeout)
    return norm_kuma(page, beats)


# ---------------------------------------------------------------------------
# Pi-hole v6 (session login, reused until rejected)
# ---------------------------------------------------------------------------


def norm_pihole(raw: dict) -> dict:
    return {
        "queries": int(req(raw, "queries", "total")),
        "blocked": int(req(raw, "queries", "blocked")),
        "pct_blocked": round(float(req(raw, "queries", "percent_blocked")), 1),
        "gravity": int(req(raw, "gravity", "domains_being_blocked")),
        "level": "good",
    }


def _pihole_login(cfg: Config) -> str:
    body = json.dumps({"password": cfg.pihole_password}).encode()
    resp = http.request("POST", f"{cfg.pihole_url}/api/auth", {"Content-Type": "application/json"},
                        body, timeout=cfg.timeout)
    if resp.status != 200:
        raise http.HttpError(resp.status, "POST", f"{cfg.pihole_url}/api/auth")
    return req(resp.json(), "session", "sid")


def collect_pihole(cfg: Config, mem: dict) -> dict:
    url = f"{cfg.pihole_url}/api/stats/summary"
    for attempt in (1, 2):
        if not mem.get("sid"):
            mem["sid"] = _pihole_login(cfg)
        resp = http.request("GET", url, {"X-FTL-SID": mem["sid"]}, timeout=cfg.timeout)
        if resp.status == 401 and attempt == 1:
            mem["sid"] = None          # expired: log in once more
            continue
        if resp.status != 200:
            raise http.HttpError(resp.status, "GET", url)
        return norm_pihole(resp.json())
    raise http.HttpError(401, "GET", url)


def close_pihole(cfg: Config, mem: dict) -> None:
    if mem.get("sid"):
        try:
            http.request("DELETE", f"{cfg.pihole_url}/api/auth", {"X-FTL-SID": mem["sid"]}, timeout=5)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Files written by OliveTin's host-side collectors (proposal 008) — unchanged
# ---------------------------------------------------------------------------


def norm_media_share(raw: dict) -> dict:
    state = req(raw, "state")
    out = {"state": state, "_updated": iso(parse_iso(req(raw, "updated")))}
    if state == "ok":
        p = float(req(raw, "pct"))
        out.update(size=req(raw, "size"), used=req(raw, "used"), avail=req(raw, "avail"),
                   pct=p, level=level("disk", p))
    else:
        out["level"] = "bad"      # unmounted / unreachable: the media stack is down
    return out


def norm_updates(raw: dict) -> dict:
    total = int(req(raw, "pending_total"))
    hosts = [{"host": h.get("host"), "pending": h.get("pending", 0), "error": bool(h.get("error"))}
             for h in raw.get("hosts", [])]
    failed = [h["host"] for h in hosts if h["error"]]
    return {"pending_total": total, "hosts": hosts, "failed_hosts": failed,
            "level": "warn" if (total or failed) else "good",
            "_updated": iso(parse_iso(req(raw, "updated")))}


def norm_qbit_move(raw: dict) -> dict:
    return {"moving": int(req(raw, "moving")), "current": req(raw, "current"),
            "pct": req(raw, "pct"), "level": "good",
            "_updated": iso(parse_iso(req(raw, "updated")))}


def collect_file(name: str, norm: Callable[[dict], dict]) -> Callable[[Config, dict], dict]:
    def collect(cfg: Config, mem: dict) -> dict:
        with open(os.path.join(cfg.results_dir, f"{name}.json")) as f:
            raw = json.load(f)
        if raw.get("error"):
            raise RuntimeError(f"OliveTin collector reported an error for {name}")
        return norm(raw)
    return collect


# ---------------------------------------------------------------------------
# Docker container states (socket proxy, GET only)
# ---------------------------------------------------------------------------

HEALTH_RE = re.compile(r"\((healthy|unhealthy|health: starting)\)")


def norm_docker(raw: list) -> dict:
    containers = {}
    for c in raw:
        name = req(c, "Names", 0).lstrip("/")
        m = HEALTH_RE.search(c.get("Status", ""))
        health = {"health: starting": "starting"}.get(m.group(1), m.group(1)) if m else None
        containers[name] = {"state": req(c, "State"), "health": health}
    running = sum(1 for c in containers.values() if c["state"] == "running")
    unhealthy = sorted(n for n, c in containers.items() if c["health"] == "unhealthy")
    return {"running": running, "total": len(containers), "unhealthy": unhealthy,
            "containers": containers, "level": "warn" if unhealthy else "good"}


def collect_docker(cfg: Config, mem: dict) -> dict:
    return norm_docker(http.get_json(f"{cfg.docker_url}/containers/json?all=1", timeout=cfg.timeout))


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


@dataclass
class Source:
    name: str
    section: str            # which output file: perf | health
    interval: int           # seconds between runs
    collect: Callable[[Config, dict], dict]
    stale_after: int = 0    # 0 → 3 × interval
    close: Optional[Callable[[Config, dict], None]] = None

    def __post_init__(self):
        if not self.stale_after:
            self.stale_after = 3 * self.interval


def registry(cfg: Config) -> List[Source]:
    """Phase 2 scope: Performance + Health (proposal 014 §9). Services come in phase 4."""
    perf = [Source(n.name, "perf", 15, collect_pve(n)) for n in cfg.pve_nodes]
    perf += [
        Source("ciri", "perf", 15, collect_ciri),
        Source("pbs_datastore", "perf", 60, collect_pbs_datastore),
        # OliveTin refreshes media-df every 5 min: stale after 15.
        Source("media_share", "perf", 30, collect_file("media-df", norm_media_share), stale_after=900),
    ]
    health = [
        Source("kuma", "health", 120, collect_kuma),
        Source("backups", "health", 300, collect_pbs_backups),
        Source("pihole", "health", 60, collect_pihole, close=close_pihole),
        # updates.json is written once a day (07:30) or on demand: stale after 26 h.
        Source("updates", "health", 300, collect_file("updates", norm_updates), stale_after=26 * 3600),
        # qbit-move.json every minute.
        Source("qbit_move", "health", 30, collect_file("qbit-move", norm_qbit_move), stale_after=180),
        Source("docker", "health", 30, collect_docker),
    ]
    return perf + health

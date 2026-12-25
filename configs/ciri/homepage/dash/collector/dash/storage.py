"""Storage page (proposal 021): three host scans → one tree, findings, history.

Pure functions over scripts/ops/storage-scan.py output, plus one thin
`collect_storage` that reads the files and writes storage.json and
storage-history.json. Layout is discovered from the scans; the two tables below
only add what a scan can't know: friendly names and what a volume is for. A disk
or volume missing from them still shows up, under its own name.

A byte belongs to the disk that stores it. Sizes inside a guest are the guest's
own figures (`inner`), because the pool compresses what the guest wrote.
"""

from __future__ import annotations

import json
import os
import re
from datetime import timedelta
from typing import Dict, List, Optional, Tuple

from .config import Config
from .util import iso, now, parse_iso, pct

GIB = 2**30
HOSTS = ("geralt", "yennefer", "ciri")
SHOW_MIN = 50 * 2**20          # an unexplained gap smaller than this is not worth a row
DIR_HISTORY_MIN = GIB          # folders tracked in the history
FULL_PCT = 80                  # same line as the Beszel alerts and docs/storage.md
IMAGES_RECLAIM_MIN = 10e9

# "<host>/<pool, volume group or file system labels>" → name on the page
DISK_NAMES = {
    "geralt/pve": "geralt boot",
    "yennefer/pve": "yennefer boot",
    "yennefer/archive+media-b": "drive B",
}
# "<host>:<mount point>" → (category, note on where else it is mounted)
VOLUMES = {
    "geralt:/mnt/media": ("lib", "Shared to ciri at /mnt/media"),
    "geralt:/meteorite/photos": ("lib", "Shared to ciri at /mnt/photos"),
    "geralt:/steel/manga": ("lib", "Shared to ciri at /mnt/manga"),
    "geralt:/steel/books": ("lib", "Shared to ciri at /mnt/books"),
    "yennefer:/mnt/media-b": ("lib", "Shared to ciri at /mnt/media-b"),
    "yennefer:/mnt/archive": ("bak", "Encrypted restic backups"),
    "yennefer:/mnt/backup": ("bak", None),
}
# what the space a scan can't itemise is, per opaque path
OPAQUE_NAMES = {
    "/data/containerd": "Container images and layers",
    "/mnt/backup/pbs/.chunks": "PBS chunks (deduplicated)",
}
GUEST_VOL = re.compile(r"(?:subvol|vm)-(\d+)-")


# ---- nodes --------------------------------------------------------------------


def node(name: str, size: float, children: Optional[list] = None, **extra) -> dict:
    out = {"n": name, "s": int(size)}
    out.update({k: v for k, v in extra.items() if v is not None})
    if children:
        seen: Dict[str, int] = {}
        for c in children:                       # links address nodes by name: keep them unique
            seen[c["n"]] = seen.get(c["n"], 0) + 1
            if seen[c["n"]] > 1:
                c["n"] = f'{c["n"]} ({seen[c["n"]]})'
        out["c"] = sorted(children, key=lambda c: -c["s"])
    return out


def total(nodes: list) -> int:
    return sum(n["s"] for n in nodes)


def with_gap(children: list, size: int, name: str = "Not itemised") -> list:
    gap = size - total(children)
    return children + [node(name, gap, k="rest")] if gap >= SHOW_MIN else children


def from_walk(t: dict) -> list:
    """Children of a scanned folder; the small items it left out become one row."""
    kids = []
    for c in t.get("c", []):
        kids.append(node(c["n"], c["s"], from_walk(c), k="file" if "b" in c else "dir"))
    if t.get("rn"):
        kids.append(node(f'{t["rn"]} smaller item{"s" if t["rn"] > 1 else ""}', t["r"], k="rest"))
    return kids


UNITS = {"B": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}


def docker_size(text: str) -> float:
    m = re.match(r"([\d.]+)\s*([kMGT]?B)", text or "")
    return float(m.group(1)) * UNITS[m.group(2)] if m else 0.0


def docker_nodes(docker: dict) -> list:
    df = {d["Type"]: docker_size(d["Size"]) for d in docker["df"]}
    images = [node(f'{i["Repository"].split("/", 1)[-1]}:{i["Tag"]}', docker_size(i["Size"]), k="image") for i in docker["images"]]
    size = df.get("Images", 0)
    shared = total(images) > size * 1.01
    out = [node("Container images", size, images, inner=1 if shared else None,
                note="Images share layers and each is listed at its full size, so the list adds up to more than the total." if shared else None),
           node("Build cache", df.get("Build Cache", 0)),
           node("Container writable layers", df.get("Containers", 0))]
    return [n for n in out if n["s"]]


def fs_children(scan: dict, mount: str) -> list:
    """What is inside one mounted file system, including what was not walked."""
    walked = scan["trees"].get(mount)
    fs = next((m for m in scan["mounts"] if m["mount"] == mount), None)
    if not walked or not fs:
        return []
    kids = from_walk(walked["tree"])
    for path in walked["opaque"]:
        gap = fs["used"] - total(kids)
        inside = docker_nodes(scan["docker"]) if path == "/data/containerd" and scan.get("docker") else []
        if inside:
            kids += inside
        elif gap > 0:
            kids.append(node(OPAQUE_NAMES.get(path, path), gap))
    return with_gap(kids, fs["used"])


# ---- guests -------------------------------------------------------------------


def find_guest_disks(scan: Optional[dict]) -> Dict[str, dict]:
    """"scsi1" → {mounts, label} as seen inside the VM."""
    out = {}
    for d in (scan or {}).get("disks", []):
        if not (d.get("serial") or "").startswith("drive-"):
            continue
        parts = [d] + d.get("children", [])
        out[d["serial"][6:]] = {
            "mounts": [m for p in parts for m in (p.get("mountpoints") or []) if m and m.startswith("/")],
            "label": next((p["label"] for p in parts if p.get("label")), None)}
    return out


def guest_node(scan: dict, gid: str, vols: Dict[str, Tuple[int, int]], scans: Dict[str, dict]) -> dict:
    """One VM or LXC. vols: volume name → (bytes stored, maximum size)."""
    g = next((x for x in scan["guests"] if x["id"] == gid), None)
    size = sum(v[0] for v in vols.values())
    if g is None:
        return node(f"guest {gid}", size, cat="guest", flag="orphan", note="A disk for a guest that no longer exists.")
    if g["kind"] == "lxc":
        t = scan["trees"].get(f"lxc:{gid}") or next(
            (t for m, t in scan["trees"].items() if g["disks"].get("rootfs") and m.endswith("/" + g["disks"]["rootfs"])), None)
        kids = from_walk(t["tree"]) if t else []
        stopped = g["status"] != "running"
        return node(f'{g["name"]} ({gid})', size, kids, k="LXC", cat="guest", cap=sum(v[1] for v in vols.values()),
                    flag="stopped" if stopped else None, inner=1 if kids else None,
                    note="Stopped." if stopped else "Sizes below are measured inside the container.")
    inside = scans.get(g["name"])
    seen = find_guest_disks(inside)
    slots = {v: k for k, v in g["disks"].items()}
    kids = []
    for vol, (used, cap) in vols.items():
        slot = slots.get(vol, vol)
        d = seen.get(slot)
        if not d:
            if used >= SHOW_MIN:
                kids.append(node(slot, used, k="volume", cap=cap))
        elif not d["mounts"]:
            kids.append(node(f'{d["label"] or slot} ({slot})', used, k="volume", cap=cap, flag="unmounted",
                             note="Attached to the VM but not mounted."))
        else:
            root = "/" in d["mounts"]
            inner = fs_children(inside, "/") if root else []
            for m in d["mounts"]:
                if not root:
                    inner += fs_children(inside, m)
                elif m != "/" and m in inside["trees"] and inside["trees"][m]["tree"]["s"] >= SHOW_MIN:
                    fs = next(x for x in inside["mounts"] if x["mount"] == m)
                    inner.append(node(m, fs["used"], fs_children(inside, m), k=fs["type"], cap=fs["size"]))
            used_in = sum(x["used"] for x in inside["mounts"] if x["mount"] in d["mounts"])
            kids.append(node("System disk" if root else d["mounts"][0], used, inner, k="volume", cap=cap, inner=1,
                             note=f"Sizes below are measured inside the VM ({used_in / GIB:.1f} GiB used there). "
                                  "The pool compresses them, and can hold blocks the VM has freed."))
    return node(f'{g["name"]} (VM {gid})', size, with_gap(kids, size), k="VM", cat="guest")


def group_guests(scan: dict, vols: Dict[str, Tuple[int, int]], scans: Dict[str, dict]) -> list:
    by_id: Dict[str, dict] = {}
    for name, v in vols.items():
        by_id.setdefault(GUEST_VOL.match(name).group(1), {})[name] = v
    return [guest_node(scan, gid, v, scans) for gid, v in by_id.items()]


# ---- disks --------------------------------------------------------------------


def volume(scan: dict, name: str, mount: str, used: int, **extra) -> dict:
    cat, note = VOLUMES.get(f'{scan["host"]}:{mount}', (None, None))
    if cat is None and mount == "/":
        cat = "sys"
    return node(name, used, fs_children(scan, mount), cat=cat, via=note, **extra)


def pool_children(scan: dict, pool: str, scans: Dict[str, dict]) -> list:
    out, guest_vols = [], {}
    for d in scan["zfs"]["datasets"]:
        if d["name"].split("/")[0] != pool:
            continue
        leaf = d["name"].rsplit("/", 1)[-1]
        used = (d["usedbydataset"] or 0) + (d["usedbysnapshots"] or 0)
        if GUEST_VOL.match(leaf):
            guest_vols[leaf] = (used, d["volsize"] or used + (d["available"] or 0))
        elif used >= 2**20:
            v = volume(scan, d["name"].split("/", 1)[-1], d["mountpoint"], used, k="ZFS dataset")
            if (d["usedbysnapshots"] or 0) >= SHOW_MIN:
                v = node(v["n"], used, v.pop("c", []) + [node("Snapshots", d["usedbysnapshots"], k="rest")],
                         **{k: x for k, x in v.items() if k not in ("n", "s")})
            out.append(v)
    return out + group_guests(scan, guest_vols, scans)


def lvm_children(scan: dict, vg: str, scans: Dict[str, dict]) -> list:
    out, thin, thin_cap = [], {}, 0
    mounts = {m["source"]: m for m in scan["mounts"]}
    for lv in scan["lvm"]:
        if lv["vg_name"] != vg:
            continue
        name, size = lv["lv_name"], int(float(lv["lv_size"]))
        fs = mounts.get(f"/dev/mapper/{vg.replace('-', '--')}-{name.replace('-', '--')}")
        if lv["segtype"] == "thin-pool":
            thin_cap += size
        elif GUEST_VOL.match(name):
            thin[name] = (int(size * float(lv["data_percent"] or 100) / 100), size)
        elif fs:
            out.append(volume(scan, "Root filesystem" if fs["mount"] == "/" else fs["mount"], fs["mount"], fs["used"], k=fs["type"], cap=fs["size"]))
        else:
            out.append(node(name.capitalize(), size, k="reserved", cat="sys", note="Reserved space, counted as used."))
    if thin:
        kids = group_guests(scan, thin, scans)
        out.append(node("Guest disks", total(kids), kids, k="LVM thin pool", cat="guest", cap=thin_cap))
    return out


def disk_node(scan: dict, d: dict, scans: Dict[str, dict]) -> dict:
    parts, kids, labels, used = [d] + d.get("children", []), [], [], None
    for p in parts:
        fs = next((m for m in scan["mounts"] if m["mount"] in (p.get("mountpoints") or [])), None)
        if p.get("fstype") == "zfs_member":
            pool = next((x for x in scan["zfs"]["pools"] if x["name"] == p.get("label")), None)
            labels.append(p.get("label") or "zfs")
            if pool:
                kids += pool_children(scan, pool["name"], scans)
                used = (used or 0) + pool["alloc"]
        elif p.get("fstype") == "LVM2_member":
            vgs = sorted({l["vg_name"] for l in scan["lvm"]})
            for vg in vgs:                       # one volume group per disk in this lab
                labels.append(vg)
                kids += lvm_children(scan, vg, scans)
        elif fs and p.get("fstype") != "vfat":
            labels.append(p.get("label") or fs["mount"])
            kids.append(volume(scan, p.get("label") or fs["mount"], fs["mount"], fs["used"], k=fs["type"], cap=fs["size"]))
    labels = sorted(set(labels))
    key = f'{scan["host"]}/{"+".join(labels) or d["name"]}'
    used = total(kids) if used is None else used
    cats: Dict[str, int] = {}
    for k in kids:
        by_cat(k, None, cats)
    return node(DISK_NAMES.get(key, "+".join(labels) or d["name"]), used, with_gap(kids, used), key=key, k="disk", cap=d["size"],
                cat=max(cats, key=cats.get) if cats else "sys",        # its main use; also covers pool overhead
                model=(d.get("model") or "unknown model").strip(), media="HDD" if d.get("rota") else "SSD")


def build_tree(scans: Dict[str, dict]) -> dict:
    hosts = []
    for name, scan in scans.items():
        disks = [disk_node(scan, d, scans) for d in scan["disks"] if d["size"] and not (d.get("serial") or "").startswith("drive-")]
        if disks:
            hosts.append(node(name, total(disks), disks, k="host", cap=sum(d["cap"] for d in disks)))
    return node("Lab", total(hosts), hosts, k="lab", cap=sum(h["cap"] for h in hosts))


# ---- findings -----------------------------------------------------------------


def visit(n: dict, path: Tuple[str, ...] = ()):
    for c in n.get("c", []):
        p = path + (c["n"],)
        yield p, c
        yield from visit(c, p)


def large_files(tree: dict) -> Dict[Tuple[str, ...], Tuple[int, int]]:
    """Path → (apparent size, allocated size). Apparent size is what matches across file systems."""
    out = {}

    def go(t, path):
        for c in t.get("c", []):
            if "b" in c:
                out[path + (c["n"],)] = (c["b"], c["s"])
            else:
                go(c, path + (c["n"],))
    go(tree, ())
    return out


def find_duplicates(scans: Dict[str, dict], tree: dict) -> List[dict]:
    libs = []
    for key, (cat, _) in VOLUMES.items():
        host, mount = key.split(":", 1)
        if cat == "lib" and mount in scans.get(host, {}).get("trees", {}):
            libs.append((host, mount, large_files(scans[host]["trees"][mount]["tree"])))
    out = []
    for i, a in enumerate(libs):
        for b in libs[i + 1:]:
            same = [p for p, v in a[2].items() if p in b[2] and b[2][p][0] == v[0]]
            if sum(a[2][p][1] for p in same) < GIB:
                continue
            top = tuple(os.path.commonprefix([p[:-1] for p in same]))
            under = lambda files: {p: v for p, v in files.items() if p[:len(top)] == top}
            fa, fb = under(a[2]), under(b[2])
            (host, mount, mine), other = ((a[0], a[1], fa), b) if sum(v[1] for v in fa.values()) <= sum(v[1] for v in fb.values()) else ((b[0], b[1], fb), a)
            matched = set(same)
            only = [p for p in mine if p not in matched]
            text = f"{len(same)} of its {len(mine)} large files are also on {other[0]} ({other[1]}), by path and size."
            if only:
                text += f" {len(only)} {'is' if len(only) == 1 else 'are'} not ({sum(mine[p][1] for p in only) / GIB:.1f} GiB): check those before deleting it."
            out.append({"level": "warn", "title": f"Second copy of {'/'.join(top) or mount} on {host}", "text": text,
                        "size": sum(v[1] for v in mine.values()), "path": locate(tree, host, mount, top)})
    return out


def locate(tree: dict, host: str, mount: str, inside: Tuple[str, ...]) -> list:
    via = VOLUMES[f"{host}:{mount}"][1]
    for p, n in visit(tree):
        if p[0] == host and len(p) == 3 and n.get("via") == via:
            return list(p + inside)
    return [host]


def findings(scans: Dict[str, dict], tree: dict) -> List[dict]:
    out = find_duplicates(scans, tree)
    for p, n in visit(tree):
        flag = n.get("flag")
        if flag == "unmounted":
            out.append({"level": "info", "title": f'Unused disk: {n["n"]}', "text": f"Attached to {p[-2]} but not mounted.", "size": n["s"], "path": list(p)})
        elif flag == "stopped":
            out.append({"level": "info", "title": f'Stopped container: {n["n"]}', "text": f"It still has its disk on {p[0]}.", "size": n["s"], "path": list(p)})
        elif flag == "orphan":
            out.append({"level": "warn", "title": f'Leftover disk: {n["n"]}', "text": f"No guest on {p[0]} uses it.", "size": n["s"], "path": list(p)})
    for host, scan in scans.items():
        for m in scan["mounts"]:
            used = pct(m["used"], m["used"] + m["avail"])
            if used >= FULL_PCT and m["type"] != "vfat":
                out.append({"level": "warn", "title": f'{m["mount"]} on {host} is {used:.0f}% full',
                            "text": f'{m["avail"] / GIB:.1f} GiB left.', "size": m["used"], "path": []})
        for d in (scan.get("docker") or {}).get("df", []):
            free = docker_size(d.get("Reclaimable", ""))
            if d["Type"] == "Images" and free >= IMAGES_RECLAIM_MIN:
                out.append({"level": "warn", "title": f"Unused container images on {host}", "text": "docker image prune -a removes them.", "size": int(free), "path": []})
    return sorted(out, key=lambda f: (f["level"] != "warn", -f["size"]))


# ---- history ------------------------------------------------------------------


def by_cat(n: dict, inherited: Optional[str], out: Dict[str, int]) -> Dict[str, int]:
    cat = n.get("cat") or inherited
    has = lambda x: bool(x.get("cat")) or (not x.get("inner") and any(map(has, x.get("c", []))))
    split = [] if n.get("inner") else [c for c in n.get("c", []) if has(c)]
    for c in split:
        by_cat(c, cat, out)
    own = n["s"] - total(split)
    if own > 0:
        out[cat or "sys"] = out.get(cat or "sys", 0) + own
    return out


def history_point(tree: dict, when: str, fresh: List[str]) -> dict:
    """One row. Hosts whose scan failed this round are left out, not repeated."""
    hosts = [h for h in tree.get("c", []) if h["n"] in fresh]
    point = {"t": when, "hosts": sorted(fresh), "disks": {d["key"]: d["s"] for h in hosts for d in h["c"]},
             "dirs": {}}
    if len(hosts) == len(tree.get("c", [])):
        point.update(total=tree["s"], cap=tree["cap"], cats=by_cat(tree, None, {}))
    for p, n in visit(tree):
        # a guest's inside comes from ciri's own scan, so it needs that one too
        if p[0] in fresh and n["s"] >= DIR_HISTORY_MIN and n.get("k") not in ("file", "rest", "image") and len(p) > 1 \
                and not (any("(VM " in x for x in p) and "ciri" not in fresh):
            point["dirs"]["\t".join(p)] = n["s"]
    return point


def add_point(history: dict, point: dict) -> dict:
    """Append and thin: every scan for 7 days, then the last of each day for
    2 years. Folder figures are kept for 100 days, disk totals throughout."""
    pts = [p for p in history.get("points", []) if p["t"] != point["t"]] + [point]
    pts.sort(key=lambda p: parse_iso(p["t"]))
    last = parse_iso(pts[-1]["t"])
    keep = []
    for i, p in enumerate(pts):
        t = parse_iso(p["t"])
        newest_of_day = i + 1 == len(pts) or parse_iso(pts[i + 1]["t"]).date() != t.date()
        if last - t > timedelta(days=730) or (last - t > timedelta(days=7) and not newest_of_day):
            continue
        keep.append({k: v for k, v in p.items() if k != "dirs"} if last - t > timedelta(days=100) else p)
    return {"schema": 1, "points": keep}


# ---- source -------------------------------------------------------------------


def load(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def build_page(scans: Dict[str, dict], status: dict) -> dict:
    tree = build_tree(scans)
    return {"schema": 1, "generated": iso(parse_iso(status["updated"])),
            "hosts": {h: {"ok": s["ok"], "error": s.get("error"),
                          "scanned": iso(parse_iso(scans[h]["generated"])) if h in scans else None}
                      for h, s in status["hosts"].items()},
            "findings": findings(scans, tree), "tree": tree}


def collect_storage(cfg: Config, mem: dict) -> dict:
    """Rebuild when a scan round finishes (storage-status.json is written last)."""
    from .runner import write_json          # runner imports sources, so not at module level
    status = load(os.path.join(cfg.results_dir, "storage-status.json"))
    if mem.get("done") != status["updated"]:
        scans = {}
        for h in HOSTS:
            path = os.path.join(cfg.results_dir, f"storage-scan-{h}.json")
            if os.path.exists(path):
                scans[h] = load(path)
        page = build_page(scans, status)
        hist_path = os.path.join(cfg.out_dir, "storage-history.json")
        # An unreadable history raises here: better an error on the page than a silent reset.
        history = load(hist_path) if os.path.exists(hist_path) else {}
        fresh = [h for h, s in status["hosts"].items() if s["ok"]]
        if fresh:
            write_json(hist_path, add_point(history, history_point(page["tree"], page["generated"], fresh)))
        write_json(os.path.join(cfg.out_dir, "storage.json"), page)
        mem.update(done=status["updated"], used=page["tree"]["s"], cap=page["tree"]["cap"], findings=len(page["findings"]))
    failed = [f'{h}: {s.get("error")}' for h, s in status["hosts"].items() if not s["ok"]]
    if failed:
        raise RuntimeError("storage scan failed on " + "; ".join(failed))
    return {"used": mem["used"], "total": mem["cap"], "findings": mem["findings"], "_updated": iso(parse_iso(status["updated"]))}

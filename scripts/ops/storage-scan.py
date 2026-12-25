#!/usr/bin/env python3
"""storage-scan.py — what is stored on this host's own disks, as ONE JSON object.

Usage:    storage-scan.py            (root; run through storage-scan.sh)
Requires: python3 only. zfs, lvs, pct, qm and docker are used where they exist.
Read-only: it lists directories and reads metadata; it never opens a file.

Proposal 021. The dashboard collector merges one scan per host into the
Storage page. This script reports facts and decides nothing about layout.

- Walks LOCAL file systems only, one at a time, never crossing into another
  mount. NFS and virtiofs are skipped by type: a walk over NFS can hang and
  would count another host's bytes.
- Counts allocated blocks, and a hard-linked file once.
- Lists files of 50 MiB and up by name. Smaller files are only counted in
  their folder. Folders are listed from 10 MiB (1 MiB in the top 3 levels).
- Running LXCs without a host mount are read through /proc/<init pid>/root.
- Never prints real disk serials; only QEMU's "drive-scsiN", which ties a
  disk seen inside a VM to its volume on the node.
"""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time

FILE_MIN = 50 * 2**20
DIR_MIN, DIR_MIN_TOP, TOP_LEVELS = 10 * 2**20, 2**20, 3
LOCAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "zfs"}
# Not walked: many thousands of hash-named files. The merge gives them the space
# the file system uses beyond everything that was walked.
OPAQUE = {"/data/containerd", "/mnt/backup/pbs/.chunks"}


def run(*cmd, required=False):
    """stdout, or None when the tool is absent or fails (unless required)."""
    if not shutil.which(cmd[0]):
        if required:
            raise RuntimeError(f"{cmd[0]} not found")
        return None
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
    if p.returncode:
        print(f"{' '.join(cmd)}: {p.stderr.strip()[:200]}", file=sys.stderr)
        if required:
            raise RuntimeError(f"{cmd[0]} failed")
        return None
    return p.stdout


def clean(name):
    """Undecodable bytes become '?', so every reader can encode the name again."""
    return name.encode("utf-8", "replace").decode("utf-8")


def walk(root):
    """Tree of root: n name, s allocated bytes, c children, r/rn bytes and count
    of small items left out. Files also carry b, their apparent size."""
    dev = os.lstat(root).st_dev
    seen, stats, opaque = set(), {"entries": 0, "errors": 0}, []

    def visit(path, name, st, level):
        total, kids, rest, nrest = st.st_blocks * 512, [], 0, 0
        try:
            with os.scandir(path) as it:
                entries = list(it)
        except OSError:
            stats["errors"] += 1
            entries = []
        for e in entries:
            stats["entries"] += 1
            try:
                est = e.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue                      # deleted while we were looking
            except OSError:
                stats["errors"] += 1
                continue
            if stat.S_ISDIR(est.st_mode):
                if est.st_dev != dev:
                    continue                  # another file system: scanned on its own
                if e.path in OPAQUE:
                    opaque.append(e.path)
                    continue
                kid = visit(e.path, e.name, est, level + 1)
                keep = kid["s"] >= (DIR_MIN_TOP if level < TOP_LEVELS else DIR_MIN)
            else:
                if est.st_nlink > 1:
                    if est.st_ino in seen:
                        continue
                    seen.add(est.st_ino)
                kid = {"n": clean(e.name), "s": est.st_blocks * 512, "b": est.st_size}
                keep = kid["s"] >= FILE_MIN
            total += kid["s"]
            if keep:
                kids.append(kid)
            elif kid["s"]:
                rest += kid["s"]
                nrest += 1
        node = {"n": clean(name), "s": total}
        if kids:
            node["c"] = sorted(kids, key=lambda k: -k["s"])
            if nrest:
                node["r"], node["rn"] = rest, nrest
        return node

    tree = visit(root, root, os.lstat(root), 0)
    return {"tree": tree, "opaque": opaque, **stats}


def mounts():
    """Local mounted file systems, each once (the shortest mount point wins)."""
    out = {}
    with open("/proc/self/mounts") as f:
        for line in f:
            src, mp, fstype = line.split()[:3]
            mp = re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), mp)
            if fstype not in LOCAL_FS or not os.path.isdir(mp):
                continue
            v = os.statvfs(mp)
            m = {"source": src, "mount": mp, "type": fstype, "size": v.f_blocks * v.f_frsize,
                 "used": (v.f_blocks - v.f_bfree) * v.f_frsize, "avail": v.f_bavail * v.f_frsize}
            dev = os.stat(mp).st_dev
            if dev not in out or len(mp) < len(out[dev]["mount"]):
                out[dev] = m
    return sorted(out.values(), key=lambda m: m["mount"])


def block_devices():
    devs = json.loads(run("lsblk", "-bJ", "-o", "NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINTS,MODEL,SERIAL,ROTA", required=True))["blockdevices"]

    def scrub(d):
        if not (d.get("serial") or "").startswith("drive-"):
            d["serial"] = None
        for c in d.get("children", []):
            scrub(c)
    for d in devs:
        scrub(d)
    return [d for d in devs if d["type"] == "disk" and not re.match(r"zd|loop|zram", d["name"])]


def zfs():
    cols = ["name", "type", "used", "usedbydataset", "usedbysnapshots", "available", "volsize", "mountpoint"]
    ds = run("zfs", "list", "-Hp", "-t", "filesystem,volume", "-o", ",".join(cols))
    pools = run("zpool", "list", "-Hp", "-o", "name,size,alloc")
    num = lambda v: int(v) if v.isdigit() else None
    return {
        "datasets": [dict(zip(cols, [p[0], p[1], *map(num, p[2:7]), p[7]])) for p in (l.split("\t") for l in (ds or "").splitlines())],
        "pools": [dict(zip(("name", "size", "alloc"), [p[0], int(p[1]), int(p[2])])) for p in (l.split("\t") for l in (pools or "").splitlines())],
    }


def lvm():
    out = run("lvs", "--units", "b", "--nosuffix", "--reportformat", "json", "-o", "vg_name,lv_name,lv_size,data_percent,pool_lv,segtype")
    return json.loads(out)["report"][0]["lv"] if out else []


def guests():
    out = []
    for kind, tool in (("lxc", "pct"), ("qemu", "qm")):
        for line in (run(tool, "list") or "").splitlines()[1:]:
            f = line.split()
            gid, status = f[0], f[1] if kind == "lxc" else f[2]
            conf = dict(l.split(": ", 1) for l in (run(tool, "config", gid) or "").splitlines() if ": " in l)
            disks = {k: v.split(",")[0].split(":", 1)[1] for k, v in conf.items()
                     if re.match(r"(scsi|virtio|sata|efidisk|ide|unused|rootfs|mp)\d*$", k) and ":" in v.split(",")[0]}
            out.append({"id": gid, "kind": kind, "status": status, "name": conf.get("hostname") or conf.get("name") or gid, "disks": disks})
    return out


def docker():
    df = run("docker", "system", "df", "--format", "json")
    if df is None:
        return None
    images = run("docker", "images", "--format", "json") or ""
    keep = ("Repository", "Tag", "Size")
    return {"df": [json.loads(l) for l in df.splitlines() if l],
            "images": [{k: i.get(k) for k in keep} for i in map(json.loads, filter(None, images.splitlines()))]}


def main():
    if os.geteuid() != 0:
        sys.exit("storage-scan: must run as root, or folders go missing")
    sys.setrecursionlimit(10000)
    t0 = time.time()
    scan = {"schema": 1, "host": socket.gethostname().split(".")[0], "disks": block_devices(), "mounts": mounts(),
            "zfs": zfs(), "lvm": lvm(), "guests": guests(), "docker": docker(), "trees": {}}
    for m in scan["mounts"]:
        scan["trees"][m["mount"]] = walk(m["mount"])
    mounted = {m["mount"] for m in scan["mounts"]}
    for g in scan["guests"]:
        # LVM-backed containers are mounted only inside their own namespace
        if g["kind"] != "lxc" or g["status"] != "running" or any(g["disks"].get("rootfs", "/") in m for m in mounted):
            continue
        pid = (run("lxc-info", "-n", g["id"], "-p", "-H") or "").strip()
        if pid.isdigit():
            t = walk(f"/proc/{pid}/root/")
            t["tree"]["n"] = "/"
            scan["trees"][f"lxc:{g['id']}"] = t
    scan["generated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    scan["seconds"] = round(time.time() - t0, 1)
    json.dump(scan, sys.stdout, separators=(",", ":"))
    print()


if __name__ == "__main__":
    main()

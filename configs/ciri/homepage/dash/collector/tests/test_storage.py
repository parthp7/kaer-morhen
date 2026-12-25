"""Storage merge, findings and history (proposal 021). Every name is made up:
real scans list library titles and must never become fixtures."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dash import storage as st  # noqa: E402

G, M = 2**30, 2**20


def f(name, size, stored=None):
    return {"n": name, "s": stored or size, "b": size}


def d(name, *kids, rest=(0, 0)):
    t = {"n": name, "s": sum(k["s"] for k in kids) + rest[0], "c": list(kids)}
    if rest[1]:
        t["r"], t["rn"] = rest
    return t


def walked(tree, opaque=()):
    return {"tree": tree, "opaque": list(opaque), "entries": 1, "errors": 0}


def fs(mount, used, size, src="/dev/x", typ="ext4"):
    return {"source": src, "mount": mount, "type": typ, "size": size, "used": used, "avail": size - used}


def ds(name, used, mount="-", vol=None):
    return {"name": name, "type": "volume" if vol else "filesystem", "used": used, "usedbydataset": used,
            "usedbysnapshots": 0, "available": 100 * G, "volsize": vol, "mountpoint": mount}


def disk(name, size, serial=None, children=(), **kw):
    return {"name": name, "size": size, "type": "disk", "fstype": None, "label": None, "mountpoints": [],
            "model": "Test disk", "serial": serial, "rota": False, "children": list(children), **kw}


def part(fstype, label=None, mounts=()):
    return {"name": "p", "size": 1, "type": "part", "fstype": fstype, "label": label, "mountpoints": list(mounts), "serial": None}


def scans():
    show = lambda *eps: d("root", d("library", d("tv", d("Show One", *eps))))
    geralt = {
        "schema": 1, "host": "geralt", "generated": "2026-12-25T00:00:00Z",
        "disks": [disk("sdc", 4000 * G, children=[part("zfs_member", "meteorite")], rota=True),
                  disk("nvme1", 500 * G, children=[part("zfs_member", "silver")])],
        "mounts": [fs("/mnt/media", 9 * G, 1000 * G, typ="zfs")],
        "zfs": {"pools": [{"name": "meteorite", "size": 4000 * G, "alloc": 9 * G}, {"name": "silver", "size": 490 * G, "alloc": 31 * G}],
                "datasets": [ds("meteorite", 1000), ds("meteorite/media", 9 * G, "/mnt/media"),
                             ds("silver/guests/subvol-101-disk-0", G, "/silver/guests/subvol-101-disk-0"),
                             ds("silver/guests/vm-150-disk-1", 20 * G, vol=128 * G), ds("silver/guests/vm-150-disk-2", 3 * G, vol=100 * G),
                             ds("silver/guests/vm-999-disk-0", 7 * G, vol=8 * G)]},
        "lvm": [], "docker": None,
        "guests": [{"id": "101", "kind": "lxc", "status": "running", "name": "dns", "disks": {"rootfs": "subvol-101-disk-0"}},
                   {"id": "150", "kind": "qemu", "status": "running", "name": "ciri", "disks": {"scsi1": "vm-150-disk-1", "scsi4": "vm-150-disk-2"}}],
        "trees": {"/mnt/media": walked(show(f("e1.mkv", 3 * G), f("e2.mkv", 3 * G), f("e3.mkv", 3 * G))),
                  "/silver/guests/subvol-101-disk-0": walked(d("x", d("usr", rest=(G, 9))))}}
    yennefer = {
        "schema": 1, "host": "yennefer", "generated": "2026-12-25T00:00:00Z",
        "disks": [disk("sdb", 250 * G, children=[part("LVM2_member")]),
                  disk("sda", 900 * G, children=[part("ext4", "backup", ["/mnt/backup"])]),
                  disk("sdc", 4000 * G, children=[part("ext4", "media-b", ["/mnt/media-b"]), part("ext4", "archive", ["/mnt/archive"])])],
        "mounts": [fs("/", 7 * G, 70 * G, "/dev/mapper/pve-root"), fs("/mnt/backup", 180 * G, 200 * G),
                   fs("/mnt/media-b", 12 * G, 2700 * G), fs("/mnt/archive", G, 1000 * G)],
        "zfs": {"pools": [], "datasets": []}, "docker": None,
        "lvm": [{"vg_name": "pve", "lv_name": "root", "lv_size": str(75 * G), "data_percent": "", "segtype": "linear"},
                {"vg_name": "pve", "lv_name": "swap", "lv_size": str(8 * G), "data_percent": "", "segtype": "linear"},
                {"vg_name": "pve", "lv_name": "data", "lv_size": str(140 * G), "data_percent": "5", "segtype": "thin-pool"},
                {"vg_name": "pve", "lv_name": "vm-202-disk-0", "lv_size": str(4 * G), "data_percent": "25.00", "segtype": "thin"}],
        "guests": [{"id": "202", "kind": "lxc", "status": "stopped", "name": "old", "disks": {"rootfs": "vm-202-disk-0"}}],
        "trees": {"/": walked(d("/", rest=(7 * G, 5))),
                  "/mnt/backup": walked(d("b", d("dump", rest=(2 * G, 2))), ["/mnt/backup/pbs/.chunks"]),
                  "/mnt/archive": walked(d("a", rest=(G, 3))),
                  # stored sizes differ between ZFS and ext4; only the apparent size can match
                  "/mnt/media-b": walked(show(f("e1.mkv", 3 * G, 3 * G + 4096), f("e2.mkv", 3 * G, 3 * G + 4096), f("e4.mkv", 6 * G)))}}
    ciri = {
        "schema": 1, "host": "ciri", "generated": "2026-12-25T00:00:00Z",
        "disks": [disk("sdb", 128 * G, "drive-scsi1", fstype="ext4", label="data", mountpoints=["/data"]),
                  disk("sde", 100 * G, "drive-scsi4", fstype="ext4", label="manga")],
        "mounts": [fs("/data", 30 * G, 126 * G)], "zfs": {"pools": [], "datasets": []}, "lvm": [], "guests": [],
        "docker": {"df": [{"Type": "Images", "Size": "20GB", "Reclaimable": "15GB (75%)"}, {"Type": "Containers", "Size": "0B", "Reclaimable": "0B"},
                          {"Type": "Build Cache", "Size": "1GB", "Reclaimable": "0B"}],
                   "images": [{"Repository": "ghcr.io/x/app", "Tag": "1", "Size": "15GB"}, {"Repository": "db", "Tag": "2", "Size": "9GB"}]},
        "trees": {"/data": walked(d("/data", d("stacks", rest=(4 * G, 40))), ["/data/containerd"])}}
    return {"geralt": geralt, "yennefer": yennefer, "ciri": ciri}


def at(tree, *path):
    for p in path:
        tree = next(c for c in tree["c"] if c["n"] == p)
    return tree


class Tree(unittest.TestCase):
    def setUp(self):
        self.scans = scans()
        self.tree = st.build_tree(self.scans)

    def test_each_disk_once_and_only_physical(self):
        self.assertEqual({x["n"] for h in self.tree["c"] for x in h["c"]}, {"meteorite", "silver", "yennefer boot", "backup", "drive B"})
        self.assertEqual({h["n"] for h in self.tree["c"]}, {"geralt", "yennefer"})   # ciri's disks are geralt's bytes
        self.assertEqual(self.tree["s"], (9 + 31 + 7 + 8 + 1 + 180 + 13) * G)

    def test_children_add_up_outside_guests(self):
        def check(n):
            if n.get("c"):
                if not n.get("inner"):
                    self.assertAlmostEqual(sum(c["s"] for c in n["c"]), n["s"], delta=st.SHOW_MIN, msg=n["n"])
                for c in n["c"]:
                    check(c)
        check(self.tree)

    def test_vm_disk_counts_stored_bytes_and_shows_inside(self):
        data = at(self.tree, "geralt", "silver", "ciri (VM 150)", "/data")
        self.assertEqual((data["s"], data["cap"], data["inner"]), (20 * G, 128 * G, 1))
        self.assertIn("30.0 GiB", data["note"])
        self.assertEqual({c["n"] for c in data["c"]}, {"stacks", "Container images", "Build cache", "Not itemised"})
        self.assertEqual(at(data, "Container images")["inner"], 1)      # 15 + 9 > 20: shared layers

    def test_thin_volume_uses_its_real_share(self):
        self.assertEqual(at(self.tree, "yennefer", "yennefer boot", "Guest disks", "old (202)")["s"], G)

    def test_opaque_folder_gets_the_unwalked_space(self):
        self.assertEqual(at(self.tree, "yennefer", "backup", "backup", "PBS chunks (deduplicated)")["s"], 178 * G)

    def test_unknown_disk_still_shows(self):
        s = scans()
        s["yennefer"]["disks"].append(disk("sdz", 50 * G))
        self.assertEqual(at(st.build_tree(s), "yennefer", "sdz")["s"], 0)

    def test_disk_takes_its_main_category(self):
        self.assertEqual({x["n"]: x["cat"] for h in self.tree["c"] for x in h["c"]},
                         {"meteorite": "lib", "silver": "guest", "yennefer boot": "sys", "backup": "bak", "drive B": "lib"})

    def test_sibling_names_are_unique(self):
        n = st.node("x", 3, [st.node("a", 1), st.node("a", 2)])
        self.assertEqual({c["n"] for c in n["c"]}, {"a", "a (2)"})


class Findings(unittest.TestCase):
    def test_all_rules(self):
        s = scans()
        tree = st.build_tree(s)
        got = {x["title"]: x for x in st.findings(s, tree)}
        self.assertEqual(set(got), {"Second copy of library/tv/Show One on geralt", "Unused disk: manga (scsi4)", "Stopped container: old (202)",
                                    "Leftover disk: guest 999", "/mnt/backup on yennefer is 90% full", "Unused container images on ciri"})
        dup = got["Second copy of library/tv/Show One on geralt"]
        self.assertIn("2 of its 3 large files", dup["text"])
        self.assertIn("1 is not (3.0 GiB)", dup["text"])
        for x in got.values():                    # every link leads somewhere
            at(tree, *x["path"])


class History(unittest.TestCase):
    def point(self, when, fresh=("geralt", "yennefer", "ciri")):
        return st.history_point(st.build_tree(scans()), when, list(fresh))

    def test_point(self):
        p = self.point("2026-12-25T04:30:00+05:30")
        self.assertEqual(p["total"], sum(p["disks"].values()))
        self.assertEqual(sum(p["cats"].values()), p["total"])
        self.assertIn("geralt\tmeteorite\tmedia\tlibrary\ttv", p["dirs"])
        self.assertFalse(any(k.endswith(".mkv") for k in p["dirs"]))

    def test_failed_host_is_left_out(self):
        p = self.point("2026-12-25T04:30:00+05:30", ["geralt", "ciri"])
        self.assertNotIn("total", p)
        self.assertFalse(any(k.startswith("yennefer") for k in [*p["disks"], *p["dirs"]]))
        p = self.point("2026-12-25T04:30:00+05:30", ["geralt", "yennefer"])
        self.assertIn("total", p)                 # ciri stores nothing of its own
        self.assertFalse(any("(VM " in k for k in p["dirs"]))

    def test_thinning(self):
        from datetime import datetime, timedelta
        from dash.util import IST, iso
        h, t0 = {}, datetime(2024, 1, 1, 4, 30, tzinfo=IST)
        for i in range(800):
            for hour in (0, 10):
                h = st.add_point(h, {"t": iso(t0 + timedelta(days=i, hours=hour)), "dirs": {"a": 1}, "total": i})
        pts = h["points"]
        self.assertLess(len(pts), 730 + 10)
        self.assertEqual([p["total"] for p in pts[-4:]], [798, 798, 799, 799])     # last week: every scan
        self.assertEqual(len({p["t"][:10] for p in pts[:-20]}), len(pts[:-20]))     # before: one a day
        self.assertTrue(80 < sum("dirs" in p for p in pts) < 120)

    def test_same_round_is_not_added_twice(self):
        h = st.add_point(st.add_point({}, {"t": "2026-12-25T04:30:00+05:30", "total": 1}), {"t": "2026-12-25T04:30:00+05:30", "total": 2})
        self.assertEqual([p["total"] for p in h["points"]], [2])


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = types.SimpleNamespace(results_dir=self.tmp.name, out_dir=self.tmp.name)
        for h, s in scans().items():
            self.put(f"storage-scan-{h}.json", s)

    def put(self, name, data):
        with open(os.path.join(self.tmp.name, name), "w") as fh:
            json.dump(data, fh)

    def get(self, name):
        return st.load(os.path.join(self.tmp.name, name))

    def status(self, when, bad=()):
        self.put("storage-status.json", {"updated": when, "hosts": {h: {"ok": h not in bad, "error": "timed out" if h in bad else None} for h in st.HOSTS}})

    def test_rebuilds_once_per_round_and_survives_restart(self):
        mem = {}
        self.status("2026-12-25T00:00:00Z")
        out = st.collect_storage(self.cfg, mem)
        self.assertEqual(out["used"], self.get("storage.json")["tree"]["s"])
        os.unlink(os.path.join(self.tmp.name, "storage.json"))
        st.collect_storage(self.cfg, mem)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "storage.json")))   # nothing new: no rewrite
        st.collect_storage(self.cfg, {})                                                # collector restarted
        self.assertEqual(len(self.get("storage-history.json")["points"]), 1)
        self.status("2026-12-25T01:00:00Z")
        st.collect_storage(self.cfg, mem)
        self.assertEqual(len(self.get("storage-history.json")["points"]), 2)

    def test_failed_host_keeps_old_figures_and_is_reported(self):
        self.status("2026-12-25T00:00:00Z", bad=["yennefer"])
        with self.assertRaisesRegex(RuntimeError, "yennefer: timed out"):
            st.collect_storage(self.cfg, {})
        page = self.get("storage.json")
        self.assertFalse(page["hosts"]["yennefer"]["ok"])
        self.assertEqual({h["n"] for h in page["tree"]["c"]}, {"geralt", "yennefer"})

    def test_damaged_history_is_never_overwritten(self):
        self.status("2026-12-25T00:00:00Z")
        path = os.path.join(self.tmp.name, "storage-history.json")
        with open(path, "w") as fh:
            fh.write("{broken")
        with self.assertRaises(ValueError):
            st.collect_storage(self.cfg, {})
        with open(path) as fh:
            self.assertEqual(fh.read(), "{broken")


class Scanner(unittest.TestCase):
    """The host script's walk, on a real temporary folder."""

    def test_walk(self):
        import importlib.util
        path = os.path.join(ROOT, "../../../../../scripts/ops/storage-scan.py")
        spec = importlib.util.spec_from_file_location("scan", path)
        scan = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(scan)
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(f"{t}/lib/a")
            os.makedirs(f"{t}/skip")
            for name, mb in (("lib/a/big.mkv", 60), ("lib/a/small.srt", 1), ("skip/x", 60)):
                with open(f"{t}/{name}", "wb") as fh:
                    fh.write(b"x" * mb * M)
            os.link(f"{t}/lib/a/big.mkv", f"{t}/lib/again.mkv")
            os.symlink("/", f"{t}/lib/root")
            scan.OPAQUE = {f"{t}/skip"}
            w = scan.walk(t)
        self.assertEqual(w["opaque"], [f"{t}/skip"])
        self.assertTrue(61 * M <= w["tree"]["s"] < 62 * M, w["tree"]["s"])     # hard link once, symlink not followed
        text = json.dumps(w)
        self.assertEqual(text.count(".mkv"), 1)
        self.assertNotIn("small.srt", text)


if __name__ == "__main__":
    unittest.main()

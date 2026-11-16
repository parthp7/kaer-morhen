"""Normalisers against recorded (sanitised) responses — proposal 014 §7.

Run from the collector directory, no network, stdlib only:
    python3 -m unittest discover -s tests -v

When an app changes its API: record the new response into tests/fixtures/,
make the test fail, fix the normaliser in dash/sources.py, run again.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest

from dash import sources as S
from dash.http import TLS, normalise_fingerprint
from dash.config import ConfigError, from_env
from dash.runner import State, check, run_source, write_json
from dash.util import SchemaError, level, worst

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def load(name):
    with open(os.path.join(FIX, name)) as f:
        return json.load(f) if name.endswith(".json") else f.read()


class PveTest(unittest.TestCase):
    def test_node(self):
        v = S.norm_pve(load("pve-status.json"), load("pve-resources.json"), "geralt")
        self.assertEqual(v["cpu_pct"], 9.2)
        self.assertEqual(v["mem_pct"], 87.2)
        self.assertEqual(v["disk_pct"], 19.6)
        self.assertEqual(v["levels"], {"cpu": "good", "mem": "warn", "disk": "good"})
        self.assertEqual(v["level"], "warn")
        self.assertEqual(v["vms"], {"running": 1, "total": 1})
        self.assertEqual(v["lxc"], {"running": 3, "total": 3})
        self.assertEqual(v["uptime_s"], 906139)
        self.assertEqual(v["version"], "9.2.24")

    def test_api_change_is_named(self):
        raw = load("pve-status.json")
        del raw["data"]["memory"]
        with self.assertRaisesRegex(SchemaError, "missing data.memory|missing memory"):
            S.norm_pve(raw, load("pve-resources.json"), "geralt")

    def test_stopped_guest_counts(self):
        res = load("pve-resources.json")
        res["data"][0]["status"] = "stopped"
        v = S.norm_pve(load("pve-status.json"), res, "geralt")
        self.assertEqual(v["lxc"], {"running": 2, "total": 3})


class CiriTest(unittest.TestCase):
    def test_cpu_between_samples(self):
        prev = S.parse_cpu_line(load("proc-stat"))
        # 1000 more jiffies, 250 of them busy (user)
        f = load("proc-stat").splitlines()[0].split()
        f[1] = str(int(f[1]) + 250)
        f[4] = str(int(f[4]) + 750)
        cur = S.parse_cpu_line(" ".join(f))
        self.assertEqual(S.cpu_pct_between(prev, cur), 25.0)
        self.assertIsNone(S.cpu_pct_between(cur, cur))

    def test_meminfo(self):
        used, total = S.parse_meminfo(load("proc-meminfo"))
        self.assertEqual(total, 24534924 * 1024)
        self.assertEqual(used, (24534924 - 16894436) * 1024)
        with self.assertRaises(SchemaError):
            S.parse_meminfo("MemTotal: 1 kB\n")

    def test_disk_like_df(self):
        # 100 blocks, 40 free of which 30 available to users: df says 60/(60+30)
        used, size, p = S.disk_usage(100, 40, 30, 4096)
        self.assertEqual((used, size, p), (60 * 4096, 100 * 4096, 66.7))

    def test_card(self):
        v = S.norm_ciri(31.0, (19 * 2**30, 23 * 2**30), 906115.91,
                        [("/data", (63, 100, 63.0)), ("/mnt/torrents", (92, 100, 92.0))])
        self.assertEqual(v["mem_pct"], 82.6)
        self.assertEqual(v["levels"]["mem"], "warn")
        self.assertEqual(v["disks"][1]["level"], "bad")
        self.assertEqual(v["level"], "bad")


class PbsTest(unittest.TestCase):
    def test_datastore(self):
        v = S.norm_pbs_datastore(load("pbs-datastore.json"))
        self.assertEqual(v["store"], "vault")
        self.assertEqual(v["pct"], 18.0)
        self.assertEqual(v["level"], "good")

    def test_backups(self):
        v = S.norm_pbs_backups(load("pbs-tasks.json"), 1794852239 + 3600)
        self.assertEqual(v["backups_24h"], 6)
        self.assertEqual(v["failed_24h"], 0)
        self.assertEqual(v["last_status"], "OK")
        self.assertEqual(v["last_backup"], "2026-11-16T23:33:59+05:30")
        self.assertEqual(v["level"], "good")

    def test_backup_failure_and_absence(self):
        raw = load("pbs-tasks.json")
        raw["data"][3]["status"] = "backup failed: connection reset"
        self.assertEqual(S.norm_pbs_backups(raw, 0)["level"], "bad")
        none = {"data": [t for t in load("pbs-tasks.json")["data"] if t["worker_type"] != "backup"]}
        v = S.norm_pbs_backups(none, 0)
        self.assertEqual((v["level"], v["last_backup"]), ("warn", None))
        raw = load("pbs-tasks.json")
        raw["data"][4]["status"] = "WARNINGS: 1"
        v = S.norm_pbs_backups(raw, 0)
        self.assertEqual((v["level"], v["failed_24h"], v["warnings_24h"]), ("warn", 0, 1))


class KumaTest(unittest.TestCase):
    def test_all_up(self):
        v = S.norm_kuma(load("kuma-statuspage.json"), load("kuma-heartbeat.json"))
        self.assertEqual((v["total"], v["up"], v["down"]), (6, 6, 0))
        self.assertEqual(v["level"], "good")

    def test_one_down_by_name(self):
        beats = load("kuma-heartbeat.json")
        beats["heartbeatList"]["7"][-1]["status"] = 0
        v = S.norm_kuma(load("kuma-statuspage.json"), beats)
        self.assertEqual((v["up"], v["down"], v["down_names"]), (5, 1, ["monitor-7"]))
        self.assertEqual(v["level"], "bad")

    def test_monitor_without_beats_is_unknown(self):
        beats = load("kuma-heartbeat.json")
        del beats["heartbeatList"]["7"]
        self.assertEqual(S.norm_kuma(load("kuma-statuspage.json"), beats)["unknown"], 1)


class PiholeTest(unittest.TestCase):
    def test_summary(self):
        v = S.norm_pihole(load("pihole-summary.json"))
        self.assertEqual(v, {"queries": 67968, "blocked": 4794, "pct_blocked": 7.1,
                             "gravity": 76105, "level": "good"})


class FilesTest(unittest.TestCase):
    def test_media_share(self):
        v = S.norm_media_share(load("results-media-df.json"))
        self.assertEqual((v["state"], v["pct"], v["level"]), ("ok", 91.0, "bad"))
        self.assertEqual(v["_updated"], "2026-11-17T01:25:00+05:30")

    def test_media_share_down(self):
        v = S.norm_media_share({"state": "unreachable", "updated": "2026-11-16T19:55:00Z"})
        self.assertEqual(v["level"], "bad")
        self.assertNotIn("pct", v)

    def test_updates(self):
        v = S.norm_updates(load("results-updates.json"))
        self.assertEqual(v["pending_total"], 161)
        self.assertEqual(v["level"], "warn")
        self.assertEqual(v["failed_hosts"], [])

    def test_qbit_move(self):
        v = S.norm_qbit_move(load("results-qbit-move.json"))
        self.assertEqual((v["moving"], v["current"]), (0, "idle"))

    def test_olivetin_error_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            write_json(os.path.join(d, "media-df.json"), {"error": True, "word": "media-df"})
            cfg = type("C", (), {"results_dir": d})()
            with self.assertRaises(RuntimeError):
                S.collect_file("media-df", S.norm_media_share)(cfg, {})


class DockerTest(unittest.TestCase):
    def test_states(self):
        v = S.norm_docker(load("docker-containers.json"))
        self.assertEqual((v["running"], v["total"], v["unhealthy"]), (41, 41, []))
        self.assertEqual(v["containers"]["jellyfin"], {"state": "running", "health": "healthy"})
        self.assertEqual(v["containers"]["suwayomi"], {"state": "running", "health": None})

    def test_unhealthy_and_starting(self):
        raw = copy.deepcopy(load("docker-containers.json"))
        raw[0]["Status"] = "Up 2 minutes (unhealthy)"
        raw[1]["Status"] = "Up 3 seconds (health: starting)"
        v = S.norm_docker(raw)
        self.assertEqual(v["unhealthy"], [raw[0]["Names"][0].lstrip("/")])
        self.assertEqual(v["containers"][raw[1]["Names"][0].lstrip("/")]["health"], "starting")
        self.assertEqual(v["level"], "warn")


class HelpersTest(unittest.TestCase):
    def test_levels(self):
        self.assertEqual([level("cpu", x) for x in (69.9, 70, 85)], ["good", "warn", "bad"])
        self.assertEqual(worst("good", "bad", "warn"), "bad")

    def test_fingerprint_forms(self):
        want = "ab" * 32
        for form in ("AB:" * 31 + "AB", "sha256 Fingerprint=" + "AB:" * 31 + "AB", want):
            self.assertEqual(normalise_fingerprint(form), want)

    def test_lab_ca_context_is_not_x509_strict(self):
        # geralt's PVE root CA has no keyUsage; Python 3.13+ strict mode rejects it
        # (as-built 2026-11-17). Chain + hostname checks must stay on.
        import ssl
        from dash.http import _context
        ctx = _context(TLS(cafile=os.path.join(FIX, "ca-no-keyusage.pem")))
        self.assertFalse(ctx.verify_flags & getattr(ssl, "VERIFY_X509_STRICT", 0))
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_config_lists_every_missing_var(self):
        with self.assertRaises(ConfigError) as cm:
            from_env({"LAN_PREFIX": "10.0.0"})
        for name in ("PVE_HOMEPAGE_TOKEN", "PBS_HOMEPAGE_TOKEN", "PBS_CERT_SHA256", "PIHOLE_APP_PASSWORD"):
            self.assertIn(name, str(cm.exception))

    def test_config_builds_urls_from_prefix(self):
        env = {"LAN_PREFIX": "10.0.0", "PVE_HOMEPAGE_TOKEN": "a", "PVE_HOMEPAGE_TOKEN_YENNEFER": "b",
               "PBS_HOMEPAGE_TOKEN": "c", "PBS_CERT_SHA256": "d", "PIHOLE_APP_PASSWORD": "e"}
        cfg = from_env(env)
        self.assertEqual([n.url for n in cfg.pve_nodes], ["https://10.0.0.21:8006", "https://10.0.0.22:8006"])
        self.assertEqual(cfg.pve_nodes[1].token, "homepage@pve!dashboard=b")
        self.assertEqual(cfg.pbs_token, "homepage@pbs!dashboard:c")
        self.assertEqual(cfg.pbs_tls, TLS(pin_sha256="d"))


class RunnerTest(unittest.TestCase):
    def test_failure_keeps_last_good_values(self):
        calls = {"n": 0}

        def flaky(cfg, mem):
            calls["n"] += 1
            if calls["n"] > 1:
                raise ConnectionRefusedError("connection refused")
            return {"x": 1, "level": "good"}

        src = S.Source("flaky", "perf", 15, flaky)
        st = State([src])
        run_source(None, st, src)
        good = st.entries["flaky"]
        run_source(None, st, src)
        bad = st.entries["flaky"]
        self.assertTrue(good["ok"])
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["values"], {"x": 1, "level": "good"})
        self.assertEqual(bad["updated"], good["updated"])
        self.assertEqual(bad["error"], "ConnectionRefusedError: connection refused")
        self.assertEqual(bad["stale_after"], 45)

    def test_file_timestamp_drives_updated(self):
        src = S.Source("f", "health", 30, lambda c, m: {"a": 1, "_updated": "2026-11-17T01:25:00+05:30"})
        st = State([src])
        run_source(None, st, src)
        self.assertEqual(st.entries["f"]["updated"], "2026-11-17T01:25:00+05:30")
        self.assertNotIn("_updated", st.entries["f"]["values"])

    def test_snapshot_and_atomic_write(self):
        a = S.Source("a", "perf", 15, lambda c, m: {"v": 1})
        b = S.Source("b", "health", 15, lambda c, m: {"v": 2})
        st = State([a, b])
        run_source(None, st, a)
        run_source(None, st, b)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "perf.json")
            write_json(p, st.snapshot("perf"))
            with open(p) as f:
                data = json.load(f)
            self.assertEqual(list(data["sources"]), ["a"])
            self.assertEqual([f for f in os.listdir(d)], ["perf.json"])
            self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o644")

    def test_check_reports_and_exits_nonzero(self):
        import io
        ok = S.Source("good", "perf", 15, lambda c, m: {"n": 3})
        bad = S.Source("bad", "perf", 15, lambda c, m: (_ for _ in ()).throw(SchemaError("missing queries.total")))
        buf = io.StringIO()
        rc = check(None, [ok, bad], out=buf)
        self.assertEqual(rc, 1)
        self.assertIn("ok    good", buf.getvalue())
        self.assertIn("FAIL  bad            SchemaError: missing queries.total", buf.getvalue())
        self.assertIn("1/2 sources ok", buf.getvalue())


if __name__ == "__main__":
    unittest.main()

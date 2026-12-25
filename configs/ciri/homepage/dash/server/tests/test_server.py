"""dash-web over real HTTP on a random local port. No network beyond localhost."""
import contextlib
import gzip
import http.client
import io
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "web")
PASSWORD = "pä$$ & word=1"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = os.path.join(self.tmp.name, "public")
        os.makedirs(os.path.join(root, "data"))
        os.makedirs(os.path.join(root, "fonts"))
        with open(os.path.join(WEB, "login.html"), "rb") as f:
            self.put("public/login.html", f.read())
        for name, body in {"index.html": b"HOME", "storage.html": b"STORAGE", "app.js": b"js", "app.css": b"css",
                           "login.css": b"css", "theme.js": b"js", "fonts/inter-latin.woff2": b"font",
                           "data/perf.json": b'{"a": "' + b"x" * 5000 + b'"}', ".hidden.json": b"no",
                           "notes.bak": b"no"}.items():
            self.put("public/" + name, body)
        self.put("outside.json", b"SECRET")
        self.srv = server.build(root, 0, server.make_login("ciri", PASSWORD, 1000))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        quiet = contextlib.redirect_stdout(io.StringIO())
        self.log = quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def put(self, name, body):
        with open(os.path.join(self.tmp.name, name), "wb") as f:
            f.write(body)

    def req(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=5)
        try:
            c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
            r = c.getresponse()
            r.body = r.read()
            return r
        finally:
            c.close()

    def login(self, user="ciri", password=PASSWORD, path="/login", **headers):
        return self.req("POST", path, urlencode({"username": user, "password": password}), **headers)

    def session(self):
        return self.login().getheader("Set-Cookie").split(";")[0]

    def test_nothing_private_without_a_session(self):
        for path in ("/data/perf.json", "/app.js", "/data/", "/nope.json", "/%64ata/perf.json",
                     "/fonts/../data/perf.json", "/fonts/%2e%2e/data/perf.json", "//data/perf.json"):
            for method in ("GET", "HEAD"):
                r = self.req(method, path)
                self.assertEqual(r.status, 401, path)
                self.assertIsNone(r.getheader("WWW-Authenticate"), "that header is the popup")
        for path in ("/", "/index.html", "/storage.html", "/login.html"):
            r = self.req("GET", path)
            self.assertEqual((r.status, r.body), (303, b""), path)
        self.assertEqual(self.req("GET", "/storage.html").getheader("Location"), "/login?next=/storage.html")

    def test_open_paths(self):
        for path in ("/health", "/login", "/login.css?v=1", "/app.css", "/theme.js", "/fonts/inter-latin.woff2"):
            self.assertEqual(self.req("GET", path).status, 200, path)

    def test_login_form_is_fillable(self):
        body = self.req("GET", "/login").body
        for part in (b'type="password"', b'autocomplete="current-password"', b'autocomplete="username"'):
            self.assertIn(part, body)

    def test_login_sets_a_14_day_cookie(self):
        r = self.login()
        self.assertEqual((r.status, r.getheader("Location")), (303, "/"))
        c = r.getheader("Set-Cookie")
        self.assertTrue(c.startswith("__Host-dash="))
        for part in ("Max-Age=1209600", "Path=/", "Secure", "HttpOnly", "SameSite=Lax"):
            self.assertIn(part, c)
        cookie = c.split(";")[0]
        self.assertEqual(self.req("GET", "/", Cookie=cookie).body, b"HOME")
        self.assertEqual(self.req("GET", "/data/perf.json", Cookie=cookie).status, 200)
        self.assertEqual(self.req("GET", "/login", Cookie=cookie).status, 303)

    def test_wrong_login(self):
        for user, pw in (("ciri", "nope"), ("geralt", PASSWORD), ("", ""), ("ciri", "")):
            r = self.login(user, pw)
            self.assertEqual(r.status, 401)
            self.assertIsNone(r.getheader("Set-Cookie"))
            self.assertIsNone(r.getheader("WWW-Authenticate"))
            self.assertIn(b"Wrong username or password", r.body)
        self.assertNotIn("nope", self.log.getvalue())

    def test_lockout_and_recovery(self):
        cookie = self.session()
        for _ in range(server.MAX_FAILURES):
            self.assertEqual(self.login(password="x").status, 401)
        self.assertEqual(self.login().status, 429)
        self.assertEqual(self.req("GET", "/", Cookie=cookie).status, 200, "existing sessions keep working")
        later = server.time.monotonic() + server.FAILURE_WINDOW + 1
        with mock.patch.object(server.time, "monotonic", return_value=later):
            self.assertEqual(self.login().status, 303)

    def test_session_expiry_and_tampering(self):
        cookie = self.session()
        now = server.time.time()
        for age, status in ((server.SESSION_SECONDS - 60, 200), (server.SESSION_SECONDS + 1, 401)):
            with mock.patch.object(server.time, "time", return_value=now + age):
                self.assertEqual(self.req("GET", "/data/perf.json", Cookie=cookie).status, status)
        name, token = cookie.split("=")
        expiry, sig = token.split(".")
        for bad in (f"{int(expiry) + 1}.{sig}", f"{expiry}.{'0' * 64}", expiry, "", "x.y"):
            self.assertEqual(self.req("GET", "/data/perf.json", Cookie=f"{name}={bad}").status, 401, bad)

    def test_new_password_line_ends_sessions(self):
        cookie = self.session()
        self.srv.auth = server.Auth(server.make_login("ciri", PASSWORD, 1000))
        self.assertEqual(self.req("GET", "/data/perf.json", Cookie=cookie).status, 401)

    def test_next_stays_on_this_site(self):
        self.assertEqual(self.login(path="/login?next=/storage.html").getheader("Location"), "/storage.html")
        for bad in ("https://evil.example", "//evil.example", "/\\evil.example", "/login", "/login.html",
                    "/a%0d%0aSet-Cookie:x", "javascript:alert(1)"):
            self.assertEqual(self.login(path="/login?next=" + bad).getheader("Location"), "/", bad)

    def test_logout(self):
        r = self.req("POST", "/logout")
        self.assertEqual((r.status, r.getheader("Location")), (303, "/login"))
        self.assertIn("Max-Age=0", r.getheader("Set-Cookie"))

    def test_bad_posts(self):
        self.assertEqual(self.login(Sec_Fetch_Site="cross-site").status, 403)
        self.assertEqual(self.login(Sec_Fetch_Site="same-origin").status, 303)
        self.assertEqual(self.req("POST", "/data/perf.json").status, 404)
        self.assertEqual(self.req("POST", "/login", "a", Content_Length="99999").status, 413)

    def test_files_stay_inside_the_root(self):
        cookie = self.session()
        os.symlink(os.path.join(self.tmp.name, "outside.json"), os.path.join(self.srv.root, "link.json"))
        for path in ("/../outside.json", "/%2e%2e/outside.json", "/link.json", "/.hidden.json", "/notes.bak",
                     "/data", "/x%00.json"):
            r = self.req("GET", path, Cookie=cookie)
            self.assertEqual((r.status, r.body), (404, b"not found\n"), path)

    def test_gzip_and_revalidation(self):
        cookie = self.session()
        r = self.req("GET", "/data/perf.json", Cookie=cookie, Accept_Encoding="gzip")
        self.assertEqual(r.getheader("Content-Encoding"), "gzip")
        self.assertEqual(len(gzip.decompress(r.body)), 5009)
        tag = r.getheader("ETag")
        self.assertEqual(self.req("GET", "/data/perf.json", Cookie=cookie, If_None_Match=tag).status, 304)
        self.assertEqual(self.req("GET", "/data/perf.json", If_None_Match=tag).status, 401)

    def test_malformed_login_line_is_refused_without_echoing_it(self):
        for bad in ("", "ciri", "ciri:$2y$10$abc", "ciri:pbkdf2:1000:zz:zz", "ciri:pbkdf2:0:" + "a" * 32 + ":" + "b" * 64):
            with self.assertRaises(ValueError) as e:
                server.Auth(bad)
            self.assertIn("DASH_LOGIN is malformed", str(e.exception))


if __name__ == "__main__":
    unittest.main()

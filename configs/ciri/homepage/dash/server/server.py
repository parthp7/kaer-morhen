#!/usr/bin/env python3
"""dash-web: serves the dashboard behind a login page (proposal 014 §6).

Purpose  A real HTML form instead of the HTTP basic-auth popup, so password
         managers recognise the site and fill it. Standard library only.
Usage    python3 server.py            serve
         python3 server.py hash USER  prompt for a password, print the .env line
Env      DASH_LOGIN  required, "user:pbkdf2:<iterations>:<salt hex>:<hash hex>"
         DASH_ROOT   folder to serve (default /public)
         DASH_PORT   port to listen on (default 8080)

The session is a signed cookie holding only its expiry; nothing is stored on the
server, so restarts don't log anyone out. The signing key is derived from the
password hash: changing the password (or re-hashing the same one) ends every
session. Log out clears the cookie on that device only.
"""
import getpass
import gzip
import hashlib
import hmac
import os
import re
import sys
import threading
import time
from collections import deque
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit

SESSION_SECONDS = 14 * 24 * 3600     # fixed, counted from the login
COOKIE = "__Host-dash"               # __Host-: browsers insist on Secure, Path=/, no Domain
ITERATIONS = 600_000
MAX_FORM = 4096
# Wrong passwords allowed per window, for everyone together. Not per address: the
# bare port makes X-Forwarded-For forgeable. Existing sessions are unaffected.
MAX_FAILURES = 10
FAILURE_WINDOW = 300

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}
# What the login page itself needs. Everything else requires a session.
PUBLIC = re.compile(r"/(login\.css|app\.css|theme\.js|fonts/[a-z0-9-]+\.woff2)")
PAGE = re.compile(r"/([A-Za-z0-9_-]+\.html)?")
ERROR_SLOT = b"<!--error-->"

HEADERS = {
    # Revalidate every load, so a deploy shows at once.
    "Cache-Control": "no-cache",
    # Same-origin only: no CDN, no inline script or style. form-action is for the
    # login and logout forms.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


def derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8", "replace"), salt, iterations)


def make_login(user: str, password: str, iterations: int = ITERATIONS) -> str:
    """The DASH_LOGIN value. No `$` in it, so .env needs no quoting."""
    if not re.fullmatch(r"[A-Za-z0-9._@-]+", user):
        raise ValueError("user name: letters, digits and . _ @ - only")
    if not password:
        raise ValueError("empty password")
    salt = os.urandom(16)
    return f"{user}:pbkdf2:{iterations}:{salt.hex()}:{derive(password, salt, iterations).hex()}"


class Auth:
    def __init__(self, login: str):
        try:
            self.user, scheme, iterations, salt, digest = login.strip().split(":")
            self.iterations, self.salt, self.digest = int(iterations), bytes.fromhex(salt), bytes.fromhex(digest)
            if not (self.user and scheme == "pbkdf2" and self.iterations > 0
                    and len(self.salt) >= 16 and len(self.digest) == 32):
                raise ValueError
        except ValueError:
            # never echo the value: it holds the hash
            raise ValueError("DASH_LOGIN is malformed; generate it with: python3 server.py hash USER") from None
        self.key = hmac.new(self.digest, b"dash-session-v1", hashlib.sha256).digest()
        self.failures = deque()
        self.lock = threading.Lock()

    def check(self, user: str, password: str) -> str:
        """'ok', 'wrong' or 'locked'. One at a time, so guesses can't pile up."""
        with self.lock:
            now = time.monotonic()
            while self.failures and now - self.failures[0] > FAILURE_WINDOW:
                self.failures.popleft()
            if len(self.failures) >= MAX_FAILURES:
                return "locked"
            # always hash, so a wrong user name takes as long as a wrong password
            pw_ok = hmac.compare_digest(derive(password, self.salt, self.iterations), self.digest)
            user_ok = hmac.compare_digest(user.encode("utf-8", "replace"), self.user.encode())
            if pw_ok and user_ok:
                self.failures.clear()
                return "ok"
            self.failures.append(now)
            return "wrong"

    def _sign(self, expiry: str) -> str:
        return hmac.new(self.key, expiry.encode(), hashlib.sha256).hexdigest()

    def issue(self) -> str:
        expiry = str(int(time.time()) + SESSION_SECONDS)
        return f"{expiry}.{self._sign(expiry)}"

    def valid(self, token: str) -> bool:
        m = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", token)
        return bool(m) and hmac.compare_digest(self._sign(m[1]), m[2]) and time.time() < int(m[1])


def safe_next(value: str) -> str:
    """Only one of our own pages; anything else (other sites included) → home."""
    return value if PAGE.fullmatch(value) and value != "/login.html" else "/"


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.0 (the default): one request per connection, so Caddy can never
    # reuse a connection this side is about to close.
    timeout = 15
    server_version = "dash"
    sys_version = ""

    # ---- replies ----

    def reply(self, status: int, body: bytes = b"", ctype: str = "text/plain; charset=utf-8", **extra):
        self.send_response(status)
        for k, v in HEADERS.items():
            self.send_header(k, v)
        for k, v in extra.items():
            self.send_header(k.replace("_", "-"), v)
        if status != 304:
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(body)

    def redirect(self, to: str, **extra):
        self.reply(303, Location=to, **extra)

    def cookie(self, value: str, max_age: int) -> str:
        return f"{COOKIE}={value}; Max-Age={max_age}; Path=/; Secure; HttpOnly; SameSite=Lax"

    def login_page(self, status: int = 200, error: str = "", **extra):
        with open(os.path.join(self.server.root, "login.html"), "rb") as f:
            page = f.read()
        if error:
            page = page.replace(ERROR_SLOT, f'<p class="login-error" role="alert">{error}</p>'.encode())
        self.reply(status, page, TYPES[".html"], **extra)

    def serve_file(self, path: str):
        root = self.server.root
        full = os.path.realpath(os.path.join(root, path.lstrip("/") or "index.html"))
        ctype = TYPES.get(os.path.splitext(full)[1])
        inside = full.startswith(root + os.sep)
        hidden = any(p.startswith(".") for p in path.split("/"))
        if not inside or hidden or ctype is None or not os.path.isfile(full):
            return self.reply(404, b"not found\n")
        with open(full, "rb") as f:
            st = os.fstat(f.fileno())
            etag = f'W/"{st.st_mtime_ns:x}-{st.st_size:x}"'
            if self.headers.get("If-None-Match") == etag:
                return self.reply(304, ETag=etag)
            body = f.read()
        extra = {"ETag": etag, "Vary": "Accept-Encoding"}
        if ctype != TYPES[".woff2"] and len(body) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 5)
            extra["Content_Encoding"] = "gzip"
        self.reply(200, body, ctype, **extra)

    # ---- requests ----

    def signed_in(self) -> bool:
        try:
            morsel = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return False
        return morsel is not None and self.server.auth.valid(morsel.value)

    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/health":                       # open: Kuma holds no password
            return self.reply(200, b"OK\n")
        if path == "/login":
            nxt = safe_next(parse_qs(url.query).get("next", ["/"])[0])
            return self.redirect(nxt) if self.signed_in() else self.login_page()
        if "\0" in path:
            return self.reply(404, b"not found\n")
        if PUBLIC.fullmatch(path) or self.signed_in():
            return self.serve_file(path)
        if PAGE.fullmatch(path):
            return self.redirect("/login" if path == "/" else "/login?next=" + quote(path))
        # data and scripts: a plain 401. No WWW-Authenticate: that is the popup.
        self.reply(401, b"login required\n")

    do_HEAD = do_GET

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path not in ("/login", "/logout"):
            return self.reply(404, b"not found\n")
        # Another site can't submit our forms. (Origin is no use here: it is
        # "null" under our no-referrer policy.)
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            return self.reply(403, b"cross-site request refused\n")
        if url.path == "/logout":
            return self.redirect("/login", Set_Cookie=self.cookie("", 0))

        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,6}", length) or int(length) > MAX_FORM:
            return self.reply(413, b"bad form\n")
        form = parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace"), keep_blank_values=True)
        result = self.server.auth.check(form.get("username", [""])[0], form.get("password", [""])[0])
        # %r: the forwarded address is client input. Never log what was typed.
        print(f"login {result} from {self.client_address[0]} "
              f"forwarded-for {self.headers.get('X-Forwarded-For', '')[:80]!r}", flush=True)
        if result == "ok":
            nxt = safe_next(parse_qs(url.query).get("next", ["/"])[0])
            return self.redirect(nxt, Set_Cookie=self.cookie(self.server.auth.issue(), SESSION_SECONDS))
        if result == "locked":
            return self.login_page(429, "Too many wrong passwords. Try again in a few minutes.",
                                   Retry_After=str(FAILURE_WINDOW))
        self.login_page(401, "Wrong username or password.")

    def log_request(self, code="-", size="-"):
        pass                                        # the page polls every 15 s


def build(root: str, port: int, login: str) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("", port), Handler)
    server.daemon_threads = True
    server.root = os.path.realpath(root)
    server.auth = Auth(login)
    return server


def main(argv) -> int:
    if len(argv) == 3 and argv[1] == "hash":
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Again: "):
            print("the two passwords differ", file=sys.stderr)
            return 1
        try:
            print("DASH_LOGIN=" + make_login(argv[2], password))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        port = int(os.environ.get("DASH_PORT", "8080"))
        server = build(os.environ.get("DASH_ROOT", "/public"), port, os.environ.get("DASH_LOGIN", ""))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"dash-web on :{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:                       # docker stop (STOPSIGNAL SIGINT)
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

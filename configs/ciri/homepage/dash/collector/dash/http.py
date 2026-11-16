"""Minimal HTTP client on http.client, with the two TLS modes the lab needs.

- CA mode (PVE): verify the chain against the node's own root CA and check the
  hostname. Connecting by IP works because PVE puts the LAN IP in the SAN.
- Pin mode (PBS): its self-signed certificate has no IP in the SAN, so accept
  exactly one certificate, identified by its SHA-256 fingerprint, and nothing else.

Error messages carry the method, URL and status only, never headers or bodies,
so a key or password can't end up in the JSON the page shows.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import ssl
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit


class HttpError(Exception):
    def __init__(self, status: int, method: str, url: str):
        super().__init__(f"HTTP {status} on {method} {url}")
        self.status = status


class PinError(Exception):
    pass


@dataclass(frozen=True)
class TLS:
    cafile: Optional[str] = None
    pin_sha256: Optional[str] = None


def normalise_fingerprint(fp: str) -> str:
    """'AB:CD:…' or 'sha256 Fingerprint=AB:CD…' or 'abcd…' → 'abcd…'."""
    fp = fp.split("=", 1)[-1]
    return fp.replace(":", "").replace(" ", "").strip().lower()


def _context(tls: Optional[TLS]) -> ssl.SSLContext:
    if tls and tls.pin_sha256:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # replaced by the exact pin check below
        return ctx
    if tls and tls.cafile:
        ctx = ssl.create_default_context(cafile=tls.cafile)
        # Python 3.13+ sets VERIFY_X509_STRICT by default, which rejects a CA
        # without a keyUsage extension. geralt's PVE root CA (created at install,
        # 2026-07) has none; yennefer's (re-created 2026-11-15) does. Chain and
        # hostname/IP checks stay on — only that RFC 5280 strictness is relaxed,
        # and only for the pinned lab CA file.
        ctx.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
        return ctx
    return ssl.create_default_context()


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes

    def json(self):
        return json.loads(self.body)


def request(method: str, url: str, headers: Optional[dict] = None, body: Optional[bytes] = None,
            tls: Optional[TLS] = None, timeout: float = 10.0) -> Response:
    parts = urlsplit(url)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=timeout, context=_context(tls))
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.connect()
        if tls and tls.pin_sha256:
            der = conn.sock.getpeercert(binary_form=True)
            got = hashlib.sha256(der).hexdigest()
            if got != normalise_fingerprint(tls.pin_sha256):
                raise PinError(f"certificate fingerprint mismatch on {parts.hostname}:{parts.port}")
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        return Response(resp.status, {k.lower(): v for k, v in resp.getheaders()}, data)
    finally:
        conn.close()


def get_json(url: str, headers: Optional[dict] = None, tls: Optional[TLS] = None, timeout: float = 10.0):
    resp = request("GET", url, headers=headers, tls=tls, timeout=timeout)
    if resp.status != 200:
        raise HttpError(resp.status, "GET", url)
    return resp.json()

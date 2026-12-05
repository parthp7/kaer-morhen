"""Configuration from the environment (the stack's .env, via compose).

Addresses follow the lab's VMID = last-octet convention, so only LAN_PREFIX is
needed; every secret is the same read-only key Homepage already holds.
Missing variables fail loudly at startup, all of them listed at once.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .http import TLS


@dataclass(frozen=True)
class PveNode:
    name: str
    url: str
    token: str          # "user@realm!tokenid=secret"
    tls: TLS


@dataclass(frozen=True)
class Config:
    out_dir: str
    results_dir: str
    host_proc: str
    disks: List[Tuple[str, str]]          # (label, path inside the container)
    pve_nodes: List[PveNode]
    pbs_url: str
    pbs_token: str
    pbs_tls: TLS
    kuma_url: str
    kuma_slug: str
    pihole_url: str
    pihole_password: str
    docker_url: str
    kuma_push_url: Optional[str] = None
    timeout: float = 10.0


class ConfigError(Exception):
    pass


def from_env(env=None) -> Config:
    env = os.environ if env is None else env
    missing = []

    def need(name: str) -> str:
        val = env.get(name, "")
        if not val:
            missing.append(name)
        return val

    lan = need("LAN_PREFIX")
    pve_user = env.get("PVE_TOKEN_ID", "homepage@pve!dashboard")
    pbs_user = env.get("PBS_TOKEN_ID", "homepage@pbs!dashboard")
    certs = env.get("DASH_CERTS", "/certs")

    nodes = [
        PveNode("geralt", f"https://{lan}.21:8006",
                f"{pve_user}={need('PVE_HOMEPAGE_TOKEN')}",
                TLS(cafile=f"{certs}/geralt-ca.pem")),
        PveNode("yennefer", f"https://{lan}.22:8006",
                f"{pve_user}={need('PVE_HOMEPAGE_TOKEN_YENNEFER')}",
                TLS(cafile=f"{certs}/yennefer-ca.pem")),
    ]
    cfg = Config(
        out_dir=env.get("DASH_OUT", "/out"),
        results_dir=env.get("DASH_RESULTS", "/results"),
        host_proc=env.get("DASH_HOST_PROC", "/host/proc"),
        disks=[("/data", env.get("DASH_DISK_DATA", "/host/data")),
               ("/mnt/torrents", env.get("DASH_DISK_TORRENTS", "/host/torrents"))],
        pve_nodes=nodes,
        pbs_url=f"https://{lan}.200:8007",
        pbs_token=f"{pbs_user}:{need('PBS_HOMEPAGE_TOKEN')}",
        pbs_tls=TLS(pin_sha256=need("PBS_CERT_SHA256")),
        kuma_url=f"http://{lan}.104:3001",
        kuma_slug=env.get("DASH_KUMA_SLUG", "lab"),
        pihole_url=f"http://{lan}.101",
        pihole_password=need("PIHOLE_APP_PASSWORD"),
        docker_url=env.get("DASH_DOCKER_URL", "http://socket-proxy:2375"),
        kuma_push_url=env.get("DASH_KUMA_PUSH_URL") or None,
        timeout=float(env.get("DASH_TIMEOUT", "10")),
    )
    if missing:
        raise ConfigError("missing environment variables: " + ", ".join(missing))
    return cfg

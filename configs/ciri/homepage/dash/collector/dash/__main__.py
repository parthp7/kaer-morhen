"""Entry point.

  python -m dash run     the collector loop (the container's CMD)
  python -m dash check   every source once, one line each; exit 1 if any fails.
                         Read-only. Part of the weekly maintenance pass (§7):
                         docker compose exec dash-collector python -m dash check
"""

from __future__ import annotations

import sys

from .config import ConfigError, from_env
from .runner import check, run_forever
from .sources import registry


def main(argv) -> int:
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd not in ("run", "check"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        cfg = from_env()
    except ConfigError as exc:
        print(f"config: {exc}", file=sys.stderr)
        return 2
    sources = registry(cfg)
    if cmd == "check":
        return check(cfg, sources)
    run_forever(cfg, sources)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

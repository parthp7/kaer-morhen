"""Small shared helpers: time, schema checks, percentages and threshold levels."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

# The lab runs on IST. Fixed offset, not a zone database: India has no DST,
# and the slim base image has no tzdata.
IST = timezone(timedelta(hours=5, minutes=30))


def now() -> datetime:
    return datetime.now(IST)


def iso(dt: datetime) -> str:
    return dt.astimezone(IST).isoformat(timespec="seconds")


def iso_from_ts(ts: float) -> str:
    return iso(datetime.fromtimestamp(ts, IST))


def parse_iso(text: str) -> datetime:
    """ISO 8601 with a trailing Z (what OliveTin's collectors write) or an offset."""
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


class SchemaError(Exception):
    """An upstream response lacks a field we rely on: the app's API changed."""


def req(data, *path):
    """data[path0][path1]… or SchemaError naming the missing path.

    Normalisers use this for every field they depend on, so an upstream API
    change surfaces as `missing memory.total` instead of a KeyError traceback.
    """
    cur = data
    for i, key in enumerate(path):
        try:
            cur = cur[key]
        except (KeyError, IndexError, TypeError):
            raise SchemaError("missing " + ".".join(str(p) for p in path[: i + 1])) from None
    return cur


def pct(used: float, total: float) -> float:
    return round(100.0 * used / total, 1) if total else 0.0


# (warn at or above, bad at or above) — proposal 014 §4.
THRESHOLDS = {
    "cpu": (70, 85),
    "mem": (80, 90),
    "disk": (75, 90),
    "store": (75, 90),
}


def level(kind: str, value: float) -> str:
    warn, bad = THRESHOLDS[kind]
    if value >= bad:
        return "bad"
    if value >= warn:
        return "warn"
    return "good"


def worst(*levels: str) -> str:
    order = {"good": 0, "warn": 1, "bad": 2}
    return max(levels, key=lambda l: order.get(l, 0)) if levels else "good"

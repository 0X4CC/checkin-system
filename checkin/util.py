from __future__ import annotations

from datetime import datetime, timedelta, timezone

# China Standard Time is UTC+8 all year round (no daylight saving).
TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")


def now() -> datetime:
    return datetime.now(TZ)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def today_str() -> str:
    return now().strftime("%Y-%m-%d")


def end_of_today_iso() -> str:
    end = now().replace(hour=23, minute=59, second=59, microsecond=0)
    return end.isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None

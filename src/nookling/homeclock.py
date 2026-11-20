"""Real time for accounting; a shared, optionally independent clock for life in the home.

A server's own zone is often not the owner's (a container usually runs on UTC), yet "today" in the spending
panel and the time members are told ("现在是晚上 10 点") must be the owner's. The browser says which zone that is
when the owner sets up the home or signs in. A custom home clock stores an offset and its time zone,
so it continues at normal speed across page closures and server restarts.
"""

from __future__ import annotations

import calendar
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .db import Database

KEY = "timezone"
CLOCK_KEY = "world_clock"
clock = time.time


def zone(db: Database) -> ZoneInfo | None:
    """The owner's zone, or None to use the server's own."""
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    if not row:
        return None
    try:
        return ZoneInfo(row["value"])
    except (ZoneInfoNotFoundError, ValueError):
        return None


def set_zone(db: Database, name: str) -> bool:
    """Keep the owner's zone, an IANA name like "Asia/Shanghai"; an unknown or empty one changes nothing."""
    name = (name or "").strip()
    if not name or len(name) > 64:
        return False
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, name),
    )
    return True


def at(db: Database, ts: float) -> datetime:
    """A real moment in the owner's zone, also used for spending and rate limits."""
    return datetime.fromtimestamp(ts, zone(db))


def settings(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (CLOCK_KEY,))
    return json.loads(row["value"]) if row else {"mode": "system", "offset": 0}


def offset(db: Database) -> float:
    saved = settings(db)
    return saved["offset"] if saved["mode"] == "custom" else 0


def world_at(db: Database, ts: float) -> datetime:
    """The time members live by. Stored records and elapsed timers still use real timestamps."""
    saved = settings(db)
    if saved["mode"] == "custom":
        return datetime.fromtimestamp(ts + saved["offset"], ZoneInfo(saved["timezone"]))
    return at(db, ts)


def view(db: Database, now: float | None = None) -> dict:
    now = clock() if now is None else now
    saved = settings(db)
    here = world_at(db, now)
    if here.tzinfo is None:
        here = here.astimezone()
    tz = saved.get("timezone") if saved["mode"] == "custom" else getattr(zone(db), "key", None)
    return {
        "mode": saved["mode"],
        "timezone": tz,
        "timestamp": here.timestamp(),
        "local_time": here.strftime("%Y-%m-%dT%H:%M:%S"),
        "utc_offset": int(here.utcoffset().total_seconds()),
    }


def change(db: Database, body: dict, now: float | None = None) -> dict:
    """Choose the system clock or set a local date/time which then keeps running at normal speed."""
    now = clock() if now is None else now
    mode = body.get("mode")
    if mode == "system":
        saved = {"mode": "system", "offset": 0}
    elif mode == "custom":
        name = body.get("timezone") or getattr(zone(db), "key", "UTC")
        try:
            tz = ZoneInfo(name)
            local = datetime.fromisoformat(body.get("local_time", ""))
            if local.tzinfo is not None or not 2000 <= local.year <= 2100:
                raise ValueError
            stamp = local.replace(tzinfo=tz).timestamp()
            if datetime.fromtimestamp(stamp, tz).replace(tzinfo=None) != local:
                raise ValueError  # a skipped hour when daylight saving starts
        except (ValueError, TypeError, ZoneInfoNotFoundError):
            raise ValueError("请选择有效的日期、时间和时区（2000—2100 年）") from None
        saved = {"mode": "custom", "offset": stamp - now, "timezone": name}
    else:
        raise ValueError("请选择跟随系统时间或自定义时间")
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (CLOCK_KEY, json.dumps(saved)),
    )
    return view(db, now)


def start_of_month(db: Database, ts: float, day: int = 1) -> int:
    """Where the month ``ts`` is in began, at midnight in the home's time, as Unix seconds: the 1st, or ``day`` for
    one that starts on a billing day (the latest one not after ``ts``; past a month's end, its last day)."""
    now = at(db, ts)

    def begun(year: int, month: int) -> datetime:
        last = calendar.monthrange(year, month)[1]
        return now.replace(year=year, month=month, day=min(day, last), hour=0, minute=0, second=0, microsecond=0)

    first = begun(now.year, now.month)
    if first > now:
        first = begun(now.year, now.month - 1) if now.month > 1 else begun(now.year - 1, 12)
    return int(first.timestamp())


def start_of_day(db: Database, ts: float) -> int:
    """Midnight before ``ts``, in the home's time, as Unix seconds."""
    day = at(db, ts)
    return int(day.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())

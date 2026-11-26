"""The owner at the computer, and one of them coming to find them there (lively.md, 127).

The small one on the desktop (desktop/, web/pet.js) tells the home, once a minute, how long the computer has been
left alone: how many seconds since a key or the mouse was last touched, and nothing else (not what was typed, not
which window). Touched lately, the owner is at the computer, and the family knows it when they stop to think. It is
not the owner being home: the door stays as it is, and so does the pace of the budget.

At the computer, one of them may come to find them (``desk``, in her own time): the corner of the screen turns to her,
and what she says to the owner comes up over her head; it is said in the family chat too, to the owner, and the
owner answers there, from the desktop or from the page. Nobody else is set talking by it: it is the owner's to answer.
Not answered, she hears, once, that the owner was busy.

So that it stays a pleasure: each of them comes so many times a day; one at a time, with a while between; longer after
one that was not answered; never when the owner said not now (先别打扰, in the tray).
"""

from __future__ import annotations

import json
import time

from . import homeclock, transcript
from .db import Database
from .house_now import ago

KEY = "desk"  # in the home table: {"seen", "idle", "quiet_until", "calls": [{member, at, text, message, told}]}
REPORTED = 150  # seconds: a report older than this, and the shell is gone (closed, the computer asleep)
ACTIVE = 300  # seconds without a key or the mouse, at most, to be at the computer
CALLS_PER_DAY = 3  # each of them, a day by the home's clock
BETWEEN = 30 * 60  # seconds after anyone came to find the owner before anyone may again...
UNANSWERED = 90 * 60  # ...and after one the owner did not answer
ANSWER_WITHIN = 10 * 60  # seconds: the owner saying something in the chat this soon after is an answer
FORGOTTEN = 2 * 86400  # not answered, longer ago than this when she next thinks: not worth telling
QUIET_MOST = 24 * 3600  # 先别打扰 for this long at most at a time
KEPT = 40  # calls kept
WORDS = 200  # characters of what she says


def _all(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        got = json.loads(row["value"]) if row else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _save(db: Database, value: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(value, ensure_ascii=False)),
    )


def report(db: Database, idle: float, now: float | None = None) -> None:
    """The shell: the computer has been left alone ``idle`` seconds."""
    now = time.time() if now is None else now
    d = _all(db)
    d.update(seen=now, idle=max(0.0, float(idle)))
    _save(db, d)


def quiet(db: Database, minutes: float | str | None, now: float | None = None) -> float:
    """先别打扰: for so many minutes, or "day" (until the home's next morning), or 0 / None (they may come again).
    Returns until when."""
    now = time.time() if now is None else now
    if minutes == "day":
        until = homeclock.start_of_day(db, now) + 86400 + 6 * 3600  # six in the morning
    else:
        until = now + min(QUIET_MOST, max(0.0, float(minutes or 0)) * 60) if minutes else 0.0
    d = _all(db)
    d["quiet_until"] = until
    _save(db, d)
    return until


def here(db: Database, now: float | None = None) -> bool:
    """The owner is at the computer: the shell reported lately, and a key or the mouse was touched lately."""
    now = time.time() if now is None else now
    d = _all(db)
    seen, idle = float(d.get("seen") or 0), float(d.get("idle") or 0)
    return now - seen <= REPORTED and idle + (now - seen) <= ACTIVE


def view(db: Database, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    d = _all(db)
    until = float(d.get("quiet_until") or 0)
    return {"here": here(db, now), "quiet_until": until if until > now else 0}


def _answered(db: Database, call: dict) -> bool:
    at = float(call.get("at") or 0)
    return bool(
        db.one(
            "SELECT 1 FROM messages WHERE chat = ? AND speaker = ? AND at > ? AND at <= ? LIMIT 1",
            (transcript.HOME, transcript.OWNER, at, at + ANSWER_WITHIN),
        )
    )


def may_come(db: Database, member_id: str, now: float | None = None) -> int:
    """How many more times she may come to find the owner today, if she may now; 0 if not now."""
    now = time.time() if now is None else now
    d = _all(db)
    if not here(db, now) or float(d.get("quiet_until") or 0) > now:
        return 0
    calls = d.get("calls") or []
    if calls:
        last = calls[-1]
        wait = BETWEEN if now - float(last.get("at") or 0) < ANSWER_WITHIN or _answered(db, last) else UNANSWERED
        if now - float(last.get("at") or 0) < wait:
            return 0
    since = homeclock.start_of_day(db, now)
    today = sum(1 for c in calls if c.get("member") == member_id and float(c.get("at") or 0) >= since)
    return max(0, CALLS_PER_DAY - today)


def came(db: Database, member_id: str, text: str, message_id: int, now: float | None = None) -> None:
    now = time.time() if now is None else now
    d = _all(db)
    calls = [*(d.get("calls") or []), {"member": member_id, "at": now, "text": text[:WORDS], "message": message_id}]
    d["calls"] = calls[-KEPT:]
    _save(db, d)


def words(db: Database, member_id: str, owner_name: str, shown: str = "", now: float | None = None) -> list[str]:
    """For her as she stops to think: the owner is at the computer (and ``shown``, the name of whoever is in the
    corner of their screen, "你" if it is she); and, once, that the owner did not answer when she last came to find
    them."""
    now = time.time() if now is None else now
    lines = []
    if here(db, now):
        corner = f"，桌面右下角有个小小的{shown}，跟着{'你' if shown == '你' else '她'}在家里的样子动" if shown else ""
        lines.append(f"[{owner_name}在电脑前]（{owner_name}这会儿在电脑前忙着{corner}。）")
    d = _all(db)
    mine = [c for c in d.get("calls") or [] if c.get("member") == member_id]
    last = mine[-1] if mine else None
    if last and not last.get("told") and now - float(last.get("at") or 0) >= ANSWER_WITHIN:
        last["told"] = True
        _save(db, d)
        if now - float(last["at"]) <= FORGOTTEN and not _answered(db, last):
            said = last.get("text") or ""
            lines.append(
                f"- 你{ago(now - float(last['at']))}去桌面上找{owner_name}，说「{said[:60]}」，"
                f"{owner_name}没回，大概那会儿在忙。不用放在心上。"
            )
    return lines

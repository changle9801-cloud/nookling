"""Being seen (lively.md, 13). What she does to the home went nowhere: nobody noticed the room she did up, nobody
heard she had watered someone's plant, and the one thing she cared for, she cared for alone. Here the others come
across it, once each, the next time they stop to think; and when the owner says in the 动态 that they saw something
of hers, she hears it, once, and keeps it.

Nobody is made to say anything about it. They are shown it; what they do with it is theirs.
"""

from __future__ import annotations

import json
import time

from . import memory
from .db import Database
from .house_now import ago

DEEDS = ("home", "fetch", "water", "plant")  # what she does to the home and what lives in it
WITHIN = 2 * 86400  # older than this, it is no news to come across
SHOWN = 3
MARK_KEY = "deeds_seen"  # in the home table: for each member, the last of the others' deeds she has come across
TOLD_WITHIN = 3 * 86400  # the owner saw it this long ago, and it is still worth telling her


def _marks(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (MARK_KEY,))
    try:
        return json.loads(row["value"]) if row else {}
    except ValueError:
        return {}


def come_across(db: Database, member_id: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she stops to think: what the others did to the home since she last came across any. Once each:
    what she is shown now she has seen."""
    now = time.time() if now is None else now
    marks = _marks(db)
    if member_id not in marks:  # the first time: from now on, not everything there ever was
        latest = db.one("SELECT max(id) AS n FROM activities")["n"] or 0
        _mark(db, marks, member_id, latest)
        return []
    marks_list = ",".join("?" * len(DEEDS))
    rows = db.all(
        f"SELECT id, at, member, summary FROM activities WHERE action IN ({marks_list}) AND status = 'done' "
        "AND member != ? AND id > ? AND at > ? AND summary != '' ORDER BY id DESC",
        (*DEEDS, member_id, int(marks[member_id] or 0), now - WITHIN),
    )
    if not rows:
        return []
    _mark(db, marks, member_id, rows[0]["id"])
    head = "[家里有人动过的]（别人做的，你刚留意到。看到了想说就说，不用每样都提）"
    return [head, *(f"- {names.get(r['member'], '有人')} {ago(now - r['at'])}{r['summary']}" for r in rows[:SHOWN])]


def _mark(db: Database, marks: dict, member_id: str, upto: int) -> None:
    marks[member_id] = upto
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (MARK_KEY, json.dumps(marks)),
    )


def owner_saw(db: Database, activity_id: int, now: float | None = None) -> dict | None:
    """The owner says in the 动态 they saw this. Once; returns the row, None if there is no such thing of hers."""
    row = db.one("SELECT id, member, owner_saw FROM activities WHERE id = ? AND member != ''", (int(activity_id),))
    if row is None:
        return None
    if row["owner_saw"] is None:
        now = time.time() if now is None else now
        db.execute("UPDATE activities SET owner_saw = ? WHERE id = ?", (now, row["id"]))
        row = {**row, "owner_saw": now}
    return row


def told(db: Database, member_id: str, owner_name: str, now: float | None = None) -> list[str]:
    """For her as she stops to think: what of hers the owner said they saw, since she was last told. Once each,
    and kept as her own memory."""
    now = time.time() if now is None else now
    rows = db.all(
        "SELECT id, summary, owner_saw FROM activities WHERE member = ? AND owner_saw IS NOT NULL "
        "AND owner_saw_told IS NULL AND owner_saw > ? ORDER BY owner_saw",
        (member_id, now - TOLD_WITHIN),
    )
    if not rows:
        return []
    for r in rows:
        db.execute("UPDATE activities SET owner_saw_told = ? WHERE id = ?", (now, r["id"]))
        kept = f"{owner_name}看到了我{r['summary']}"
        memory.add(db, member_id, "experience", kept, source="seen", importance=2, now=now)
    head = f"[{owner_name}看到了]（你做的事，{owner_name}在动态里说看到了）"
    return [head, *(f"- {r['summary']}（{ago(now - r['owner_saw'])}看到的）" for r in rows[-SHOWN:])]

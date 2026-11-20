"""地方记得事: what happened in a room stays with the room (lively.md, 13). The home was a list of furniture to them;
nothing they did left a mark on it, so there was little in it to come across or talk about. Now what someone did in a
room is there for the next one who comes in, once each, and she can leave a line behind for whoever comes next.

What was said in private stays private: a room remembers that two of them talked there, not what about. A note is
remembered as written, not what it says.
"""

from __future__ import annotations

import json
import re
import time

from .db import Database
from .house_now import ago

KEPT = 40  # for each room, the latest
WITHIN = 3 * 86400  # older than this, it is no news to walk in on
SHOWN = 4  # walking in
REMEMBERED_WITHIN = 7 * 86400  # looking around, she takes in more
REMEMBERED = 8
WHAT_LEN = 120
LEFT_LEN = 100
MARK_KEY = "traces_seen"  # in the home table: for each member and room, the last of it she has come across
NOT_ROOMS_BUSINESS = ("stay", "rest", "share", "propose", "report", "wish", "self", "look", "stopped", "tool", "")


def of_activity(action: str, summary: str) -> str:
    """What a room keeps of something she did there; '' for what it doesn't."""
    if action in NOT_ROOMS_BUSINESS or not summary:
        return ""
    if action == "note":
        return "在这儿写了点东西" if summary.startswith("写了") else "在这儿坐了一会儿"
    if action == "chat":
        found = re.match(r"和(.+?)聊了", summary)
        if summary.startswith("想找"):  # she went to someone who was busy: nothing was said here
            return ""
        return f"和{found[1]}在这儿私下聊了一会儿" if found else "在这儿和人私下聊了一会儿"
    return summary[:WHAT_LEN]


def leave(
    db: Database, member_id: str, room: str, what: str, kind: str = "did", now: float | None = None
) -> int | None:
    """``kind``: did, something she did here; left, a line she left for whoever comes next."""
    what = " ".join(str(what or "").split())[: LEFT_LEN if kind == "left" else WHAT_LEN]
    if not what or not room or not member_id:
        return None
    now = time.time() if now is None else now
    last = db.one("SELECT member, what, kind FROM traces WHERE room = ? ORDER BY id DESC LIMIT 1", (room,))
    if last and (last["member"], last["what"], last["kind"]) == (member_id, what, kind):
        return None
    tid = db.execute(
        "INSERT INTO traces (at, member, room, what, kind) VALUES (?, ?, ?, ?, ?)", (now, member_id, room, what, kind)
    ).lastrowid
    db.execute(
        "DELETE FROM traces WHERE room = ? AND id NOT IN "
        "(SELECT id FROM traces WHERE room = ? ORDER BY id DESC LIMIT ?)",
        (room, room, KEPT),
    )
    return tid


def _line(row: dict, who: str, now: float) -> str:
    when = ago(now - row["at"])
    if row["kind"] == "left":
        return f"- {who} {when}在这儿留了句话：「{row['what']}」"
    return f"- {who} {when}{row['what']}"


def _marks(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (MARK_KEY,))
    try:
        return json.loads(row["value"]) if row else {}
    except ValueError:
        return {}


def come_into(
    db: Database, member_id: str, room: str | None, names: dict[str, str], now: float | None = None
) -> list[str]:
    """For her as she stops to think: what happened in the room she is in that she hasn't come across. Once each."""
    if not room:
        return []
    now = time.time() if now is None else now
    marks = _marks(db)
    seen_here = int(marks.get(member_id, {}).get(room, 0))
    rows = db.all(
        "SELECT * FROM traces WHERE room = ? AND member != ? AND id > ? AND at > ? ORDER BY id DESC",
        (room, member_id, seen_here, now - WITHIN),
    )
    if not rows:
        return []
    marks.setdefault(member_id, {})[room] = rows[0]["id"]
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (MARK_KEY, json.dumps(marks)),
    )
    left = [r for r in rows if r["kind"] == "left"]  # a line left for whoever comes next comes first
    shown = (left + [r for r in rows if r["kind"] != "left"])[:SHOWN]
    head = "[这间屋记得的]（你走进来碰到的。想接就接，想说就说，不用每样都提）"
    return [head, *(_line(r, names.get(r["member"], "有人"), now) for r in shown)]


def remembered(db: Database, member_id: str, room: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she looks around: what this room has seen lately, her own part in it too."""
    now = time.time() if now is None else now
    rows = db.all(
        "SELECT * FROM traces WHERE room = ? AND at > ? ORDER BY id DESC LIMIT ?",
        (room, now - REMEMBERED_WITHIN, REMEMBERED),
    )
    return [_line(r, "你" if r["member"] == member_id else names.get(r["member"], "有人"), now) for r in rows]

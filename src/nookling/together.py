"""Thinking of something to do together, and saying so (lively.md, 22).

With everything from outside switched off they sat about: seven turns of 待着 in fifty minutes, and one of them
said 「外面的东西都关了，也没特别想聊的」. The author's picture of it: a family that lives on the net, the day the
net goes down. Everyone is bored, and what is missing is that somebody asks herself whether she could think of
something to talk about, or a game, for all of them, thinks of one, and tells the others.

Nobody is appointed to do that, and nothing is made to happen. When she and nearly everyone else at home have
only been sitting about for a while and the chat has gone quiet, that is told her as it is, with the question she
might ask herself; not again for an hour and a half. Whoever stops to think first has the thought first; if she
says something to the others the home is no longer quiet, and the thought comes to nobody else. What she starts
(``together`` beside what she says in the chat) is kept in front of everyone for a while, so that those who join
know what it is and how it goes, and it lapses by itself when they stop.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import time

from . import budget, members
from .db import Database
from .house import House

KEY = "together"  # in the home table: what was last started, by whom, when
THOUGHT = "idle_thought"  # ...and for each member, when the thought last came to her
SAT_ABOUT = ("stay", "rest")
LATELY = 3 * 3600  # her last thing was no longer ago than this: she is about, not gone since the morning
QUIET = 30 * 60  # for this long she has done nothing but sit about
SILENT = 20 * 60  # nobody has said a line in the chat for this long
AGAIN = 90 * 60  # the thought does not come back to her sooner
LASTS = 30 * 60  # what was started stays in front of everyone this long...
GOES_ON = 10 * 60  # ...and this long after the last line anyone said, while they keep at it...
AT_MOST = 2 * 3600  # ...but not longer than this
WHAT_LEN = 80
JSON = ', "together": ""'  # added to what she answers with, when the thought has come to her

ASK = (
    "大家都闲了好一阵了：{others}也都只是待着，群里也有一会儿没人说话了。这种时候你也许会问自己："
    "能不能想个话题，或者想个{game}，和大家一起？{table}想在群里张罗就选 share，message 里直接跟大家说；"
    "together 写一句这是什么、怎么玩，接下来一阵大家都看得到。没想到、不想张罗都没事，待着也行。"
)
# With the game table there, it is said here too (lively.md, 116): sent to the chat for 「不用东西就能玩的小游戏」,
# nobody had ever sat down at it.
TABLE = "家里有游戏桌，想玩猜词、五子棋就选 game，叫上她们。"


def _get(db: Database, key: str, default):
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    try:
        return json.loads(row["value"]) if row else default
    except ValueError:
        return default


def _put(db: Database, key: str, value) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def around(db: Database, house: House) -> list[dict]:
    """Who is at home, awake and able to speak: the ones there would be anything to do with."""
    out = []
    for m in members.all_(db):
        w = house.where.get(m["id"]) or {}
        if not m["at_home"] or w.get("pose") in (None, "out") or w.get("why") in House.ASLEEP:
            continue
        conn = budget.connection_of(db, m["id"])
        if conn is None or budget.connection_ok(db, conn):
            continue
        out.append(m)
    return out


def sitting_about(db: Database, member_id: str, now: float) -> bool:
    """The last thing she did was only sitting about, and she has done nothing else this past half hour. One who
    sat down on the sofa forty minutes ago and has not stirred since is as idle as anyone (at first only what she
    did in the last half hour was looked at, and she counted as busy). Someone who has done nothing at all yet is
    not bored: she has only just arrived; nor is one who watered her plant ten minutes ago."""
    rows = db.all(
        "SELECT at, action FROM activities WHERE member = ? AND action NOT IN ('', 'tool') "
        "AND status IN ('done', 'rest') AND at > ? ORDER BY at DESC, id DESC",
        (member_id, now - LATELY),
    )
    return (
        bool(rows)
        and rows[0]["action"] in SAT_ABOUT
        and all(r["action"] in SAT_ABOUT for r in rows if now - r["at"] < QUIET)
    )


def _last_line(db: Database) -> float:
    return db.one("SELECT max(at) AS at FROM messages")["at"] or 0.0


def going(db: Database, now: float | None = None) -> dict | None:
    """What they are at together now, if anything: it lapses a while after it was started, or a while after the
    last line anyone said, whichever is later."""
    now = time.time() if now is None else now
    kept = _get(db, KEY, None)
    if not isinstance(kept, dict) or not kept.get("what"):
        return None
    last = _last_line(db)
    until = max(kept["at"] + LASTS, (last + GOES_ON) if last > kept["at"] else 0.0)
    return kept if now < min(until, kept["at"] + AT_MOST) else None


def thought(db: Database, house: House, member: dict, now: float | None = None, *, table: bool = False) -> str:
    """The question she might ask herself, when it is so: she and nearly everyone else around have only been
    sitting about, and the chat is quiet. '' otherwise. Having come to her, it does not come again for a while.
    ``table``: she can play at the game table now."""
    now = time.time() if now is None else now
    mid = member["id"]
    here = around(db, house)
    if all(m["id"] != mid for m in here) or len(here) < 2:
        return ""
    if not sitting_about(db, mid, now) or going(db, now) or now - _last_line(db) < SILENT:
        return ""
    others = [m for m in here if m["id"] != mid]
    bored = [m for m in others if sitting_about(db, m["id"], now)]
    if not bored or len(bored) < len(others) - 1:  # all of them, or all but one who is busy with something
        return ""
    came = _get(db, THOUGHT, {})
    if now - came.get(mid, 0) < AGAIN:
        return ""
    _put(db, THOUGHT, {**came, mid: now})
    return ASK.format(
        others="、".join(m["name"] for m in bored),
        game="小游戏" if table else "不用东西就能玩的小游戏",
        table=TABLE if table else "",
    )


def start(db: Database, member_id: str, what, now: float | None = None) -> dict | None:
    """She told the others what she has in mind. None: she named nothing, or something is going on already."""
    now = time.time() if now is None else now
    what = " ".join(str(what or "").split())[:WHAT_LEN]
    if not what or going(db, now):
        return None
    kept = {"by": member_id, "what": what, "at": now}
    _put(db, KEY, kept)
    return kept


def told(db: Database, member_id: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she thinks or talks: what they are at together just now, and who began it."""
    from .house_now import ago  # house_now tells her this too

    now = time.time() if now is None else now
    kept = going(db, now)
    if not kept:
        return []
    when = ago(now - kept["at"])
    if kept["by"] == member_id:
        return [f"[大家正在一起做的事] 你 {when}起的头：{kept['what']}。有人接就接着来，没人接也没事。"]
    who = names.get(kept["by"], "家里人")
    return [
        f"[大家正在一起做的事] {who} {when}起的头：{kept['what']}。想一起就接着来；"
        "手头有自己的事就忙自己的，不用特意回，也不用陪着。"
    ]

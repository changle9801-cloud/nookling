"""学会的事: what she has worked out how to do, and how, so that she need not work it out again (lively.md, 13).

Her memories keep what happened; how a thing is done got lost among them, and the tablet's notebook is the family's,
seen only on picking it up. This is hers. It counts once she has really done it. Heard from someone else, it is kept
as heard and untried, until she does it herself: nobody knows a thing for having been told. A way that stops working
is hers to change or give up.
"""

from __future__ import annotations

import re
import time

from . import memory
from .db import Database

WHAT_LEN = 40
HOW_LEN = 200
SHOWN = 15  # the latest, when she is about to use something
NAMED = 12  # when she is deciding what to do: only what they are
PAGE = 30
LEARNED = re.compile(r"\[学会[:：]\s*([^\]\n|｜]{1,40}?)\s*[|｜]\s*([^\]\n]{1,200}?)\s*\]")
HEARD = re.compile(r"\[听会[:：]\s*([^\]\n|｜]{1,20}?)\s*[|｜]\s*([^\]\n|｜]{1,40}?)\s*[|｜]\s*([^\]\n]{1,200}?)\s*\]")


def _same(what: str) -> str:
    return "".join(what.split()).casefold()


def _find(db: Database, member_id: str, what: str) -> dict | None:
    rows = db.all("SELECT * FROM skills WHERE member = ? AND status = 'active'", (member_id,))
    return next((r for r in rows if _same(r["what"]) == _same(what)), None)


def learn(db: Database, member_id: str, what: str, how: str, place: str = "", now: float | None = None) -> dict | None:
    """She did it herself. What she already knows only gets its way brought up to date; what she had only heard about
    is hers now. Returns it when that is news, for the record of what she did; else None."""
    what, how = " ".join(what.split())[:WHAT_LEN], " ".join(how.split())[:HOW_LEN]
    if not what or not how:
        return None
    now = time.time() if now is None else now
    known = _find(db, member_id, what)
    if known:
        db.execute(
            "UPDATE skills SET how = ?, place = ?, tried = 1, updated = ? WHERE id = ?",
            (how, place or known["place"], now, known["id"]),
        )
        if known["tried"]:
            return None
        said = f"之前听{known['taught_by']}讲过怎么{what}，这回自己做成了：{how}"
        memory.add(db, member_id, "experience", said, source=f"skill:{known['id']}", importance=3, now=now)
        return {**known, "how": how, "tried": 1}
    sid = db.execute(
        "INSERT INTO skills (member, what, how, place, tried, at, updated) VALUES (?, ?, ?, ?, 1, ?, ?)",
        (member_id, what, how, place, now, now),
    ).lastrowid
    memory.add(db, member_id, "experience", f"学会了{what}：{how}", source=f"skill:{sid}", importance=3, now=now)
    return db.one("SELECT * FROM skills WHERE id = ?", (sid,))


def hear(db: Database, member_id: str, teacher: str, what: str, how: str, now: float | None = None) -> dict | None:
    """Someone told her how, and she wants to know. Kept as heard: it is not hers until she has done it."""
    what, how = " ".join(what.split())[:WHAT_LEN], " ".join(how.split())[:HOW_LEN]
    if not what or not how or _find(db, member_id, what):
        return None
    now = time.time() if now is None else now
    teacher = " ".join(teacher.split())[:20]
    sid = db.execute(
        "INSERT INTO skills (member, what, how, taught_by, tried, at, updated) VALUES (?, ?, ?, ?, 0, ?, ?)",
        (member_id, what, how, teacher, now, now),
    ).lastrowid
    said = f"听{teacher}讲了怎么{what}：{how}（还没自己试过）"
    memory.add(db, member_id, "experience", said, source=f"skill:{sid}", importance=2, now=now)
    return db.one("SELECT * FROM skills WHERE id = ?", (sid,))


def fix(db: Database, member_id: str, skill_id, how: str, now: float | None = None) -> dict | None:
    """The way she wrote down doesn't work any more: the one that does, or, none known, she gives it up."""
    try:
        skill_id = int(skill_id)
    except (TypeError, ValueError):
        return None
    row = db.one("SELECT * FROM skills WHERE id = ? AND member = ? AND status = 'active'", (skill_id, member_id))
    if row is None:
        return None
    now = time.time() if now is None else now
    how = " ".join(str(how or "").split())[:HOW_LEN]
    if how:
        db.execute("UPDATE skills SET how = ?, tried = 1, updated = ? WHERE id = ?", (how, now, skill_id))
        return {**row, "how": how, "tried": 1}
    db.execute("UPDATE skills SET status = 'gone', updated = ? WHERE id = ?", (now, skill_id))
    said = f"以前记的{row['what']}的做法不管用了：{row['how']}"
    memory.add(db, member_id, "experience", said, source=f"skill:{skill_id}", importance=2, now=now)
    return {**row, "status": "gone"}


def _active(db: Database, member_id: str, most: int) -> list[dict]:
    return db.all(
        "SELECT * FROM skills WHERE member = ? AND status = 'active' ORDER BY updated DESC, id DESC LIMIT ?",
        (member_id, most),
    )


def _heard_from(row: dict) -> str:
    return "" if row["tried"] else f"（听{row['taught_by']}讲的，还没试过）"


def how_words(db: Database, member_id: str) -> str:
    """When she is about to use something, with the way each is done and what to call it to change it."""
    rows = _active(db, member_id, SHOWN)
    if not rows:
        return ""
    lines = [f"{r['id']}. {r['what']}：{r['how']}{_heard_from(r)}" for r in rows]
    return "[你会的事]（前面的数字是编号）\n" + "\n".join(lines) + "\n"


def names(db: Database, member_id: str) -> list[str]:
    """When she is deciding what to do: only what they are."""
    rows = _active(db, member_id, NAMED)
    if not rows:
        return []
    return ["[你会的事] " + "、".join(r["what"] + ("（听来的）" if not r["tried"] else "") for r in rows)]


def take_tags(text: str) -> tuple[str, list[tuple[str, str]], list[tuple[str, str, str]]]:
    """A reply without its [学会:什么事|怎么做] and [听会:谁|什么事|怎么做] parts, and those."""
    done = LEARNED.findall(text or "")
    told = HEARD.findall(text or "")
    return HEARD.sub("", LEARNED.sub("", text or "")).strip(), done, told


def view(db: Database, member_id: str) -> list[dict]:
    """For the family page."""
    return [
        {k: r[k] for k in ("id", "what", "how", "place", "taught_by", "tried", "at")}
        for r in _active(db, member_id, PAGE)
    ]

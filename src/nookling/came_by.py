"""Someone came looking for her while she was busy (lively.md, 24).

One of them wanted to talk to another about something she could not put down; both happened to stop and think
in the same second, so the home answered 「她在忙」 and that was the end of it: the one never said it, and the
other never knew she had been wanted. Now going to someone who is busy or asleep is not a failure: she leaves it
for now, keeps it on her mind if it matters to her (cares.py, 'tell'), and the other is told, when she next
thinks or talks, who came by and about what, until the two of them have talked or a few hours have gone.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import time

from .db import Database

KEY = "came_by"  # in the home table: the latest of them
KEPT = 12
NEWS = 3 * 3600  # how long she is still told of it
ABOUT_LEN = 60


def _all(db: Database) -> list[dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        return json.loads(row["value"]) if row else []
    except ValueError:
        return []


def _put(db: Database, entries: list[dict]) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(entries[-KEPT:], ensure_ascii=False)),
    )


def note(db: Database, frm: str, to: str, about: str, why: str, now: float | None = None) -> dict:
    """``frm`` went to talk to ``to`` about something; ``to`` was ``why`` (在忙, 在睡觉). The latest from one to
    the other is the one kept."""
    entry = {
        "at": time.time() if now is None else now,
        "from": frm,
        "to": to,
        "about": " ".join(str(about or "").split())[:ABOUT_LEN],
        "why": why,
    }
    _put(db, [*(e for e in _all(db) if (e["from"], e["to"]) != (frm, to)), entry])
    return entry


def talked(db: Database, a: str, b: str) -> None:
    """The two of them have talked: nobody needs telling that the other came by."""
    _put(db, [e for e in _all(db) if {e["from"], e["to"]} != {a, b}])


def told(db: Database, member_id: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she thinks or talks: who came looking for her while she could not answer, and about what."""
    from .house_now import ago  # house_now tells her this too

    now = time.time() if now is None else now
    lines = []
    for e in _all(db):
        if e["to"] != member_id or now - e["at"] > NEWS or e["from"] not in names:
            continue
        about = f"想跟你说「{e['about']}」" if e["about"] else "想跟你说点事"
        lines.append(f"- {names[e['from']]} {ago(now - e['at'])}来找过你，{about}，你那会儿{e['why']}。")
    head = "[有人找过你]（知道就行。想聊可以去找她，选 chat；你有自己的事就先忙自己的）"
    return [head, *lines] if lines else []

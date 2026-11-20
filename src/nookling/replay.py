"""Replay (plug-points.md, 6): before trusting another recall engine, see what it would have done.

The latest times a member spoke in the family chat are taken again: what had been said just before, and the
memories she could have had then. The home's own way and the engine each pick what she would remember, side
by side; nothing is counted as used, nothing is said. The owner marks which side was more right, and the tally
is kept per engine (``recall_votes`` in the home table).
"""

from __future__ import annotations

import json

from . import engines, members, memory, plugins
from .db import Database

VOTES = "recall_votes"  # {engine id: {message id: "home" | "engine" | "same"}}
PICKS = ("home", "engine", "same")
BEFORE = 8  # messages before hers: what was going on
TURNS = (1, 100)


async def recall(db: Database, eid: str, limit: int = 50) -> dict:
    """The latest ``limit`` times a member spoke, each with what the home's own way and engine ``eid`` would
    have had her remember."""
    if not TURNS[0] <= limit <= TURNS[1]:
        raise ValueError(f"回放 {TURNS[0]} 到 {TURNS[1]} 次")
    found = plugins.engines(db).get(eid)
    if found is None or found[1].kind != "recall":
        raise ValueError("没有这个「想起来」的引擎（它的插件可能没开）")
    family = {m["id"]: m for m in members.all_(db)}
    names = [m["name"] for m in family.values()]
    theirs_said = db.all(
        "SELECT id, at, speaker, name, text FROM messages WHERE chat = 'home' AND speaker != 'owner' "
        "ORDER BY id DESC LIMIT ?",
        (limit,),
    )
    votes = _votes(db).get(eid, {})
    turns = []
    for said in theirs_said:
        mid = said["speaker"]
        if mid not in family:
            continue
        before = db.all(
            "SELECT name, text FROM messages WHERE chat = 'home' AND id < ? ORDER BY id DESC LIMIT ?",
            (said["id"], BEFORE),
        )
        about = "\n".join(m["text"] for m in reversed(before))
        then = [m for m in memory.candidates(db, mid) if m["created"] <= said["at"]]
        home = memory.recall(db, mid, about, names=names, now=said["at"], rows=then, touch=False)
        error = ""
        try:
            picks = await engines.recall(db, mid, about, then, eid=eid, strict=True, namespace="replay")
            other = memory.recall(db, mid, about, names=names, now=said["at"], rows=then, theirs=picks, touch=False)
        except Exception as e:  # noqa: BLE001 - another's code: shown, not raised
            other, error = [], str(e)[:200] or type(e).__name__
        home_ids, other_ids = {m["id"] for m in home}, {m["id"] for m in other}
        turns.append({
            "message": said["id"], "at": said["at"], "name": said["name"], "said": said["text"][:200],
            "before": [f"{m['name']}：{m['text'][:120]}" for m in reversed(before)][-4:],
            "home": [{"text": m["text"], "only": m["id"] not in other_ids} for m in home],
            "engine": [{"text": m["text"], "only": m["id"] not in home_ids} for m in other],
            "same": home_ids == other_ids and not error, "error": error, "vote": votes.get(str(said["id"]), ""),
        })  # fmt: skip
    return {"engine": eid, "turns": turns, "tally": tally(db, eid)}


def _votes(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (VOTES,))
    return json.loads(row["value"]) if row else {}


def vote(db: Database, eid: str, message: int, pick: str) -> dict:
    """The owner's mark for one replayed turn: which side was more right."""
    if pick not in PICKS:
        raise ValueError("选家里自带、引擎，或者差不多")
    if not db.one("SELECT 1 FROM messages WHERE id = ?", (int(message),)):
        raise ValueError("没有这条消息")
    votes = _votes(db)
    votes.setdefault(eid, {})[str(int(message))] = pick
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (VOTES, json.dumps(votes)),
    )
    return tally(db, eid)


def tally(db: Database, eid: str) -> dict:
    marks = list(_votes(db).get(eid, {}).values())
    return {pick: marks.count(pick) for pick in PICKS}

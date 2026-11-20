"""Things that change by themselves (living-things.md, 2): a plant in its pot grows when it is watered.

A kind of thing comes from a plugin that is on (``plugins.Thing``): it lives on a kind of furniture, starts as
something, changes with time by rules (no model, no money), and is said in words and drawn. Each piece of
that furniture in the house has one thing (``sync``). Its state is worked out from the time that has passed
whenever it is looked at (``all_``), so a home that was off for a day comes back as it should be: wilted, if
nobody watered. Members change things through their plugin's activities; the owner through ``act``.
"""

from __future__ import annotations

import json
import time

from . import plugins
from .db import Database

clock = time.time


class ThingError(Exception):
    """Something that cannot be done to a thing; the message is for the owner."""


def _row(r: dict) -> dict:
    return {**r, "state": json.loads(r["state"])}


def sync(db: Database, house, now: float | None = None) -> bool:
    """A thing on every piece of furniture one of the kinds that are on lives on; none on pieces that went.
    Things of a kind whose plugin is off are kept, unseen, for when it is on again. Returns whether any changed."""
    now = clock() if now is None else now
    kinds = plugins.things(db)
    furniture = house.all_kinds()
    pieces = {p["id"]: p for p in house.pieces}
    names = {r["id"]: r.get("name") or "" for r in house.rooms}
    rows = {r["piece"]: r for r in db.all("SELECT id, piece, kind, room, place FROM things")}
    changed = False
    for pid in [pid for pid in rows if pid not in pieces]:
        db.execute("DELETE FROM things WHERE piece = ?", (pid,))
        changed = True
    for pid, p in pieces.items():
        category = furniture.get(p["type"], {}).get("category")
        kid = next((k for k, t in kinds.items() if category in t.on), None)
        row = rows.get(pid)
        if row is None and kid is not None:
            db.execute(
                "INSERT INTO things (piece, kind, room, place, state, at) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    pid,
                    kid,
                    p["room"],
                    names.get(p["room"], ""),
                    json.dumps(kinds[kid].start(), ensure_ascii=False),
                    now,
                ),
            )
            changed = True
        elif row is not None and (row["room"], row["place"]) != (p["room"], names.get(p["room"], "")):
            db.execute(
                "UPDATE things SET room = ?, place = ? WHERE id = ?", (p["room"], names.get(p["room"], ""), row["id"])
            )
            changed = True
    return changed


def _grown(db: Database, row: dict, kind: plugins.Thing, now: float) -> dict:
    """The thing as it is now; kept, if time changed it."""
    if now <= row["at"]:
        return row
    state = kind.grow(row["state"], row["at"], now)
    if state != row["state"]:
        db.execute(
            "UPDATE things SET state = ?, at = ? WHERE id = ?", (json.dumps(state, ensure_ascii=False), now, row["id"])
        )
        row = {**row, "state": state, "at": now}
    return row


def all_(db: Database, now: float | None = None) -> list[dict]:
    """Every thing of a kind that is on, as it is now."""
    now = clock() if now is None else now
    kinds = plugins.things(db)
    out = []
    for r in db.all("SELECT * FROM things ORDER BY id"):
        if r["kind"] in kinds:
            out.append(_grown(db, _row(r), kinds[r["kind"]], now))
    return out


def get(db: Database, thing_id: int, now: float | None = None) -> dict | None:
    now = clock() if now is None else now
    r = db.one("SELECT * FROM things WHERE id = ?", (thing_id,))
    kind = plugins.things(db).get(r["kind"]) if r else None
    return _grown(db, _row(r), kind, now) if kind else None


def put(db: Database, thing: dict, state: dict, now: float | None = None, **fields) -> dict:
    """Her change to it (or the owner's): its new state, as of now; ``fields``: owner, name."""
    now = clock() if now is None else now
    sets = {"state": json.dumps(state, ensure_ascii=False), "at": now, **fields}
    db.execute(
        f"UPDATE things SET {', '.join(f'{k} = :{k}' for k in sets)} WHERE id = :id", {**sets, "id": thing["id"]}
    )
    return {**thing, **fields, "state": state, "at": now}


def say(db: Database, thing: dict, now: float | None = None) -> str:
    kind = plugins.things(db).get(thing["kind"])
    return kind.say(thing["state"], clock() if now is None else now) if kind else ""


def hers(db: Database, member_id: str, now: float | None = None) -> str:
    """Her things as they are now, a line each, for when she decides or talks ('' if she has none)."""
    now = clock() if now is None else now
    kinds = plugins.things(db)
    lines = []
    for t in all_(db, now):
        if t["owner"] == member_id:
            called = f"《{t['name']}》" if t["name"] else kinds[t["kind"]].label
            lines.append(f"- {called}（在{t['place']}）：{kinds[t['kind']].say(t['state'], now)}")
    return "\n".join(["[你的东西]", *lines]) if lines else ""


def view(db: Database, house=None, now: float | None = None) -> dict[str, dict]:
    """For the page, by piece: how to draw it, what it is, and what the owner can do to it now."""
    now = clock() if now is None else now
    if house is not None:
        sync(db, house, now)
    kinds = plugins.things(db)
    # Pots whose plant stands apart from the pot (a flower bed): of these the page is told when they are empty
    # too, to show bare earth. Any other thing with nothing to show is left out.
    apart = set()
    if house is not None:
        furniture = house.all_kinds()
        apart = {p["id"] for p in house.pieces if ((furniture.get(p["type"]) or {}).get("model") or {}).get("grows")}
    out = {}
    for t in all_(db, now):
        kind = kinds[t["kind"]]
        look = kind.look(t["state"], now)
        if not look.get("icon") and not (look.get("bare") and t["piece"] in apart):
            continue
        acts = {word: a.label for word, a in kind.acts.items() if a.can(t["state"], now) is None}
        out[t["piece"]] = {
            **look,
            "id": t["id"],
            "kind": kind.label,
            "name": t["name"],
            "owner": t["owner"],
            "say": kind.say(t["state"], now),
            "acts": acts,
        }
    return out


def act(db: Database, thing_id: int, word: str, now: float | None = None) -> dict:
    """The owner does something to a thing from the page (浇水)."""
    now = clock() if now is None else now
    thing = get(db, thing_id, now)
    kind = plugins.things(db).get(thing["kind"]) if thing else None
    if thing is None or kind is None:
        raise ThingError("没有这样东西")
    a = kind.acts.get(word)
    if a is None:
        raise ThingError(f"{kind.label}不能这样")
    why = a.can(thing["state"], now)
    if why:
        raise ThingError(why)
    return put(db, thing, a.do(thing["state"], now), now)

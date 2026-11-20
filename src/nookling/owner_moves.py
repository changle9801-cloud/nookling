"""What the owner did with their things, said as it happened (lively.md, 18).

The owner took a member's bed out of her room and put it in the storage room, to see what she would make of it.
She made nothing of it, and neither did the others: nobody had been told. The home said 「the owner put a bed in
the storage room, for whoever wants it」, the list of changes said that a bed had gone from one room to another
without saying who had moved it, and her own room was simply a list one item shorter. She went on moving her rug
towards the foot of a bed that was no longer there.

So when the owner carries a piece out of a room, or out of the home, it is kept here as it happened: what, whose,
from where, to where. Whoever's it was is told at once, in so many words (「小林把你卧室的单人床搬到了储物间」), and
everyone hears of it while it is still so. Put back, or carried off again by one of them, it is no longer news.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import time

from . import furniture, members
from .db import Database
from .house import House

KEY = "owner_moves"  # in the home table: the latest of them
KEPT = 12
NEWS = 24 * 3600  # how long one is still told


def _all(db: Database) -> list[dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        return json.loads(row["value"]) if row else []
    except ValueError:
        return []


def record(db: Database, house: House, before: dict, after: dict | None, now: float | None = None) -> dict | None:
    """The owner moved a piece (``before``: as it was; ``after``: as it is, None when it left the home). Kept
    when it left the room it was in. ``whose``: hers whose piece it was, else hers whose bedroom it stood in."""
    if after is not None and after.get("room") == before.get("room"):
        return None
    ids = {m["id"] for m in members.all_(db)}
    room = next((r for r in house.rooms if r["id"] == before.get("room")), None) or {}
    whose = before.get("owner") if before.get("owner") in ids else room.get("owner") if room.get("owner") in ids else ""
    entry = {
        "at": time.time() if now is None else now,
        "piece": before["id"],
        "name": furniture.kind_name(before, house.all_kinds()),
        "whose": whose or "",
        "from": before.get("room") or "",
        "to": after["room"] if after else "",
    }
    # Dragged through another room on the way: where it started and where it is now are the news, not each stop.
    earlier = next((e for e in _all(db) if e["piece"] == entry["piece"] and entry["at"] - e["at"] < NEWS), None)
    if earlier:
        entry.update({"from": earlier["from"], "whose": earlier["whose"] or entry["whose"]})
    kept = [e for e in _all(db) if e["piece"] != entry["piece"]]
    back = entry["to"] == entry["from"]  # put back where it was: nothing to tell
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps((kept if back else [*kept, entry])[-KEPT:], ensure_ascii=False)),
    )
    return None if back else entry


def standing(db: Database, house: House, now: float | None = None) -> list[dict]:
    """Those still so, the earliest first: lately, and the piece is still where the owner put it (or gone)."""
    from . import storage  # what the owner carried into the storage room is marked on the piece itself
    from .house import bedroom

    now = time.time() if now is None else now
    where = {p["id"]: p["room"] for p in house.pieces}
    out = [e for e in _all(db) if now - e["at"] < NEWS and where.get(e["piece"], "") == e["to"]]
    # A member's own piece waiting in the storage room was carried there by the owner, written down here or not
    # (it may have been moved before this was kept).
    known = {e["piece"] for e in out}
    ids = {m["id"] for m in members.all_(db)}
    for p in storage.kept(house):
        if p["id"] in known or p.get("owner") not in ids or now - (p.get("stocked") or 0) >= NEWS:
            continue
        out.append(
            {
                "at": p["stocked"],
                "piece": p["id"],
                "name": furniture.kind_name(p, house.all_kinds()),
                "whose": p["owner"],
                "from": p.get("taken_from") or bedroom(p["owner"]),
                "to": p["room"],
            }
        )
    return sorted(out, key=lambda e: e["at"])


def _room(house: House, room_id: str, member_id: str) -> str:
    room = next((r for r in house.rooms if r["id"] == room_id), None)
    if room is None:
        return "家里"
    return "你卧室" if room.get("owner") == member_id else room.get("name") or "家里"


def said(house: House, entry: dict, member_id: str, owner_name: str, names: dict[str, str]) -> str:
    """One of them in words, to this member: 「小林把你卧室的单人床搬到了储物间」."""
    hers = entry["whose"] == member_id
    place = _room(house, entry["from"], member_id)
    whose = ""
    if entry["whose"] and not hers and not place.startswith(names.get(entry["whose"], "\0")):
        whose = f"（{names.get(entry['whose'], '家里人')}的）"
    elif hers and place != "你卧室":
        whose = "（你的）"
    thing = f"{place}的{entry['name']}{whose}"
    if not entry["to"]:
        return f"{owner_name}把{thing}搬走了，家里没有它了"
    return f"{owner_name}把{thing}搬到了{_room(house, entry['to'], member_id)}"


def turn(db: Database, house: House, member_id: str, last: float, owner_name: str) -> str:
    """Why it is her turn, if the owner moved something of hers since she last did anything; '' otherwise."""
    names = {m["id"]: m["name"] for m in members.all_(db)}
    mine = [e for e in standing(db, house) if e["whose"] == member_id and e["at"] > last]
    return said(house, mine[-1], member_id, owner_name, names) if mine else ""


def told(
    db: Database, house: House, member_id: str, owner_name: str, names: dict[str, str], now: float | None = None
) -> list[str]:
    """For her as she thinks or talks: what of theirs the owner has moved lately and is still where it was put."""
    from . import storage  # storage tells of what the owner carried in
    from .house_now import ago  # house_now tells her this too

    now = time.time() if now is None else now
    store = (storage.room(house) or {}).get("id")
    lines = []
    for e in standing(db, house, now):
        if not e["whose"]:
            continue  # nobody's in particular: it is in the list of changes
        line = f"- {ago(now - e['at'])}，{said(house, e, member_id, owner_name, names)}。"
        if e["whose"] == member_id and e["to"] and e["to"] == store:
            line += "它还在那儿，想要回来可以自己去搬（fetch）。"
        elif e["whose"] == member_id and e["to"]:
            line += "它现在还在那儿。"
        lines.append(line)
    return [f"[{owner_name}动过的东西]（是真的，就发生在这个家里）", *lines] if lines else []

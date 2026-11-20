"""New things come into the home through the owner, by way of the storage room (lively.md, 15).

Furniture used to be free: she named a kind and it stood in her room. Wanting something needed nobody, so nobody
was ever asked and nothing came of it: no wish in the home's whole life, and not one piece added. Now she asks
(a wish), the owner puts the thing in the storage room, and she goes there, carries it to the room she wants it
in and says where it stands. What the owner puts in the storage room by hand, without saying whose, is there for
whoever wants it; what furnished the room before (its boxes) stays.

Nothing here calls a model.
"""

from __future__ import annotations

import time

from . import members, redecorate
from .furniture import PlacementError
from .house import House, purpose_of
from .house_now import ago

ROOM = "storage"  # the default house's storage room; one renamed or built later is found by its name
NAMED = ("储物", "仓库")
# On a piece while it waits there: for whom, since when, for which wish, and the room the owner took it out of.
MARKS = ("kept_for", "stocked", "wish", "taken_from")


def room(house: House) -> dict | None:
    """The storage room, if the house has one: the room that is for storing things (the one the house came with
    while it still is, or one the owner said so of); failing that, a room nobody said the use of whose name says
    it (one renamed or built before rooms had a use)."""
    shared = [r for r in house.rooms if r.get("kind") != "hall" and not r.get("owner")]
    kept = sorted((r for r in shared if purpose_of(r) == ROOM), key=lambda r: r["id"] != ROOM)
    return next(iter(kept), None) or next(
        (r for r in shared if not purpose_of(r) and any(word in (r.get("name") or "") for word in NAMED)), None
    )


def kept(house: House) -> list[dict]:
    """What waits in the storage room to be taken, the earliest first: what the owner put there, not what the
    room was furnished with."""
    store = room(house)
    if store is None:
        return []
    kinds = house.all_kinds()
    waiting = [p for p in house.pieces if p["room"] == store["id"] and p["type"] in kinds and p.get("stocked")]
    return sorted(waiting, key=lambda p: p["stocked"])


def _for(house: House, piece: dict) -> str:
    """Whose it is while it waits: a member still in the home, or '' for anyone's."""
    who = piece.get("kept_for") or ""
    return who if any(m["id"] == who for m in members.all_(house.db)) else ""


def guess(house: House, words: str) -> str:
    """The kind she most likely means by her wish: the longest name of one that her words contain, or ''."""
    found = [
        (len(k["name"]), kid)
        for kid, k in house.all_kinds().items()
        if kid not in redecorate.NOT_ADDED and k["name"] and k["name"] in (words or "")
    ]
    return max(found)[1] if found else ""


def stock(house: House, kind_id: str, member_id: str = "", wish: int = 0, now: float | None = None) -> dict:
    """The owner puts one of this kind in the storage room, for her if said. Where it first fits; a full
    storage room says so."""
    store = room(house)
    if store is None:
        raise PlacementError("家里没有储物间了：先加一间共用的房间，起名叫储物间")
    kind = house.all_kinds().get(kind_id)
    if kind is None or kind_id in redecorate.NOT_ADDED:
        raise PlacementError(f"没有这种家具：{kind_id}")
    piece = house.put(kind_id, store["id"])
    piece.update(kept_for=member_id or "", stocked=time.time() if now is None else now)
    if wish:
        piece["wish"] = int(wish)
    house.save()
    return piece


def by_owner(house: House, change, *args) -> dict:
    """A piece the owner adds or moves by hand (``change(*args)`` gives the piece). Put in the storage room, it
    is there for whoever wants it; taken out of it by the owner, it waits for nobody any more."""
    was = next((p["room"] for p in house.pieces if args and p["id"] == args[0]), None)  # moved: from where
    piece = change(*args)
    store = room(house)
    if store is not None and piece["room"] == store["id"]:
        if not piece.get("stocked"):
            piece.update(kept_for="", stocked=house.now())
            if was and was != store["id"]:  # not new: it stood in a room of the home, perhaps someone's own
                piece["taken_from"] = was
            house.save()
    elif any(mark in piece for mark in MARKS):
        for mark in MARKS:
            piece.pop(mark, None)
        house.save()
    return piece


def check(house: House, member_id: str, piece_id: str, room_id: str) -> dict:
    """The piece she means to carry and the room she means it for, if she may: PlacementError says why not."""
    store = room(house)
    piece = next((p for p in kept(house) if p["id"] == piece_id), None)
    if store is None or piece is None:
        raise PlacementError("储物间里没有这样东西")
    if _for(house, piece) not in ("", member_id):
        raise PlacementError("那是留给别人的，不是给你的")
    shut = house.shut_rooms()
    if store["id"] in shut:
        raise PlacementError("储物间现在进不去")
    to = next((r for r in house.rooms if r["id"] == room_id), None)
    if (
        to is None
        or to.get("kind") == "hall"
        or to.get("owner") not in (None, "", member_id)
        or room_id in shut
        or room_id == store["id"]
    ):
        raise PlacementError("只能搬到自己的卧室或共用的房间")
    if to.get("owner") and sum(p["room"] == room_id for p in house.pieces) >= redecorate.BEDROOM_MAX:
        raise PlacementError(f"卧室里最多 {redecorate.BEDROOM_MAX} 件，先搬走一件")
    return piece


def carry(house: House, piece_id: str, member_id: str, room_id: str, change, reason: str = "") -> dict:
    """She has carried it over: it stands where her words say (``change``, as in redecorate), and is hers.
    Returns what happened: the piece's name, where it went in words, and the wish it came from (0: none).
    A room with no place for it leaves it in the storage room."""
    piece = check(house, member_id, piece_id, room_id)
    kind = house.all_kinds()[piece["type"]]
    name = redecorate.label(piece, kind)
    wish = int(piece.get("wish") or 0)
    there = {k: v for k, v in piece.items() if k not in ("wall", "along", "y", "at")}
    there.update(room=room_id, turn=piece.get("turn", 0))
    spot = redecorate.place_by_words(house, there, change if isinstance(change, dict) else {}, moving=piece_id)
    if "wall" in spot:
        house.hang(piece_id, room=room_id, **spot)
    else:
        house.move(piece_id, room=room_id, at=spot["at"], turn=spot["turn"])
    piece = house.piece(piece_id)
    for mark in MARKS:
        piece.pop(mark, None)
    piece.update(owner=member_id, changed_by=member_id, change_reason=reason[:200])
    house.save()
    where = redecorate.where_words(piece, kind, house.room(room_id), redecorate.on_words(house, piece))
    return {"name": name, "where": where, "wish": wish}


def told(house: House, member_id: str, owner_name: str, now: float | None = None) -> list[str]:
    """For her as she stops to think: what is in the storage room for her, or for anyone. What is there for
    somebody else she only hears of. Nothing she could take: nothing said."""
    now = time.time() if now is None else now
    kinds = house.all_kinds()
    names = {m["id"]: m["name"] for m in members.all_(house.db)}
    mine, anyones, others = [], [], []
    for p in kept(house):
        name = redecorate.label(p, kinds[p["type"]])
        who = _for(house, p)
        since = f"，{ago(now - p['stocked'])}放的"
        was = came_from(house, p, member_id)
        if who == member_id:
            mine.append(f"- {p['id']}：{name}，{owner_name}给你的{since}")
        elif not who and p.get("owner") == member_id:  # her own, carried here by the owner
            origin = f"，原来在{was}" if was else ""
            mine.append(f"- {p['id']}：{name}，是你的{origin}，{owner_name}搬过来的{since}")
        elif not who and (was or p.get("owner") in names):
            origin = f"原来在{was}" if was else f"原来是{names[p['owner']]}的"
            anyones.append(f"- {p['id']}：{name}，{origin}，{owner_name}搬过来的，没说给谁{since}")
        elif not who:
            anyones.append(f"- {p['id']}：{name}，没说给谁，谁想要都行{since}")
        else:
            others.append(f"{name}（给{names[who]}的）")
    if not mine and not anyones:
        return []
    store = room(house)
    head = (
        f"[{store['name']}里的东西] 家里的新东西都是{owner_name}放进{store['name']}的，放着等人搬。"
        "想要哪件就选 fetch，自己去搬回来摆好；不想要就放着。"
    )
    return [head, *mine, *anyones, *([f"- 还放着：{'、'.join(others)}"] if others else [])]


def arrived(house: House, member_id: str, since: float) -> str:
    """The name of something put there for her after ``since`` (the latest), or ''."""
    kinds = house.all_kinds()
    new = [p for p in kept(house) if _for(house, p) == member_id and (p.get("stocked") or 0) > since]
    return redecorate.label(new[-1], kinds[new[-1]["type"]]) if new else ""


def put_out(house: House, since: float) -> list[str]:
    """The names of what was put there for anyone after ``since`` and is still there, for telling everyone once:
    whoever wants it carries it off, and the first to go has it."""
    kinds = house.all_kinds()
    new = [p for p in kept(house) if not _for(house, p) and (p.get("stocked") or 0) > since]
    said = []
    for p in new:
        was = came_from(house, p)
        said.append(redecorate.label(p, kinds[p["type"]]) + (f"（从{was}搬来的）" if was else ""))
    return list(dict.fromkeys(said))


def came_from(house: House, piece: dict, member_id: str = "") -> str:
    """The room the owner took it out of, in words (「你的卧室」 to the one whose room it is); '' for a new thing."""
    room_ = next((r for r in house.rooms if r["id"] == piece.get("taken_from")), None)
    if room_ is None:
        return ""
    return "你的卧室" if member_id and room_.get("owner") == member_id else room_.get("name") or "别的房间"

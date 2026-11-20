"""Attention to the home at natural pauses, and changes she has thought of herself.

A room becoming unfamiliar is an opportunity to look, never a task to decorate. Offered cues and actual
observations are separate: choosing to ignore a room must neither keep interrupting her nor pretend she saw
a picture. Character movement and the passage of time alone do not create new cues.
"""

from __future__ import annotations

import hashlib
import json
import time

from . import belongings, furniture, plugins
from .db import Database
from .house import House, bedroom, room_doors

KEY = "environment:"
ROOMS_KEPT = 40
NOTICED_LEN = 240
WANT_LEN = 180
WHY_LEN = 180
ELSEWHERE_AGAIN = 20 * 3600  # the same rooms elsewhere, still unseen: not said again for this long
ELSEWHERE_SOONEST = 3 * 3600  # ...and however the house changes, not sooner than this after the last time
ELSEWHERE_SHOWN = 5


def _text(value, length: int) -> str:
    return " ".join(value.split())[:length] if isinstance(value, str) else ""


def _room(house: House, member_id: str, room: str | None) -> dict | None:
    """Only rooms she may enter; no detailed observations of another person's bedroom."""
    return next(
        (
            r
            for r in house.rooms
            if r["id"] == room
            and r.get("kind") != "hall"
            and r.get("owner") in (None, "", member_id)
            and r["id"] not in house.shut_rooms()
        ),
        None,
    )


# Things a note about a room is likely to speak of, and how to tell whether the room still has one. Her notes are
# kept in her own words: 「地毯离床有点远」 goes on being shown her after the bed has left the room, and she went on
# arranging the room round a bed that was not there, with the picture of the room in front of her.
SPOKEN_OF = (
    ("床", lambda kind: kind.get("category") == "bed"),
    ("地毯", lambda kind: kind.get("category") == "rug"),
    ("沙发", lambda kind: kind.get("category") == "sofa"),
    ("书桌", lambda kind: kind.get("category") == "desk"),
    ("电视", lambda kind: kind.get("category") == "tv"),
    ("灯", lambda kind: kind.get("category") == "lamp" or bool(kind.get("light"))),
)


def gone_since(house: House, room: str, said: str) -> list[str]:
    """What her words speak of that this room no longer has: 「床」 when she wrote of the bed and there is none."""
    kinds = house.all_kinds()
    here = [kinds[p["type"]] for p in house.pieces if p["room"] == room and p["type"] in kinds]
    said = said.replace("床头柜", "")  # a nightstand is not a bed
    return [word for word, is_one in SPOKEN_OF if word in said and not any(is_one(kind) for kind in here)]


def _stale(house: House, room: str, said: str, what: str) -> str:
    gone = gone_since(house, room, said)
    things = "、".join(gone)
    return f"现在这屋里已经没有{things}了，这是{things}还在时的{what}。" if gone else ""


def _had(house: House, room: str) -> dict[str, str]:
    """What stands in a room, by piece: kept with what she saw, to say later what has gone or come since."""
    kinds = house.all_kinds()
    return {p["id"]: furniture.kind_name(p, kinds) for p in house.pieces if p["room"] == room}


def _differs(house: House, room: str, old: dict) -> str:
    """「：少了单人床；多了落地灯」 since she last looked, when what stood there then was kept; else ''."""
    had = old.get("had")
    if not isinstance(had, dict):
        return ""
    has = _had(house, room)
    gone = [name for pid, name in had.items() if pid not in has]
    new = [name for pid, name in has.items() if pid not in had]
    said = [f"少了{'、'.join(gone)}"] if gone else []
    said += [f"多了{'、'.join(new)}"] if new else []
    return "：" + "；".join(said) if said else ""


def _read(db: Database, member_id: str) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY + member_id,))
    try:
        state = json.loads(row["value"]) if row else {}
    except (ValueError, TypeError):
        state = {}
    if not isinstance(state, dict) or not isinstance(state.get("rooms", {}), dict):
        state = {}
    return state


def _write(db: Database, member_id: str, state: dict, house: House | None = None) -> None:
    rooms = state.setdefault("rooms", {})
    if house is not None:
        rooms = {rid: row for rid, row in rooms.items() if _room(house, member_id, rid)}
    state["rooms"] = dict(sorted(rooms.items(), key=lambda item: item[1].get("at", 0), reverse=True)[:ROOMS_KEPT])
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY + member_id, json.dumps(state, ensure_ascii=False)),
    )


def fingerprint(db: Database, house: House, room: str, now: float | None = None) -> str:
    """The room's layout and meaningful object stages, independent of movement, age, and global revision.

    Use this before capturing a picture and pass it to remember_observation afterwards if a model call may
    overlap somebody else's redecorating. That newer change then remains available to notice.
    """
    now = time.time() if now is None else now
    found = next((r for r in house.rooms if r["id"] == room), None)
    if found is None:
        return ""
    kinds = house.all_kinds()
    pieces = sorted((p for p in house.pieces if p["room"] == room), key=lambda p: p["id"])
    shape = {
        "room": {
            k: found[k]
            for k in ("id", "name", "size", "at", "level", "palette", "floor", "walls", "owner")
            if k in found
        },
        "doors": room_doors(found, house.doors, house.rooms),
        "pieces": pieces,
        "kinds": {p["type"]: kinds.get(p["type"]) for p in pieces},
    }
    visible = []
    available = plugins.things(db)
    for row in db.all("SELECT piece, kind, name, owner, state, at FROM things WHERE room = ? ORDER BY piece", (room,)):
        kind = available.get(row["kind"])
        if kind is None:
            continue
        try:
            state = json.loads(row["state"])
            grown = kind.grow(state, row["at"], now) if now > row["at"] else state
            look = kind.look(grown, now)
        except Exception:  # noqa: BLE001 - a broken plugin cannot prevent ordinary life
            continue
        visible.append(
            {
                "piece": row["piece"],
                "kind": row["kind"],
                "name": row["name"],
                "owner": row["owner"],
                "look": {k: look[k] for k in ("icon", "stage", "model", "color") if k in look},
            }
        )
    shape["things"] = visible
    here = {p["id"] for p in pieces}  # a small thing left or taken away is a change worth another look
    left = [
        [t["id"], t["piece"], t["slot"], t["what"], t["form"], t["color"]]
        for t in belongings.there(db, house)
        if t["piece"] in here
    ]
    if left:  # a room with nothing lying about is the room it was before there were such things
        shape["left"] = left
    return hashlib.sha256(json.dumps(shape, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _cue(room: dict, old: dict, signature: str, house: House | None = None) -> str:
    if old.get("offered") == signature or old.get("observed") == signature:
        return ""
    name = room.get("name") or room["id"]
    if old.get("offered") or old.get("observed"):
        differs = _differs(house, room["id"], old) if house is not None else ""
        return f"你所在的{name}，布置或里面的东西和上次留意时有了变化{differs}。"
    return f"你还没有仔细看过现在这间{name}。"


def pending(db: Database, house: House, member: dict, now: float | None = None) -> str:
    """Read-only cue for the current room. Call before context(), which acknowledges its delivery."""
    mid = member["id"]
    here = house.where.get(mid, {}).get("room")
    room = _room(house, mid, here)
    if room is None:
        return ""
    state = _read(db, mid)
    return _cue(room, state.get("rooms", {}).get(here, {}), fingerprint(db, house, here, now), house)


def release_offer(db: Database, member: dict | str, room: str, signature: str) -> None:
    """A decision failed before she could receive the cue. Retry at her next ordinary pause.

    Compare the version: another concurrent observation or offer must not be undone by this failed call.
    """
    mid = member["id"] if isinstance(member, dict) else member
    with db.transaction():
        state = _read(db, mid)
        row = state.get("rooms", {}).get(room, {})
        if row.get("offered") == signature and row.get("observed") != signature:
            row.pop("offered", None)
            _write(db, mid, state)


def context(db: Database, house: House, member: dict, now: float | None = None) -> str:
    """At her own decision point: a fresh cue, known impressions, and relevant ideas she has not finished.

    Ideas resurface when newly expressed, when returning to their place, or when that place changes. Simply
    asking again in the same unchanged room is not another reminder to finish them.
    """
    now = time.time() if now is None else now
    mid = member["id"]
    here = house.where.get(mid, {}).get("room")
    with db.transaction():
        state = _read(db, mid)
        rows = state.setdefault("rooms", {})
        entered = state.get("last_room") != here
        room = _room(house, mid, here)
        cue = ""
        lines = []
        if room:
            signature = fingerprint(db, house, here, now)
            row = rows.setdefault(here, {})
            cue = _cue(room, row, signature, house)
            if cue:
                lines += ["[眼前的环境]", cue, "可以看看真实画面，也可以继续手头的事；这里没有要求你改造房间。"]
                row.update(offered=signature, at=now)
        wanted = {here, bedroom(mid)}
        for rid, row in rows.items():
            if rid not in wanted or not (place := _room(house, mid, rid)):
                continue
            name = place.get("name") or rid
            if row.get("noticed"):
                source = "看过画面时留意到" if row.get("viewed") else "根据当时的环境信息想到"
                stale = _stale(house, rid, row["noticed"], "印象")
                lines.append(
                    f"[你对{name}的印象] 之前{source}：{row['noticed']}（是当时的印象，变化后要重新看。{stale}）"
                    if stale
                    else f"[你对{name}的印象] 之前{source}：{row['noticed']}（是当时的印象，变化后要重新看）"
                )
            intent = row.get("intent") or {}
            if intent.get("status") != "open":
                continue
            key = intent.get("key")
            stale = _stale(house, rid, f"{intent['want']} {intent.get('why') or ''}", "想法")
            # Shown again when the thing it is about has gone: it is no longer the idea it was.
            if key != row.get("intent_offered") or (rid == here and (entered or cue)) or stale:
                lines.append(
                    f"[你自己还想做的·{name}] {intent['want']}"
                    + (f"；当时的理由：{intent['why']}" if intent.get("why") else "")
                    + "。这还只是你的想法，可以继续、改主意或放下，没做成不能说成做过。"
                    + stale
                )
                row["intent_offered"] = key
        state["last_room"] = here
        _write(db, mid, state, house)
    return "\n".join(lines)


def elsewhere(db: Database, house: House, member: dict, now: float | None = None) -> str:
    """The rooms she is not in that are not as she last saw them, or that she has never looked round: one line,
    for her to know. Those who walk about find what is new and use it; those who stay in their own room were told
    only of the room in front of them, and the rest of the house changed without their ever being told.

    Said once for the house as it now stands and not again for most of a day; however often the house changes,
    not more often than every few hours. Looking round a room (a look) takes it off the list."""
    now = time.time() if now is None else now
    mid = member["id"]
    here = house.where.get(mid, {}).get("room")
    with db.transaction():
        state = _read(db, mid)
        rows = state.get("rooms", {})
        changed = []
        for room in house.rooms:
            rid = room["id"]
            if rid in (here, bedroom(mid)) or not _room(house, mid, rid):
                continue
            signature = fingerprint(db, house, rid, now)
            if rows.get(rid, {}).get("observed") != signature:
                changed.append((room.get("name") or rid, f"{rid}:{signature}"))
        if not changed:
            return ""
        key = hashlib.sha256("|".join(sorted(s for _, s in changed)).encode()).hexdigest()[:16]
        told = state.get("elsewhere") or {}
        since = now - float(told.get("at") or 0)
        if since < ELSEWHERE_SOONEST or (told.get("key") == key and since < ELSEWHERE_AGAIN):
            return ""
        state["elsewhere"] = {"key": key, "at": now}
        _write(db, mid, state, house)
    names = "、".join(name for name, _ in changed[:ELSEWHERE_SHOWN])
    more = "等几间" if len(changed) > ELSEWHERE_SHOWN else ""
    return (
        f"[家里别处] {names}{more}和你上次看时不一样了，或者你还没进去好好看过。"
        "知道就行，不是要你去；想看就选 look，where 写那间屋。"
    )


def remember_observation(
    db: Database,
    house: House,
    member: dict,
    room: str,
    noticed: str = "",
    want: str = "",
    why: str = "",
    now: float | None = None,
    *,
    viewed: bool = True,
    seen_fingerprint: str | None = None,
) -> None:
    """Keep her own words, never fabricate a preference from a repeated action or a room's contents.

    viewed=False is for an intention formed from text or an experience without an actual picture. Blank want
    leaves an existing intention alone; only resolve() closes one, so silence is not mistaken for completion.
    """
    mid = member["id"]
    if _room(house, mid, room) is None:
        return
    now = time.time() if now is None else now
    noticed, want, why = _text(noticed, NOTICED_LEN), _text(want, WANT_LEN), _text(why, WHY_LEN)
    with db.transaction():
        state = _read(db, mid)
        row = state.setdefault("rooms", {}).setdefault(room, {})
        row["at"] = now
        if viewed:
            signature = seen_fingerprint if seen_fingerprint is not None else fingerprint(db, house, room, now)
            row.update(observed=signature, offered=signature, had=_had(house, room))
        if noticed:
            row.update(noticed=noticed, viewed=viewed, noticed_at=now)
        if want:
            key = hashlib.sha256((want + "\n" + why).encode()).hexdigest()
            old = row.get("intent") or {}
            if old.get("key") != key or old.get("status") != "open":
                row["intent"] = {"key": key, "want": want, "why": why, "at": now, "status": "open"}
                row.pop("intent_offered", None)
        _write(db, mid, state, house)


def intention(db: Database, member_id: str, room: str) -> str:
    """Her current open idea, for matching a later successful action to the idea that started it."""
    intent = _read(db, member_id).get("rooms", {}).get(room, {}).get("intent") or {}
    return intent.get("want", "") if intent.get("status") == "open" else ""


def resolve(
    db: Database,
    member_id: str,
    room: str,
    answer: str = "",
    now: float | None = None,
    *,
    expected_want: str | None = None,
) -> bool:
    """Explicit completion or dropping of her own intention. A failed action must not call this."""
    with db.transaction():
        state = _read(db, member_id)
        intent = state.get("rooms", {}).get(room, {}).get("intent") or {}
        if intent.get("status") != "open" or (expected_want is not None and intent.get("want") != expected_want):
            return False
        intent.update(status="closed", answer=_text(answer, NOTICED_LEN), closed=time.time() if now is None else now)
        _write(db, member_id, state)
    return True

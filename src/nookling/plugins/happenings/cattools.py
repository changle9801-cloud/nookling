"""The cat, as the home's tools (hometools.py; lively.md, 83): she goes over to it, looks at it, does one thing at a
time to it and sees how it took that (in words, and a picture where her model can look at one), gives it a name.

Before, going out to it was one choice of six, made before she had seen it, and the visit was over: what it did in
answer went into the record, not to her. Here she sees it first, and after each thing what came of it, and decides
what next, as many times as MOST_DOES, or stops.
"""

from __future__ import annotations

import math
import random

from ... import hometools
from ...tool_output import ToolOutput
from . import cat, catbond, store

MOST_DOES = 4  # things she does to it in one visit
NEAR = 1.6  # metres: by it, near enough to do something to it
DOES = {
    "watch": "在旁边看着它，什么都不做",
    "feed": "喂它：回厨房拿点吃的，或往它的碗里倒",
    "pet": "蹲下，伸手摸摸它",
    "play": "蹲下逗它玩（在花园拿根草叶，在屋里用手指）",
    "call": "招手叫它过来",
    "keep": "把它留在家里养：跟它熟了才行，留下以后它就住在家里",
}
WHICH = {"cat": {"type": "string", "description": "哪只猫的编号；只有一只时不用写"}}


def _cid(session: hometools.Session, args: dict) -> str:
    """The cat she means: the one she names, of those there are; else the one the visit is about."""
    wanted = str(args.get("cat") or "").strip().strip("「」")
    return wanted if wanted and wanted in store.cats(session.life.db) else session.state["cid"]


def _room_name(session: hometools.Session, room_id: str) -> str:
    try:
        return session.life.house.room(room_id).get("name") or "花园"
    except Exception:  # noqa: BLE001 - a room that is gone: said plainly
        return "那边"


def _near(session: hometools.Session, there: dict) -> bool:
    hers = session.life.house.where.get(session.member["id"], {})
    return bool(
        hers.get("room") == there["room"] and hers.get("at") and there.get("at")
        and math.dist(hers["at"], there["at"]) <= NEAR
    )  # fmt: skip


async def _sight(session: hometools.Session, cid: str) -> ToolOutput:
    """What she sees of it, up close: what it is doing, how it takes her, how hungry it looks, how close they are;
    and it, in a picture."""
    life, mid = session.life, session.member["id"]
    db, now = life.db, life.now()
    st = store.state(db, cid)
    there = st["there"]
    first = mid not in (st.get("known") or {})
    words = cat._scene(st, mid, first, now) + cat._named(st, mid, cat._names(db))
    cat._saw(st, mid, now)
    if mid not in st.setdefault("met", []):
        st["met"].append(mid)
    store.keep(db, cid, st)
    images = await hometools.picture(session, there["room"], cid) if st.get("model") else []
    if images:
        words += "\n附图是它此刻的样子：毛色、姿势照图里看到的说；图里看不出的（它是哪只、它对你怎样）以上面写的为准。"
    elif not st.get("model"):
        words += f"\n{cat.NOT_IN_PICTURES}。"
    return ToolOutput(f"你在{_room_name(session, there['room'])}。{words}", images)


async def go_to(session: hometools.Session, args: dict) -> ToolOutput:
    life, mid = session.life, session.member["id"]
    db, house = life.db, life.house
    cid = _cid(session, args)
    st = store.state(db, cid)
    there = st.get("there")
    if cat.lives(st) and st.get("out"):
        raise ValueError(f"{cat.called(st)}出去找吃的了，还没回来")
    if not there:
        raise ValueError("它已经不在了")
    if there["room"] in house.shut_rooms():
        raise ValueError(f"{_room_name(session, there['room'])}进不去")
    if not there.get("at"):
        there["at"] = cat._place(house, house.room(there["room"]), there.get("piece"), cat._taken(db))
        store.keep(db, cid, st)
    if cat._stand_by(house, mid, there):
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    life._doing(mid, f"🐈 在{_room_name(session, there['room'])}看猫")
    session.state["went"] = True
    return await _sight(session, cid)


async def look(session: hometools.Session, args: dict) -> ToolOutput:
    life, mid = session.life, session.member["id"]
    cid = _cid(session, args)
    st = store.state(life.db, cid)
    there = st.get("there")
    if not there:
        raise ValueError("它已经不在了")
    hers = life.house.where.get(mid, {})
    if hers.get("room") != there["room"]:
        where = _room_name(session, there["room"])
        return ToolOutput(f"你不在{where}，看不到它。它在{where}的{there['spot']}。想看清就先 go_to_cat 走过去。")
    return await _sight(session, cid)


async def do(session: hometools.Session, args: dict) -> ToolOutput:
    life, member, mid = session.life, session.member, session.member["id"]
    db, house = life.db, life.house
    does = str(args.get("do") or "").strip().lower()
    if does not in DOES:
        raise ValueError(f"do 写这几个之一：{'、'.join(DOES)}")
    if session.state.get("does", 0) >= MOST_DOES:
        raise ValueError(f"这回已经对它做了 {MOST_DOES} 件事了，让它歇歇吧")
    cid = _cid(session, args)
    st = store.state(db, cid)
    there = st.get("there")
    if not there:
        raise ValueError("它已经走了")
    if not _near(session, there):
        raise ValueError("你还没走到它旁边，先用 go_to_cat 走过去")
    bowl = cat._piece_of(house, cat.BOWL) if cat.lives(st) else None
    can_feed = cat._kitchen(house) or bowl is not None
    if does == "feed" and not can_feed:
        raise ValueError("家里没有厨房，拿不到吃的")
    after = life.now()
    if does == "keep":
        if cat.lives(st):
            raise ValueError("它已经住在家里了")
        if catbond.level(catbond.close(st, mid, after)) < cat.KEEPS_AT:
            raise ValueError("它跟你还不够熟，不肯跟你走")
    did, came, keeps = cat._act(life, member, st, does, bowl, can_feed, after)
    did = did or "，在旁边看了它一会儿"  # watching: said, for the record of each thing done
    cat._saw(st, mid, after)
    store.keep(db, cid, st)
    where = _room_name(session, st["there"]["room"])
    answered = f"。{came['words']}" if came["words"] else ""
    store.note(db, cid, f"{member['name']}在{where}{did.lstrip('，')}{answered}", after)
    if keeps:  # it lives here from now (lively.md, 75)
        store.note(db, cid, cat.move_in(db, house, st, mid, after, random.Random()), after)
        store.keep(db, cid, st)
        life.tell({"type": "house", "revision": house.revision})
    life.tell({"type": "happenings"})
    session.state["does"] = session.state.get("does", 0) + 1
    session.state.setdefault("did", []).append(did)
    st = store.state(db, cid)
    now_it = f"{cat.called(st)}{cat._does(st, after)}。" if st.get("there") else ""
    text = f"{came['words'] or '它没什么反应。'}\n现在：{now_it}{cat.state_words(st, mid, after)}"
    there = st.get("there") or {}
    images = await hometools.picture(session, there["room"], cid) if st.get("model") and there else []
    return ToolOutput(text, images)


async def name(session: hometools.Session, args: dict) -> str:
    life, member, mid = session.life, session.member, session.member["id"]
    cid = _cid(session, args)
    st = store.state(life.db, cid)
    called = cat._name(args.get("name"))
    if not called:
        raise ValueError(f"name 写一个名字（{cat.NAME_MAX} 个字以内）")
    if st.get("name"):
        raise ValueError(f"它已经叫「{st['name']}」了")
    if mid not in (st.get("known") or {}):
        raise ValueError("你还没见过它，先走过去看看")
    st["name"], st["named_by"] = called, mid
    store.keep(life.db, cid, st)
    store.note(life.db, cid, f"{member['name']}给它起名叫「{called}」", life.now())
    life.tell({"type": "happenings"})
    session.state["named"] = called
    return f"好，它现在叫「{called}」了。"


def tools() -> list[hometools.Tool]:
    """The cat's tools, as she is told of them."""
    return [
        hometools.Tool(
            "go_to_cat",
            "从你现在在的地方走到猫旁边，面朝它站着。到了会告诉你它此刻在做什么、对你来了是什么反应、饿不饿、跟你熟不熟；"
            "能看图的话附一张它的近照。",
            {"type": "object", "properties": dict(WHICH)},
            go_to,
        ),
        hometools.Tool(
            "look_at_cat",
            "再看看猫现在怎样。你在它那间屋（或花园）里才看得到；看得到时和 go_to_cat 到了时说的一样，有图就附图。",
            {"type": "object", "properties": dict(WHICH)},
            look,
        ),
        hometools.Tool(
            "cat_do",
            "在猫旁边对它做一件事，每次一件。它怎么回应由它自己定（看它跟你多熟、它正在做什么），做完会告诉你它的反应、"
            f"它现在的样子，有图就附图。一次去看它最多做 {MOST_DOES} 件。可以做的："
            + "；".join(f"{k}：{v}" for k, v in DOES.items()),
            {
                "type": "object",
                "properties": {
                    "do": {"type": "string", "enum": list(DOES), "description": "做哪件事"},
                    **WHICH,
                },
                "required": ["do"],
            },
            do,
        ),
        hometools.Tool(
            "name_cat",
            f"给还没有名字的猫起个名字（{cat.NAME_MAX} 个字以内）。见过它才能起；它有名字了就不用。",
            {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "名字"}, **WHICH},
                "required": ["name"],
            },
            name,
        ),
    ]

"""Things to do that belong to a place (lively.md, 39): light the fire, put a record on, make something to eat and
leave it for the others.

The rooms were where the furniture stood that reaches the tools; the kitchen and most of what was brought in were
scenery, to be sat on, looked at and talked about. These three need no tool and nothing from outside. Each is hers
to choose when she decides what to do anyway, like watering a plant, and none of it calls a model: she walks over,
does it, and it stays for a while as something of the house's that the others are told of and can see.

    the fire     burns a couple of hours in the fireplace; whoever is at home knows it is lit and who lit it
    the record   plays for the length of a record; what it is she says herself
    the pot      something she made stands on the stove, kept warm, for anyone to sit down to; she is told who did

Nothing is needed: nobody is hungry, no fire has to be kept in. A count a day only stops a loop.
"""

from __future__ import annotations

from ... import homeclock, memory, plugins, things
from ...db import Database
from ...house import House
from .. import Activity, Plugin, Thing

FIRE, MUSIC, MEAL = "fire", "music", "meal"  # the things; each on its own category of furniture
BURNS = 2 * 3600.0  # a fire, once lit
PLAYS = 40 * 60.0  # a record, once put on
KEEPS = 2 * 3600.0  # what was made, on the stove
NEWS = 6 * 3600.0  # who ate what she made is told her this long
EACH_A_DAY = 2  # of each, by each of them
WHAT_MAX = 16  # characters of her own words for what plays, or what she made


def _ago(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 2:
        return "刚刚"
    return f"{minutes} 分钟前" if minutes < 60 else f"{minutes // 60} 小时前"


def _left(seconds: float) -> str:
    minutes = max(1, int(seconds // 60))
    return (
        f"{minutes} 分钟"
        if minutes < 60
        else f"{minutes // 60} 小时{f' {minutes % 60} 分钟' if minutes % 60 >= 10 else ''}"
    )


# ---- the rules: each thing is what was last done to it, and how long ago ----


def burning(state: dict, now: float) -> bool:
    return bool(state.get("lit")) and now - state["lit"] < BURNS


def playing(state: dict, now: float) -> bool:
    return bool(state.get("on")) and now - state["on"] < PLAYS


def warm(state: dict, now: float) -> bool:
    return bool(state.get("made")) and now - state["made"] < KEEPS


def _same(state: dict, since: float, now: float) -> dict:
    return state  # nothing grows: what it is now is read from when it was done


def _fire_say(state: dict, now: float) -> str:
    if not burning(state, now):
        return "没生火"
    return f"生着火，{state.get('by_name') or '有人'}点的，还能烧 {_left(state['lit'] + BURNS - now)}"


def _music_say(state: dict, now: float) -> str:
    if not playing(state, now):
        return "没在放"
    what = f"《{state['what']}》" if state.get("what") else "一张唱片"
    return f"在放{what}，{state.get('by_name') or '有人'}放的"


def _meal_say(state: dict, now: float) -> str:
    if not warm(state, now):
        return "灶上没东西"
    ate = "、".join(a["name"] for a in state.get("ate") or [])
    return f"温着{state.get('by_name') or '有人'}做的{state['what']}" + (f"，{ate}吃过了" if ate else "，还没人吃")


FIRE_THING = Thing(
    label="炉火",
    on=("fire",),
    start=dict,
    grow=_same,
    say=_fire_say,
    look=lambda state, now: {"icon": "🔥" if burning(state, now) else "", "scale": 1.0},
    acts={},
)
MUSIC_THING = Thing(
    label="唱片",
    on=("music",),
    start=dict,
    grow=_same,
    say=_music_say,
    look=lambda state, now: {"icon": "🎵" if playing(state, now) else "", "scale": 1.0},
    acts={},
)
MEAL_THING = Thing(
    label="灶上的",
    on=("stove",),
    start=dict,
    grow=_same,
    say=_meal_say,
    look=lambda state, now: {"icon": "🍲" if warm(state, now) else "", "scale": 1.0},
    acts={},
)


# ---- what members do ----


def _on(db: Database) -> bool:
    return FIRE in plugins.things(db)


def _reachable(db: Database, kind: str, mid: str, now: float) -> list[dict]:
    """The things of a kind in rooms she can walk into: the shared ones, and her own."""
    house = House(db)
    shut = house.shut_rooms()
    open_to_her = {
        r["id"]
        for r in house.rooms
        if r.get("kind") != "hall" and r.get("owner") in (None, "", mid) and r["id"] not in shut
    }
    return [t for t in things.all_(db, now) if t["kind"] == kind and t["room"] in open_to_her]


def _done_today(db: Database, mid: str, action: str, now: float) -> int:
    row = db.one(
        "SELECT count(*) AS n FROM activities WHERE member = ? AND action = ? AND status = 'done' AND at >= ?",
        (mid, action, homeclock.start_of_day(db, now)),
    )
    return row["n"]


def _may(db: Database, mid: str, action: str, now: float) -> bool:
    return _on(db) and _done_today(db, mid, action, now) < EACH_A_DAY


def _fire_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if not _may(db, mid, "fire", now):
        return None
    cold = [t for t in _reachable(db, FIRE, mid, now) if not burning(t["state"], now)]
    if not cold:
        return None
    where = "、".join(f"[{t['id']}] {t['place']}的壁炉" for t in cold[:3])
    return (
        "生火：把壁炉点上，能烧两个小时左右，家里人都会知道那间屋生着火，想来的会过来坐。不为了什么，想点就点。"
        f'JSON 里加上 "thing": 编号。没生火的：{where}。'
    )


def _record_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if not _may(db, mid, "record", now):
        return None
    quiet = [t for t in _reachable(db, MUSIC, mid, now) if not playing(t["state"], now)]
    if not quiet:
        return None
    where = "、".join(f"[{t['id']}] {t['place']}的唱片机" for t in quiet[:3])
    return (
        "放张唱片：放什么你自己说，一张放四十分钟左右，那间屋里的人都听得见。"
        f'JSON 里加上 "thing": 编号, "what": 放的是什么（十来个字，你自己的话）。现在没在放的：{where}。'
    )


def _cook_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if not _may(db, mid, "cook", now):
        return None
    free = [t for t in _reachable(db, MEAL, mid, now) if not warm(t["state"], now)]
    if not free:
        return None
    where = "、".join(f"[{t['id']}] {t['place']}的灶台" for t in free[:3])
    return (
        "做点吃的：做什么你自己定，做好了在灶上温着，谁想吃自己来盛，谁吃了你会知道。不是到点吃饭，想做才做。"
        f'JSON 里加上 "thing": 编号, "what": 做的是什么（十来个字）。空着的：{where}。'
    )


def _uneaten(db: Database, mid: str, now: float) -> list[dict]:
    return [
        t
        for t in _reachable(db, MEAL, mid, now)
        if warm(t["state"], now) and mid not in {a["id"] for a in t["state"].get("ate") or []}
    ]


def _eat_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if not _may(db, mid, "eat", now):
        return None
    there = _uneaten(db, mid, now)
    if not there:
        return None

    def by(state: dict) -> str:
        return "你自己" if state["by"] == mid else state["by_name"]

    listed = "、".join(f"[{t['id']}] {t['place']}灶上{by(t['state'])}做的{t['state']['what']}" for t in there[:3])
    return f'去吃一点：{listed}。想吃才去。JSON 里加上 "thing": 编号。'


def _thing(db: Database, decision: dict, kind: str, called: str) -> dict:
    try:
        t = things.get(db, int(decision.get("thing")))
    except (TypeError, ValueError):
        t = None
    if t is None or t["kind"] != kind:
        # She did not say which, or gave something else's number: with one in the house there is no which. (The
        # first evening one of them went to eat what another had made and was turned away for not naming the stove.)
        only = [x for x in things.all_(db) if x["kind"] == kind]
        if len(only) != 1:
            raise ValueError(f"没说是哪个{called}，或者没有这个{called}")
        t = only[0]
    return t


def _hers_to_reach(db: Database, t: dict, mid: str, now: float) -> None:
    if t["id"] not in {x["id"] for x in _reachable(db, t["kind"], mid, now)}:
        raise ValueError("那是别人的卧室里的，或者现在进不去的房间")


def _stand_at(life, member: dict, t: dict, doing: str) -> None:
    """She walks over and stands at it."""
    house, mid = life.house, member["id"]
    piece = next((p for p in house.pieces if p["id"] == t["piece"]), None)
    if piece and house.wander(mid, "stand", piece["room"], piece, "use"):
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    life._doing(mid, doing)


def _what(decision: dict, otherwise: str = "") -> str:
    return " ".join(str(decision.get("what") or "").strip().strip("《》").split())[:WHAT_MAX] or otherwise


def _felt(decision: dict) -> str:
    return " ".join(str(decision.get("felt") or "").split())[:20]


def _check(db: Database, mid: str, action: str, now: float) -> None:
    if not _on(db):
        raise ValueError("这个还没有启用")
    if _done_today(db, mid, action, now) >= EACH_A_DAY:
        raise ValueError(f"今天已经做过 {EACH_A_DAY} 回了")


async def _light(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    _check(db, mid, "fire", now)
    t = _thing(db, decision, FIRE, "壁炉")
    _hers_to_reach(db, t, mid, now)
    if burning(t["state"], now):
        raise ValueError(f"{t['place']}的壁炉已经生着火了")
    _stand_at(life, member, t, "🔥 在生火")
    things.put(db, t, {"lit": now, "by": mid, "by_name": member["name"]}, now)
    life.tell({"type": "things"})
    life._remember(mid, f"在{t['place']}把壁炉点上了", f"thing:{t['id']}", felt=_felt(decision))
    return f"把{t['place']}的壁炉点上了", f"thing:{t['id']}"


async def _play(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    _check(db, mid, "record", now)
    t = _thing(db, decision, MUSIC, "唱片机")
    _hers_to_reach(db, t, mid, now)
    if playing(t["state"], now):
        raise ValueError(f"{t['place']}的唱片机正放着呢，等它放完")
    what = _what(decision)
    _stand_at(life, member, t, "🎵 在放唱片")
    things.put(db, t, {"on": now, "by": mid, "by_name": member["name"], "what": what}, now)
    life.tell({"type": "things"})
    called = f"《{what}》" if what else "一张唱片"
    life._remember(mid, f"在{t['place']}放了{called}", f"thing:{t['id']}", felt=_felt(decision))
    return f"在{t['place']}放了{called}", f"thing:{t['id']}"


async def _cook(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    _check(db, mid, "cook", now)
    t = _thing(db, decision, MEAL, "灶台")
    _hers_to_reach(db, t, mid, now)
    if warm(t["state"], now):
        raise ValueError(f"{t['place']}的灶上还温着{t['state']['what']}，吃完了再做")
    what = _what(decision)
    if not what:
        raise ValueError("没说做的是什么")
    _stand_at(life, member, t, f"🍳 在做{what}")
    things.put(db, t, {"made": now, "by": mid, "by_name": member["name"], "what": what, "ate": []}, now)
    life.tell({"type": "things"})
    life._remember(mid, f"在{t['place']}做了{what}，在灶上温着，谁想吃自己盛", f"thing:{t['id']}", felt=_felt(decision))
    return f"在{t['place']}做了{what}，在灶上温着", f"thing:{t['id']}"


async def _eat(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    _check(db, mid, "eat", now)
    t = _thing(db, decision, MEAL, "灶台")
    _hers_to_reach(db, t, mid, now)
    state = t["state"]
    if not warm(state, now):
        raise ValueError(f"{t['place']}的灶上已经没东西了")
    if mid in {a["id"] for a in state.get("ate") or []}:
        raise ValueError(f"{state['what']}你已经吃过了")
    # At a table in that room if a seat is free, else standing by the stove with a bowl.
    house = life.house
    seats = [s for s in house.free_seats(t["room"], mid) if house.all_kinds()[s[0]["type"]]["category"] == "table"]
    if seats and house.wander(mid, "seat", seats[0][0], seats[0][1]):
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
        life._doing(mid, f"🥣 在吃{state['what']}")
    else:
        _stand_at(life, member, t, f"🥣 在吃{state['what']}")
    ate = [*(state.get("ate") or []), {"id": mid, "name": member["name"], "at": now}]
    things.put(db, t, {**state, "ate": ate}, now)
    life.tell({"type": "things"})
    felt = _felt(decision)
    if state["by"] == mid:
        life._remember(mid, f"吃了自己做的{state['what']}", f"thing:{t['id']}", felt=felt)
        return f"吃了自己做的{state['what']}", f"thing:{t['id']}"
    said = f"，觉得{felt}" if felt else ""
    memory.add(
        db, state["by"], "experience", f"{member['name']}吃了你做的{state['what']}{said}", source=f"thing:{t['id']}"
    )
    life._remember(mid, f"吃了{state['by_name']}做的{state['what']}", f"thing:{t['id']}", felt=felt)
    return f"吃了{state['by_name']}做的{state['what']}", f"thing:{t['id']}"


# ---- what everyone at home is told ----


def told(db: Database, house: House, member_id: str, now: float | None = None) -> list[str]:
    """What is lit, playing and on the stove now, and who ate what she made."""
    if not _on(db):
        return []
    now = things.clock() if now is None else now
    lines = []
    for t in things.all_(db, now):
        state = t["state"]
        if t["kind"] == FIRE and burning(state, now):
            who = "你" if state["by"] == member_id else state["by_name"]
            lines.append(f"- {t['place']}的壁炉生着火（{who}{_ago(now - state['lit'])}点的）")
        elif t["kind"] == MUSIC and playing(state, now):
            who = "你" if state["by"] == member_id else state["by_name"]
            what = f"《{state['what']}》" if state.get("what") else "一张唱片"
            lines.append(f"- {t['place']}在放{what}（{who}放的）")
        elif t["kind"] == MEAL and state.get("made") and now - state["made"] < max(KEEPS, NEWS):
            ate = state.get("ate") or []
            if state["by"] == member_id:
                others = "、".join(a["name"] for a in ate if a["id"] != member_id)
                if others:
                    lines.append(f"- 你做的{state['what']}，{others}吃了")
                elif warm(state, now):
                    lines.append(f"- 你做的{state['what']}还在{t['place']}的灶上温着，还没人来吃")
            elif warm(state, now):
                mine = "你吃过了" if any(a["id"] == member_id for a in ate) else "你还没吃，想吃可以去（eat）"
                made = f"{state['by_name']}{_ago(now - state['made'])}做的{state['what']}"
                lines.append(f"- {t['place']}的灶上温着{made}（{mine}）")
    return ["[家里现在]（知道就行，不是要你做什么）", *lines] if lines else []


def in_room(db: Database, room_id: str, now: float | None = None) -> list[str]:
    """What is lit, playing or on the stove in a room, for someone looking round it."""
    if not _on(db):
        return []
    now = things.clock() if now is None else now
    out = []
    for t in things.all_(db, now):
        if t["room"] != room_id or t["kind"] not in (FIRE, MUSIC, MEAL):
            continue
        thing = PLUGIN.things[t["kind"]]
        if thing.look(t["state"], now)["icon"]:
            out.append({FIRE: "壁炉", MUSIC: "唱片机", MEAL: "灶台"}[t["kind"]] + thing.say(t["state"], now))
    return out


PLUGIN = Plugin(
    name="hearth",
    title="炉火、唱片和灶台",
    tagline="生火、放唱片、做点吃的留给家人",
    i18n={
        "en": {
            "title": "Fire, records and the stove",
            "tagline": "Light the fire, put a record on, make something to eat for the others",
            "about": (
                "Things to do that belong to a place and need no tool: a member lights the fireplace, puts a record "
                "on, or makes something and leaves it warm on the stove for anyone to sit down to. The others are "
                "told what is lit, playing and cooked, and whoever made it learns who ate. Nothing is needed, "
                "nobody gets hungry; all of it is worked out by time, at no cost."
            ),
        }
    },
    about=(
        "属于某个地方、不靠工具的事：家人可以把壁炉点上、放张唱片、做点吃的在灶上温着，谁想吃自己来盛。"
        "家里人会知道哪里生着火、放着什么、灶上有什么，做的人会知道谁吃了。"
        "没有饿不饿、该不该，想做才做；全按时间算，不花钱。"
    ),
    things={FIRE: FIRE_THING, MUSIC: MUSIC_THING, MEAL: MEAL_THING},
    activities={
        "fire": Activity(label="生火", line=_fire_line, run=_light),
        "record": Activity(label="放唱片", line=_record_line, run=_play),
        "cook": Activity(label="做吃的", line=_cook_line, run=_cook),
        "eat": Activity(label="吃一点", line=_eat_line, run=_eat),
    },
)

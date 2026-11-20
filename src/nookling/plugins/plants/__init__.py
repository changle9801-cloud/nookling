"""Plants (living-things.md, 3): every pot in the house can hold a plant. A member plants one when she likes,
waters it, and it grows by itself, a stage every few days while it has water: 种子, 发芽, 长叶, 花苞, 开花, and
after a while the flowers are over and the pot can be planted again. Left dry it stops growing, then wilts
(watering brings it back), then dies.

All of it is rules worked out from the time that has passed (things.py), never a model: planting and watering
are activities she chooses when she decides what to do anyway, and they only change the state. The owner can
water from the page too.
"""

from __future__ import annotations

from dataclasses import dataclass

from ... import members, memory, owner, plugins, things
from ...db import Database
from ...house import House, bedroom
from .. import Act, Activity, Plugin, Thing
from . import own

DAY = 86400.0
WILT_AFTER = 1 * DAY  # dry this long past when it needed water: wilted
DIE_AFTER = 3 * DAY  # ...this long: dead
WATER_AGAIN = 16 * 3600.0  # watered less than this ago: no need yet (about once a day at most)
GROWING_EACH = 2  # plants of hers still growing at once, at most
NAME_MAX = 12

STAGES = ("种子", "发芽", "长叶", "花苞", "开花", "谢了")
BLOOM, OVER = 4, 5
SAID = ("刚种下，还是颗种子", "发芽了", "长出了叶子", "长出了花苞", "开花了")
ICONS = ("🌰", "🌱", "🌿", "🌷")  # before it blooms; in bloom, its own flower
SCALES = (0.5, 0.62, 0.78, 0.9, 1.0, 0.85)
# One the owner made, by how many stages it grows through before it is full grown: a word for each.
GROWING = (
    ("刚种下",),
    ("刚种下", "长出来了"),
    ("刚种下", "冒头了", "快长成了"),
    ("刚种下", "冒头了", "长大了些", "快长成了"),
    ("刚种下", "冒头了", "长大了些", "又大了一圈", "快长成了"),
)


@dataclass(frozen=True)
class Species:
    thirst: float  # days it goes on one watering
    days: tuple[float, ...]  # days of growing (with water) to each next stage: 发芽, 长叶, 花苞, 开花
    lasts: float  # days it is in bloom
    about: str
    flower: str  # how it looks in bloom
    # A plant the owner made (own.py): a model for each stage, the first as it is planted, and what is said of
    # it full grown. The flowers that come with the home have neither: they only change size.
    models: tuple = ()
    grown: str = ""
    withered: dict | None = None  # how it looks dead or over, when the owner picked a model for that
    notes: tuple = ()  # what the owner said of it at each stage, in place of the home's word ('' : the word)
    withered_note: str = ""


SPECIES = {
    "向日葵": Species(2, (1, 2, 2, 2), 5, "一周左右开花，两天浇一次", "🌻"),
    "薄荷": Species(1, (1, 1, 2, 2), 6, "长得快，要天天浇水", "🌼"),
    "多肉": Species(4, (1, 3, 4, 5), 10, "耐旱，长得慢，几天浇一次就行", "🌵"),
    "绣球": Species(1, (2, 3, 3, 3), 8, "娇气，要天天浇，开得最好看", "💠"),
    "月季": Species(2, (2, 2, 3, 3), 7, "两天浇一次，十天左右开花", "🌹"),
}


# ---- the rules ----


def species(state: dict) -> Species | None:
    made = state.get("own")  # the owner's own: what it is made of was copied into it when it was planted
    if made:
        try:
            return Species(
                float(made["thirst"]),
                tuple(float(d) for d in made["days"]),
                float(made["lasts"]),
                "",
                made.get("icon") or own.ICON,
                tuple(made["models"]),
                made.get("grown") or own.GROWN,
                made.get("withered") or None,
                tuple(str(n or "") for n in made.get("notes") or ()),
                str(made.get("withered_note") or ""),
            )
        except (KeyError, TypeError, ValueError):
            return None
    return SPECIES.get(state.get("species") or "")


def stage_of(sp: Species, growth: float) -> int:
    total = 0.0
    for i, days in enumerate(sp.days):
        total += days * DAY
        if growth < total:
            return i
    return len(sp.days)  # full grown: in bloom


def condition(state: dict, now: float) -> dict:
    """How it is now: its stage, and whether it is thirsty (stopped growing), wilted, dead, over."""
    sp = species(state)
    if sp is None:
        return {"stage": None, "empty": True}
    stage = stage_of(sp, state["growth"])
    bloomed = state.get("bloomed")
    over = bloomed is not None and now - bloomed >= sp.lasts * DAY
    if over:
        stage = len(sp.days) + 1
    dry = now - (state["water"] + sp.thirst * DAY)  # > 0: past when it needed water
    dead = not over and dry >= DIE_AFTER
    return {
        "stage": stage,
        "empty": False,
        "over": over,
        "dead": dead,
        "wilted": not over and not dead and dry >= WILT_AFTER,
        "thirsty": not over and not dead and dry >= 0,
        "watered_lately": now - state["water"] < WATER_AGAIN,
    }


def start() -> dict:
    return {}  # an empty pot


def planted(kind: str, now: float, by: str, made: dict | None = None) -> dict:
    """A plant just planted. ``made``: what one of the owner's own is made of (own.as_planted)."""
    state = {"species": kind, "planted": now, "water": now, "growth": 0.0, "bloomed": None, "by": by}
    return {**state, "own": made} if made else state


def grow(state: dict, since: float, now: float) -> dict:
    """It grows while it has water, and not once it is in bloom."""
    sp = species(state)
    if sp is None or state.get("bloomed") is not None:
        return state
    began = max(since, state["water"])
    gained = max(0.0, min(now, state["water"] + sp.thirst * DAY) - began)
    if not gained:
        return state
    out = {**state, "growth": state["growth"] + gained}
    need = sum(sp.days) * DAY
    if out["growth"] >= need:
        out["bloomed"] = began + (need - state["growth"])  # when it came into flower
    return out


def why_not_water(state: dict, now: float) -> str | None:
    c = condition(state, now)
    if c["empty"]:
        return "还没种东西"
    if c["dead"]:
        return "已经枯了，浇水也救不回来了"
    if c["over"]:
        return "已经过季了" if state.get("own") else "花已经谢了"
    if c["watered_lately"]:
        return "刚浇过，不用再浇"
    return None


def watered(state: dict, now: float, by: str) -> dict:
    return {**state, "water": now, "by": by}


def plantable(state: dict, now: float) -> bool:
    c = condition(state, now)
    return c["empty"] or c["dead"] or c["over"]


def say(state: dict, now: float) -> str:
    c = condition(state, now)
    if c["empty"]:
        return "空花盆，可以种点什么"
    kind = state["species"]
    gone = species(state).withered_note
    if c["dead"]:
        return f"{kind}，太久没浇水，枯死了" + (f"：{gone}" if gone else "")
    if c["over"]:
        return f"{kind}，{'过季了' if state.get('own') else '花谢了'}" + (f"：{gone}" if gone else "") + "，可以重新种"
    said = f"{kind}，{_said(species(state), c['stage'])}"
    if c["wilted"]:
        return said + "，太久没浇水，蔫了"
    if c["thirsty"]:
        return said + "，缺水了，不浇就不长"
    return said + ("，今天浇过水" if c["watered_lately"] else "")


def _said(sp: Species, stage: int) -> str:
    """How far along it is, in a word: the flowers have their own; one the owner made goes by how many stages
    it has."""
    if not sp.models:
        return SAID[stage]
    if stage < len(sp.notes) and sp.notes[stage]:  # what the owner wrote for it
        return sp.notes[stage]
    last = len(sp.days)
    if stage >= last:
        return sp.grown
    return GROWING[min(last, len(GROWING)) - 1][min(stage, len(GROWING) - 1)]


def look(state: dict, now: float) -> dict:
    c = condition(state, now)
    if c["empty"]:
        # Bare earth, where the pot has a part of its own for what grows in it (the page hides that part).
        return {"icon": "", "scale": 1.0, "bare": True}
    sp = species(state)
    if sp.models:  # the owner's own: the model of the stage it is at, at the size it comes
        model = sp.models[min(c["stage"], len(sp.models) - 1)]
        if c["dead"]:  # withered, as the owner's model for it; without one, the stage it died at, shrunk
            return {"icon": "🍂", "scale": 1.0 if sp.withered else 0.8, "model": sp.withered or model}
        if c["over"]:
            return {"icon": "🍂", "scale": 1.0, "model": sp.withered or model}
        if c["wilted"]:
            return {"icon": "🥀", "scale": 0.85, "model": model}
        icon = sp.flower if c["stage"] >= len(sp.days) else ICONS[min(c["stage"], 2)]
        return {"icon": icon + ("💧" if c["thirsty"] else ""), "scale": 1.0, "model": model}
    if c["dead"]:
        return {"icon": "🍂", "scale": 0.7}
    if c["over"]:
        return {"icon": "🍂", "scale": SCALES[OVER]}
    icon = sp.flower if c["stage"] == BLOOM else ICONS[c["stage"]]
    if c["wilted"]:
        return {"icon": "🥀", "scale": SCALES[c["stage"]] * 0.85}
    return {"icon": icon + ("💧" if c["thirsty"] else ""), "scale": SCALES[c["stage"]]}


PLANT = Thing(
    label="盆栽",
    on=("plant",),
    start=start,
    grow=grow,
    say=say,
    look=look,
    acts={"water": Act("浇水", why_not_water, lambda state, now: watered(state, now, "owner"))},
)


# ---- what members do: plant one, water ----


def _plants(db: Database) -> list[dict]:
    return [t for t in things.all_(db) if t["kind"] == "plant"]


def _plant_rooms(house: House, mid: str) -> list[dict]:
    shut = house.shut_rooms()
    return [
        r for r in house.rooms if r.get("kind") != "hall" and r.get("owner") in (None, "", mid) and r["id"] not in shut
    ]


def _hers_to_plant(t: dict, mid: str, house: House) -> bool:
    """Shared pots are available; another member's pot or room stays theirs, even after a plant dies."""
    piece = next((p for p in house.pieces if p["id"] == t["piece"]), None)
    return (
        t["room"] in {r["id"] for r in _plant_rooms(house, mid)}
        and t.get("owner") in (None, "", mid)
        and piece is not None
        and piece.get("owner") in (None, "", mid)
    )


def _called(t: dict) -> str:
    return f"《{t['name']}》" if t["name"] else f"那盆{t['state'].get('species', '花')}"


def _growing(db: Database, mid: str, now: float) -> int:
    return sum(
        1
        for t in _plants(db)
        if t["owner"] == mid and not condition(t["state"], now)["empty"] and not plantable(t["state"], now)
    )


def _plant_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if "plant" not in plugins.things(db) or _growing(db, mid, now) >= GROWING_EACH:
        return None
    house = House(db)
    pots = [t for t in _plants(db) if _hers_to_plant(t, mid, house) and plantable(t["state"], now)]
    if not pots:  # a pot is a thing like any other: she asks the owner for one (storage.py)
        return None
    names = _pot_names(house)  # in a garden it is a bed, not a pot
    pots.sort(key=lambda t: t["piece"] not in names)  # those anything can be planted in are said first

    def called(t: dict) -> str:
        return f"{'你卧室' if t['room'] == bedroom(mid) else t['place']}的{names.get(t['piece'], '花盆')}"

    where = "、".join(f"[{t['id']}] {called(t)}" for t in pots[:8])
    kinds = "、".join(f"{k}（{s.about}）" for k, s in SPECIES.items())
    line = (
        "种一盆花：挑个花盆种你喜欢的花，种了以后要记得浇水，它会一天天长大开花。"
        'JSON 里加上 "thing": 花盆编号, "species": 品种, "name": 给它起的名字（可以不起）。'
        f"空着的花盆：{where}。能种的：{kinds}。"
    )
    # The owner's own (own.py): where there is a pot they can grow in.
    made = own.all_(db)
    if made and any(t["piece"] in names for t in pots):
        theirs = "、".join(f"{m['name']}（{own.about(m)}）" for m in made[:8])
        kinds_of_pot = "、".join(sorted(set(names.values())))
        line += f"还有家里自己的：{theirs}；这些只能种在{kinds_of_pot}里，会一个阶段一个样子地长。"
    return line


def _pot_names(house: House) -> dict[str, str]:
    """The pots whose plant stands apart from the pot (a flower bed, a clay pot), by piece, and what each is
    called: one of the owner's own plants can be grown in these, its model changing as it grows."""
    kinds = house.all_kinds()
    out = {}
    for p in house.pieces:
        kind = kinds.get(p["type"]) or {}
        if (kind.get("model") or {}).get("grows"):
            out[p["id"]] = kind.get("name") or "花坛"
    return out


def _waterable(db: Database, mid: str, now: float) -> list[dict]:
    """Hers that could do with water, and others' that are thirsty: she may help."""
    out = []
    for t in _plants(db):
        if why_not_water(t["state"], now) is not None:
            continue
        if t["owner"] == mid or condition(t["state"], now)["thirsty"]:
            out.append(t)
    return sorted(out, key=lambda t: t["owner"] != mid)


def _water_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    plants = _waterable(db, mid, now)
    if not plants:
        return None
    names = {m["id"]: m["name"] for m in members.all_(db)}
    listed = []
    for t in plants[:6]:
        whose = "你的" if t["owner"] == mid else f"{names.get(t['owner'], '大家')}的"
        listed.append(f"[{t['id']}] {whose}{_called(t)}（在{t['place']}，{say(t['state'], now)}）")
    return f'给花浇水。JSON 里加上 "thing": 编号。{"、".join(listed)}'


def _go_to(life, member: dict, t: dict, doing: str) -> None:
    """She walks over to the pot and stands at it."""
    house, mid = life.house, member["id"]
    piece = next((p for p in house.pieces if p["id"] == t["piece"]), None)
    if piece and house.wander(mid, "stand", piece["room"], piece, "use"):
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    life._doing(mid, doing)


def _thing(db: Database, decision: dict) -> dict:
    try:
        t = things.get(db, int(decision.get("thing")))
    except (TypeError, ValueError):
        t = None
    if t is None or t["kind"] != "plant":
        raise ValueError("没说是哪个花盆，或者没有这个花盆")
    return t


async def _plant(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    if "plant" not in plugins.things(db):
        raise ValueError("盆栽还没有启用")
    if _growing(db, mid, now) >= GROWING_EACH:
        raise ValueError(f"已经在养 {GROWING_EACH} 盆了")
    kind = str(decision.get("species") or "").strip()
    made = None if kind in SPECIES else own.get(db, kind)
    if kind not in SPECIES and made is None:
        raise ValueError(f"没有「{kind}」这种花可以种")
    name = str(decision.get("name") or "").strip().strip("《》")[:NAME_MAX]
    if decision.get("thing") in (None, "", 0, "0"):
        asked = owner.name(db) or "主人"
        raise ValueError(f"没有说种在哪个花盆。没有空花盆的话，先找{asked}要一个（wish），到了储物间自己去搬")
    t = _thing(db, decision)
    if not _hers_to_plant(t, mid, life.house):
        raise ValueError("那是别人卧室里的花盆、别人自己的花盆，或现在进不去的房间")
    if not plantable(t["state"], now):
        raise ValueError("那个花盆里已经种着东西了")
    if made is not None:
        names = _pot_names(life.house)
        if t["piece"] not in names:
            fits = "、".join(sorted(set(names.values()))) or "花坛"
            raise ValueError(f"「{kind}」要种在{fits}里，那个花盆种不了")
    t = things.put(db, t, planted(kind, now, mid, own.as_planted(made) if made else None), now, owner=mid, name=name)
    _go_to(life, member, t, f"🌱 在种{kind}")
    life.tell({"type": "things"})
    where = "自己卧室" if t["room"] == bedroom(mid) else t["place"]
    called = f"《{name}》" if name else ""
    life._remember(mid, f"在{where}种了一盆{kind}{called}，要记得浇水", f"thing:{t['id']}")
    return f"在{where}种了一盆{kind}{called}", f"thing:{t['id']}"


async def _water(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    t = _thing(db, decision)
    why = why_not_water(t["state"], now)
    if why:
        raise ValueError(f"{_called(t)}{why}")
    _go_to(life, member, t, "💧 在浇水")
    t = things.put(db, t, watered(t["state"], now, mid), now)
    life.tell({"type": "things"})
    if t["owner"] and t["owner"] != mid:
        owner = members.get(db, t["owner"])
        whose = owner["name"] if owner else "别人"
        memory.add(db, t["owner"], "experience", f"{member['name']}帮你给{_called(t)}浇了水", source=f"thing:{t['id']}")
        life._remember(mid, f"帮{whose}给{_called(t)}浇了水", f"thing:{t['id']}")
        return f"帮{whose}给{_called(t)}浇了水", f"thing:{t['id']}"
    return f"给{_called(t)}浇了水", f"thing:{t['id']}"


PLUGIN = Plugin(
    name="plants",
    title="盆栽",
    tagline="花盆里种花，浇水就长",
    i18n={
        "en": {
            "title": "Plants",
            "tagline": "Plant flowers in the pots; water them and they grow",
            "about": (
                "Every pot in the house can hold a flower: the family picks and plants them and remembers to water "
                "them, and they grow and bloom day by day; left dry they wilt and die. All worked out by time, at no "
                "cost."
            ),
        }
    },
    about="家里的花盆可以种花：家人们自己挑品种种下、记得浇水，花会一天天长大开花；太久不浇会蔫、会枯。"
    "长得怎样都按时间算，不花钱；浇水、种花也不另外调用模型。",
    things={"plant": PLANT},
    activities={
        "plant": Activity(label="种花", line=_plant_line, run=_plant),
        "water": Activity(label="浇花", line=_water_line, run=_water),
    },
)

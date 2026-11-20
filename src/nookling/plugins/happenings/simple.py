"""Happenings that are all said in a few fields (lively.md, 67): the weather, and what the owner is to write.

The cat has rules of its own. Rain and snow have none: each is how often it comes, how long it lasts, in which
months, what those indoors and those under the open sky are told while it lasts and for a while after, the reason
it gives someone caught out in it, what it does to the home (rain: what is planted under the open sky counts as
watered), and what the page draws. A happening the owner writes on the 事件 page is to be one more such entry; that
page's form is not here yet, the fields are.

Weather is known to everybody: it is heard and seen from indoors. Only who is out in it gets a turn for it.

Out of the rain at a run, and tracks in the snow (lively.md, 68). The first real rain found one of them in the
garden: she went in, at her usual walk, and said nothing of it. Going in is still hers to choose; when she does,
on the turn the rain gave her, she runs (``run``), and the home keeps for her that she ran in and got wet. Snow
keeps who walked out in it (``tracks``): the next one out there is told whose they are, once.
"""

from __future__ import annotations

from ... import homeclock, members, plugins, things
from ...db import Database
from ...house import House, outdoors
from . import store

H, D = 3600.0, 86400.0
CAUGHT_WITHIN = 30 * 60  # seconds after it starts that being out in it is still a reason for her turn
SLOT_WAIT = H  # another of the same slot is on: tried again this much later
HEAD = "[天气]（知道就行，不是要你做什么）"

RAIN = {
    "id": "rain",
    "title": "下雨",
    "icon": "🌧️",
    "about": (
        "屋里的人都听得见；雨刚下时正在露天地方的人会被淋到，轮到她先反应。雨一下，种在露天的花就算浇过了，"
        "页面上也看得到雨。勾了「以后也自己下」：隔两到五天一场，每场一到四个小时。"
    ),
    "slot": "weather",  # one thing falls from the sky at a time
    "sky": "rain",  # what the page draws falling
    "first": (6 * H, 30 * H),
    "every": (2 * D, 5 * D),
    "lasts": (1 * H, 4 * H),
    "months": None,
    "began": "下雨了",
    "ended": "雨停了",
    "going": "正在下雨",
    "indoors": "外面在下雨，雨点打在窗上。",
    "outdoors": "雨正下着，你在露天的地方，身上淋着了。想躲雨就回屋里去。",
    "here": "这儿正下着雨，地上是湿的",
    "caught": "下雨了，你还在{room}，淋着了",
    "after": "雨停了有一会儿了，露天的地还湿着，种在露天的花这回不用浇。",
    "after_for": 3 * H,
    "effects": ("water",),
    "run": "下雨了，你从{room}跑回了{to}，头发和衣服淋湿了一点。",  # kept for her when she goes in on that turn
}
SNOW = {
    "id": "snow",
    "title": "下雪",
    "icon": "🌨️",
    "about": (
        "屋里的人都看得见窗外白了；雪刚下时正在露天地方的人先反应。页面上看得到雪，草地会白。"
        "勾了「以后也自己下」：只在十二月到二月，隔三到七天一场，每场两到六个小时。"
    ),
    "slot": "weather",
    "sky": "snow",
    "first": (6 * H, 30 * H),
    "every": (3 * D, 7 * D),
    "lasts": (2 * H, 6 * H),
    "months": (12, 1, 2),
    "began": "下雪了",
    "ended": "雪停了",
    "going": "正在下雪",
    "indoors": "外面在下雪，窗外白了一层。",
    "outdoors": "雪正下着，你在露天的地方，雪落在头上、肩上。",
    "here": "这儿正下着雪，地上积了薄薄一层",
    "caught": "下雪了，你正在{room}",
    "after": "雪停了有一会儿了，露天的地方还积着一层雪。",
    "after_for": 6 * H,
    "effects": (),
    "tracks": "雪地上有一串脚印，是{who}踩的。",  # said to the next one out there, once for each who walked
}


def _watered(db: Database, house: House, now: float) -> int:
    """What is planted under the open sky counts as watered just now. Returns how many."""
    if "plant" not in plugins.things(db):
        return 0
    from ..plants import condition  # the plants' own word on what is alive

    out = {r["id"] for r in house.rooms if outdoors(r)}
    done = 0
    for t in things.all_(db, now):
        if t["kind"] != "plant" or t["room"] not in out:
            continue
        c = condition(t["state"], now)
        if c["empty"] or c.get("dead") or c.get("over"):
            continue
        things.put(db, t, {**t["state"], "water": now}, now)
        done += 1
    return done


EFFECTS = {"water": _watered}


class Simple:
    """One happening, from its fields."""

    def __init__(self, spec: dict):
        self.spec = spec
        self.ID, self.TITLE, self.ICON, self.ABOUT = spec["id"], spec["title"], spec["icon"], spec["about"]
        self.SKY = spec.get("sky", "")

    # ---- whether it may ----

    def can(self, db: Database, house: House) -> str:
        return ""

    def _in_season(self, db: Database, now: float) -> bool:
        months = self.spec.get("months")
        return not months or homeclock.world_at(db, now).month in months

    def _slot_taken(self, db: Database) -> Simple | None:
        """Another happening of the same slot that is on now (it rains, so it does not snow)."""
        slot = self.spec.get("slot")
        for other in BUILT_IN:
            if other.ID == self.ID or not slot or other.spec.get("slot") != slot:
                continue
            if store.state(db, other.ID).get("on"):
                return other
        return None

    # ---- how it moves, by the clock ----

    def _effects(self, db: Database, house: House, now: float) -> None:
        for name in self.spec.get("effects", ()):
            EFFECTS[name](db, house, now)

    def _walked(self, house: House, st: dict, now: float) -> None:
        """Who is under the open sky now has walked in it: kept, for the tracks."""
        if not self.spec.get("tracks"):
            return
        out = {r["id"] for r in house.rooms if outdoors(r)}
        for mid, w in house.where.items():
            if w.get("room") in out:
                st.setdefault("tracks", {})[mid] = now

    def alive(self, st: dict) -> bool:
        """It has something to move on or to be told of though it does not come by itself: it is falling, or has
        fallen (what it left is told for a while after)."""
        return bool(st.get("on") or st.get("last"))

    def _begin(self, db: Database, house: House, st: dict, now: float, rng, lasts: float | None = None) -> str:
        st["on"] = {"since": now, "until": now + (lasts or rng.uniform(*self.spec["lasts"]))}
        st["times"] = int(st.get("times") or 0) + 1
        st["tracks"], st["tracks_seen"] = {}, {}
        self._effects(db, house, now)
        self._walked(house, st, now)
        out = {r["id"]: r["name"] for r in house.rooms if outdoors(r)}
        names = {m["id"]: m["name"] for m in members.all_(db)}
        caught = [names.get(mid, "有人") for mid, w in house.where.items() if w.get("room") in out]
        return self.spec["began"] + (f"，{'、'.join(caught)}正在露天的地方" if caught else "")

    def _end(self, db: Database, house: House, st: dict, now: float, rng) -> str:
        on = st["on"]
        st["on"], st["last"] = None, {"since": on["since"], "until": now}
        st["next"] = now + rng.uniform(*self.spec["every"])
        self._effects(db, house, now)  # watered until it stopped, not until it started
        return self.spec["ended"]

    def stop(self, db: Database, house: House, st: dict, now: float, rng) -> str:
        """The owner switched it off while it was on: it stops, as it would have. '' when it was not on."""
        return self._end(db, house, st, now, rng) if st.get("on") else ""

    def step(self, db: Database, house: House, st: dict, now: float, rng) -> list[str]:
        on = st.get("on")
        if on:
            other = self._slot_taken(db)
            # Two of a slot on at once (a home from before a switch ended anything): the later one stays.
            if now >= on["until"] or other and store.state(db, other.ID)["on"]["since"] > on["since"]:
                return [self._end(db, house, st, now, rng)]
            self._walked(house, st, now)
            return []
        if not store.switched_on(db, self.ID):  # it does not come by itself: only what the owner adds falls
            return []
        if st.get("next") is None:
            st["next"] = now + rng.uniform(*self.spec["first"])
            return []
        if now < st["next"]:
            return []
        if not self._in_season(db, now):
            st["next"] = now + rng.uniform(*self.spec["every"])  # not its months: looked at again later
            return []
        if self._slot_taken(db):
            st["next"] = now + SLOT_WAIT
            return []
        return [self._begin(db, house, st, now, rng)]

    def start(self, db: Database, house: House, st: dict, now: float, rng, lasts: float | None = None) -> str:
        """The owner lets it happen now, whatever the month; ``lasts``: for this many seconds."""
        if st.get("on"):
            raise ValueError(f"现在就{self.spec['going']}")
        other = self._slot_taken(db)
        if other:
            raise ValueError(f"现在{other.spec['going']}，等它停了再说")
        return self._begin(db, house, st, now, rng, lasts)

    # ---- what she is told ----

    def _out(self, house: House, member_id: str) -> dict | None:
        here = house.where.get(member_id, {}).get("room")
        return next((r for r in house.rooms if r["id"] == here and outdoors(r)), None)

    def _tracks(self, db: Database, house: House, st: dict, member_id: str) -> list[str]:
        """For her out there: whose tracks are in it, those she has not been told of. Once for each."""
        if not self.spec.get("tracks") or not self._out(house, member_id):
            return []
        seen = st.setdefault("tracks_seen", {}).setdefault(member_id, [])
        fresh = [mid for mid in st.get("tracks") or {} if mid != member_id and mid not in seen]
        if not fresh:
            return []
        seen += fresh
        names = {m["id"]: m["name"] for m in members.all_(db)}
        return ["- " + self.spec["tracks"].format(who="、".join(names.get(mid, "有人") for mid in fresh))]

    def told(self, db: Database, house: House, st: dict, member_id: str, now: float) -> list[str]:
        if st.get("on"):
            line = "- " + self.spec["outdoors" if self._out(house, member_id) else "indoors"]
            return [HEAD, line, *self._tracks(db, house, st, member_id)]
        last = st.get("last")
        if last and self.spec.get("after") and now - last["until"] < self.spec["after_for"]:
            return [HEAD, "- " + self.spec["after"], *self._tracks(db, house, st, member_id)]
        return []

    def runs_from(self, db: Database, house: House, st: dict, member_id: str, why: str) -> dict | None:
        """The room under the open sky she was caught in, when that is what her turn is for and this is
        something to run from."""
        room = self._out(house, member_id)
        if not room or not self.spec.get("run") or not st.get("on"):
            return None
        return room if why == self.spec["caught"].format(room=room["name"]) else None

    def ran_in(self, room: dict, to: str) -> str:
        """What the home keeps for her when she went in on that turn."""
        return self.spec["run"].format(room=room["name"], to=to)

    def in_room(self, db: Database, house: House, st: dict, room_id: str, member_id: str, now: float) -> list[str]:
        room = next((r for r in house.rooms if r["id"] == room_id), None)
        return [self.spec["here"]] if st.get("on") and room and outdoors(room) else []

    def turn(self, db: Database, house: House, st: dict, member_id: str, last: float, now: float) -> str:
        """It started while she was under the open sky, and she has done nothing since."""
        on = st.get("on")
        if not on or on["since"] <= last or now - on["since"] > CAUGHT_WITHIN:
            return ""
        room = self._out(house, member_id)
        return self.spec["caught"].format(room=room["name"]) if room else ""

    # ---- for the owner's page ----

    def now_words(self, db: Database, house: House, st: dict, now: float) -> str:
        on = st.get("on")
        if not on:
            return ""
        return f"{self.spec['going']}，大约还有 {max(1, round((on['until'] - now) / 60))} 分钟。"

    def facts(self, db: Database, st: dict, now: float) -> list[str]:
        out = [f"有过 {st['times']} 回"] if st.get("times") else []
        if st.get("on") or not store.switched_on(db, self.ID):
            return out
        if not self._in_season(db, now):
            months = "、".join(f"{m} 月" for m in self.spec["months"])
            return [*out, f"现在不是它的月份（{months}才会自己来）"]
        if st.get("next"):
            hours = max(0.0, st["next"] - now) / H
            out.append("下回大概：" + (f"{hours:.0f} 小时后" if hours < 48 else f"{hours / 24:.0f} 天后"))
        return out


BUILT_IN = (Simple(RAIN), Simple(SNOW))


def falling(db: Database) -> str:
    """What is falling from the sky now, for the page to draw and for whoever would rather stay in: rain, snow, ''."""
    if not store.on(db):
        return ""
    for h in BUILT_IN:
        if h.SKY and store.state(db, h.ID).get("on"):
            return h.SKY
    return ""

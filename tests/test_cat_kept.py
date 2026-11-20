"""The cat is kept (lively.md, 76): a bowl and a bed of its own; hungry, it goes to the one it is closest with and
asks; fed, it eats at its bowl; left unfed, it goes out for something and comes back; by night it sleeps in its bed."""

import asyncio
import json
import math
import random

import pytest
from PIL import Image
from test_avatars import glb

from nookling import budget, connections, furniture, homeclock, ledger, members, owner, plugins, things
from nookling.catalog import KINDS
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, purpose_of
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR = 3600.0
MORNING = NOW + 17 * HOUR  # 09:00 the next day


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Eyes:
    def __init__(self, folder):
        self.folder, self.prompts, self.shots = folder, [], []
        self.does = {"do": "watch", "text": "看了它一会儿", "name": "", "share": "", "felt": ""}

    async def capture(self, folder, member, room, who=""):
        self.shots.append((room, who))
        path = self.folder / f"shot-{len(self.shots)}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.does if prompt.startswith("你走到") else {}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    monkeypatch.setattr(cat, "EACH_A_DAY", 9)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    for m in (a, b):
        house.wander(m["id"], "stand", "living")
    made = catmodels.add(db, tmp_path, glb(clips=("sit_idle", "walk")), "cat.glb", "橘色的虎斑猫")
    happenings.add(db, house, "cat", clock(), model=made["id"])
    happenings.lives(db, house, True, clock())
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    yield db, house, life, a, b, clock, eyes
    db.close()


def go(life, eyes, member, does):
    eyes.does = {"do": does, "text": "它就在那儿", "name": "", "share": "", "felt": ""}
    return asyncio.run(life.do(members.get(life.db, member["id"]), "cat", trigger="去看看猫"))


def said(db):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == "cat"]


def close_to(db, member, value, now):
    st = store.state(db, "cat")
    st.setdefault("bond", {})[member["id"]] = {"v": value, "at": now}
    store.keep(db, "cat", st)


def piece(house, kind):
    return next((p for p in house.pieces if p["type"] == kind), None)


def hungry_at(db, clock, when=MORNING):
    """It is morning, and it last ate long enough ago."""
    clock.t = when
    st = store.state(db, "cat")
    st["ate_at"] = when - cat.HUNGRY_AFTER - 60
    st["there"]["until"] = when + 2 * HOUR  # in the middle of a stay somewhere
    st["there"].pop("night", None)
    store.keep(db, "cat", st)


def test_moving_in_the_home_puts_in_a_bowl_and_a_bed_where_it_has_none(home):
    db, house, _, _, _, clock, _ = home
    bowl, bed = piece(house, cat.BOWL), piece(house, cat.BED)
    assert purpose_of(house.room(bowl["room"])) == "kitchen" and purpose_of(house.room(bed["room"])) == "living"
    assert KINDS[cat.BOWL]["name"] == "猫碗" and KINDS[cat.BED]["name"] == "猫窝"
    assert not KINDS[cat.BOWL]["blocks"] and not KINDS[cat.BED]["blocks"]  # nobody has to walk round them
    for thing in (bowl, bed):  # on floor that is really clear: not under the fridge, not in a doorway
        room, taken = house.room(thing["room"]), set()
        for other in house.pieces:
            kind = house.all_kinds()[other["type"]]
            if other["room"] == room["id"] and kind.get("blocks"):
                taken |= furniture.footprint(other, kind)
        assert tuple(thing["at"]) not in taken | furniture.door_cells(room)
    assert said(db)[-1].endswith("从现在起它住在家里。家里给它添了猫碗和猫窝")
    assert cat.furnish(house) == []  # and not twice
    happenings.lives(db, house, False, clock())
    happenings.lives(db, house, True, clock())
    assert said(db)[-1].endswith("从现在起它住在家里")  # they are still there from before
    assert sum(p["type"] in (cat.BOWL, cat.BED) for p in house.pieces) == 2
    facts = happenings.view(db, house, clock())["happenings"][0]["facts"]
    assert "上回吃东西：0 小时前" in facts  # moving in, it is not hungry yet


def test_hungry_it_goes_to_the_one_it_is_closest_with_and_asks_and_fed_it_eats_at_its_bowl(home):
    db, house, life, a, b, clock, eyes = home
    close_to(db, a, 30.0, MORNING)
    close_to(db, b, 10.0, MORNING)
    house.wander(a["id"], "stand", "study")
    hungry_at(db, clock)
    assert happenings.step(db, house, clock()) is True and said(db)[-1] == "那只猫饿了，去找大阪要吃的"
    st = store.state(db, "cat")
    there, hers = st["there"], house.where[a["id"]]
    assert (there["room"], there["spot"], there["asks"]) == ("study", "大阪脚边", a["id"])
    assert math.hypot(there["at"][0] - hers["at"][0], there["at"][1] - hers["at"][1]) <= 1.2
    assert cat.doing(st, clock() + 60) == {"what": "ask", "until": clock() + cat.ASKS_FOR, "who": a["id"]}
    assert happenings.drawn(db, clock() + 60)["doing"]["who"] == a["id"]  # the page draws it at her feet
    assert happenings.turn(db, house, a["id"], clock() - 600, clock() + 60) == "那只猫蹭到你脚边叫，像是饿了"
    assert happenings.turn(db, house, b["id"], clock() - 600, clock() + 60) == ""
    assert happenings.turn(db, house, a["id"], clock() + 30, clock() + 60) == ""  # she has done something since
    _, line = happenings.told(db, house, a["id"], clock() + 60)
    assert "蹭着人的腿叫，像是饿了" in line
    assert line.endswith("它是冲你来的，在跟你要吃的：想喂它就选 cat，do 写 feed。不理也行。")
    assert "饿了：在跟大阪要吃的" in happenings.view(db, house, clock() + 60)["happenings"][0]["facts"]
    assert happenings.step(db, house, clock() + 600) is False  # it goes on asking her
    clock.t += 900
    done = go(life, eyes, a, "feed")
    assert done["status"] == "done" and done["summary"].endswith("从厨房拿了点吃的喂它")
    assert "- feed：往它的碗里倒点吃的（" in eyes.prompts[-1]
    st = store.state(db, "cat")
    bowl = piece(house, cat.BOWL)
    there, hers = st["there"], house.where[a["id"]]
    assert (there["room"], there["spot"], there["piece"]) == (bowl["room"], "猫碗边", bowl["id"])
    assert "asks" not in there
    assert cat.doing(st, clock() + 5) == {"what": "eat", "until": clock() + cat.EATS_FOR}  # at its bowl
    assert hers["room"] == bowl["room"] and hers["does"] == "feed"  # she is by the bowl too, putting it in
    assert math.hypot(there["at"][0] - hers["at"][0], there["at"][1] - hers["at"][1]) <= 1.3
    assert st["ate_at"] == clock() and "hunger" not in st and not cat.hungry(st, clock())
    assert st["bond"][a["id"]]["v"] == 30 + 12 + 3  # fed, and fed when it asked
    kept = db.one("SELECT text FROM memories WHERE text LIKE '%喂它%'")["text"]
    assert kept.endswith("（它早就等着了。你把吃的倒进它的碗里，它凑过来埋头吃。）")
    assert happenings.step(db, house, clock() + 60) is False  # hunger has nothing more to say


def test_it_does_not_go_into_a_bedroom_after_her_and_with_nobody_to_ask_it_waits_by_its_bowl(home):
    db, house, _, a, b, clock, _ = home
    close_to(db, a, 60.0, MORNING)
    house.wander(a["id"], "stand", f"bed-{a['id']}")  # the one it is closest with is in her own room
    house.wander(b["id"], "stand", "fun")
    hungry_at(db, clock)
    happenings.step(db, house, clock())
    assert store.state(db, "cat")["there"]["asks"] == b["id"] and said(db)[-1] == "那只猫饿了，去找阿紫要吃的"
    house.wander(b["id"], "stand", f"bed-{b['id']}")
    record = len(said(db))
    clock.t += cat.ASKS_FOR + 60  # she gave it nothing; there is nobody else it can get to
    assert happenings.step(db, house, clock()) is True
    there = store.state(db, "cat")["there"]
    assert (there["spot"], there.get("waits")) == ("猫碗边", True) and len(said(db)) == record  # not for the record


def test_asked_and_given_nothing_it_goes_out_for_something_and_comes_back(home):
    db, house, life, a, b, clock, eyes = home
    close_to(db, a, 30.0, MORNING)
    close_to(db, b, 10.0, MORNING)
    hungry_at(db, clock)
    happenings.step(db, house, clock())
    clock.t += cat.ASKS_FOR + 60
    happenings.step(db, house, clock())
    assert said(db)[-2:] == ["那只猫饿了，去找大阪要吃的", "那只猫饿了，去找阿紫要吃的"]  # the next one, in turn
    clock.t = MORNING + cat.OUT_AFTER + 60
    assert happenings.step(db, house, clock()) is True and said(db)[-1] == "没人喂那只猫，它自己出去找吃的了"
    st = store.state(db, "cat")
    assert st["there"] is None and 2 * HOUR <= st["out"]["until"] - clock() <= 4 * HOUR and "hunger" not in st
    assert st["bond"][a["id"]]["v"] == 27 and st["bond"][b["id"]]["v"] == 7  # it asked them
    assert happenings.drawn(db, clock())["there"] is None
    assert happenings.told(db, house, a["id"], clock()) == [
        "[那只猫] 家里养的猫（还没人看清它长什么样）。它饿了没人喂，自己出去找吃的了，还没回来。"
    ]
    card = happenings.view(db, house, clock())["happenings"][0]
    assert card["now"] == "那只猫饿了没人喂，自己出去找吃的了，还没回来。"
    assert any(f.startswith("出去找吃的了，大约 ") for f in card["facts"])
    out = go(life, eyes, a, "feed")
    assert out["status"] == "failed" and "它出去了，还没回来" in out["reason"]
    assert happenings.step(db, house, clock() + 600) is False
    clock.t = st["out"]["until"] + 1
    assert happenings.step(db, house, clock()) is True and said(db)[-1] == "那只猫回来了"
    st = store.state(db, "cat")
    assert st["there"] and "out" not in st and st["ate_at"] == clock()  # it found something


def test_by_night_it_sleeps_in_its_bed_and_does_not_ask_till_morning(home):
    db, house, _, a, _, clock, _ = home
    clock.t = NOW + 6 * HOUR + 60  # 22:01
    st = store.state(db, "cat")
    st["ate_at"] = clock() - cat.HUNGRY_AFTER - HOUR  # hungry, as it happens
    st["there"]["until"] = clock() - 1
    store.keep(db, "cat", st)
    happenings.step(db, house, clock())
    there, bed = store.state(db, "cat")["there"], piece(house, cat.BED)
    assert (there["room"], there["spot"], there["piece"]) == (bed["room"], "猫窝里", bed["id"])
    assert there.get("night") is True
    assert there["at"] == [round(v, 2) for v in house._centre(bed)]  # in it, not beside it
    assert cat.doing(store.state(db, "cat"), clock() + HOUR)["what"] == "sleep" and "asks" not in there
    clock.t = there["until"] + 60  # morning
    happenings.step(db, house, clock())
    assert said(db)[-1].startswith("那只猫饿了，去找")  # now it asks
    # A home whose owner took the bed away: the living room, as before.
    house.remove(bed["id"])
    st = store.state(db, "cat")
    cat._roam(db, house, st, NOW + 6 * HOUR + 60, random.Random(1))
    assert st["there"].get("night") and st["there"]["spot"] != "猫窝里" and a["id"]

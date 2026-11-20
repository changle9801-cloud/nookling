"""Things that change by themselves, and the first of them: plants (living-things.md, 2 and 3)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, ledger, members, owner, plugins, storage, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import Life
from nookling.plugins import plants

DAY = plants.DAY
T0 = 1_800_000_000.0


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(things, "clock", c)
    monkeypatch.setattr(ledger, "clock", c)
    return c


@pytest.fixture
def db(tmp_path, clock):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    plugins.switch(d, "plants", True)
    yield d
    d.close()


# ---- the rules ----


def test_a_sunflower_watered_on_time_blooms_in_a_week_then_is_over():
    s = plants.planted("向日葵", T0, "m-a")
    t = T0
    for _ in range(7):  # every day: a day's growing, then water
        s = plants.grow(s, t, t + DAY)
        t += DAY
        s = plants.watered(s, t, "m-a")
    c = plants.condition(s, t)
    assert c["stage"] == plants.BLOOM and not c["thirsty"] and s["bloomed"] == pytest.approx(T0 + 7 * DAY)
    assert plants.say(s, t).startswith("向日葵，开花了") and plants.look(s, t)["icon"] == "🌻"
    assert plants.condition(s, T0 + 12 * DAY)["over"] and plants.plantable(s, T0 + 12 * DAY)


def test_growing_in_small_steps_comes_to_the_same_as_in_one():
    s = plants.planted("月季", T0, "m-a")
    one = plants.grow(s, T0, T0 + 1.7 * DAY)
    many, t = s, T0
    while t < T0 + 1.7 * DAY:
        many = plants.grow(many, t, min(t + 600, T0 + 1.7 * DAY))
        t += 600
    assert many["growth"] == pytest.approx(one["growth"]) == pytest.approx(1.7 * DAY)


def test_left_dry_it_stops_then_wilts_and_water_brings_it_back_then_too_long_and_it_dies():
    s = plants.planted("薄荷", T0, "m-a")  # one day on a watering
    s = plants.grow(s, T0, T0 + 1.5 * DAY)
    assert s["growth"] == pytest.approx(DAY) and plants.condition(s, T0 + 1.5 * DAY)["thirsty"]
    assert plants.look(s, T0 + 1.5 * DAY)["icon"].endswith("💧")
    assert plants.condition(s, T0 + 2.5 * DAY)["wilted"] and "蔫了" in plants.say(s, T0 + 2.5 * DAY)
    assert plants.why_not_water(s, T0 + 2.5 * DAY) is None
    revived = plants.watered(s, T0 + 2.5 * DAY, "m-b")
    assert not plants.condition(revived, T0 + 2.6 * DAY)["wilted"]
    assert plants.condition(s, T0 + 4.1 * DAY)["dead"] and plants.plantable(s, T0 + 4.1 * DAY)
    assert "枯" in plants.why_not_water(s, T0 + 4.1 * DAY)


def test_watering_twice_in_one_day_is_not_needed():
    s = plants.planted("多肉", T0, "m-a")
    assert plants.why_not_water(s, T0 + 3600) == "刚浇过，不用再浇"
    assert plants.why_not_water(s, T0 + 17 * 3600) is None


# ---- things in the house ----


def home(db, clock, **decisions):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    prompts = []

    async def ask(member, system, prompt):
        prompts.append((member["name"], prompt))
        d = decisions.get(member["name"], {"action": "rest"})
        return json.dumps(d(prompt) if callable(d) else d, ensure_ascii=False)

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask, tell=lambda e: None, now=clock)
    return life, a, b, prompts


def run(life, member):
    return asyncio.run(life.run(members.get(life.db, member["id"])))


def pot(db, house, room):
    """A pot in that room, put there for the test (bedrooms start without one)."""
    piece = house.put("base/plant-small", room)
    things.sync(db, house)
    return next(t for t in things.all_(db) if t["piece"] == piece["id"])


def test_every_pot_in_the_house_has_an_empty_plant_and_they_go_with_the_pots(db, clock):
    life, a, *_ = home(db, clock)
    assert things.sync(db, life.house) and not things.sync(db, life.house)
    pots = [p for p in life.house.pieces if life.house.all_kinds()[p["type"]]["category"] == "plant"]
    assert len(things.all_(db)) == len(pots) > 0 and all(t["state"] == {} for t in things.all_(db))
    assert things.view(db) == {}  # empty pots show nothing
    life.house.pieces.remove(pots[0])
    things.sync(db, life.house)
    assert len(things.all_(db)) == len(pots) - 1
    plugins.switch(db, "plants", False)
    assert things.all_(db) == [] and things.sync(db, life.house) is False  # off: kept, unseen


def test_she_plants_a_flower_in_a_pot_she_picked_from_her_menu(db, clock):
    def choose(prompt):
        pid = int(prompt.split("空着的花盆：[")[1].split("]")[0])
        return {"action": "plant", "reason": "想种点什么", "thing": pid, "species": "向日葵", "name": "小太阳"}

    life, a, _, prompts = home(db, clock, 大阪=choose)
    done = run(life, a)
    assert done["status"] == "done" and "种了一盆向日葵《小太阳》" in done["summary"], done
    assert "- plant：种一盆花" in prompts[0][1]
    t = things.get(db, int(done["ref"].split(":")[1]))
    assert (t["owner"], t["name"], t["state"]["species"]) == (a["id"], "小太阳", "向日葵")
    assert not t["room"].startswith("bed-") or t["room"] == bedroom(a["id"])
    assert life.house.where[a["id"]]["room"] == t["room"]  # she went over to it
    clock.t += 2 * DAY
    assert "《小太阳》" in things.hers(db, a["id"]) and "发芽了" in things.hers(db, a["id"])
    view = things.view(db, life.house)[t["piece"]]
    assert view["icon"] == "🌱💧" and view["acts"] == {"water": "浇水"}


def test_she_may_not_plant_in_someone_elses_bedroom(db, clock):
    life, a, b, _ = home(db, clock)
    theirs = pot(db, life.house, bedroom(b["id"]))
    life.ask = lambda *x: asyncio.sleep(0, json.dumps({"action": "plant", "thing": theirs["id"], "species": "薄荷"}))
    done = run(life, a)
    assert done["status"] == "failed" and "别人卧室" in done["reason"]


def test_watering_someone_elses_thirsty_plant_is_remembered_by_both(db, clock):
    life, a, b, prompts = home(db, clock)
    mine = pot(db, life.house, bedroom(a["id"]))
    things.put(db, mine, plants.planted("绣球", clock.t, a["id"]), owner=a["id"], name="蓝蓝")
    clock.t += 1.2 * DAY  # thirsty now
    life.ask = lambda m, s, p: asyncio.sleep(0, json.dumps({"action": "water", "thing": mine["id"]}))
    done = run(life, b)
    assert done["summary"] == "帮大阪给《蓝蓝》浇了水", done
    assert things.get(db, mine["id"])["state"]["by"] == b["id"]
    rows = db.all("SELECT member, text FROM memories WHERE source = ?", (f"thing:{mine['id']}",))
    assert {(r["member"], r["text"]) for r in rows} == {
        (a["id"], "阿紫帮你给《蓝蓝》浇了水"),
        (b["id"], "帮大阪给《蓝蓝》浇了水"),
    }


def test_the_owner_sees_the_plants_and_waters_from_the_page(tmp_path, clock):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    plugins.switch(d, "plants", True)
    a = members.add(d, {"name": "大阪"})
    c = TestClient(create_app(d, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.get("/api/house").json()["things"] == {}  # the pots are there, empty
    t = things.all_(d)[0]
    things.put(d, t, plants.planted("多肉", clock.t, a["id"]), owner=a["id"])
    clock.t += 4.5 * DAY  # four days on a watering: thirsty, not yet wilted
    shown = c.get("/api/things").json()["things"]
    assert shown[t["piece"]]["icon"] == "🌿💧" and shown[t["piece"]]["acts"] == {"water": "浇水"}
    r = c.post(f"/api/things/{t['id']}/water")
    assert r.status_code == 200 and r.json()["things"][t["piece"]]["acts"] == {}
    again = c.post(f"/api/things/{t['id']}/water")
    assert again.status_code == 400 and again.json()["detail"]["code"] == "thing_refused"  # just watered
    d.close()


def test_without_an_empty_pot_she_has_to_ask_for_one(db, clock):
    """A pot is a thing like any other: it comes from the owner, by the storage room (lively.md, 15)."""
    decision = {
        "action": "plant",
        "reason": "想在书桌旁养一盆薄荷",
        "thing": 0,
        "species": "薄荷",
        "pot_kind": "base/plant-small",  # what used to buy her one on the spot
        "pot_where": {"against": "left"},
    }
    life, a, _, prompts = home(db, clock, 大阪=decision)
    for p in list(life.house.pieces):
        if life.house.all_kinds()[p["type"]].get("category") == "plant":
            life.house.remove(p["id"])
    things.sync(db, life.house)
    assert things.all_(db) == [] and plants._plant_line(db, a) is None
    before = life.house._shape()
    done = run(life, a)
    assert done["status"] == "failed" and "找小林要" in done["reason"]
    # Nothing to plant in, so no such choice; but she knows a pot is something to ask for.
    assert "种一盆花" not in prompts[0][1] and "小盆栽" in prompts[0][1]
    assert life.house._shape() == before and not life.house.history() and things.all_(db) == []


def test_a_pot_she_carried_in_is_hers_to_plant_in_a_shared_room_too(db, clock):
    life, a, b, _ = home(db, clock)
    brought = storage.stock(life.house, "base/plant-small", a["id"], now=clock.t)
    storage.carry(life.house, brought["id"], a["id"], "living", {"where": {"against": "left"}})
    things.sync(db, life.house)
    t = next(t for t in things.all_(db) if t["piece"] == brought["id"])
    life.ask = lambda *args: asyncio.sleep(0, json.dumps({"action": "plant", "thing": t["id"], "species": "多肉"}))
    done = run(life, a)
    assert done["status"] == "done", done
    t = things.get(db, t["id"])
    piece = next(p for p in life.house.pieces if p["id"] == t["piece"])
    assert piece["room"] == "living" and piece["owner"] == t["owner"] == a["id"]
    clock.t += 10 * DAY  # even a dead plant remains hers
    life.ask = lambda *args: asyncio.sleep(0, json.dumps({"action": "plant", "thing": t["id"], "species": "薄荷"}))
    assert run(life, b)["status"] == "failed"
    assert things.get(db, t["id"])["owner"] == a["id"]


@pytest.mark.parametrize(
    "bad",
    [
        {"species": "不存在的植物"},
        {"thing": 999999},  # a pot that is not there must not quietly become another one
        {"thing": 0},
        {"thing": 0, "pot_kind": "base/plant-small", "pot_where": {"against": "left"}},
    ],
)
def test_a_planting_that_cannot_be_leaves_the_house_as_it_was(db, clock, bad):
    life, a, _, _ = home(db, clock)
    mine = pot(db, life.house, bedroom(a["id"]))
    life.ask = lambda *args: asyncio.sleep(
        0, json.dumps({"action": "plant", "species": "多肉", "thing": mine["id"], **bad}, ensure_ascii=False)
    )
    before = life.house._shape()
    count = len(things.all_(db))
    done = run(life, a)
    assert done["status"] == "failed", done
    assert life.house._shape() == before and len(things.all_(db)) == count
    assert things.get(db, mine["id"])["state"] == {}


def test_she_grows_only_so_many_at_once(db, clock):
    life, a, _, _ = home(db, clock)
    for _ in range(plants.GROWING_EACH):
        t = pot(db, life.house, bedroom(a["id"]))
        things.put(db, t, plants.planted("多肉", clock.t, a["id"]), owner=a["id"])
    spare = pot(db, life.house, bedroom(a["id"]))
    life.ask = lambda *args: asyncio.sleep(0, json.dumps({"action": "plant", "species": "多肉", "thing": spare["id"]}))
    done = run(life, a)
    assert done["status"] == "failed" and "已经在养" in done["reason"]
    assert plants._plant_line(db, a) is None


def test_with_the_plugin_off_nothing_is_planted(db, clock):
    life, a, _, _ = home(db, clock)
    mine = pot(db, life.house, bedroom(a["id"]))
    plugins.switch(db, "plants", False)
    before = life.house._shape()
    assert plants._plant_line(db, a) is None
    with pytest.raises(ValueError, match="没有启用"):
        asyncio.run(plants._plant(life, a, {"species": "薄荷", "thing": mine["id"]}))
    assert life.house._shape() == before


def test_going_to_look_at_a_plant_by_its_name_goes_to_it(db, clock):
    life, a, b, prompts = home(db, clock, 阿紫={"action": "look", "reason": "想看看它开了没", "who": "《蓝蓝》"})
    mine = pot(db, life.house, "living")
    things.put(db, mine, plants.planted("绣球", clock.t, a["id"]), owner=a["id"], name="蓝蓝")
    life.house.wander(b["id"], "stand", "kitchen")
    done = run(life, b)
    assert done["status"] == "done" and done["action"] == "look", done  # not 「墙上没有挂着这一张」 (lively.md, 100)
    assert life.house.where[b["id"]]["room"] == "living" and done["summary"].startswith("在客厅转了转")
    (looked,) = [p for n, p in prompts if n == "阿紫" and "转了转" in p]
    assert "《蓝蓝》" in looked

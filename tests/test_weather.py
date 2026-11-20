"""Rain and snow: happenings that are all said in a few fields (lively.md, 67)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import budget, connections, homeclock, ledger, members, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings, plants
from nookling.plugins.happenings import simple, store
from nookling.scheduler import Scheduler

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai: a month it may snow in
HOUR, DAY = 3600.0, 86400.0
JULY = NOW + 180 * DAY
HEAD = "[天气]（知道就行，不是要你做什么）"


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(5))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    for name in ("happenings", "plants"):
        plugins.switch(db, name, True)
    for weather in ("rain", "snow"):  # as a home where both come by themselves
        happenings.switch(db, weather, True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    garden = house.room(new["id"])
    for m in (a, b):
        house.wander(m["id"], "stand", "living")
    yield db, house, a, b, clock, garden
    db.close()


def said(db, hid):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == hid]


def begin(db, house, clock, hid="rain"):
    return happenings.start(db, house, hid, clock())


def test_it_comes_after_a_while_everyone_knows_and_whoever_is_out_in_it_gets_her_turn(home):
    db, house, a, b, clock, garden = home
    happenings.switch(db, "snow", False)
    assert happenings.step(db, house, clock()) is False
    first = store.state(db, "rain")["next"]
    assert 6 * HOUR <= first - clock() <= 30 * HOUR
    house.wander(a["id"], "stand", garden["id"])
    clock.t = first + 1
    assert happenings.step(db, house, clock()) is True
    on = store.state(db, "rain")["on"]
    assert 1 * HOUR <= on["until"] - on["since"] <= 4 * HOUR and said(db, "rain") == ["下雨了，大阪正在露天的地方"]
    assert happenings.told(db, house, b["id"], clock()) == [HEAD, "- 外面在下雨，雨点打在窗上。"]
    assert happenings.told(db, house, a["id"], clock()) == [
        HEAD,
        "- 雨正下着，你在露天的地方，身上淋着了。想躲雨就回屋里去。",
    ]
    assert happenings.turn(db, house, a["id"], 0.0, clock()) == "下雨了，你还在花园，淋着了"
    assert happenings.turn(db, house, b["id"], 0.0, clock()) == ""  # indoors it is no reason for a turn
    assert happenings.turn(db, house, a["id"], clock() + 1, clock()) == ""  # she has done something since
    assert happenings.turn(db, house, a["id"], 0.0, clock() + 31 * 60) == ""  # half an hour on it is no news
    assert happenings.in_room(db, house, garden["id"], b["id"], clock()) == ["这儿正下着雨，地上是湿的"]
    assert happenings.in_room(db, house, "living", b["id"], clock()) == []
    assert happenings.view(db, house, clock())["sky"] == "rain"


def test_when_it_stops_they_are_told_for_a_while_and_it_is_days_before_the_next(home):
    db, house, a, _, clock, _ = home
    begin(db, house, clock)
    clock.t = store.state(db, "rain")["on"]["until"] + 1
    assert happenings.step(db, house, clock()) is True and said(db, "rain") == ["下雨了", "雨停了"]
    st = store.state(db, "rain")
    assert st["on"] is None and st["times"] == 1 and 2 * DAY <= st["next"] - clock() <= 5 * DAY
    after = "- 雨停了有一会儿了，露天的地还湿着，种在露天的花这回不用浇。"
    assert happenings.told(db, house, a["id"], clock() + 2 * HOUR) == [HEAD, after]
    assert happenings.told(db, house, a["id"], clock() + 4 * HOUR) == []
    assert happenings.view(db, house, clock())["sky"] == ""
    card = next(c for c in happenings.view(db, house, clock())["happenings"] if c["id"] == "rain")
    assert card["now"] == "" and card["facts"][0] == "有过 1 回" and card["facts"][1].startswith("下回大概：")


def test_rain_waters_what_is_planted_under_the_open_sky_and_nothing_else(home):
    db, house, a, _, clock, garden = home
    beds = [house.put("base/flower-bed", garden["id"]) for _ in range(3)]
    house.save()
    things.sync(db, house)
    spots = [next(t for t in things.all_(db) if t["piece"] == bed["id"]) for bed in beds]
    long_ago = clock() - 5 * DAY
    things.put(db, spots[0], plants.planted("多肉", long_ago, a["id"]), long_ago)  # thirsty by now, alive
    things.put(db, spots[1], plants.planted("向日葵", clock() - 30 * DAY, a["id"]), clock() - 30 * DAY)  # long dead
    assert plants.condition(things.get(db, spots[0]["id"])["state"], clock())["thirsty"]
    assert plants.condition(things.get(db, spots[1]["id"])["state"], clock())["dead"]
    begin(db, house, clock)
    alive, dead, empty = (things.get(db, s["id"])["state"] for s in spots)
    assert alive["water"] == clock() and alive["by"] == a["id"]  # watered, and still hers
    assert not plants.condition(alive, clock())["thirsty"]
    assert plants.condition(dead, clock())["dead"] and empty == {}  # rain raises nothing from the dead
    clock.t = store.state(db, "rain")["on"]["until"] + 1
    happenings.step(db, house, clock())
    assert things.get(db, spots[0]["id"])["state"]["water"] == clock()  # watered until it stopped
    assert simple._watered(db, house, clock()) == 1
    plugins.switch(db, "plants", False)
    assert simple._watered(db, house, clock()) == 0  # with no plants in the home there is nothing to water


def test_snow_keeps_to_its_months_and_only_one_thing_falls_at_a_time(home):
    db, house, a, _, clock, garden = home
    happenings.switch(db, "rain", False)
    happenings.step(db, house, clock())
    clock.t = JULY
    store.keep(db, "snow", {**store.state(db, "snow"), "next": clock() - 1})
    assert happenings.step(db, house, clock()) is False  # not in July
    st = store.state(db, "snow")
    assert st.get("on") is None and st["next"] > clock()  # looked at again later
    card = next(c for c in happenings.view(db, house, clock())["happenings"] if c["id"] == "snow")
    assert card["facts"] == ["现在不是它的月份（12 月、1 月、2 月才会自己来）"]
    assert begin(db, house, clock, "snow") == "下雪了"  # the owner may let it snow whatever the month
    assert happenings.view(db, house, clock())["sky"] == "snow"
    assert happenings.told(db, house, a["id"], clock()) == [HEAD, "- 外面在下雪，窗外白了一层。"]
    happenings.switch(db, "rain", True)
    with pytest.raises(ValueError, match="现在正在下雪，等它停了再说"):
        begin(db, house, clock, "rain")
    with pytest.raises(ValueError, match="现在就正在下雪"):
        begin(db, house, clock, "snow")
    store.keep(db, "rain", {"next": clock() - 1})
    assert happenings.step(db, house, clock()) is False and store.state(db, "rain").get("on") is None
    assert store.state(db, "rain")["next"] == clock() + HOUR  # it waits its turn
    clock.t = NOW + 365 * DAY  # a January again
    happenings.switch(db, "rain", False)
    store.keep(db, "snow", {"next": clock() - 1})
    assert happenings.step(db, house, clock()) is True and said(db, "snow")[-1] == "下雪了"


def test_the_cat_does_not_come_while_it_falls(home):
    db, house, _, _, clock, _ = home
    happenings.switch(db, "cat", True)
    happenings.switch(db, "snow", False)
    begin(db, house, clock)
    store.keep(db, "cat", {"next": clock() - 1})
    assert happenings.step(db, house, clock()) is False and not store.state(db, "cat").get("there")
    clock.t = store.state(db, "rain")["on"]["until"] + 1
    assert happenings.step(db, house, clock()) is True  # it stops, and then the cat comes after all
    assert store.state(db, "cat")["there"] and said(db, "cat")[0].startswith("一只猫来了花园")


def test_the_scheduler_gives_her_caught_in_it_her_turn_and_no_one_else(home):
    db, house, a, b, clock, garden = home

    async def ask(member, system, prompt):
        return "{}"

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask, tell=lambda event: None, now=clock)
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)
    assert s.due() == []
    s.next_at = {a["id"]: clock.t + 100 * HOUR, b["id"]: clock.t + 100 * HOUR}
    house.wander(b["id"], "stand", garden["id"])
    clock.t += 60
    begin(db, house, clock, "snow")
    clock.t += 60
    ((who, why),) = s.due()
    assert who["id"] == b["id"] and why == "下雪了，你正在花园"


def test_the_page_is_told_what_is_falling(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    plugins.switch(db, "happenings", True)
    for each in happenings.ALL:  # as a home where each of them has been added: the cat let come, the weather by itself
        happenings.switch(db, each, True)
    assert client.get("/api/happenings").json()["sky"] == ""
    shown = client.post("/api/happenings/rain/now").json()
    rain = next(c for c in shown["happenings"] if c["id"] == "rain")
    assert shown["sky"] == "rain" and rain["now"].startswith("正在下雨，大约还有 ")
    assert shown["log"][0]["what"] == "下雨了"
    assert client.post("/api/happenings/snow/now").json()["detail"] == "现在正在下雨，等它停了再说"
    off = client.post("/api/happenings/rain", json={"on": False}).json()
    assert off["sky"] == "" and next(c for c in off["happenings"] if c["id"] == "rain")["now"] == ""
    snow = client.post("/api/happenings/snow/now").json()  # switched off, the rain no longer holds the sky
    assert snow["sky"] == "snow"
    db.close()


# ---- out of the rain at a run, tracks in the snow, switched off it ends (lively.md, 68) ----


def living(db, house, clock, decides):
    """A life whose model decides what the test says."""

    async def ask(member, system, prompt):
        return json.dumps(decides if "现在想做什么" in prompt else {}, ensure_ascii=False)

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    return Life(db, house, chat, ask=ask, tell=lambda event: None, now=clock)


def test_caught_in_the_rain_she_chooses_and_going_in_she_runs_and_it_is_kept_for_her(home):
    db, house, a, b, clock, garden = home
    happenings.switch(db, "snow", False)
    house.wander(a["id"], "stand", garden["id"])
    begin(db, house, clock)
    why = happenings.turn(db, house, a["id"], 0.0, clock())
    assert why == "下雨了，你还在花园，淋着了"
    rain, room = happenings.runs_from(db, house, a["id"], why)
    assert (rain.ID, room["id"]) == ("rain", garden["id"])
    assert happenings.runs_from(db, house, a["id"], "该她了") is None  # any other turn is no reason to run
    assert happenings.runs_from(db, house, b["id"], why) is None  # she is indoors
    life = living(db, house, clock, {"action": "stay", "reason": "躲雨", "where": "living", "doing": "擦头发"})
    assert life.hurrying() == {}
    done = asyncio.run(life.run(members.get(db, a["id"]), trigger=why))
    assert done["status"] == "done" and house.where[a["id"]]["room"] == "living"
    assert life.hurrying() == {a["id"]: True}  # the page draws her way in as a run
    kept = db.one("SELECT text, source FROM memories WHERE text LIKE '下雨了，你从花园跑回了%'")
    assert kept["text"] == "下雨了，你从花园跑回了客厅，头发和衣服淋湿了一点。" and kept["source"] == "happening:rain"
    clock.t += 301
    assert life.hurrying() == {}  # and no longer than that


def test_staying_out_in_it_is_hers_to_choose_and_snow_is_nothing_to_run_from(home):
    db, house, a, _, clock, garden = home
    happenings.switch(db, "snow", False)
    house.wander(a["id"], "stand", garden["id"])
    begin(db, house, clock)
    why = happenings.turn(db, house, a["id"], 0.0, clock())
    life = living(db, house, clock, {"action": "stay", "reason": "想淋一会儿", "doing": "站在雨里"})
    asyncio.run(life.run(members.get(db, a["id"]), trigger=why))
    assert house.where[a["id"]]["room"] == garden["id"] and life.hurrying() == {}
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '下雨了，你从%'") is None
    happenings.switch(db, "rain", False, house, clock())
    happenings.switch(db, "snow", True)
    clock.t += 3600
    begin(db, house, clock, "snow")
    why = happenings.turn(db, house, a["id"], 0.0, clock())
    assert why == "下雪了，你正在花园" and happenings.runs_from(db, house, a["id"], why) is None


def test_whoever_walks_out_in_the_snow_leaves_tracks_the_next_one_is_told_of_once(home):
    db, house, a, b, clock, garden = home
    happenings.switch(db, "rain", False)
    house.wander(a["id"], "stand", garden["id"])
    begin(db, house, clock, "snow")
    assert store.state(db, "snow")["tracks"] == {a["id"]: clock()}
    assert happenings.told(db, house, a["id"], clock())[2:] == []  # her own are not news to her
    house.wander(a["id"], "stand", "living")
    clock.t += 600
    assert happenings.told(db, house, b["id"], clock()) == [HEAD, "- 外面在下雪，窗外白了一层。"]  # not from indoors
    house.wander(b["id"], "stand", garden["id"])
    assert happenings.told(db, house, b["id"], clock()) == [
        HEAD,
        "- 雪正下着，你在露天的地方，雪落在头上、肩上。",
        "- 雪地上有一串脚印，是大阪踩的。",
    ]
    assert len(happenings.told(db, house, b["id"], clock())) == 2  # once
    happenings.step(db, house, clock())  # and now hers are in it too
    assert set(store.state(db, "snow")["tracks"]) == {a["id"], b["id"]}
    clock.t = store.state(db, "snow")["on"]["until"] + 1
    happenings.step(db, house, clock())
    house.wander(a["id"], "stand", garden["id"])  # it has stopped; the snow still lies, and so do the tracks
    assert happenings.told(db, house, a["id"], clock())[1:] == [
        "- 雪停了有一会儿了，露天的地方还积着一层雪。",
        "- 雪地上有一串脚印，是阿紫踩的。",
    ]


def test_switched_off_while_it_falls_it_stops_and_two_at_once_come_down_to_the_later(home):
    db, house, _, _, clock, _ = home
    begin(db, house, clock)
    happenings.switch(db, "rain", False, house, clock() + 60)
    st = store.state(db, "rain")
    assert st["on"] is None and st["last"]["until"] == clock() + 60 and said(db, "rain") == ["下雨了", "雨停了"]
    assert happenings.view(db, house, clock())["sky"] == ""
    happenings.switch(db, "rain", True)
    assert begin(db, house, clock, "snow") == "下雪了"  # the sky is free
    # A home left with both on, from before a switch ended anything: the one that began later stays.
    store.keep(db, "rain", {"on": {"since": clock() + 30, "until": clock() + 7200}, "times": 2})
    assert happenings.step(db, house, clock() + 60) is True
    assert store.state(db, "snow")["on"] is None and store.state(db, "rain")["on"] and said(db, "snow")[-1] == "雪停了"
    assert happenings.view(db, house, clock() + 60)["sky"] == "rain"


def test_the_cat_switched_off_is_gone_and_met_up_close_for_the_first_time_is_said_so(home):
    db, house, a, _, clock, garden = home
    happenings.switch(db, "cat", True)
    for weather in ("rain", "snow"):
        happenings.switch(db, weather, False)
    happenings.start(db, house, "cat", clock())
    house.wander(a["id"], "stand", garden["id"])
    assert happenings.told(db, house, a["id"], clock())  # she sees it across the garden
    life = living(db, house, clock, {})
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["summary"] == "去花园看了一只没见过的猫"  # up close for the first time, whatever she saw from the gate
    again = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert again["summary"] == "去花园看了那只猫"
    happenings.switch(db, "cat", False, house, clock())
    st = store.state(db, "cat")
    assert st["there"] is None and st["next"] is None and not st.get("missed") and not st.get("prints")
    assert said(db, "cat")[-1] == "那只猫走了"

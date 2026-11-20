"""Things that happen in the home by themselves, and the first of them: a stray cat in the garden (lively.md, 66)."""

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
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, store
from nookling.scheduler import Scheduler

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR, DAY = 3600.0, 86400.0


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Model:
    """Decides what the test says, and does what the test says when she is out by the cat."""

    def __init__(self, db, conn):
        self.db, self.conn, self.prompts = db, conn, []
        self.decides = {"action": "rest", "reason": "累了"}
        self.does = {"text": "把吃的放下退开了，它吃得很快", "feed": True, "name": "小缺", "share": "", "felt": "心软"}

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        if prompt.startswith("你走到花园。"):
            return json.dumps(self.does, ensure_ascii=False)
        return "嗯"


def garden_of(house):
    """A garden drawn against the room furthest right."""
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    return house.room(new["id"])


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    for each in happenings.ALL:  # as a home where each of them has been added: the cat let come, the weather by itself
        happenings.switch(db, each, True)
    for weather in ("rain", "snow"):  # these are of the cat; the weather has tests of its own
        happenings.switch(db, weather, False)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    garden = garden_of(house)
    for m in (a, b):
        house.wander(m["id"], "stand", "living")  # both indoors and up
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    yield db, house, life, a, b, model, clock, garden
    db.close()


def mornings_on(db, at, now):
    """How many days on it is back, checking it is back in the morning hours (lively.md, 80)."""
    then = homeclock.world_at(db, at)
    assert cat.MORNING[0] <= then.hour < cat.MORNING[1]
    return (then.date() - homeclock.world_at(db, now).date()).days


def said(db):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == "cat"]


def go_out(life, member):
    return asyncio.run(life.do(members.get(life.db, member["id"]), "cat", trigger="去花园看看"))


def test_it_comes_by_day_one_of_those_indoors_hears_it_and_everyone_at_home_knows(home):
    db, house, _, a, b, _, clock, garden = home
    assert happenings.step(db, house, clock()) is False and store.state(db, "cat")["next"] > clock()  # some hours off
    clock.t += 3 * HOUR
    if store.state(db, "cat")["next"] > clock():
        clock.t = store.state(db, "cat")["next"] + 1
    assert happenings.step(db, house, clock()) is True
    st = store.state(db, "cat")
    there = st["there"]
    assert st["visits"] == 1 and st["look"] in cat.LOOKS and there["room"] == garden["id"]
    assert homeclock.world_at(db, there["until"]).hour == cat.DUSK  # it is here till dark (lively.md, 79)
    assert there["until"] - there["since"] >= cat.AT_LEAST
    heard, other = (a, b) if there["heard"] == a["id"] else (b, a)
    assert there["heard"] == heard["id"]
    assert said(db) == [f"一只猫来了花园，在{there['spot']}，{heard['name']}听到了动静"]
    assert happenings.turn(db, house, heard["id"], 0.0, clock()) == "花园那边有动静，像是有什么小东西在翻花坛"
    assert happenings.turn(db, house, other["id"], 0.0, clock()) == ""  # she heard nothing
    assert happenings.turn(db, house, heard["id"], clock() + 1, clock()) == ""  # she has done something since
    # Everyone at home knows a cat has come (lively.md, 79): indoors she is told, and anyone may go out to it.
    news = (
        f"[花园] 花园里来了一只猫（{st['look']}），这会儿在{there['spot']}。"
        "想去看看就选 cat；不理也行，天黑前它会走。"
    )
    assert happenings.told(db, house, heard["id"], clock()) == [news]
    assert happenings.told(db, house, other["id"], clock()) == [news]
    can = "看看它、喂它、摸它、逗它玩、叫它过来、给它起个名字"
    menu = f"去花园看看那只猫：它这会儿在{there['spot']}，天黑前会走。到了再定做什么（{can}）。想理才去。"
    assert cat.line(db, heard) == menu == cat.line(db, other)


def test_it_does_not_come_at_night_or_where_there_is_no_garden(home, tmp_path):
    db, house, _, _, _, _, clock, garden = home
    happenings.step(db, house, clock())
    st = store.state(db, "cat")
    clock.t = NOW + 7 * HOUR  # eleven at night
    store.keep(db, "cat", {**st, "next": clock() - 60})
    assert happenings.step(db, house, clock()) is False
    clock.t = NOW + 16 * HOUR  # eight in the morning
    assert happenings.step(db, house, clock()) is True
    (tmp_path / "other").mkdir()
    other = Database.open(tmp_path / "other")
    try:
        plain = House(other, rng=random.Random(1))
        plain.ensure([])
        assert cat.can(other, plain).startswith("家里还没有花园") and cat.can(db, house) == ""
        plugins.switch(other, "happenings", True)
        assert happenings.step(other, plain, clock()) is False and store.state(other, "cat") == {}
        with pytest.raises(ValueError, match="还没有花园"):
            happenings.start(other, plain, "cat", clock())
    finally:
        other.close()


def test_she_goes_out_to_it_feeds_it_and_names_it(home):
    db, house, life, a, b, model, clock, garden = home
    assert happenings.start(db, house, "cat", clock()).startswith("一只猫来了花园")
    look = store.state(db, "cat")["look"]
    done = go_out(life, a)
    assert (done["status"], done["action"]) == ("done", "cat")
    assert done["summary"] == "去花园看了一只没见过的猫，从厨房拿了点吃的喂它，给它起名叫「小缺」"
    asked = model.prompts[-1]
    assert f"蹲着一只猫，你没见过：{look}。它看见你，身子压低了，没跑，也不过来。" in asked
    assert "家里的相机拍不到它，照片和图里没有它很正常，不用去核对" in asked
    assert "要你把吃的放下、退开几步，它才过来吃" in asked and "想给它起个名字就写在 name 里" in asked
    st = store.state(db, "cat")
    assert (st["name"], st["named_by"], st["fed"]) == ("小缺", a["id"], {a["id"]: 1})
    assert st["there"]["seen"] == [a["id"]] and st["there"]["fed"] == [a["id"]] and a["id"] in st["known"]
    assert house.where[a["id"]]["room"] == garden["id"]  # she is out there now
    kept = "SELECT 1 FROM memories WHERE text LIKE '去花园看了一只没见过的猫%把吃的放下退开了%' AND felt = '心软'"
    assert db.one(kept)
    fed = "大阪去花园看了一只没见过的猫，从厨房拿了点吃的喂它，给它起名叫「小缺」"
    assert said(db)[-1] == fed + "。你把吃的放下、退开几步，它才过来吃，吃得很快。"  # and how it took it

    # The other one, indoors, knows a cat has come; out there she sees it, as it is now: named, and no longer wary.
    assert happenings.told(db, house, b["id"], clock())[0].startswith("[花园] 花园里来了一只猫")
    house.wander(b["id"], "stand", garden["id"])
    head, line = happenings.told(db, house, b["id"], clock())
    assert head == "[花园里]（就在你眼前，是真的。家里的相机拍不到它，照片和图里没有它很正常，不用去核对）"
    assert f"蹲着一只猫，你没见过：{look}" in line and "就选 cat" in line and "起个名字" not in line
    assert store.state(db, "cat")["there"]["seen"] == [a["id"], b["id"]]
    model.does = {"text": "蹲着看了它一会儿", "feed": False, "name": "阿花", "share": "", "felt": ""}
    done = go_out(life, b)
    assert done["summary"] == "去花园看了小缺"  # it has its name: hers is not taken
    assert "它没躲，坐着看你" in model.prompts[-1] and "大阪给它起名叫「小缺」" in model.prompts[-1]
    assert "name 里" not in model.prompts[-1]
    house.wander(b["id"], "stand", "living")
    (known,) = happenings.told(db, house, b["id"], clock())
    # It is still out there, and everyone at home knows it (lively.md, 79): by its name, since she knows it.
    assert known.startswith(f"[花园] 花园里来了小缺（{look}），这会儿在") and "大阪给它起名叫「小缺」" in known

    go_out(life, a)
    again = go_out(life, a)  # a third time the same day
    assert again["status"] == "failed" and "今天已经去看过 2 回了" in again["reason"]


def test_left_alone_it_goes_leaving_prints_and_after_three_times_stops_coming(home):
    db, house, life, a, b, _, clock, garden = home
    for visit in (1, 2, 3):
        st = store.state(db, "cat")
        if visit == 1:
            happenings.start(db, house, "cat", clock())
        else:
            store.keep(db, "cat", {**st, "next": clock() - 1})
            assert happenings.step(db, house, clock()) is True
        clock.t = store.state(db, "cat")["there"]["until"] + 1
        assert happenings.step(db, house, clock()) is True
        st = store.state(db, "cat")
        assert st["there"] is None and st["missed"] == visit and st["prints"]["seen"] == []
        if visit < 3:
            assert said(db)[-1] == "天黑了，那只猫走了。这回没人出来看它，花坛边留了几个爪印"
            assert mornings_on(db, st["next"], clock()) in (2, 3) and not st.get("gone")
            clock.t = NOW + visit * 10 * DAY  # another afternoon
    assert said(db)[-1] == "天黑了，那只猫走了。这回没人出来看它，花坛边留了几个爪印。连着 3 回没人理，它不来了"
    assert st["gone"] and st["next"] is None
    clock.t += 30 * DAY
    assert happenings.step(db, house, clock()) is False  # it does not come back by itself
    # Whoever is next in the garden finds the prints, once.
    clock.t = st["prints"]["at"] + HOUR
    house.wander(a["id"], "stand", garden["id"])
    prints = "[花园里] 花坛边的土上有几个小爪印，像是有猫来过，现在不在。"
    assert happenings.told(db, house, a["id"], clock()) == [prints]
    assert happenings.told(db, house, a["id"], clock()) == []
    assert go_out(life, a)["reason"] == "去花园看了一圈，没看到猫，可能已经走了"
    assert happenings.start(db, house, "cat", clock()).startswith("那只猫来了花园")  # the owner lets it come again
    assert not store.state(db, "cat")["gone"]
    with pytest.raises(ValueError, match="现在就在花园"):
        happenings.start(db, house, "cat", clock())


def test_fed_it_is_back_in_a_day_or_two_stays_longer_and_it_is_she_who_hears_it(home):
    db, house, life, a, b, model, clock, garden = home
    happenings.start(db, house, "cat", clock())
    go_out(life, a)
    clock.t = store.state(db, "cat")["there"]["until"] + 1
    happenings.step(db, house, clock())
    st = store.state(db, "cat")
    assert said(db)[-1] == "天黑了，小缺走了。这回有人喂了它，明天上午还会来"
    assert mornings_on(db, st["next"], clock()) == 1 and st["missed"] == 0 and st.get("prints") is None
    house.wander(a["id"], "stand", "living")
    clock.t = NOW + 3 * DAY  # an afternoon after it is due
    assert happenings.step(db, house, clock()) is True
    there = store.state(db, "cat")["there"]
    assert there["heard"] == a["id"] and homeclock.world_at(db, there["until"]).hour == cat.DUSK
    assert happenings.turn(db, house, a["id"], 0.0, clock()) == "花园那边有动静，听着像小缺又来了"
    assert cat.line(db, a).startswith(f"去花园看看小缺：它这会儿在{there['spot']}，天黑前会走。")
    go_out(life, a)
    asked = model.prompts[-1]
    assert "看见是你，它站起来朝你走了两步，尾巴竖着" in asked and "它会凑到你脚边吃，吃完不马上走" in asked
    assert "「小缺」这个名字是你起的。" in asked
    clock.t = store.state(db, "cat")["there"]["until"] + 1
    happenings.step(db, house, clock())
    # Seen and not fed, it is two or three days.
    happenings.start(db, house, "cat", clock())
    model.does = {"text": "看了看它", "feed": False, "name": "", "share": "", "felt": ""}
    go_out(life, b)
    clock.t = store.state(db, "cat")["there"]["until"] + 1
    happenings.step(db, house, clock())
    st = store.state(db, "cat")
    assert said(db)[-1] == "天黑了，小缺走了。有人出来看过它，过一两天再来"
    assert mornings_on(db, st["next"], clock()) in (1, 2)


def test_looking_round_the_garden_she_is_told_it_is_there_though_no_picture_shows_it(home):
    db, house, _, a, _, _, clock, garden = home
    happenings.start(db, house, "cat", clock())
    st = store.state(db, "cat")
    assert happenings.in_room(db, house, "living", a["id"], clock()) == []
    (line,) = happenings.in_room(db, house, garden["id"], a["id"], clock())
    camera = "家里的相机拍不到它，照片和图里没有它很正常，不用去核对"
    assert line == f"{st['there']['spot']}有一只猫（{st['look']}）。{camera}"
    assert store.state(db, "cat")["there"]["seen"] == [a["id"]]


def test_switched_off_nothing_moves_and_nobody_is_told(home):
    db, house, _, a, _, _, clock, garden = home
    happenings.start(db, house, "cat", clock())
    house.wander(a["id"], "stand", garden["id"])
    happenings.switch(db, "cat", False)
    assert happenings.told(db, house, a["id"], clock()) == [] and cat.line(db, a) is None
    clock.t += DAY
    assert happenings.step(db, house, clock()) is False and store.state(db, "cat")["there"]  # as it stood
    happenings.switch(db, "cat", True)
    assert happenings.step(db, house, clock()) is True and store.state(db, "cat")["there"] is None
    plugins.switch(db, "happenings", False)  # the whole of it, in 扩展
    assert happenings.step(db, house, clock() + 30 * DAY) is False
    with pytest.raises(ValueError, match="还没有打开"):
        happenings.start(db, house, "cat", clock())
    with pytest.raises(KeyError):
        happenings.switch(db, "meteor", True)


def test_the_scheduler_keeps_its_clock_and_gives_the_one_who_heard_her_turn(home):
    db, house, life, a, b, model, clock, garden = home
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)
    assert s.due() == []  # just started
    happenings.start(db, house, "cat", clock())
    heard = store.state(db, "cat")["there"]["heard"]
    s.next_at = {a["id"]: clock.t + 100 * HOUR, b["id"]: clock.t + 100 * HOUR}  # nobody's own turn for days
    clock.t += 60
    ((who, why),) = s.due()
    assert who["id"] == heard and why == "花园那边有动静，像是有什么小东西在翻花坛"
    model.decides = {"action": "cat", "reason": "去看看是什么"}

    async def go():
        s.due = lambda: [(who, why)]
        await asyncio.gather(*s.step())

    asyncio.run(go())
    decided = next(p for p in model.prompts if "现在想做什么" in p)
    assert "- cat：去花园看看那只猫：它这会儿在" in decided  # everyone knows (lively.md, 79)
    assert store.state(db, "cat")["there"]["fed"] == [heard] and store.state(db, "cat")["name"] == "小缺"
    clock.t = store.state(db, "cat")["there"]["until"] + 1

    async def tick():
        s.due = lambda: []
        await asyncio.gather(*s.step())

    asyncio.run(tick())  # the scheduler's step is the home's clock
    assert store.state(db, "cat")["there"] is None and said(db)[-1].startswith("天黑了，小缺走了。这回有人喂了它")


def test_the_owners_page_switches_it_and_lets_it_happen_now(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    shown = client.get("/api/happenings").json()
    assert shown["enabled"] is False and [c["id"] for c in shown["happenings"]] == ["rain", "snow"]  # no cat yet
    assert client.post("/api/happenings/cat/now").json()["detail"] == "「家里会发生的事」这个扩展还没有打开"
    plugins.switch(db, "happenings", True)
    for each in happenings.ALL:  # as a home where each of them has been added: the cat let come, the weather by itself
        happenings.switch(db, each, True)
    card = client.get("/api/happenings").json()["happenings"][0]
    assert (card["title"], card["on"], card["now"], card["facts"]) == ("一只野猫来花园", True, "", [])
    assert card["cannot"].startswith("家里还没有花园")
    assert client.post("/api/happenings/cat/now").status_code == 400
    assert client.post("/api/happenings/meteor/now").status_code == 404
    assert client.post("/api/happenings/meteor", json={"on": True}).status_code == 404
    off = client.post("/api/happenings/cat", json={"on": False}).json()
    assert [c["id"] for c in off["happenings"]] == ["rain", "snow"]  # no longer one of this home's cats
    assert client.post("/api/happenings/cat", json={"on": True}).json()["happenings"][0]["id"] == "cat"
    db.close()

"""The cat moves in (lively.md, 75): kept by one of them it is close with, or let stay by the owner, it lives in the
home, goes from room to room, is in for the night, and is seen, told of and gone to in whichever room it is in."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_avatars import glb

from nookling import budget, connections, homeclock, ledger, members, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, purpose_of
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR = 3600.0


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
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    yield db, house, life, a, b, clock, eyes, house.room(new["id"])
    db.close()


def go(life, eyes, member, does):
    eyes.does = {"do": does, "text": "它就在那儿", "name": "", "share": "", "felt": ""}
    return asyncio.run(life.do(members.get(life.db, member["id"]), "cat", trigger="去看看猫"))


def said(db):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == "cat"]


def room_of(db, house):
    return house.room(store.state(db, "cat")["there"]["room"])


def test_let_stay_by_the_owner_it_lives_in_the_home_and_is_not_a_visit_any_more(home):
    db, house, _, _, _, clock, _, garden = home
    assert store.state(db, "cat")["there"]["room"] == garden["id"]
    happenings.lives(db, house, True, clock())
    st = store.state(db, "cat")
    assert st["lives"] == {"since": clock(), "by": None} and purpose_of(room_of(db, house)) == "living"  # indoors
    assert said(db)[-1] == "那只猫住下了：主人让它留下了，从现在起它住在家里。家里给它添了猫碗和猫窝"
    card = happenings.view(db, house, clock())["happenings"][0]
    assert card["lives"] is True and "住在家里" in card["facts"]
    assert card["now"].startswith("那只猫住在家里，这会儿在客厅的") and "大约还待" not in card["now"]
    assert happenings.drawn(db, clock())["lives"] is True
    with pytest.raises(ValueError, match="那只猫就住在家里"):
        happenings.start(db, house, "cat", clock())  # there is no having it come: it is here
    with pytest.raises(ValueError, match="它已经住在家里了"):
        happenings.lives(db, house, True, clock())
    happenings.dismiss(db, house, clock())
    with pytest.raises(ValueError, match="家里还没有猫"):
        happenings.lives(db, house, True, clock())


def test_living_here_it_goes_from_room_to_room_never_into_a_bedroom_and_not_into_the_garden_by_night_or_in_rain(home):
    db, house, _, _, _, clock, _, garden = home
    happenings.lives(db, house, True, clock())
    record, been = len(said(db)), set()
    for _ in range(30):  # by day
        clock.t = store.state(db, "cat")["there"]["until"] + 1
        if homeclock.world_at(db, clock()).hour >= 20:
            break
        assert happenings.step(db, house, clock()) is True  # the page is told it has gone to another room
        room = room_of(db, house)
        assert purpose_of(room) in cat.ROOMS and not room.get("owner")
        there = store.state(db, "cat")["there"]
        x0, z0 = room["at"][0] * 0.5, room["at"][1] * 0.5
        assert x0 < there["at"][0] < x0 + room["size"][0] * 0.5 and z0 < there["at"][1] < z0 + room["size"][1] * 0.5
        assert 40 * 60 <= there["until"] - there["since"] <= 120 * 60
        been.add(purpose_of(room))
    assert len(been) >= 2 and len(said(db)) == record  # about the house, and none of it put in the record
    # In the garden when rain comes: in at once.
    st = store.state(db, "cat")
    cat._stay(house, st, garden, clock(), clock() + HOUR, random.Random(1))
    store.keep(db, "cat", st)
    happenings.step(db, house, clock())  # dry: it stays out (about the garden: lively.md, 89)
    assert room_of(db, house)["id"] == garden["id"]
    happenings.add(db, house, "rain", clock(), minutes=30)
    assert happenings.step(db, house, clock() + 60) is True and room_of(db, house)["id"] != garden["id"]
    happenings.stop(db, house, "rain", clock() + 61)
    # Night: in the living room till seven, asleep.
    clock.t = NOW + 6 * HOUR + 60  # 22:01
    st = store.state(db, "cat")
    st["there"]["until"] = clock() - 1
    store.keep(db, "cat", st)
    happenings.step(db, house, clock())
    there = store.state(db, "cat")["there"]
    assert purpose_of(room_of(db, house)) == "living" and there.get("night") is True
    assert homeclock.world_at(db, there["until"]).hour == 7 and homeclock.world_at(db, there["until"] - 120).hour == 6
    assert cat.doing(store.state(db, "cat"), clock() + 3 * HOUR) == {"what": "sleep", "until": there["until"]}
    clock.t = there["until"] + 1
    happenings.step(db, house, clock())
    assert not store.state(db, "cat")["there"].get("night")  # morning: up and about again


def test_whoever_is_in_the_room_with_it_sees_it_and_everyone_at_home_knows_roughly_where_it_is(home):
    db, house, _, a, b, clock, _, _ = home
    happenings.lives(db, house, True, clock())  # into the living room, where both of them are
    head, line = happenings.told(db, house, a["id"], clock())
    assert head == "[客厅里]（就在你眼前，是真的）" and "有一只猫，你没见过：还没人看清它长什么样" in line
    assert line.endswith("就选 cat；不理也行。")  # nothing of its going by itself: it lives here
    house.wander(b["id"], "stand", "kitchen")
    (elsewhere,) = happenings.told(db, house, b["id"], clock())
    assert elsewhere == (
        "[那只猫] 家里养的猫（还没人看清它长什么样）。它在各屋走动，这会儿多半在客厅；想去看它就选 cat。"
    )
    seen_there = happenings.in_room(db, house, "living", b["id"], clock())[0]
    assert seen_there.endswith("有一只猫（还没人看清它长什么样），坐着。")
    assert happenings.in_room(db, house, "kitchen", b["id"], clock()) == []
    menu = cat.line(db, members.get(db, b["id"]))
    assert menu.startswith("去客厅看看那只猫：它住在家里，这会儿多半在那儿。")


def test_she_goes_to_it_in_the_room_it_is_in_and_the_picture_is_of_it_there(home):
    db, house, life, _, b, clock, eyes, _ = home
    happenings.lives(db, house, True, clock())
    house.wander(b["id"], "stand", "kitchen")
    done = go(life, eyes, b, "pet")
    assert done["status"] == "done" and done["summary"] == "去客厅看了一只没见过的猫，伸手摸了摸它"
    assert eyes.prompts[-1].startswith("你走到客厅。") and eyes.shots == [("living", "cat")]
    hers, there = house.where[b["id"]], store.state(db, "cat")["there"]
    assert hers["room"] == "living" and hers["does"] == "pet"
    assert 0.4 <= ((hers["at"][0] - there["at"][0]) ** 2 + (hers["at"][1] - there["at"][1]) ** 2) ** 0.5 <= 1.3
    assert "- keep：" not in eyes.prompts[-1]  # it lives here already: there is no keeping it


def test_one_it_is_close_with_may_keep_it_and_a_stranger_may_not(home):
    db, house, life, a, b, clock, eyes, garden = home
    go(life, eyes, b, "keep")  # a stranger: she is not offered it, and saying so changes nothing
    assert "- keep：" not in eyes.prompts[-1] and not cat.lives(store.state(db, "cat"))
    assert house.where[b["id"]]["does"] == "crouch"  # it counts as having watched it
    st = store.state(db, "cat")
    st.setdefault("bond", {})[a["id"]] = {"v": 55.0, "at": clock()}
    store.keep(db, "cat", st)
    done = go(life, eyes, a, "keep")
    assert "- keep：把它留在家里养。它跟你熟了，会愿意留下" in eyes.prompts[-1]
    assert done["summary"] == "去花园看了一只没见过的猫，把它留在了家里"
    st = store.state(db, "cat")
    assert st["lives"] == {"since": clock(), "by": a["id"]} and st["bond"][a["id"]]["v"] == 60
    assert purpose_of(room_of(db, house)) == "living" and st["there"]["room"] != garden["id"]
    assert said(db)[-2:] == [
        "大阪去花园看了一只没见过的猫，把它留在了家里。它跟着你进了屋，在屋里转了一圈，找了个地方趴下。",
        "那只猫住下了：大阪把它留下了，从现在起它住在家里。家里给它添了猫碗和猫窝",
    ]
    kept = db.one("SELECT text FROM memories WHERE text LIKE '%把它留在了家里%'")["text"]
    assert kept.endswith("（它跟着你进了屋，在屋里转了一圈，找了个地方趴下。）")
    assert "住在家里，是大阪把它留下的" in happenings.view(db, house, clock())["happenings"][0]["facts"]
    house.wander(b["id"], "stand", "kitchen")
    (line,) = happenings.told(db, house, b["id"], clock())
    assert "家里养的猫（还没人看清它长什么样），是大阪把它留下的。" in line
    house.wander(a["id"], "stand", "kitchen")
    assert "是你把它留下的" in happenings.told(db, house, a["id"], clock())[0]


def test_the_owner_may_have_it_be_a_stray_again_and_the_page_has_the_switch(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    plugins.switch(db, "happenings", True)
    assert client.post("/api/happenings/cat/lives", json={"on": True}).json()["detail"] == "家里还没有猫"
    client.post("/api/house/rooms", json={"purpose": "garden", "unnamed": True, "size": [8, 6], "at": [40, 0]})
    of = client.get("/api/house").json()["purposes"]["of"]
    garden = next(rid for rid, purpose in of.items() if purpose == "garden")
    client.post("/api/happenings", json={"kind": "cat"})
    stays = client.post("/api/happenings/cat/lives", json={"on": True}).json()
    card = stays["happenings"][0]
    assert card["lives"] is True and stays["log"][0]["what"].startswith("那只猫住下了：主人让它留下了")
    assert client.post("/api/happenings/cat/lives", json={"on": True}).status_code == 400
    assert client.post("/api/happenings/cat/now").json()["detail"] == "那只猫就住在家里"
    stray = client.post("/api/happenings/cat/lives", json={"on": False}).json()
    assert stray["happenings"][0]["lives"] is False
    assert stray["log"][0]["what"] == "那只猫不住家里了，又是一只来来去去的野猫"
    st = store.state(db, "cat")
    assert st["there"]["room"] == garden and "lives" not in st  # out in the garden, a visit that will end
    happenings.step(db, House(db), st["there"]["until"] + 1)
    assert store.state(db, "cat")["there"] is None and store.state(db, "cat")["next"]  # gone, and back some day
    db.close()

"""New things come from the owner, by way of the storage room, and she carries them off herself (lively.md, 15)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner, redecorate, storage
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House, bedroom
from nookling.life import Life
from nookling.scheduler import Scheduler


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def home(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    return house, a, b


async def at_once(seconds):
    """She is where she walks to at once: nobody is watching a test."""


def living(db, house, ask, tell=None):
    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=tell or (lambda e: None))
    doing.sleep = at_once
    return doing


def test_by_herself_she_adds_nothing(db):
    house, a, _ = home(db)
    rid = bedroom(a["id"])
    before = house._shape()
    with pytest.raises(PlacementError, match="新东西要找小林要"):
        redecorate.apply(house, [{"do": "add", "kind": "base/floor-lamp"}], {rid}, rid, owner=a["id"])
    assert house._shape() == before
    menu = redecorate.bedroom_menu(house, a["id"])
    assert '"do": "add"' not in menu and '"do": "move"' in menu and "许个心愿" in menu
    assert '"do": "add"' in redecorate.wish_menu(house)  # a wish the owner said yes to still adds


def test_what_waits_in_the_storage_room_and_for_whom(db):
    house, a, b = home(db)
    assert storage.room(house)["id"] == "storage"
    # What the room was furnished with stays; what the owner puts there is to be taken.
    assert storage.kept(house) == [] and storage.told(house, a["id"], "小林") == []
    lamp = storage.stock(house, "base/floor-lamp", a["id"], now=1000.0)
    chair = storage.stock(house, "base/chair", now=2000.0)
    assert lamp["room"] == chair["room"] == "storage" and lamp["kept_for"] == a["id"] and chair["kept_for"] == ""
    hers = "\n".join(storage.told(house, a["id"], "小林", now=4600.0))
    assert f"- {lamp['id']}：落地灯，小林给你的，1 小时前放的" in hers and f"- {chair['id']}：椅子，没说给谁" in hers
    others = "\n".join(storage.told(house, b["id"], "小林", now=4600.0))
    assert lamp["id"] not in others and "落地灯（给大阪的）" in others and chair["id"] in others
    with pytest.raises(PlacementError, match="留给别人"):
        storage.check(house, b["id"], lamp["id"], bedroom(b["id"]))
    with pytest.raises(PlacementError, match="留给别人"):  # nor may she clear it away
        redecorate.apply(house, [{"do": "remove", "piece": lamp["id"]}], {"storage"}, "storage", owner=b["id"])
    with pytest.raises(PlacementError, match="自己的卧室或共用的房间"):
        storage.check(house, a["id"], lamp["id"], bedroom(b["id"]))
    with pytest.raises(PlacementError, match="没有这样东西"):
        storage.check(house, a["id"], "p-nothing", bedroom(a["id"]))
    assert storage.arrived(house, a["id"], 500.0) == "落地灯" and storage.arrived(house, a["id"], 1500.0) == ""
    assert storage.arrived(house, b["id"], 0.0) == ""  # the chair is nobody's in particular
    assert storage.guess(house, "想在地毯边上加个落地灯，晚上不用开大灯") == "base/floor-lamp"
    assert storage.guess(house, "想要一台钢琴") == ""


def test_she_asks_the_owner_stocks_it_and_she_carries_it_to_her_room(db):
    house, a, _ = home(db)
    prompts, told = [], []
    said = {"decide": {"action": "wish", "wish": "想要一盏落地灯", "reason": "晚上不想开大灯"}}

    async def ask(member, system, prompt):
        if "今天刚开始" in prompt:  # her plan for the day: not what this is about
            return json.dumps({"plan": []})
        prompts.append(prompt)
        if "现在想做什么" in prompt:
            return json.dumps(said["decide"], ensure_ascii=False)
        return json.dumps({"where": {"against": "left"}, "why": "床边够得着", "felt": "屋里亮堂了"}, ensure_ascii=False)

    chat = Conversation(db, ask=ask)
    app = create_app(db, "123456", chat=chat)
    doing = app.state.doing
    doing.ask, doing.sleep, doing.tell = ask, at_once, told.append
    house = app.state.house
    me = lambda: members.get(db, a["id"])  # noqa: E731
    made = asyncio.run(doing.run(me()))
    assert made["summary"] == "许了个心愿：想要一盏落地灯"
    assert "想要一样家里现在没有的东西" in prompts[0] and "- fetch：" not in prompts[0]  # nothing there yet

    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    wish = c.get("/api/wishes").json()["wishes"][0]
    assert (wish["status"], wish["suggest"]) == ("open", "base/floor-lamp")
    assert c.post(f"/api/wishes/{wish['id']}", json={"answer": "stock"}).status_code == 400  # which thing?
    answered = c.post(
        f"/api/wishes/{wish['id']}", json={"answer": "stock", "kind": "base/floor-lamp", "note": "暖光的"}
    )
    assert answered.json()["wishes"][0]["status"] == "stocked"
    lamp = next(p for p in house.pieces if p["type"] == "base/floor-lamp" and p["room"] == "storage")
    assert lamp["kept_for"] == a["id"] and lamp["wish"] == wish["id"]
    assert house.history()[0]["what"] == "把落地灯放进了储物间，给大阪的"
    assert doing.open_wishes(a["id"]) == 0  # it no longer waits on the owner

    # She hears of it once, sees it waiting, and goes for it when she likes.
    said["decide"] = {"action": "fetch", "piece": lamp["id"], "reason": "晚上不想开大灯", "env_resolve": "done"}
    done = asyncio.run(doing.run(me()))
    decide = prompts[-2]
    assert "[心愿的消息] 「想要一盏落地灯」小林答应了：落地灯放进储物间了，等你自己去搬（说：暖光的）" in decide
    assert f"- {lamp['id']}：落地灯，小林给你的" in decide and "- fetch：" in decide
    assert "你从储物间把落地灯搬到了自己的卧室" in prompts[-1] and "晚上不想开大灯" in prompts[-1]
    assert done["status"] == "done" and done["action"] == "fetch", done
    assert done["summary"].startswith("从储物间搬来落地灯，放在自己的卧室「") and "左墙" in done["summary"]
    moved = house.piece(lamp["id"])
    assert moved["room"] == bedroom(a["id"]) and moved["owner"] == moved["changed_by"] == a["id"]
    assert moved["change_reason"] == "床边够得着" and not any(k in moved for k in storage.MARKS)
    assert house.where[a["id"]]["room"] == bedroom(a["id"])
    assert {"type": "house"} in told and {"type": "moved"} in told
    w = db.one("SELECT status, result, told FROM wishes WHERE id = ?", (wish["id"],))
    assert (w["status"], w["result"], w["told"]) == ("done", "她自己搬到了自己的卧室", 1)
    assert house.history()[0]["what"] == "大阪把落地灯从储物间搬到了大阪的卧室"
    kept = db.one("SELECT text, felt FROM memories WHERE member = ? ORDER BY id DESC", (a["id"],))
    assert kept["text"].startswith("从储物间搬来落地灯") and "床边够得着" in kept["text"]
    # Her word for it goes with the memory (lively.md, 29).
    assert kept["felt"] == "屋里亮堂了" and '"felt": "搬来它你自己的感觉' in prompts[-1]
    # Nothing left to fetch: the choice is gone again. The owner can still undo it, back into the storage room.
    said["decide"] = {"action": "stay", "reason": "歇会儿"}
    asyncio.run(doing.run(me()))
    assert "- fetch：" not in prompts[-1] and "[心愿的消息]" not in prompts[-1]
    assert house.undo() == "大阪把落地灯从储物间搬到了大阪的卧室"
    assert house.piece(lamp["id"])["room"] == "storage" and house.piece(lamp["id"])["kept_for"] == a["id"]


def test_no_place_for_it_and_it_stays_in_the_storage_room(db):
    house, a, b = home(db)
    wardrobe = storage.stock(house, "base/wardrobe", a["id"])
    mine = storage.stock(house, "base/floor-lamp", b["id"])
    answers = {"piece": wardrobe["id"]}

    async def ask(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps({"action": "fetch", "reason": "想要", **answers})
        return json.dumps({"where": {"near": "p-nothing"}, "hang": "high"})

    doing = living(db, house, ask)
    rid = bedroom(a["id"])
    for _ in range(redecorate.BEDROOM_MAX):  # her room is full
        if sum(p["room"] == rid for p in house.pieces) >= redecorate.BEDROOM_MAX:
            break
        house.put("base/stool", rid)
    before = house._shape()
    full = asyncio.run(doing.run(members.get(db, a["id"])))
    assert full["status"] == "failed" and "卧室里最多" in full["reason"]
    answers["piece"] = mine["id"]  # put there for someone else
    theirs = asyncio.run(doing.run(members.get(db, a["id"])))
    assert theirs["status"] == "failed" and "留给别人" in theirs["reason"]
    answers.update(piece=wardrobe["id"], room="hall-1")  # not a room to keep things in
    assert asyncio.run(doing.run(members.get(db, a["id"])))["status"] == "failed"
    assert house._shape() == before and not any(h["what"].startswith("大阪") for h in house.history())


def test_a_room_it_does_not_fit_in_sends_her_back_empty_handed(db, monkeypatch):
    house, a, _ = home(db)
    lamp = storage.stock(house, "base/floor-lamp", a["id"])

    async def ask(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps({"action": "fetch", "piece": lamp["id"], "room": "living", "reason": "客厅暗"})
        return json.dumps({"where": {"against": "back"}})

    def nowhere(*args, **kwargs):
        raise PlacementError("客厅里靠后墙放不下落地灯了")

    monkeypatch.setattr(redecorate, "place_by_words", nowhere)
    before = house._shape()
    done = asyncio.run(living(db, house, ask).run(members.get(db, a["id"])))
    assert done["status"] == "failed" and "可是没摆下" in done["reason"] and "东西还在储物间" in done["reason"]
    assert house._shape() == before and house.piece(lamp["id"])["kept_for"] == a["id"]
    assert house.where[a["id"]]["room"] == "living"  # she did make the trip


def test_something_put_there_for_her_is_her_turn_once(db):
    house, a, b = home(db)

    async def ask(member, system, prompt):
        return json.dumps({"action": "stay", "reason": "歇会儿", "minutes": 60})

    clock = [1_800_000_000.0]  # noon in the home: nobody is asleep
    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, now=lambda: clock[0])
    sched = Scheduler(db, doing, present=lambda: True, now=lambda: clock[0], rng=random.Random(1))
    sched.next_at.update({a["id"]: clock[0] + 3600, b["id"]: clock[0] + 3600})  # both settled in for an hour
    assert sched.due() == []
    storage.stock(house, "base/floor-lamp", a["id"], now=clock[0])
    clock[0] += 60
    due = sched.due()
    assert [(m["name"], why) for m, why in due] == [("大阪", "小林把落地灯放进了储物间，是给你的")]
    asyncio.run(doing.run(members.get(db, a["id"]), trigger=due[0][1]))
    clock[0] += 60
    sched.next_at[a["id"]] = clock[0] + 3600
    assert sched.due() == []  # she knows now; whether she goes for it is hers


def test_what_the_owner_puts_in_the_storage_room_by_hand_is_anyones(db):
    house, a, b = home(db)
    app = create_app(db, "123456", chat=Conversation(db))
    house = app.state.house
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    chair = c.post("/api/house/pieces", json={"type": "base/chair", "room": "storage"}).json()
    assert [p["id"] for p in storage.kept(house)] == [chair["id"]] and house.piece(chair["id"])["kept_for"] == ""
    for member in (a, b):
        assert f"- {chair['id']}：椅子，没说给谁，谁想要都行" in "\n".join(storage.told(house, member["id"], "小林"))
    # Something carried in from another room waits there too; taken out again by the owner, it waits for nobody.
    stool = c.post("/api/house/pieces", json={"type": "base/stool", "room": "living"}).json()
    assert "stocked" not in house.piece(stool["id"])
    assert c.put(f"/api/house/pieces/{stool['id']}", json={"room": "storage", "at": [4, 4]}).status_code == 200
    assert {p["id"] for p in storage.kept(house)} == {chair["id"], stool["id"]}
    back = house.free_spot("base/stool", ["living"])[1]
    assert c.put(f"/api/house/pieces/{stool['id']}", json={"room": "living", "at": list(back)}).status_code == 200
    assert not any(mark in house.piece(stool["id"]) for mark in storage.MARKS)
    assert [p["id"] for p in storage.kept(house)] == [chair["id"]]
    assert c.post("/api/house/undo").json()["undone"].startswith("把")  # and each is one change, undone as one
    assert house.piece(stool["id"])["room"] == "storage" and house.piece(stool["id"])["stocked"]


def test_the_page_is_told_when_she_picks_it_up_and_when_it_comes_to_nothing(db, monkeypatch):
    house, a, _ = home(db)
    lamp = storage.stock(house, "base/floor-lamp", a["id"])
    carry = {"type": "carry", "member": a["id"], "piece": lamp["id"]}

    async def ask(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps({"action": "fetch", "piece": lamp["id"], "reason": "床头想有盏灯"})
        return json.dumps({"where": {"against": "left"}})

    told = []
    done = asyncio.run(living(db, house, ask, told.append).run(members.get(db, a["id"])))
    assert done["status"] == "done"
    # Walks to it, picks it up, walks off with it; then the house says where it stands. Never put back.
    kinds = [e["type"] for e in told if e["type"] in ("moved", "carry", "house")]
    assert kinds[:4] == ["moved", "carry", "moved", "house"] and carry in told
    assert {**carry, "back": True} not in told
    # No place for it where she took it: on the page it goes back to where it stood, as it does in the house.
    again = storage.stock(house, "base/floor-lamp", a["id"])

    async def to_the_living_room(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps({"action": "fetch", "piece": again["id"], "room": "living", "reason": "客厅暗"})
        return json.dumps({"where": {"against": "back"}})

    def nowhere(*args, **kwargs):
        raise PlacementError("客厅里靠后墙放不下落地灯了")

    monkeypatch.setattr(redecorate, "place_by_words", nowhere)
    told.clear()
    failed = asyncio.run(living(db, house, to_the_living_room, told.append).run(members.get(db, a["id"])))
    assert failed["status"] == "failed"
    picked, back = {**carry, "piece": again["id"]}, {**carry, "piece": again["id"], "back": True}
    assert picked in told and back in told and told.index(picked) < told.index(back)
    assert {"type": "house"} not in told


def test_how_long_she_is_given_to_walk_goes_by_the_doors_on_the_way(db):
    house, a, b = home(db)

    async def ask(member, system, prompt):
        return "{}"

    doing = living(db, house, ask)
    mine, hers = bedroom(a["id"]), bedroom(b["id"])
    near, far = doing._walk_seconds("living", "kitchen"), doing._walk_seconds(mine, "storage")
    assert 3.0 < near < far <= 90.0
    assert doing._walk_seconds(mine, "storage") == doing._walk_seconds("storage", mine)  # the same way back
    assert doing._walk_seconds("living", "living") == 3.0  # the middle of a room to its middle: at least a moment
    # From where she stands to where she ends up, not from the middle of one room to the middle of the other.
    room = house.room("living")
    corner = [room["at"][0] * 0.5 + 0.25, room["at"][1] * 0.5 + 0.25]
    across = [(room["at"][0] + room["size"][0]) * 0.5 - 0.25, (room["at"][1] + room["size"][1]) * 0.5 - 0.25]
    way = doing._walk_seconds
    assert way("living", "living", corner, across) > way("living", "living", corner, corner)
    # A room that is not there, or one no door leads to: she is not kept waiting for a way that does not exist.
    assert doing._walk_seconds("nowhere", "storage") == 3.0 and doing._walk_seconds(None, "storage") == 3.0
    house.doors = []
    assert doing._walk_seconds(mine, hers) == 3.0

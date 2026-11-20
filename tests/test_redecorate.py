"""Members changing the house: their own bedroom now and then, shared rooms by wish (n2-alive.md, 6)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, life, members, owner, plugins, redecorate, storage, things
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House, bedroom
from nookling.life import Life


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
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    return house, a


def piece(house, rid, kind):
    return next(p for p in house.pieces if p["room"] == rid and p["type"] == kind)


def test_her_words_become_places_in_her_room(db):
    """As for a wish the owner said yes to: by herself she adds nothing (test_storage.py)."""
    house, a = home(db)
    rid = bedroom(a["id"])
    bed = piece(house, rid, "base/bed")
    done = redecorate.apply(
        house,
        [
            {"do": "add", "kind": "base/armchair", "where": {"against": "front"}, "face": bed["id"]},
            {"do": "add", "kind": "base/frame-small", "where": {"against": "left"}, "hang": "high"},
            {"do": "palette", "palette": "B"},
        ],
        {rid},
        rid,
    )
    assert done == ["添了单人沙发", "添了小画框", "换了配色（粉彩）"]
    chair = piece(house, rid, "base/armchair")
    frame = piece(house, rid, "base/frame-small")
    assert frame["wall"] == "left" and frame["y"] == 1.7
    assert house.room(rid)["palette"] == "B"
    words = redecorate.where_words(chair, house.all_kinds()["base/armchair"], house.room(rid))
    assert "前墙" in words or "靠外" in words


def test_what_she_may_not_do_is_refused_and_the_rest_still_happens(db):
    house, a = home(db)
    rid = bedroom(a["id"])
    sofa = piece(house, "living", "base/sofa")
    bed = piece(house, rid, "base/bed")
    done = redecorate.apply(
        house,
        [
            {"do": "move", "piece": sofa["id"], "where": {"against": "back"}},  # not her room
            {"do": "remove", "piece": bed["id"]},  # her only bed
            {"do": "room_name", "name": "小阪的窝"},
        ],
        {rid},
        rid,
    )
    assert done == ["把「大阪的卧室」改名叫「小阪的窝」"]
    with pytest.raises(PlacementError, match="床不能扔"):
        redecorate.apply(house, [{"do": "remove", "piece": bed["id"]}], {rid}, rid)


def test_a_move_says_from_where_to_where(db):
    house, a = home(db)
    rid = bedroom(a["id"])
    desk = piece(house, rid, "base/desk")
    done = redecorate.apply(house, [{"do": "move", "piece": desk["id"], "where": {"against": "left"}}], {rid}, rid)
    assert done[0].startswith("把大阪的卧室的书桌从「靠") and "左墙" in done[0].split("」挪到「")[1]


def test_she_changes_her_room_when_she_likes_and_the_owner_can_undo_it(db, monkeypatch):
    house, a = home(db)
    rid = bedroom(a["id"])
    prompts = []
    desk = piece(house, rid, "base/desk")
    was = list(desk["at"])
    sides = iter(["left", "right", "left"])

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if "现在想做什么" in prompt:
            return json.dumps({"action": "home", "reason": "想让书桌换个地方"})
        change = {"do": "move", "piece": desk["id"], "where": {"against": next(sides)}}
        return json.dumps({"changes": [change], "why": "换个地方坐"})

    told = []
    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=told.append)
    done = asyncio.run(doing.run(members.get(db, a["id"])))
    assert done["status"] == "done" and done["summary"].startswith("动了自己的卧室：把大阪的卧室的书桌从「")
    assert "- home：" in prompts[0] and "这是你自己的卧室" in prompts[1]
    # She knows what there is to ask for before she decides, and that it is asked for, not taken.
    assert "[能找小林要的东西]" in prompts[0] and "小盆栽" in prompts[0]
    assert '"do": "add"' not in prompts[1] and "新东西要找小林要" in prompts[1]
    assert "这周" not in prompts[0]
    assert house.history()[0]["what"].startswith("大阪动了自己的卧室：把大阪的卧室的书桌从「")
    assert {"type": "house"} in told
    again = asyncio.run(doing.run(members.get(db, a["id"])))
    assert again["status"] == "done"  # no waiting a week
    monkeypatch.setattr(life, "HOME_PER_DAY", 2)
    third = asyncio.run(doing.run(members.get(db, a["id"])))
    assert third["status"] == "failed" and third["reason"] == "今天已经动过很多次卧室了"
    assert "- home：" not in prompts[4]  # only something gone wrong gets this far
    assert house.undo().startswith("大阪动了自己的卧室：把")
    assert house.undo().startswith("大阪动了自己的卧室：把")
    assert piece(house, rid, "base/desk")["at"] == was


def test_a_question_waiting_for_her_is_told_her_when_she_decides(db):
    house, a = home(db)
    other = members.add(db, {"name": "阿紫", "connection_id": a["connection_id"]})
    house.ensure(members.all_(db))
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return json.dumps({"action": "stay", "reason": "歇会儿"})

    async def go():
        chat = Conversation(db, ask=ask)
        chat._append(a["id"], "大阪", "刚吃了碗面", [])
        chat._append(other["id"], "阿紫", "好吃吗", [])
        await Life(db, house, chat, ask=ask, tell=lambda _: None).run(members.get(db, a["id"]))

    asyncio.run(go())
    assert "阿紫接着你说的「刚吃了碗面」问：好吃吗" in prompts[0]
    assert "换一件别的" not in prompts[0] and "可以接着聊" in prompts[0]


def test_a_wish_waits_for_the_owner_who_says_yes_or_no(db):
    house, a = home(db)
    prompts, billed_to_owner = [], []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        billed_to_owner.append(life._by_owner.get())
        if "现在想做什么" in prompt:
            return json.dumps({"action": "wish", "wish": "客厅想要一盆大绿植", "reason": "客厅有点空"})
        if "同意了你的心愿" in prompt:
            return json.dumps(
                {
                    "changes": [
                        {"do": "add", "kind": "base/big-plant", "room": "living", "where": {"against": "left"}}
                    ],
                    "why": "放在角落",
                }
            )
        return "{}"

    chat = Conversation(db, ask=ask)
    app = create_app(db, "123456", chat=chat)
    doing = app.state.doing
    doing.ask = ask
    house = app.state.house  # the app's own: the one the wish changes
    made = asyncio.run(doing.run(members.get(db, a["id"])))
    assert made["summary"] == "许了个心愿：客厅想要一盆大绿植"
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    wishes = c.get("/api/wishes").json()["wishes"]
    assert [(w["name"], w["what"], w["why"], w["status"]) for w in wishes] == [
        ("大阪", "客厅想要一盆大绿植", "客厅有点空", "open")
    ]
    before = sum(p["type"] == "base/big-plant" for p in house.pieces)

    async def grant():
        with TestClient(app, client=("127.0.0.1", 50000)) as live:
            live.post("/api/login", json={"password": "a long password"})
            live.post(f"/api/wishes/{wishes[0]['id']}", json={"answer": "yes", "note": "放个好养的"})
            for _ in range(50):
                if db.one("SELECT status FROM wishes WHERE id = ?", (wishes[0]["id"],))["status"] != "granting":
                    break
                await asyncio.sleep(0.05)

    asyncio.run(grant())
    w = db.one("SELECT * FROM wishes WHERE id = ?", (wishes[0]["id"],))
    assert (w["status"], w["result"], w["note"]) == ("done", "添了大盆栽", "放个好养的")
    assert sum(p["type"] == "base/big-plant" for p in house.pieces) == before + 1
    assert house.history()[0]["what"] == "大阪的心愿：客厅想要一盆大绿植"
    assert "放个好养的" in prompts[-1] and billed_to_owner[-1] is True and billed_to_owner[0] is False
    done = db.one("SELECT * FROM activities WHERE action = 'wish' AND status = 'done' ORDER BY id DESC")
    assert done["summary"] == "心愿实现了：客厅想要一盆大绿植（添了大盆栽）"
    # She hears how it went, once.
    asyncio.run(doing.run(members.get(db, a["id"])))
    assert "[心愿的消息] 「客厅想要一盆大绿植」实现了：添了大盆栽" in prompts[-1]
    second = c.get("/api/wishes").json()["wishes"][0]
    assert (
        c.post(f"/api/wishes/{second['id']}", json={"answer": "no", "note": "先不了"}).json()["wishes"][0]["status"]
        == "declined"
    )
    asyncio.run(doing.run(members.get(db, a["id"])))
    assert "小林没同意" in prompts[-1]
    assert c.post(f"/api/wishes/{second['id']}", json={"answer": "yes"}).status_code == 400  # answered already


def test_three_wishes_wait_at_most(db):
    house, a = home(db)

    async def ask(member, system, prompt):
        return json.dumps({"action": "wish", "wish": "想要一台钢琴", "reason": "想弹琴"})

    doing = Life(db, house, Conversation(db, ask=ask), ask=ask)
    results = [asyncio.run(doing.run(members.get(db, a["id"]))) for _ in range(4)]
    assert [r["status"] for r in results] == ["done", "done", "done", "failed"]
    assert results[-1]["reason"] == "已经有 3 条心愿在等了"


def test_she_can_make_a_small_shared_room_change_and_its_provenance_survives_reload(db):
    house, a = home(db)
    assert "共用的房间" in redecorate.room_menu(house, a["id"], "living")
    table = piece(house, "living", "base/coffee-table")
    was = list(table["at"])
    house.edit(
        "大阪想让茶几离沙发近一点",
        redecorate.apply,
        house,
        [{"do": "move", "piece": table["id"], "where": {"against": "left"}}],
        {"living"},
        "living",
        owner=a["id"],
        reason="想让茶几离沙发近一点",
    )
    loaded = next(p for p in House(db).pieces if p["id"] == table["id"])
    assert loaded["at"] != was and loaded["changed_by"] == a["id"] and not loaded["owner"]  # still shared
    assert loaded["change_reason"] == "想让茶几离沙发近一点"
    description = "\n".join(redecorate.describe(house, "living"))
    assert "大阪调整过：想让茶几离沙发近一点" in description
    assert house.undo() == "大阪想让茶几离沙发近一点"
    assert piece(house, "living", "base/coffee-table")["at"] == was


def test_another_members_room_is_protected_by_both_menu_and_executor(db):
    house, a = home(db)
    b = members.add(db, {"name": "阿紫", "connection_id": a["connection_id"]})
    house.ensure(members.all_(db))
    rid = bedroom(b["id"])
    before = house._shape()
    with pytest.raises(PlacementError):
        redecorate.room_menu(house, a["id"], rid)
    with pytest.raises(PlacementError):
        redecorate.apply(house, [{"do": "palette", "palette": "B"}], {rid}, rid, owner=a["id"])
    assert house._shape() == before


@pytest.mark.parametrize("action", ["move", "turn", "remove"])
def test_her_shared_room_furniture_cannot_be_changed_by_another_member(db, action):
    house, a = home(db)
    b = members.add(db, {"name": "阿紫", "connection_id": a["connection_id"]})
    house.ensure(members.all_(db))
    # What she carried in from the storage room is hers, in a shared room too.
    brought = storage.stock(house, "base/plant-small", b["id"])
    storage.carry(house, brought["id"], b["id"], "living", {})
    theirs = house.piece(brought["id"])
    assert theirs["room"] == "living" and theirs["owner"] == b["id"]
    before = house._shape()
    with pytest.raises(PlacementError, match="别人"):
        redecorate.apply(
            house,
            [{"do": action, "piece": theirs["id"], "where": {"against": "right"}, "face": "left"}],
            {"living"},
            "living",
            owner=a["id"],
        )
    assert house._shape() == before


@pytest.mark.parametrize("action", ["move", "turn", "remove"])
def test_occupied_shared_furniture_waits_until_the_other_member_has_finished(db, action):
    house, a = home(db)
    b = members.add(db, {"name": "阿紫", "connection_id": a["connection_id"]})
    house.ensure(members.all_(db))
    house.gather([b["id"]], "living")
    occupied = house.where[b["id"]]["piece"]
    before = house._shape()
    with pytest.raises(PlacementError, match="正在用"):
        redecorate.apply(
            house,
            [{"do": action, "piece": occupied, "where": {"against": "right"}, "face": "left"}],
            {"living"},
            "living",
            owner=a["id"],
        )
    assert house._shape() == before and house.where[b["id"]]["piece"] == occupied


def test_a_plant_someone_grew_in_a_shared_pot_also_counts_as_their_property(db):
    from nookling.plugins.plants import planted

    house, a = home(db)
    b = members.add(db, {"name": "阿紫", "connection_id": a["connection_id"]})
    house.ensure(members.all_(db))
    plugins.switch(db, "plants", True)
    things.sync(db, house)
    plant = next(t for t in things.all_(db) if t["room"] == "living")
    things.put(db, plant, planted("薄荷", 1800000000.0, b["id"]), owner=b["id"])
    pot = next(p for p in house.pieces if p["id"] == plant["piece"])
    assert not pot.get("owner")  # this was a shared pot, before she planted it
    before = house._shape()
    with pytest.raises(PlacementError, match="别人"):
        redecorate.apply(house, [{"do": "remove", "piece": pot["id"]}], {"living"}, "living", owner=a["id"])
    assert house._shape() == before


def test_looking_at_a_room_and_keeping_it_as_it_is_creates_no_change_or_provenance(db):
    house, a = home(db)

    async def ask(member, system, prompt):
        return json.dumps({"changes": [], "why": "现在这样坐着就挺舒服"})

    doing = Life(db, house, Conversation(db, ask=ask), ask=ask)
    before = house._shape()
    result, _ = asyncio.run(doing._redecorate(a, members.all_(db), {"room": "living", "reason": "看看摆得怎样"}))
    assert "保持原样" in result
    assert house._shape() == before and not house.history()
    assert not any(p.get("changed_by") for p in house.pieces)

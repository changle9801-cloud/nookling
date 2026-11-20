"""What a room is for, and the colour of its walls (lively.md, 31)."""

import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import PURPOSES, House, bedroom, purpose_of
from nookling.house_now import see


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    yield db, house, a
    db.close()


def test_a_room_is_what_it_came_as_until_the_owner_says_otherwise(home):
    db, house, a = home
    of = house.view()["purposes"]["of"]
    assert (of["living"], of["kitchen"], of["storage"], of[bedroom(a["id"])]) == (
        "living",
        "kitchen",
        "storage",
        "bedroom",
    )
    assert all(of[r["id"]] == "" for r in house.rooms if r.get("kind") == "hall")
    new = house.add_room("小屋", "small")
    assert purpose_of(new) == "" and new["icon"] == "🚪"
    assert house.view()["purposes"]["kinds"]["tea"] == {"name": "茶室", "icon": "🍵"}
    # Nothing is said after a name that already says it: the family's list of rooms reads as before.
    said = house.rooms_in_words()
    assert "- 客厅：" in said and "- 储物间：" in said and "- 大阪的卧室：" in said and "- 小屋：空着" in said
    assert "（" not in said.replace("（没有床）", "")


def test_the_owner_says_what_a_room_is_for_and_the_family_is_told(home):
    db, house, a = home
    new = house.add_room("小屋", "small")
    house.dress_room(new["id"], {"purpose": "tea"})
    room = house.room(new["id"])
    assert (room["purpose"], room["icon"], purpose_of(room)) == ("tea", "🍵", "tea")
    assert "- 小屋（茶室）：空着" in house.rooms_in_words()
    house.dress_room(new["id"], {"about": "  下午一起  喝茶聊天的地方 "})
    assert "- 小屋（茶室，下午一起 喝茶聊天的地方）：空着" in house.rooms_in_words()
    told = see(db, house, members.get(db, a["id"]), members.all_(db), set())
    assert "- 小屋（茶室，下午一起 喝茶聊天的地方）：空着" in told
    # A name that says it needs only the owner's words; a room that came with the house can be given another use.
    house.rename_room(new["id"], "茶室")
    assert "- 茶室（下午一起 喝茶聊天的地方）：空着" in house.rooms_in_words()
    house.dress_room("fun", {"purpose": "music", "about": ""})
    assert house.room("fun")["icon"] == "🎵" and "- 娱乐室（音乐室）：" in house.rooms_in_words()
    # Taken back: it is what it came as again, or nothing in particular.
    house.dress_room("fun", {"purpose": ""})
    house.dress_room(new["id"], {"purpose": None, "about": None})
    assert (house.room("fun")["icon"], purpose_of(house.room("fun"))) == ("🎮", "fun")
    assert house.room(new["id"])["icon"] == "🚪" and "about" not in house.room(new["id"])


def test_what_cannot_be_said_of_a_room(home):
    db, house, a = home
    hall = next(r["id"] for r in house.rooms if r.get("kind") == "hall")
    for rid, change, why in (
        ("living", {"purpose": "ballroom"}, "没有这种用途"),
        ("living", {"purpose": "bedroom"}, "没有这种用途"),  # a bedroom is somebody's
        (bedroom(a["id"]), {"purpose": "tea"}, "她的卧室"),
        (hall, {"purpose": "tea"}, "走廊就是走廊"),
        (hall, {"about": "过道"}, "走廊就是走廊"),
    ):
        with pytest.raises(PlacementError, match=why):
            house.dress_room(rid, change)
    house.dress_room(bedroom(a["id"]), {"about": "她自己布置的"})  # the owner may still say a word about it
    assert "- 大阪的卧室（她自己布置的）：" in house.rooms_in_words()
    assert len(house.dress_room("living", {"about": "很" * 80})["about"]) == 30
    assert "bedroom" in PURPOSES and "garden" in PURPOSES  # the garden is a purpose too: the one that is outdoors


def test_the_page_sets_a_purpose_and_paints_the_walls(home):
    db, house, a = home
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    made = c.post("/api/house/rooms", json={"name": "小屋", "size": "small"}).json()
    assert c.put(f"/api/house/rooms/{made['id']}", json={"purpose": "dining"}).json()["icon"] == "🍽️"
    assert c.put(f"/api/house/rooms/{made['id']}", json={"about": "周末一起吃饭"}).json()["about"] == "周末一起吃饭"
    assert c.put(f"/api/house/rooms/{made['id']}", json={"purpose": "ballroom"}).status_code == 400
    data = c.get("/api/house").json()
    assert data["purposes"]["of"][made["id"]] == "dining" and "bedroom" in data["purposes"]["kinds"]
    history = [x["what"] for x in c.get("/api/house/history").json()["changes"]][:2]
    assert history == ["写了小屋是做什么的", "把小屋定成了餐厅"]
    # Like any change to the house it can be undone, and the sign goes back with it.
    assert c.post("/api/house/undo").json() == {"undone": "写了小屋是做什么的"}
    assert c.post("/api/house/undo").json() == {"undone": "把小屋定成了餐厅"}
    back = next(r for r in c.get("/api/house").json()["rooms"] if r["id"] == made["id"])
    assert back["icon"] == "🚪" and "purpose" not in back and "about" not in back
    # The walls: one colour for the room, kept and handed to the page; None puts the home's own back.
    painted = c.put(f"/api/house/rooms/{made['id']}", json={"walls": {"color": "#AACCEE"}}).json()
    assert painted["walls"] == {"color": "#aaccee"}
    assert c.put(f"/api/house/rooms/{made['id']}", json={"walls": {"color": "sky"}}).status_code == 400
    assert "walls" not in c.put(f"/api/house/rooms/{made['id']}", json={"walls": None}).json()

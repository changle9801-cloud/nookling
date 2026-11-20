"""A new room drawn on the ground: any size, anywhere it fits, named after what it is for (lively.md, 32)."""

import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    yield db, house
    db.close()


def edge(house):
    """The room furthest to the right on the ground floor, and the line its right wall stands on."""
    rooms = [r for r in house.rooms if r.get("level", 0) == 0]
    last = max(rooms, key=lambda r: r["at"][0] + r["size"][0])
    return last, last["at"][0] + last["size"][0]


def test_drawn_against_another_room_it_gets_a_door_and_a_name_for_now(home):
    db, house = home
    last, x = edge(house)
    doors = len(house.doors)
    new = house.add_room("", [8, last["size"][1]], [x, last["at"][1]])
    assert (new["name"], new["unnamed"], new["size"], new["at"]) == (
        "新房间",
        True,
        [8, last["size"][1]],
        [x, last["at"][1]],
    )
    assert len(house.doors) == doors + 1 and new["id"] not in house.shut_rooms()  # in through the wall they share
    assert "- 新房间：空着" in house.rooms_in_words()
    # Said what it is for, it is called that; said again, it follows; named by the owner, it keeps the name.
    house.dress_room(new["id"], {"purpose": "tea"})
    assert (house.room(new["id"])["name"], house.room(new["id"])["icon"]) == ("茶室", "🍵")
    house.dress_room(new["id"], {"purpose": "music"})
    assert house.room(new["id"])["name"] == "音乐室" and "- 音乐室：空着" in house.rooms_in_words()
    house.rename_room(new["id"], "小角落")
    house.dress_room(new["id"], {"purpose": "gym"})
    room = house.room(new["id"])
    assert (room["name"], room["icon"], "unnamed" in room) == ("小角落", "🏃", False)
    assert "- 小角落（健身房）：空着" in house.rooms_in_words()


def test_two_of_a_kind_do_not_share_a_name(home):
    db, house = home
    last, x = edge(house)
    one = house.add_room("", [6, 6], [x, last["at"][1]])
    two = house.add_room("", [6, 6], [x + 6, last["at"][1]])
    assert (one["name"], two["name"]) == ("新房间", "新房间2")
    house.dress_room(two["id"], {"purpose": "storage"})  # the house already has a 储物间
    assert house.room(two["id"])["name"] == "储物间2"
    house.dress_room(one["id"], {"purpose": "tea"})
    house.dress_room(two["id"], {"purpose": "tea"})
    assert (house.room(one["id"])["name"], house.room(two["id"])["name"]) == ("茶室", "茶室2")


def test_where_a_room_cannot_be_drawn_and_one_that_stands_apart(home):
    db, house = home
    last, x = edge(house)
    with pytest.raises(PlacementError):  # on top of another room
        house.add_room("", [8, 6], [x - 2, last["at"][1]])
    with pytest.raises(PlacementError):  # narrower than a hallway
        house.add_room("", [2, 6], [x, last["at"][1]])
    with pytest.raises(PlacementError, match="房间要有名字"):  # only a drawn room may go without a name
        house.add_room("", "small")
    apart = house.add_room("", [6, 6], [x + 20, last["at"][1]])
    assert apart["id"] in house.shut_rooms() and not any(
        apart["id"] in d.get("rooms", []) for d in house.view()["doors"]
    )
    # Brought up against the house it gets its door (dragging its middle on the page).
    house.reshape_room(apart["id"], at=[x, last["at"][1]])
    assert apart["id"] not in house.shut_rooms()


def test_the_page_draws_one_and_it_can_be_undone(home):
    db, house = home
    last, x = edge(house)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    body = {"name": "新房间", "unnamed": True, "size": [8, 6], "at": [x, last["at"][1]], "level": 0}
    made = c.post("/api/house/rooms", json=body).json()
    assert (made["name"], made["unnamed"]) == ("新房间", True)
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "画了一间新房间"
    assert c.put(f"/api/house/rooms/{made['id']}", json={"purpose": "dining"}).json()["name"] == "餐厅"
    assert c.post("/api/house/rooms", json=body).status_code == 400  # the same ground twice
    named = c.post("/api/house/rooms", json={"name": "画室", "size": [6, 6], "at": [x + 8, last["at"][1]]}).json()
    assert named["name"] == "画室" and "unnamed" not in named  # drawn with a name given: it is that
    assert c.post("/api/house/undo").json() == {"undone": "加了房间「画室」"}
    assert c.post("/api/house/undo").json() == {"undone": "把新房间定成了餐厅"}
    assert c.post("/api/house/undo").json() == {"undone": "画了一间新房间"}
    assert all(r["id"] != made["id"] for r in c.get("/api/house").json()["rooms"])

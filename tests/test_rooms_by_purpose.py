"""The rules go by what a room is for, not by which room it was (lively.md, 33)."""

import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, floorplan, homeclock, members, owner, storage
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
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    yield db, house, a, b
    db.close()


def beside(house, w=8, d=6):
    """A new room drawn against the room furthest right: it shares a wall, so it has a door."""
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    return house.add_room("", [w, min(d, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])


def test_as_the_house_came_the_rooms_are_the_ones_they_always_were(home):
    db, house, a, b = home
    assert (house.room_of("living"), house.room_of("study"), house.room_of("storage")) == ("living", "study", "storage")
    assert house.room_of("tea") is None and house.gathering_room() == "living"
    assert storage.room(house)["id"] == "storage"
    house.gather([a["id"], b["id"]])  # not said where: where the family gathers
    assert {house.where[m["id"]]["room"] for m in (a, b)} == {"living"}


def test_the_family_gathers_in_whichever_room_is_the_living_room_now(home):
    db, house, a, b = home
    new = beside(house)
    # Two living rooms: the one the house came with is still the one.
    house.dress_room(new["id"], {"purpose": "living"})
    assert house.room_of("living") == "living"
    # The old one becomes a tea room: the family gathers in the new one, and two apart go there to talk.
    house.dress_room("living", {"purpose": "tea"})
    assert house.room_of("living") == new["id"] == house.gathering_room()
    house.gather([a["id"], b["id"]])
    assert {house.where[m["id"]]["room"] for m in (a, b)} == {new["id"]}
    app = create_app(db, "123456")  # the page's 「叫大家到客厅」, with no room said
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    app.state.house.gather([a["id"]], "study")
    assert c.post("/api/house/gather", json={}).status_code == 200
    assert app.state.house.where[a["id"]]["room"] == new["id"]
    # A room nobody can get into is never where anyone is sent.
    apart = house.add_room("", [6, 6], [new["at"][0] + 30, new["at"][1]])
    house.dress_room(new["id"], {"purpose": "music"})
    house.dress_room(apart["id"], {"purpose": "living"})
    assert apart["id"] in house.shut_rooms() and house.room_of("living") is None
    # No living room at all: the biggest room they share.
    biggest = max(
        (
            r
            for r in house.rooms
            if r.get("kind") != "hall" and not r.get("owner") and r["id"] not in house.shut_rooms()
        ),
        key=lambda r: r["size"][0] * r["size"][1],
    )
    assert house.gathering_room() == biggest["id"]


def test_the_study_and_the_storage_room_are_whichever_are_for_that(home):
    db, house, a, b = home
    new = beside(house)
    house.dress_room("study", {"purpose": "music"})
    assert house.room_of("study") is None  # no study now: she reads at her own desk (life.py)
    house.dress_room(new["id"], {"purpose": "study"})
    assert house.room_of("study") == new["id"]
    # Storage: the room that is for it; one the owner gave another use is no longer it, whatever it is called.
    house.dress_room("storage", {"purpose": "workshop"})
    assert storage.room(house) is None
    with pytest.raises(PlacementError, match="没有储物间"):
        storage.stock(house, "base/floor-lamp")
    house.dress_room(new["id"], {"purpose": "storage"})
    assert storage.room(house)["id"] == new["id"]
    lamp = storage.stock(house, "base/floor-lamp", a["id"])
    assert lamp["room"] == new["id"] and [p["id"] for p in storage.kept(house)] == [lamp["id"]]
    # A room nobody said the use of, named for it (built before rooms had a use), still counts.
    house.remove(lamp["id"])
    house.dress_room(new["id"], {"purpose": ""})
    house.rename_room(new["id"], "小仓库")
    assert storage.room(house)["id"] == new["id"]


def test_the_living_room_can_go_once_the_house_does_not_need_it(home):
    db, house, a, b = home
    with pytest.raises(PlacementError, match="客厅有大门，先把大门开到别的房间"):
        house.delete_room("living")
    # The front door moves to another room's outside wall; emptied, the old living room can be pulled down.
    kitchen = house.room("kitchen")
    for p in [p for p in house.pieces if p["room"] == "living"]:
        house.remove(p["id"])
    for mid in list(house.where):
        house.wander(mid, "stand", "study")
    spot = None
    for wall, line, at in (
        ("back", "z", [kitchen["at"][0] + 2, kitchen["at"][1]]),
        ("left", "x", [kitchen["at"][0], kitchen["at"][1] + 2]),
        ("front", "z", [kitchen["at"][0] + 2, kitchen["at"][1] + kitchen["size"][1]]),
    ):
        try:
            house.add_door(line, at, outside=True, front=True)
            spot = wall
            break
        except PlacementError:
            continue
    assert spot, "the kitchen has an outside wall for the front door"
    assert not any(d.get("outside") and "living" in floorplan.door_sides(d, house.rooms) for d in house.doors)
    house.delete_room("living")
    assert all(r["id"] != "living" for r in house.rooms)
    assert house.gathering_room() != "living" and house.room(house.gathering_room())["kind"] != "hall"
    house.gather([a["id"]])  # still somewhere to come together

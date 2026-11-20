"""The front door is the house's; a garden standing apart has a gate of its own, and the ground outside joins them
(lively.md, 37)."""

import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, floorplan, homeclock, members, owner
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


def outside(house):
    return [d for d in house.doors if d.get("outside")]


def far_corner(house):
    """A place for a garden a cell away from the house, level with its back."""
    return [max(r["at"][0] + r["size"][0] for r in house.rooms) + 1, 0]


def test_a_garden_drawn_apart_gets_a_gate_and_the_front_door_stays(home):
    db, house = home
    (front,) = outside(house)
    assert front["id"] == floorplan.FRONT
    room = house.add_room("", [16, 17], at=far_corner(house))
    assert outside(house) == [front]  # a room that is not a garden and touches nothing: no way in, as before
    assert room["id"] in house.shut_rooms()
    house.dress_room(room["id"], {"purpose": "garden"})
    (gate,) = [d for d in outside(house) if d["id"] != floorplan.FRONT]
    assert floorplan.door_sides(gate, house.rooms) == [room["id"]] and gate["width"] == floorplan.DOOR
    assert next(d for d in house.doors if d["id"] == floorplan.FRONT) == front  # the house keeps its own door
    assert room["id"] not in house.shut_rooms() and not house.shut_rooms()  # all reached, across the ground outside
    # On the side nearest the front door: the garden's front edge, as the house's front door is further forward.
    assert gate["line"] == "z" and gate["at"][1] == room["at"][1] + room["size"][1]
    assert house.view()["doors"][-1]["rooms"] == [room["id"]]


def test_a_door_in_a_gardens_edge_is_another_gate_not_the_front_door(home):
    db, house = home
    (front,) = outside(house)
    room = house.add_room("", [16, 17], at=far_corner(house))
    house.dress_room(room["id"], {"purpose": "garden"})
    x, z = room["at"]
    second = house.add_door("x", [x + 16, z + 4], outside=True)  # its far side
    assert second["id"] != floorplan.FRONT and second["outside"] is True
    assert len(outside(house)) == 3 and next(d for d in house.doors if d["id"] == floorplan.FRONT) == front
    with pytest.raises(PlacementError, match="已经有一扇门"):
        house.add_door("x", [x + 16, z + 5], outside=True)
    # A gate can be closed up, but not the last way into the garden; the front door never.
    first = next(d for d in outside(house) if d["id"] not in (floorplan.FRONT, second["id"]))
    house.remove_door(first["id"])
    with pytest.raises(PlacementError, match="只有这一扇门"):
        house.remove_door(second["id"])
    with pytest.raises(PlacementError, match="大门不能删"):
        house.remove_door(floorplan.FRONT)
    # In a room's outside wall it is the front door only when asked (lively.md, 51).
    living = house.room("living")
    moved = house.add_door("z", [living["at"][0] + 1, living["at"][1] + living["size"][1]], outside=True, front=True)
    assert moved["id"] == floorplan.FRONT and [d["id"] for d in outside(house)].count(floorplan.FRONT) == 1


def test_a_gate_follows_its_garden_and_a_garden_can_be_pulled_down(home):
    db, house = home
    at = far_corner(house)
    room = house.add_room("", [16, 17], at=at)
    house.dress_room(room["id"], {"purpose": "garden"})
    (gate,) = [d for d in outside(house) if d["id"] != floorplan.FRONT]
    house.reshape_room(room["id"], at=[at[0] + 4, at[1] + 2])  # moved: the gate goes along
    (after,) = [d for d in outside(house) if d["id"] != floorplan.FRONT]
    assert after["at"] == [gate["at"][0] + 4, gate["at"][1] + 2] and after["id"] == gate["id"]
    house.reshape_room(room["id"], size=[16, 8])  # its front edge pulled back: the old gate is on nothing now
    (again,) = [d for d in outside(house) if d["id"] != floorplan.FRONT]
    assert floorplan.door_sides(again, house.rooms) == [room["id"]] and again["id"] != gate["id"]
    gx, gz = again["at"]  # just outside it, whichever edge it is in
    if again["line"] == "x":
        beyond = [gx - 3 if gx == room["at"][0] else gx, gz]
    else:
        beyond = [gx, gz - 3 if gz == room["at"][1] else gz]
    with pytest.raises(PlacementError, match="栅栏门"):  # nothing is built across a gate
        house.add_room("", [3, 3], at=beyond)
    house.delete_room(room["id"])  # a gate is not the front door: the garden goes, and its gate with it
    assert [d["id"] for d in outside(house)] == [floorplan.FRONT]


def test_a_house_whose_front_door_was_moved_onto_the_garden_is_mended_at_the_start(home):
    db, house = home
    (front,) = outside(house)
    was = dict(front)
    room = house.add_room("", [16, 17], at=far_corner(house))
    house.dress_room(room["id"], {"purpose": "garden"})
    # As it was before a garden had a gate: one door to the outside, and the owner dragged it onto the garden.
    x, z = room["at"]
    house.doors = [d for d in house.doors if not d.get("outside")]
    house.doors.append({"id": "front", "level": 0, "line": "z", "at": [x + 6, z + 17], "width": 3, "outside": True})
    house.save()
    assert set(house.shut_rooms()) == {r["id"] for r in house.rooms} - {room["id"]}  # the whole house was shut

    again = House(db, rng=random.Random(1))
    assert again.ensure(members.all_(db)) is True
    doors = {d["id"]: d for d in outside(again)}
    assert doors[floorplan.FRONT] == was  # back in the living room's front wall, where the first house had it
    (gate,) = [d for d in doors.values() if d["id"] != floorplan.FRONT]
    assert gate["at"] == [x + 6, z + 17] and floorplan.door_sides(gate, again.rooms) == [room["id"]]  # kept as the gate
    assert not again.shut_rooms()
    assert again.ensure(members.all_(db)) is False  # mended once: nothing more to do

    # Furniture standing where the door was: the door goes beside it, in the same wall.
    living = again.room("living")
    again.doors = [d for d in again.doors if d["id"] != floorplan.FRONT]
    again.place(
        {"type": "base/stool", "room": "living", "at": [was["at"][0] - living["at"][0] + 1, living["size"][1] - 1]}
    )
    again.save()
    third = House(db, rng=random.Random(1))
    third.ensure(members.all_(db))
    new = next(d for d in third.doors if d["id"] == floorplan.FRONT)
    assert new["line"] == "z" and new["at"][1] == was["at"][1] and new["at"] != was["at"]
    assert floorplan.door_sides(new, third.rooms) == ["living"]


def test_the_page_draws_a_garden_with_its_gate_in_one_change(home):
    db, house = home
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    at = far_corner(app.state.house)
    r = c.post("/api/house/rooms", json={"unnamed": True, "size": [12, 10], "at": at, "purpose": "garden"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    doors = c.get("/api/house").json()["doors"]
    gates = [d for d in doors if d.get("outside") and d["id"] != floorplan.FRONT]
    assert len(gates) == 1 and gates[0]["rooms"] == [rid]
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "画了一片花园"
    # The owner opens another in its edge: said as a gate.
    x, z = at
    r = c.post("/api/house/doors", json={"line": "z", "at": [x + 2, z], "outside": True, "level": 0})
    assert r.status_code == 200 and r.json()["id"] != floorplan.FRONT
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "给花园开了一扇栅栏门"
    assert c.post("/api/house/undo").status_code == 200  # one change back: the second gate is gone
    assert len([d for d in c.get("/api/house").json()["doors"] if d.get("outside")]) == 2


def test_the_page_walks_the_ground_outside_and_swings_the_doors():
    from pathlib import Path

    import nookling

    web = Path(nookling.__file__).parent / "web"
    walk, view = (web / "people.js").read_text(encoding="utf-8"), (web / "house3d.js").read_text(encoding="utf-8")
    panel = (web / "arrange.js").read_text(encoding="utf-8")
    assert "OUTSIDE" in walk and "d.outside ? 1 : 2" in walk  # the ground is walked on; outside doors are ways through
    assert "stepDoors" in view and "this.swings || []" in view and "this.gates" in view
    assert "g.door.outside && !garden" in view  # a garden's gate is the fence's, not a house door standing in it
    assert "arrange.gate" in panel and 'door.id === "front"' in panel


# ---- a room standing apart (a shed) has a door of its own; the front door moves only when asked (lively.md, 51) ----


def test_a_shed_standing_apart_gets_its_own_door_and_the_front_door_stays(home):
    db, house = home
    (front,) = outside(house)
    shed = house.add_room("仓库", [10, 8], at=far_corner(house))
    assert shed["id"] in house.shut_rooms()  # no way in yet
    x, z = shed["at"]
    door = house.add_door("z", [x + 2, z + 8], outside=True)
    assert door["id"] != floorplan.FRONT and floorplan.door_sides(door, house.rooms) == [shed["id"]]
    assert next(d for d in house.doors if d["id"] == floorplan.FRONT) == front  # the house's front door is where it was
    assert not house.shut_rooms()  # in through its own door, across the ground outside
    # Its only door cannot be closed; moved, it goes along with the shed.
    with pytest.raises(PlacementError, match="只有这一扇门"):
        house.remove_door(door["id"])
    house.reshape_room(shed["id"], at=[x + 4, z + 2])
    moved = next(d for d in house.doors if d["id"] == door["id"])
    assert moved["at"] == [x + 6, z + 10] and not house.shut_rooms()
    # Made the front door: the old one stays where it was, a door of the living room's own.
    house.make_front(door["id"])
    fronts = [d for d in house.doors if d["id"] == floorplan.FRONT]
    assert len(fronts) == 1 and floorplan.door_sides(fronts[0], house.rooms) == [shed["id"]]
    assert any(d["at"] == front["at"] and d["id"] != floorplan.FRONT for d in outside(house))
    # A door between rooms, or a garden's gate, cannot be the front door.
    inner = next(d for d in house.doors if not d.get("outside"))
    with pytest.raises(PlacementError, match="外墙上通往屋外的门"):
        house.make_front(inner["id"])


def test_the_owner_opens_a_sheds_door_and_makes_it_the_front_door(home):
    db, house = home
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    at = far_corner(app.state.house)
    rid = c.post("/api/house/rooms", json={"name": "仓库", "size": [10, 8], "at": at}).json()["id"]
    r = c.post("/api/house/doors", json={"line": "z", "at": [at[0] + 2, at[1] + 8], "outside": True, "level": 0})
    assert r.status_code == 200 and r.json()["id"] != floorplan.FRONT
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "开了一扇通往屋外的门"
    fronts = [d for d in c.get("/api/house").json()["doors"] if d["id"] == floorplan.FRONT]
    assert len(fronts) == 1 and fronts[0]["rooms"] != [rid]
    assert c.put(f"/api/house/doors/{r.json()['id']}", json={}).status_code == 400
    r = c.put(f"/api/house/doors/{r.json()['id']}", json={"front": True})
    assert r.status_code == 200 and r.json()["id"] == floorplan.FRONT
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "换了大门"
    fronts = [d for d in c.get("/api/house").json()["doors"] if d["id"] == floorplan.FRONT]
    assert len(fronts) == 1 and fronts[0]["rooms"] == [rid]
    assert c.post("/api/house/undo").status_code == 200  # one change back: the front door is the house's again
    fronts = [d for d in c.get("/api/house").json()["doors"] if d["id"] == floorplan.FRONT]
    assert fronts[0]["rooms"] != [rid]


def test_the_arrange_panel_is_in_pages_and_a_room_moves_by_its_floor():
    from pathlib import Path

    import nookling

    web = Path(nookling.__file__).parent / "web"
    panel = (web / "arrange.js").read_text(encoding="utf-8")
    assert 'const TABS = ["shelf", "rooms", "wishes", "books", "layouts", "history", "family"]' in panel
    assert "arr-tabs" in panel
    assert "floor: true" in panel and "drag.clash" in panel and "arrange.make_front" in panel
    assert "arrange.this_is_a_s" not in panel  # no question that the front door moves: it does not
    # What a room is for: pressed, not picked from a list that drops down; a new one is drawn (lively.md, 56).
    assert "arr-purposes" in panel and "arr-area-card" in panel and "roomBox" in panel

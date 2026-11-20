"""The owner arranges the house through the page: every change is kept, and the latest can be undone."""

import pytest
from fastapi.testclient import TestClient

from nookling.app import create_app
from nookling.db import Database


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    c.app_state = c.app.state
    yield c
    db.close()


def piece_of(c, kind, room):
    return next(p for p in c.get("/api/house").json()["pieces"] if p["type"] == kind and p["room"] == room)


def test_moving_turning_and_taking_away_furniture(client):
    arm = piece_of(client, "base/armchair", "living")
    moved = client.put(f"/api/house/pieces/{arm['id']}", json={"at": [12, 7]})
    assert moved.status_code == 200 and moved.json()["at"] == [12, 7]
    assert client.put(f"/api/house/pieces/{arm['id']}", json={"turn": 0}).json()["turn"] == 0
    blocked = client.put(f"/api/house/pieces/{arm['id']}", json={"at": [6, 0]})  # onto the sofa
    assert blocked.status_code == 400 and "叠在一起" in blocked.json()["detail"]
    lamp = client.post("/api/house/pieces", json={"type": "base/floor-lamp", "room": "storage"}).json()
    assert lamp["room"] == "storage" and "at" in lamp  # where it first fits
    frame = client.post("/api/house/pieces", json={"type": "base/frame-small", "room": "storage"}).json()
    assert frame["wall"] == "back"  # what hangs goes on a wall
    assert client.delete(f"/api/house/pieces/{lamp['id']}").status_code == 200
    changes = [c["what"] for c in client.get("/api/house/history").json()["changes"]]
    assert changes[0] == "搬走了储物间的落地灯"
    assert changes[1].startswith("在储物间添了小画框「挂在后墙上") and changes[2].startswith("在储物间添了落地灯「")
    assert changes[3] == "把客厅的单人沙发转到朝前"
    assert changes[4].startswith("把客厅的单人沙发从「") and "」挪到「" in changes[4]


def test_undo_puts_the_house_back_one_change_at_a_time(client):
    before = client.get("/api/house").json()
    room = client.post("/api/house/rooms", json={"name": "阳光房", "size": "small"}).json()
    client.put(f"/api/house/rooms/{room['id']}", json={"name": "画室", "palette": "B"})
    assert client.post("/api/house/undo").json() == {"undone": "把阳光房改名叫「画室」"}
    assert next(r for r in client.get("/api/house").json()["rooms"] if r["id"] == room["id"])["name"] == "阳光房"
    assert client.post("/api/house/undo").json() == {"undone": "加了房间「阳光房」"}
    after = client.get("/api/house").json()
    assert after["rooms"] == before["rooms"] and after["doors"] == before["doors"]
    assert after["revision"] > before["revision"]
    nothing = client.post("/api/house/undo")
    assert nothing.status_code == 400 and "没有" in nothing.json()["detail"]


def test_a_change_that_fails_halfway_leaves_nothing_behind(client):
    arm = piece_of(client, "base/armchair", "living")
    bad = client.put(f"/api/house/pieces/{arm['id']}", json={"at": [12, 7], "color": "red"})
    assert bad.status_code == 400 and "#rrggbb" in bad.json()["detail"]
    assert piece_of(client, "base/armchair", "living")["at"] == arm["at"]  # the move went too
    assert client.get("/api/house/history").json()["changes"] == []


def test_rooms_doors_and_floors(client):
    kitchen = client.put("/api/house/rooms/kitchen", json={"at": [-2, 28], "size": [14, 12]})
    assert kitchen.status_code == 200 and kitchen.json()["size"] == [14, 12]
    door = client.post("/api/house/doors", json={"line": "x", "at": [12, 37]}).json()
    assert set(door["at"]) == {12, 37}
    assert client.delete(f"/api/house/doors/{door['id']}").status_code == 200
    assert client.post("/api/house/floors", json={}).json()["name"] == "二楼"
    hall = client.post("/api/house/rooms", json={"kind": "hall", "size": [18, 12], "at": [0, 13], "level": 1}).json()
    stairs = client.post("/api/house/pieces", json={"type": "base/stairs", "room": "study", "at": [6, 4], "turn": 0})
    assert stairs.status_code == 200
    gone = client.delete("/api/house/floors/1")
    assert gone.status_code == 400  # it has a room
    assert client.delete(f"/api/house/rooms/{hall['id']}").status_code == 400  # the stairs need it
    whats = [c["what"] for c in client.get("/api/house/history").json()["changes"]]
    assert whats[0].startswith("在书房添了楼梯「") and whats[1:3] == ["加了一段走廊", "加了一层楼"]


def test_whoever_sat_on_a_piece_that_moves_gets_up(client):
    mid = client.post("/api/members", json={"name": "大阪"}).json()["id"]
    client.post("/api/house/gather", json={})
    where = client.get("/api/house").json()["where"][mid]
    assert where["piece"]
    seat = next(p for p in client.get("/api/house").json()["pieces"] if p["id"] == where["piece"])
    client.put(f"/api/house/pieces/{seat['id']}", json={"turn": (seat["turn"] + 180) % 360})
    now = client.get("/api/house").json()["where"][mid]
    assert now["piece"] is None and now["pose"] == "stand" and now["room"] == "living"  # she got up beside it
    client.post("/api/house/undo")
    assert client.get("/api/house").json()["where"][mid]["room"] == "living"


def test_pages_are_told_the_house_changed(client):
    events = []
    client.app_state.hub.publish = events.append
    client.post("/api/house/floors", json={})
    client.post("/api/house/undo")
    assert [e["type"] for e in events] == ["house", "house"]

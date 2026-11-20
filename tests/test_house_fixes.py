"""Small things in corners picked, furniture clear of the walls, windows of the owner's own, a path to every door
to the outside (lively.md, 59)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import owner
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import room_windows

WEB = Path(nookling.__file__).parent / "web"


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    yield c
    db.close()


def test_windows_are_on_a_wall_within_it_and_few():
    room = {"id": "x", "kind": "room", "size": [10, 8], "at": [0, 0]}
    room_windows(room, [{"wall": "front", "at": 2}, {"wall": "back", "at": 4.25}, {"wall": "back", "at": "1"}])
    assert room["windows"] == [{"wall": "back", "at": 1.0}, {"wall": "back", "at": 4.25}, {"wall": "front", "at": 2.0}]
    room_windows(room, [])
    assert room["windows"] == []  # none at all: the owner closed them all
    room_windows(room, None)
    assert "windows" not in room  # the house spreads them again
    for bad in ([{"wall": "up", "at": 1}], [{"wall": "back", "at": 6}], [{"wall": "back"}], "back", [{}] * 25):
        with pytest.raises(PlacementError):
            room_windows(room, bad)
    with pytest.raises(PlacementError, match="不开窗"):
        room_windows({"id": "h", "kind": "hall", "size": [3, 10]}, [])


def test_the_owner_puts_windows_in_and_takes_them_out_and_undoes_it(client):
    rid = "living"
    one = [{"wall": "back", "at": 2.5}]
    got = client.put(f"/api/house/rooms/{rid}", json={"windows": one})
    assert got.status_code == 200 and got.json()["windows"] == one
    living = next(r for r in client.get("/api/house").json()["rooms"] if r["id"] == rid)
    assert living["windows"] == one  # the house draws them from here
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "改了客厅的窗户"
    client.put(f"/api/house/rooms/{rid}", json={"windows": None})
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "让客厅的窗户照原样摆"
    client.post("/api/house/undo")
    assert next(r for r in client.get("/api/house").json()["rooms"] if r["id"] == rid)["windows"] == one
    assert client.put(f"/api/house/rooms/{rid}", json={"windows": [{"wall": "back", "at": 99}]}).status_code == 400


def test_the_page_picks_through_walls_clears_them_and_lays_the_paths():
    view = (WEB / "house3d.js").read_text(encoding="utf-8")
    # Picking: past the walls to the first piece; else the piece whose middle is nearest the pointer.
    assert "for (const x of this.ray.intersectObject(group, true))" in view
    assert "ray.distanceToPoint(bounds.getCenter(mid))" in view
    # Clear of the walls: the model moves, the piece does not; seats and what is left on it go with it.
    assert "clearWalls(holder, body, r, p, kind)" in view and "this.clearWalls(holder, made, r, p, kind)" in view
    assert "this.clearWalls(holder, shape, r, p, kind)" in view
    assert "const [nx, nz] = this.nudgeOf(pieceId)" in view and "holder.userData.shift || [0, 0]" in view
    people = (WEB / "people.js").read_text(encoding="utf-8")
    assert "feetAt(w, view)" in people and "this.feetAt(place, view)" in people
    # Windows where the owner put them; where each is, for 布置.
    assert "r.windows ? r.windows.filter((wd) => wd.wall === wall)" in view and "this.windowSpots.push" in view
    # Stones to every door to the outside, not only the garden gates.
    assert "this.outDoors.push" in view and "[...this.gates, ...this.outDoors" in view
    panel = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert "async function editWindow(e)" in panel and "if (windowMode) return editWindow(e);" in panel
    assert "view.windowSpots" in panel and "{ windows: null }" in panel
    for lang in ("zh", "en"):
        words = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        keys = ("arrange.add_a_window", "arrange.remove_a_window", "arrange.windows_auto", "arrange.no_window_there")
        for key in keys:
            assert words[key], (lang, key)

"""Where a frame's picture goes, and the owner's own models on a wall (lively.md, 54)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import library, owner
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House, picture_area
from tests.test_models import add_bench

WEB = Path(nookling.__file__).parent / "web"
AREA = {"x0": 0.2, "y0": 0.15, "x1": 0.8, "y1": 0.9, "depth": 0.3, "fit": "contain"}


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    yield c
    db.close()


def kind(c, kid):
    return next(k for k in c.get("/api/interactions").json()["kinds"] if k["id"] == kid)


def test_an_area_is_parts_of_the_front_and_nothing_odd_gets_in():
    assert picture_area({"x0": 0, "y0": 0, "x1": 1, "y1": 1}) == {
        "x0": 0.0, "y0": 0.0, "x1": 1.0, "y1": 1.0, "depth": 0.0, "fit": "cover"
    }  # fmt: skip
    assert picture_area(AREA) == AREA
    for bad in (
        {**AREA, "x0": 0.9},  # left of it right of its right
        {**AREA, "y1": 1.2},  # off the top
        {**AREA, "x1": 0.22},  # too narrow
        {**AREA, "depth": 2},
        {**AREA, "fit": "stretch"},
        {**AREA, "x0": "nan"},
        {"x0": 0.1},
        "middle",
    ):
        with pytest.raises(PlacementError):
            picture_area(bad)


def test_the_houses_own_frame_keeps_its_area_and_goes_back_to_the_middle(tmp_path):
    db = Database.open(tmp_path)
    house = House(db)
    assert "picture" not in house.all_kinds()["base/frame"]
    house.set_picture("base/frame", AREA)
    assert House(db).all_kinds()["base/frame"]["picture"] == AREA  # kept
    house.set_kind_tools("base/frame", [])
    assert house.all_kinds()["base/frame"]["picture"] == AREA  # other changes to it leave it be
    house.set_picture("base/frame", None)
    assert "picture" not in house.all_kinds()["base/frame"] and house.kind_changes["base/frame"] == {"tools": []}
    with pytest.raises(PlacementError, match="只有相框"):
        house.set_picture("base/sofa", AREA)
    with pytest.raises(PlacementError, match="没有这种家具"):
        house.set_picture("base/nothing", AREA)
    db.close()


def test_the_area_is_set_from_the_page_and_undone(client):
    done = client.put("/api/kinds/picture", json={"kind": "base/frame-wide", "picture": AREA})
    assert done.status_code == 200 and done.json()["kind"]["picture"] == AREA
    assert kind(client, "base/frame-wide")["picture"] == AREA
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "调了「宽画框」放图片的地方"
    assert client.get("/api/house").json()["kinds"]["base/frame-wide"]["picture"] == AREA  # the house draws it so
    narrow = {**AREA, "x1": 0.1}
    assert client.put("/api/kinds/picture", json={"kind": "base/frame-wide", "picture": narrow}).status_code == 400
    assert client.put("/api/kinds/picture", json={"kind": "base/sofa", "picture": AREA}).status_code == 400
    client.post("/api/house/undo")
    assert "picture" not in kind(client, "base/frame-wide")


def test_ones_own_frame_hangs_on_a_wall_or_stands_and_shows_a_picture_either_way(client):
    kid = add_bench(client, name="相框", category="frame").json()["kind"]["id"]
    assert kind(client, kid)["mount"] == "floor"
    tries = (
        client.post("/api/house/pieces", json={"type": kid, "room": "living", "at": [x, z]})
        for z in range(11)
        for x in range(15)
    )
    on_floor = next(r for r in tries if r.status_code == 200)  # the first free spot
    # Only on a wall would leave the one on the floor where it cannot be; either is fine.
    refused = client.put("/api/kinds/own", json={"kind": kid, "mount": "wall"})
    assert refused.status_code == 400 and "摆在地上" in refused.json()["detail"]
    either = client.put("/api/kinds/own", json={"kind": kid, "mount": "either", "wall_y": 1.4}).json()["kind"]
    assert (either["mount"], either["wall_y"]) == ("either", 1.4)
    pid = on_floor.json()["id"]
    walls = (
        client.put(f"/api/house/pieces/{pid}", json={"wall": wall, "along": along, "y": 1.4})
        for wall in ("back", "left", "right", "front")
        for along in range(12)
    )
    hung = next(r for r in walls if r.status_code == 200)  # clear of the doors
    assert hung.json()["y"] == 1.4 and "at" not in hung.json()
    refused = client.put("/api/kinds/own", json={"kind": kid, "mount": "floor"})
    assert refused.status_code == 400 and "挂在墙上" in refused.json()["detail"]
    assert client.put("/api/kinds/own", json={"kind": kid, "mount": "wall"}).json()["kind"]["mount"] == "wall"
    assert client.put("/api/kinds/own", json={"kind": kid, "mount": "ceiling"}).status_code == 400
    assert client.put("/api/kinds/own", json={"kind": kid, "wall_y": 9}).status_code == 400
    # Its area is its own, and a change of name keeps it.
    client.put("/api/kinds/picture", json={"kind": kid, "picture": AREA})
    assert client.put("/api/kinds/own", json={"kind": kid, "name": "大相框"}).json()["kind"]["picture"] == AREA
    # Not a frame any more: nothing to hang in it, so no area to set.
    client.put("/api/kinds/own", json={"kind": kid, "category": "decor"})
    assert client.put("/api/kinds/picture", json={"kind": kid, "picture": AREA}).status_code == 400


def test_a_frame_from_the_models_folder_is_a_frame_that_hangs_or_stands():
    row = {"id": "x", "name": "pictureframe_large_A", "folder": "kaykit", "path": "kaykit/a.glb",
           "box": [0, 0, 0, 1, 1, 0.1], "scale": 1.0}  # fmt: skip
    base = {"mount": "floor", "wall_y": None}
    hangs = library.as_kind(base, row)
    assert (hangs["category"], hangs["mount"], hangs["wall_y"]) == ("frame", "either", 1.2)
    stands = library.as_kind(base, {**row, "name": "pictureframe_standing_A"})
    assert (stands["category"], stands["mount"]) == ("frame", "floor")
    assert library.likely_category("bed_frame") == "bed"  # a bed's frame is still a bed


def test_the_page_draws_the_picture_where_it_was_set_and_lets_it_be_dragged():
    house3d = (WEB / "house3d.js").read_text(encoding="utf-8")
    assert "export function pictureSpot(face, area)" in house3d and "export function fitPicture" in house3d
    assert 'p.wall || kind.category === "frame"' in house3d  # standing frames too
    assert "holder.userData.area = kind.picture" in house3d
    assert "glbPiece(kind, onWall)" in house3d  # one's own model hangs with its back to the wall
    models = (WEB / "models.js").read_text(encoding="utf-8")
    assert "function pictureSettings(k)" in models and '"/api/kinds/picture"' in models
    assert "areaPart" in models and "frontView" in models
    assert 'h("span", { class: "seg" }, ...MOUNTS.map' in models  # buttons, not a list to pick from
    for lang in ("zh", "en"):
        words = (WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
        assert '"models.picture_fit.contain"' in words and '"models.mount.either"' in words

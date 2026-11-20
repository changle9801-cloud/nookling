"""Whole layouts (lively.md, 108): the house kept under a name and put back, sent as a file and taken in by another
home with another family, and back to the house a new home starts with."""

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from test_avatars import glb

from nookling import connections, members
from nookling.app import create_app
from nookling.db import Database
from nookling.house import bedroom


def home_with(tmp_path, names):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = Database.open(tmp_path)
    conn = connections.add(db, {"name": "nowhere", "kind": "openai", "base_url": "http://127.0.0.1:9/v1", "model": "m"})
    made = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in names]
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    c.db, c.made = db, made
    return c


@pytest.fixture
def two(tmp_path):
    c = home_with(tmp_path / "a", ["大阪", "阿紫"])
    yield c
    c.db.close()


def shape(c):
    h = c.get("/api/house").json()
    return {k: h[k] for k in ("rooms", "doors", "pieces")}


def test_kept_and_put_back_as_one_change_that_can_be_undone(two):
    before = shape(two)
    kept = two.post("/api/layouts", json={"name": "  原来的样子 "}).json()
    assert kept["kept"]["name"] == "原来的样子" and kept["kept"]["rooms"] == len(before["rooms"])
    room = two.post("/api/house/rooms", json={"name": "阳光房", "size": "small"}).json()
    took = two.post(f"/api/layouts/{kept['kept']['id']}/take").json()
    assert took["took"]["skipped"] == [] and shape(two)["rooms"] == before["rooms"]
    assert shape(two)["pieces"] == before["pieces"]  # the same home's layout: the same pieces, ids and all
    changes = [x["what"] for x in two.get("/api/house/history").json()["changes"]]
    assert changes[0] == "换上了布局「原来的样子」"
    two.post("/api/house/undo")
    assert any(r["id"] == room["id"] for r in shape(two)["rooms"])
    assert two.patch(f"/api/layouts/{kept['kept']['id']}", json={"name": "旧家"}).json()["layouts"][0]["name"] == "旧家"
    assert two.post("/api/layouts", json={"name": " "}).status_code == 400
    assert two.delete(f"/api/layouts/{kept['kept']['id']}").json() == {"layouts": []}
    assert two.post("/api/layouts/nosuch/take").status_code == 404


def test_back_to_the_first_house(two):
    before = shape(two)
    two.put("/api/house/rooms/storage", json={"name": "画室"})
    lamp = two.post("/api/house/pieces", json={"type": "base/floor-lamp", "room": "storage"}).json()
    assert any(p["id"] == lamp["id"] for p in shape(two)["pieces"])
    two.post("/api/layout/first")
    after = shape(two)
    assert {r["id"]: r["name"] for r in after["rooms"]} == {r["id"]: r["name"] for r in before["rooms"]}
    assert len(after["pieces"]) == len(before["pieces"]) and lamp["id"] not in {p["id"] for p in after["pieces"]}


def test_a_file_holds_nobodys_rooms_and_another_family_takes_it_in(two, tmp_path):
    a, b = two.made
    bed = next(p for p in shape(two)["pieces"] if p["room"] == bedroom(a["id"]))
    two.put(f"/api/house/pieces/{bed['id']}", json={"color": "#336699"})
    sent = two.get("/api/layout/file")
    assert sent.status_code == 200 and sent.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(sent.content))
    assert z.namelist() == ["layout.json"]
    doc = json.loads(z.read("layout.json"))
    assert doc["format"] == "nookling-layout" and doc["version"] == 1
    beds = sorted((r for r in doc["rooms"] if "bedroom" in r), key=lambda r: r["bedroom"])
    assert [r["bedroom"] for r in beds] == [0, 1] and all("owner" not in r and r["name"] == "卧室" for r in beds)
    assert a["id"] not in json.dumps(doc, ensure_ascii=False) and "大阪" not in json.dumps(doc, ensure_ascii=False)
    assert all(p["owner"] == "" and "tools" not in p for p in doc["pieces"])

    other = home_with(tmp_path / "b", ["小雨", "阿青", "团子"])
    try:
        looked = other.post("/api/layouts/look", content=sent.content).json()
        assert (looked["bedrooms"], looked["members"], looked["unknown"]) == (2, 3, [])
        took = other.post("/api/layouts/bring?then=take", content=sent.content).json()
        assert took["took"]["skipped"] == []
        house = other.get("/api/house").json()
        x, y, z3 = other.made
        names = {r["id"]: r["name"] for r in house["rooms"]}
        assert names[bedroom(x["id"])] == "小雨的卧室" and names[bedroom(y["id"])] == "阿青的卧室"
        assert names[bedroom(z3["id"])] == "团子的卧室"  # the third had none in it: given one, as on joining
        theirs = [p for p in house["pieces"] if p["room"] == bedroom(x["id"])]
        assert theirs and all(p["owner"] == x["id"] for p in theirs)
        assert any(p.get("color") == "#336699" for p in theirs)  # how it looked came along
        assert not {p["id"] for p in house["pieces"]} & {p["id"] for p in shape(two)["pieces"]}  # ids of its own
        changes = [c["what"] for c in other.get("/api/house/history").json()["changes"]]
        assert changes[0] == "换上了带进来的布局「现在的布局」"
        kept = other.post("/api/layouts/bring", content=sent.content).json()
        assert kept["kept"]["name"] == "现在的布局" and len(kept["layouts"]) == 1
    finally:
        other.db.close()


def test_the_owners_own_furniture_goes_with_its_model(two, tmp_path):
    made = two.post("/api/kinds?name=小书架&category=decor&box=0,0,0,0.5,0.8,0.3&scale=1", content=glb(skeleton=False))
    assert made.status_code == 200, made.text
    kid = made.json()["kind"]["id"]
    put = two.post("/api/house/pieces", json={"type": kid, "room": "storage"})
    assert put.status_code == 200, put.text
    sent = two.get("/api/layout/file").content
    z = zipfile.ZipFile(io.BytesIO(sent))
    models = [n for n in z.namelist() if n.startswith("models/")]
    assert len(models) == 1 and f"models/{kid.split('/')[1]}.glb" == models[0]
    other = home_with(tmp_path / "b", ["小雨"])
    try:
        took = other.post("/api/layouts/bring?then=take", content=sent).json()
        assert took["took"]["skipped"] == []
        house = other.get("/api/house").json()
        assert any(p["type"] == kid for p in house["pieces"]) and kid in house["kinds"]
    finally:
        other.db.close()


def test_what_is_not_a_layout_file_is_turned_away(two):
    assert two.post("/api/layouts/look", content=b"not a zip").status_code == 400
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("layout.json", json.dumps({"format": "nookling-layout", "version": 1, "rooms": []}))
        z.writestr("run.py", "print('hi')")
    assert "不认识" in two.post("/api/layouts/look", content=out.getvalue()).json()["detail"]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("layout.json", json.dumps({"format": "nookling-layout", "version": 9, "rooms": []}))
    assert "更新" in two.post("/api/layouts/look", content=out.getvalue()).json()["detail"]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("layout.json", json.dumps({"format": "nookling-layout", "version": 1, "rooms": [{"id": 1}]}))
    bad = two.post("/api/layouts/bring?then=take", content=out.getvalue())
    assert bad.status_code == 400 and "看不懂" in bad.json()["detail"]
    assert len(two.get("/api/house/history").json()["changes"]) == 0  # nothing changed

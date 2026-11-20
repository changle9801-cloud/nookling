"""The owner's own furniture and the model page's changes (models.md, 2 and 4)."""

import struct

import pytest
from fastapi.testclient import TestClient

from nookling import avatars, owner
from nookling.app import create_app
from nookling.db import Database


def tiny_glb() -> bytes:
    """A real .glb with one triangle in it."""
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 36}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "nodes": [{"mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    return avatars.write_glb(gltf, struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0))


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    c.app_state = app.state
    yield c
    db.close()


def add_bench(c, **query):
    params = {"name": "长凳", "category": "seat", "box": "-0.75,0,-0.2,0.75,0.45,0.2", "scale": "1", **query}
    return c.post("/api/kinds", params=params, content=tiny_glb(), headers={"Content-Type": "model/gltf-binary"})


def test_an_uploaded_model_becomes_a_kind_of_furniture(client):
    made = add_bench(client).json()["kind"]
    assert made["id"].startswith("own/") and (made["size"], made["height"], made["category"]) == ([3, 1], 0.45, "seat")
    assert made["model"]["kit"] == "glb" and made["tags"] == ["自己的"]
    model = client.get(f"/api/kinds/models/{made['model']['file']}")
    assert model.status_code == 200 and model.content[:4] == b"glTF"
    listed = next(k for k in client.get("/api/interactions").json()["kinds"] if k["id"] == made["id"])
    assert listed["own"] is True and listed["can"] == ["sit", "call", "write"]
    assert client.get("/api/kinds/models/..%2Fnookling.db").status_code == 404
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "加了自己的家具「长凳」"


def test_what_cannot_be_used_is_refused(client):
    bad = client.post("/api/kinds", params={"name": "x", "box": "0,0,0,1,1,1"}, content=b"not a model")
    assert bad.status_code == 400
    assert add_bench(client, box="1,2,3").status_code == 400
    assert add_bench(client, scale="1000").status_code == 400  # 1.5 km wide
    assert add_bench(client, category="spaceship").status_code == 400
    assert client.get("/api/interactions").json()["kinds"][-1]["id"].startswith("base/")  # nothing was added


def test_its_name_category_scale_and_spots_can_be_changed(client):
    kid = add_bench(client).json()["kind"]["id"]
    after = client.put("/api/kinds/interactions", json={"kind": kid, "interactions": ["sit"]}).json()
    bench = next(k for k in after["kinds"] if k["id"] == kid)
    assert [u["pose"] for u in bench["uses"]] == ["sit", "sit"]  # 1.5 m: two people
    spots = [{"pose": "sit", "at": [1.5, 0.5], "face": 0}]
    assert client.put("/api/kinds/uses", json={"kind": kid, "uses": spots}).json()["kind"]["uses"] == spots
    assert client.put("/api/kinds/uses", json={"kind": kid, "uses": [{"pose": "sit", "at": [9, 9]}]}).status_code == 400
    assert client.put("/api/kinds/uses", json={"kind": kid, "uses": []}).status_code == 400  # it can be sat on
    changed = client.put("/api/kinds/own", json={"kind": kid, "name": "大长凳", "scale": 2}).json()["kind"]
    assert (changed["name"], changed["size"], changed["height"]) == ("大长凳", [6, 2], 0.9)
    sofa = client.put("/api/kinds/own", json={"kind": kid, "category": "decor"}).json()["kind"]
    assert (sofa["interactions"], sofa["uses"]) == ([], [])  # decor does nothing
    assert client.put("/api/kinds/own", json={"kind": "base/sofa", "name": "x"}).status_code == 400  # built-in
    spots = [{"pose": "sit", "at": [1.0, 0.4], "face": 90}, {"pose": "sit", "at": [3.0, 0.4], "face": 90}]
    assert client.put("/api/kinds/uses", json={"kind": "base/sofa", "uses": spots}).json()["kind"]["uses"] == spots


def test_it_must_still_fit_where_it_stands_and_goes_only_when_none_is_placed(client):
    kid = add_bench(client).json()["kind"]["id"]
    tries = (
        client.post("/api/house/pieces", json={"type": kid, "room": "living", "at": [x, z]})
        for z in range(11)
        for x in range(15)
    )
    placed = next(r for r in tries if r.status_code == 200)  # the first free spot
    assert client.put("/api/kinds/own", json={"kind": kid, "scale": 30}).status_code == 400  # 45 m: no room for it
    assert client.get("/api/interactions").json()["kinds"][-1]["size"] == [3, 1]  # unchanged
    assert client.delete("/api/kinds/own", params={"kind": kid}).status_code == 400
    client.delete(f"/api/house/pieces/{placed.json()['id']}")
    assert client.delete("/api/kinds/own", params={"kind": kid}).status_code == 200
    assert all(k["id"] != kid for k in client.get("/api/interactions").json()["kinds"])
    assert client.delete("/api/kinds/own", params={"kind": "base/sofa"}).status_code == 400


def test_a_kind_says_what_it_can_carry_and_each_piece_turns_it_on(client):
    from nookling import members, tools

    tools.change(client.app_state.db, {"add": {"id": "video", "name": "看视频", "command": "uv"}})
    a = members.add(client.app_state.db, {"name": "大阪"})
    assert client.put("/api/kinds/tools", json={"kind": "base/tv", "tools": ["nothing"]}).status_code == 400
    tv = client.put("/api/kinds/tools", json={"kind": "base/tv", "tools": ["video"]}).json()["kind"]
    assert tv["tools"] == ["video"] and client.get("/api/tools").json()["on"] == {"video": ["电视"]}
    piece = client.post("/api/house/pieces", json={"type": "base/tv", "room": "living"}).json()
    listed = next(k for k in client.get("/api/interactions").json()["kinds"] if k["id"] == "base/tv")
    here = next(p for p in listed["placed"] if p["id"] == piece["id"])
    assert (here["room"], here["owner"], here["tools"]) == ("客厅", None, {})  # it can carry it; not on yet
    on = client.put(f"/api/house/pieces/{piece['id']}", json={"tool": "video", "on": True}).json()
    assert on["tools"] == {"video": {"users": None}}
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "给电视打开了「看视频」"
    bad = client.put(f"/api/house/pieces/{piece['id']}", json={"tool": "video", "users": ["m-nobody"]})
    assert bad.status_code == 400
    changed = client.put(f"/api/house/pieces/{piece['id']}", json={"tool": "video", "users": [a["id"]]}).json()
    assert changed["tools"]["video"]["users"] == [a["id"]]
    assert client.get("/api/house/history").json()["changes"][0]["what"].startswith("改了谁能用")

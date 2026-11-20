"""The cards' pictures in 模型管理 (pages.md, 2): drawn in a browser, kept at home, drawn again when the
furniture comes to look different."""

import pytest
from fastapi.testclient import TestClient

from nookling import owner, thumbs
from nookling.app import create_app
from nookling.db import Database

PNG = thumbs.PNG + b"\0" * 64


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    yield c
    db.close()


def test_a_picture_is_named_after_how_the_furniture_looks():
    sofa = {"name": "沙发", "category": "sofa", "size": [5, 3], "model": {"file": "a.glb", "scale": 1}}
    assert thumbs.key(sofa) == thumbs.key({**sofa, "name": "大沙发", "interactions": ["sit"], "tools": ["video"]})
    assert thumbs.key(sofa) != thumbs.key({**sofa, "model": {"file": "a.glb", "scale": 2}})


def test_a_drawn_picture_is_kept_and_then_listed_with_its_kind(client):
    kinds = client.get("/api/interactions").json()["kinds"]
    sofa = next(k for k in kinds if k["category"] == "sofa")
    assert sofa["thumb"] is None and len(sofa["thumb_key"]) == 16
    r = client.put(f"/api/thumbs/{sofa['thumb_key']}.png", content=PNG, headers={"Content-Type": "image/png"})
    assert r.status_code == 200 and r.json()["thumb"] == f"/api/thumbs/{sofa['thumb_key']}.png"
    again = next(k for k in client.get("/api/interactions").json()["kinds"] if k["id"] == sofa["id"])
    assert again["thumb"] == r.json()["thumb"]
    got = client.get(again["thumb"])
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"


@pytest.mark.parametrize(
    "name, body",
    [("../../evil", PNG), ("0123456789abcdef.png", b"not a png"), ("0123456789abcdef.png", PNG * 10_000)],
)
def test_only_a_png_of_a_sensible_size_under_a_proper_name_is_kept(client, name, body):
    r = client.put(f"/api/thumbs/{name}", content=body)
    assert r.status_code in (400, 404)
    if r.status_code == 400:
        assert r.json()["detail"]["code"] == "thumb_refused"

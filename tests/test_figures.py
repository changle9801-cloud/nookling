"""The family's models as a library of their own (2026-11-11): brought in apart from the family, given to someone
from either side, one each, shareable; the old one-per-member files moved in once, still theirs."""

import pytest
from fastapi.testclient import TestClient
from test_avatars import glb

from nookling import avatars, figures
from nookling.app import create_app
from nookling.db import Database


def test_old_models_move_into_the_library_still_hers(tmp_path):
    avatars.keep(tmp_path / "avatars" / "m1.glb", avatars.prepare_avatar(glb()))
    avatars.keep(tmp_path / "avatars" / "gone.glb", avatars.prepare_avatar(glb()))
    figures.settle(tmp_path, {"m1": "大阪"})
    shown = figures.view(tmp_path)["figures"]
    assert [(f["name"], f["members"]) for f in shown] == [("大阪的模型", ["m1"]), ("原来的模型", [])]
    assert not (tmp_path / "avatars").exists()
    assert figures.member_version(tmp_path, "m1").startswith(shown[0]["id"])
    figures.settle(tmp_path, {"m1": "大阪"})  # once only
    assert len(figures.load(tmp_path)["figures"]) == 2


def test_one_model_each_and_shared_ones(tmp_path):
    a = figures.add(tmp_path, glb(), "猫", ["m1"])
    b = figures.add(tmp_path, glb(), "  狗  ", ["m1", "m2"])  # m1 leaves 猫
    assert b["name"] == "狗" and figures.of(tmp_path, "m1")["id"] == b["id"]
    assert figures.load(tmp_path)["figures"][0]["members"] == []
    figures.give(tmp_path, "m2", a["id"])
    assert figures.of(tmp_path, "m2")["id"] == a["id"] and figures.of(tmp_path, "m1")["id"] == b["id"]
    figures.change(tmp_path, b["id"], {"members": ["m1", "m2"], "name": "大狗"}, {"m1", "m2"})
    shown = [(f["name"], f["members"]) for f in figures.load(tmp_path)["figures"]]
    assert shown == [("猫", []), ("大狗", ["m1", "m2"])]
    with pytest.raises(figures.BadModel):
        figures.change(tmp_path, b["id"], {"members": ["nobody"]}, {"m1", "m2"})
    with pytest.raises(figures.BadModel):
        figures.change(tmp_path, b["id"], {"name": "  "}, {"m1"})
    with pytest.raises(figures.BadModel):
        figures.add(tmp_path, glb(skeleton=False), "没骨头")
    figures.forget_member(tmp_path, "m1")
    assert figures.of(tmp_path, "m1") is None and figures.of(tmp_path, "m2")["id"] == b["id"]
    assert figures.remove(tmp_path, b["id"]) == ["m2"]
    assert figures.of(tmp_path, "m2") is None and not (figures.folder(tmp_path) / b["file"]).exists()


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    yield c
    db.close()


def test_the_pages_bring_one_in_and_give_it_from_either_side(client):
    a = client.post("/api/members", json={"name": "大阪"}).json()["id"]
    b = client.post("/api/members", json={"name": "阿紫"}).json()["id"]
    made = client.post("/api/figures", params={"name": "星星", "actions": True}, content=glb(clips=("wave",))).json()
    fid = made["added"]
    assert made["figures"][0]["members"] == [] and made["figures"][0]["version"]
    assert [x["name"] for x in client.get("/api/actions").json()["batches"]] == ["星星带的动作"]
    assert client.get(f"/api/figures/{fid}/file").content[:4] == b"glTF"
    assert client.get(f"/api/members/{a}/avatar").status_code == 404

    shown = client.patch(f"/api/figures/{fid}", json={"members": [a, b]}).json()["figures"][0]
    assert shown["names"] == ["大阪", "阿紫"]
    people = {p["id"]: p for p in client.get("/api/house").json()["people"]}
    assert people[a]["avatar"] and people[a]["avatar"] == people[b]["avatar"]  # one model, two of the family

    other = client.post("/api/figures", params={"name": "月亮", "member": b}, content=glb()).json()["added"]
    hers = client.get("/api/members").json()["members"]
    assert {m["name"]: m["figure"] for m in hers} == {"大阪": fid, "阿紫": other}
    assert client.put(f"/api/members/{a}/figure", json={"figure": other}).json()["figure"] == other
    assert client.put(f"/api/members/{a}/figure", json={"figure": None}).json()["avatar"] is None
    assert client.put(f"/api/members/{a}/figure", json={"figure": "nothing"}).status_code == 400
    assert client.patch(f"/api/figures/{fid}", json={"members": ["nobody"]}).status_code == 400
    assert client.post("/api/figures", params={"member": "nobody"}, content=glb()).status_code == 404

    left = client.delete(f"/api/figures/{other}").json()["figures"]
    assert [f["id"] for f in left] == [fid] and client.get(f"/api/members/{b}/avatar").status_code == 404
    assert client.delete(f"/api/figures/{other}").status_code == 404

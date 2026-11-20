"""Tags on furniture, written on the model page, shelve it in 布置 (lively.md, 55)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import library, owner
from nookling.app import create_app
from nookling.catalog import KINDS
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House, kind_tags
from tests.test_library import gltf
from tests.test_models import add_bench

WEB = Path(nookling.__file__).parent / "web"


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    c.db = db
    yield c
    db.close()


def test_tags_are_tidied_and_kept_few():
    tidy = kind_tags([" 家具 ", "家具", "", "我的  最爱", "一个很长很长很长的标签"])
    assert tidy == ["家具", "我的 最爱", "一个很长很长很长"]  # 8 characters at most
    assert kind_tags([]) == []
    with pytest.raises(PlacementError):
        kind_tags("家具")
    with pytest.raises(PlacementError, match="最多 12"):
        kind_tags([str(i) for i in range(13)])


def test_the_houses_own_furniture_takes_tags_and_goes_back_to_its_own(tmp_path):
    db = Database.open(tmp_path)
    house = House(db)
    came = KINDS["base/sofa"]["tags"]
    house.set_tags("base/sofa", ["家具", "软的"])
    assert House(db).all_kinds()["base/sofa"]["tags"] == ["家具", "软的"]  # kept
    house.set_tags("base/sofa", came)
    assert house.all_kinds()["base/sofa"]["tags"] == came and "base/sofa" not in house.kind_changes
    house.set_tags("base/sofa", [])
    assert house.all_kinds()["base/sofa"]["tags"] == []  # none: 其他 on the shelf
    with pytest.raises(PlacementError, match="没有这种家具"):
        house.set_tags("base/nothing", ["家具"])
    db.close()


def test_tags_are_written_on_the_page_offered_again_and_undone(client):
    kid = add_bench(client).json()["kind"]["id"]
    got = client.put("/api/kinds/tags", json={"kind": kid, "tags": ["家具", "户外"]})
    assert got.status_code == 200 and got.json()["kind"]["tags"] == ["家具", "户外"]
    words = {w["name"]: w["n"] for w in got.json()["tag_words"]}
    assert words["家具"] == 1 and words["装饰"] > 1  # the house's own are there too, the most used first
    client.put("/api/kinds/tags", json={"kind": "base/sofa", "tags": ["家具"]})
    listed = client.get("/api/interactions").json()
    assert listed["tag_words"][0]["n"] >= listed["tag_words"][-1]["n"]
    assert {w["name"]: w["n"] for w in listed["tag_words"]}["家具"] == 2
    assert client.get("/api/house").json()["kinds"]["base/sofa"]["tags"] == ["家具"]  # 布置 shelves it so
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "改了「沙发」的标签"
    client.post("/api/house/undo")
    assert client.get("/api/house").json()["kinds"]["base/sofa"]["tags"] == KINDS["base/sofa"]["tags"]
    assert client.put("/api/kinds/tags", json={"kind": kid, "tags": "家具"}).status_code == 400
    assert client.put("/api/kinds/tags", json={"kind": "base/nothing", "tags": []}).status_code == 400
    # A name or scale change leaves its tags be.
    assert client.put("/api/kinds/own", json={"kind": kid, "name": "大长凳"}).json()["kind"]["tags"] == ["家具", "户外"]


def test_a_tag_on_a_model_in_the_folder_is_offered_and_comes_with_it(client, tmp_path):
    park = library.root(tmp_path) / "Park"
    park.mkdir(parents=True)
    (park / "bench.gltf").write_text(json.dumps(gltf((-1, 0, -0.5), (1, 1.4, 0.5))), encoding="utf-8")
    (park / "model.bin").write_bytes(bytes(4))
    row = library.scan(tmp_path, fresh=True, folder=library.chosen(client.db, tmp_path))[0]
    library.retag(client.db, [row["path"]], ["长椅"], [])
    assert "长椅" in {w["name"] for w in client.get("/api/interactions").json()["tag_words"]}
    added = client.post("/api/library/add", json={"ids": [row["id"]]}).json()["added"]
    assert client.get("/api/house").json()["kinds"][added[0]]["tags"] == ["长椅", "Park"]


def test_the_page_writes_tags_as_chips_and_the_shelf_groups_by_them():
    models = (WEB / "models.js").read_text(encoding="utf-8")
    assert "function tagBox(k)" in models and '"/api/kinds/tags"' in models
    assert "e.isComposing" in models  # Enter while choosing Chinese characters does not add half a word
    assert "data.tag_words" in models
    arrange = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert "under(k).includes(shelfTag)" in arrange and "k.tags[0]" not in arrange
    css = (WEB / "style.css").read_text(encoding="utf-8")
    assert ".tag-pick-list" in css and ".tag.tag-on" in css
    for lang in ("zh", "en"):
        words = (WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
        assert '"models.tags_placeholder"' in words

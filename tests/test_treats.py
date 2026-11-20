"""A kitchen, a bathroom, a living room to sit in, things for a bedroom, plants and a garden to be in: the Tiny Treats
kinds (lively.md, 38)."""

import json
import random
from pathlib import Path

import pytest

import nookling
from nookling import catalog, connections, homeclock, members, owner
from nookling.db import Database
from nookling.house import PURPOSES, House, purpose_of

WEB = Path(nookling.__file__).parent / "web"
TREATS = {k["id"]: k for k in catalog.TREATS}


@pytest.fixture
def house(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    home = House(db, rng=random.Random(1))
    home.ensure(members.all_(db))
    yield home
    db.close()


def test_every_model_is_in_the_home_with_what_it_is_made_of_and_its_licence():
    boxes = json.loads((Path(nookling.__file__).parent / "tinytreats.json").read_text(encoding="utf-8"))
    used = {p["file"] for k in catalog.KINDS.values() for p in (k["model"] or {}).get("parts", [])}
    for name in boxes:
        path = WEB / "models" / f"{name}.gltf"
        g = json.loads(path.read_text(encoding="utf-8"))
        for file in [b["uri"] for b in g["buffers"]] + [i["uri"] for i in g.get("images", [])]:
            assert (path.parent / file).is_file(), (name, file)
        assert (path.parent / "LICENSE.txt").is_file()
        if "/home/" in name:  # brought in for these kinds: none lies there unused
            assert name in used, name
    assert len(TREATS) >= 75 and all(kid in catalog.KINDS for kid in TREATS)
    assert len({k["name"] for k in catalog.KINDS.values()}) == len(catalog.KINDS)  # no two kinds called the same


def test_what_each_is_for():
    said = {kid[5:]: (k["category"], k["interactions"]) for kid, k in TREATS.items()}
    assert said["kitchen-sink"] == ("kitchen", ["use"]) and said["fridge-double"][0] == "kitchen"
    assert said["wing-chair"] == ("seat", ["sit", "call"]) and said["rocking-chair"][0] == "seat"
    assert said["breakfast-table"] == ("table", ["sit"]) and len(TREATS["base/breakfast-table"]["uses"]) == 2
    assert said["picnic-table"][1] == ["sit"] and len(TREATS["base/picnic-table"]["uses"]) == 2
    assert said["tall-bookcase"][0] == "shelf"  # one more shelf for what they write, as the bookshelf is
    assert said["monstera"][0] == "decor"  # to look at: not a pot to plant in
    assert TREATS["base/swing"]["uses"] == []  # until a seat under a bar can be found
    lit = {kid[5:] for kid, k in TREATS.items() if k["light"]}
    assert {"fireplace", "aquarium", "side-table-lamp", "shade-lamp", "bedside-blue"} <= lit
    hung = {kid[5:] for kid, k in TREATS.items() if k["mount"] == "wall"}
    assert {"kitchen-wall-cabinet", "bath-mirror", "towel-shelf", "poster", "round-clock"} <= hung
    for kid, k in TREATS.items():  # nothing hangs higher than a wall is
        if k["mount"] == "wall":
            assert k["wall_y"] + k["height"] <= 2.6, kid
        assert k["height"] <= 3.5 and max(k["size"]) <= 9, kid
    assert {t for k in TREATS.values() for t in k["tags"]} == {
        "厨房",
        "浴室",
        "客厅",
        "娱乐",
        "书房",
        "卧室",
        "装饰",
        "绿植",
        "花园",
    }


def test_a_bathroom_is_something_a_room_can_be_and_all_of_it_can_be_put_down(house):
    assert PURPOSES["bathroom"] == ("浴室", "🛁")
    room = house.add_room("", [40, 40], at=[60, 0])
    house.dress_room(room["id"], {"purpose": "bathroom"})
    assert house.room(room["id"])["name"] == "浴室" and purpose_of(house.room(room["id"])) == "bathroom"
    for kid in TREATS:
        assert house.put(kid, room["id"])["type"] == kid, kid
    assert len([p for p in house.pieces if p["room"] == room["id"]]) == len(TREATS)


def test_the_page_has_the_words_and_a_floor_for_it():
    for lang in ("zh", "en"):
        words = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        assert words["purpose.bathroom"] and words["tag.浴室"] and words["tag.绿植"], lang
    assert 'bathroom: "tiles"' in (WEB / "house3d.js").read_text(encoding="utf-8")

"""A garden: a room under the open sky, with a fence, a gate and beds to plant in (lively.md, 35)."""

import asyncio
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import catalog, connections, homeclock, members, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House, outdoors, purpose_of
from nookling.life import Life

WEB = Path(nookling.__file__).parent / "web"


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "plants", True)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    yield db, house, a
    db.close()


def garden(house, w=10, d=8):
    """A garden drawn against the room furthest right: it shares a wall, so there is a gate into it."""
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [w, min(d, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    return house.room(new["id"])


def test_the_models_it_is_drawn_with_came_with_the_home():
    boxes = json.loads((Path(nookling.__file__).parent / "tinytreats.json").read_text(encoding="utf-8"))
    for key in boxes:  # every model measured is there to be drawn, with the texture it names, and the licence
        folder, name = key.split("/")[1:]
        model = json.loads((WEB / "models" / "tinytreats" / folder / f"{name}.gltf").read_text(encoding="utf-8"))
        assert (WEB / "models" / "tinytreats" / folder / model["buffers"][0]["uri"]).is_file()
        assert all((WEB / "models" / "tinytreats" / folder / i["uri"]).is_file() for i in model["images"])
    for folder in ("outdoor", "plants"):
        assert "Creative Commons Zero" in (WEB / "models" / "tinytreats" / folder / "LICENSE.txt").read_text("utf-8")
    assert {
        "tinytreats/outdoor/fence_straight",
        "tinytreats/outdoor/fence_post",
        "tinytreats/outdoor/gate_single",
    } <= set(boxes)
    # The kinds made of them: a bed is something to plant in, a bench something to sit on.
    bed, bench = catalog.KINDS["base/flower-bed"], catalog.KINDS["base/bench"]
    assert (bed["category"], bed["model"]["grows"], bed["tags"]) == ("plant", [1], ["花园"])
    assert bench["category"] == "seat" and [u["pose"] for u in bench["uses"]] == ["sit", "sit"]
    assert all(catalog.KINDS[f"base/{k}"]["tags"] == ["花园"] for k in ("bush", "hedge", "fountain", "tree", "flowers"))
    page = (WEB / "house3d.js").read_text(encoding="utf-8")
    assert "fenceStretch" in page and 'garden: "grass"' in page and "tinytreats/outdoor/" in page


def test_a_room_said_to_be_a_garden_is_outdoors_and_the_family_is_told(home):
    db, house, a = home
    room = garden(house)
    assert (room["name"], room["icon"], purpose_of(room), outdoors(room)) == ("花园", "🌷", "garden", True)
    assert room["id"] not in house.shut_rooms()  # in by the gate, like any door
    assert "- 花园（露天）：空着" in house.rooms_in_words()
    house.rename_room(room["id"], "后院")
    assert "- 后院（花园，露天）：空着" in house.rooms_in_words()
    assert house.view()["purposes"]["kinds"]["garden"] == {"name": "花园", "icon": "🌷"}
    assert not outdoors(house.room("living"))


def test_nothing_hangs_on_a_fence(home):
    db, house, a = home
    room = garden(house)
    with pytest.raises(PlacementError, match="是露天的，没有墙可以挂东西"):
        house.put("base/frame", room["id"])
    frame = next(p for p in house.pieces if p["type"] == "base/frame" and p["room"] == "living")
    with pytest.raises(PlacementError, match="露天"):
        house.hang(frame["id"], room=room["id"], wall="back", along=1)
    with pytest.raises(PlacementError, match="先把墙上挂的东西取下来"):  # a room with pictures up cannot become one
        house.dress_room("living", {"purpose": "garden"})
    assert house.put("base/bench", room["id"])["room"] == room["id"]  # what stands on the ground is welcome


def test_she_plants_in_a_bed_in_the_garden_and_sits_on_the_bench(home):
    db, house, a = home
    room = garden(house)
    bed = house.put("base/flower-bed", room["id"])
    house.put("base/bench", room["id"])
    house.save()
    things.sync(db, house)
    spot = next(t for t in things.all_(db) if t["piece"] == bed["id"])
    assert spot["kind"] == "plant" and spot["place"] == "花园"
    said = {}

    async def ask(member, system, prompt):
        said["menu"] = prompt if "现在想做什么" in prompt else said.get("menu", "")
        if "今天刚开始" in prompt:
            return json.dumps({"plan": []})
        if "现在想做什么" in prompt:
            return json.dumps(
                {"action": "plant", "thing": spot["id"], "species": "向日葵", "name": "小太阳"}, ensure_ascii=False
            )
        return "{}"

    async def capture(data_dir, member_id, room_id):
        shot = Path(data_dir) / "shot.png"
        shot.write_bytes(b"")
        return shot

    life = Life(
        db, house, Conversation(db, ask=ask), ask=ask, capture=capture, ask_image=lambda m, s, p, pic: ask(m, s, p)
    )
    done = asyncio.run(life.run(members.get(db, a["id"])))
    assert f"[{spot['id']}] 花园的花坛" in said["menu"]  # a bed, not a pot, on her menu
    assert (done["status"], done["summary"]) == ("done", "在花园种了一盆向日葵《小太阳》")
    assert house.where[a["id"]]["room"] == room["id"]  # she went out to it
    assert "- 花园（露天）：" in house.rooms_in_words() and "花坛" in house.rooms_in_words()
    # The bench is a seat like any other.
    assert house.free_seats(room["id"], "")


def test_the_page_makes_one_and_puts_things_in_it(home):
    db, house, a = home
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    body = {"name": "新房间", "unnamed": True, "size": [10, 8], "at": [last["at"][0] + last["size"][0], last["at"][1]]}
    made = c.post("/api/house/rooms", json=body).json()
    room = c.put(f"/api/house/rooms/{made['id']}", json={"purpose": "garden"}).json()
    assert (room["name"], room["icon"]) == ("花园", "🌷")
    data = c.get("/api/house").json()
    assert data["purposes"]["of"][made["id"]] == "garden" and "base/flower-bed" in data["kinds"]
    assert data["kinds"]["base/flower-bed"]["model"]["parts"][0]["file"] == "tinytreats/plants/pot_C_large"
    bed = c.post("/api/house/pieces", json={"type": "base/flower-bed", "room": made["id"], "at": [2, 2]})
    assert bed.status_code == 200
    assert (
        c.post(
            "/api/house/pieces", json={"type": "base/frame", "room": made["id"], "wall": "back", "along": 1}
        ).status_code
        == 400
    )
    assert c.get("/static/models/tinytreats/outdoor/fence_straight.gltf").status_code == 200
    assert c.get("/static/models/tinytreats/plants/tiny_treats_texture_1.png").status_code == 200


def test_a_garden_is_drawn_as_one_from_the_start(home):
    db, house, a = home
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    at = [last["at"][0] + last["size"][0], last["at"][1]]
    body = {"name": "新房间", "unnamed": True, "size": [10, 8], "at": at, "purpose": "garden"}
    made = c.post("/api/house/rooms", json=body).json()
    assert (made["name"], made["icon"], made["purpose"]) == ("花园", "🌷", "garden")
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "画了一片花园"
    assert c.post("/api/house/undo").json() == {
        "undone": "画了一片花园"
    }  # the grass and its being a garden go together
    assert all(r["id"] != made["id"] for r in c.get("/api/house").json()["rooms"])
    for wrong in ("ballroom", "bedroom"):
        assert c.post("/api/house/rooms", json={**body, "purpose": wrong}).status_code == 400
    assert len(c.get("/api/house").json()["rooms"]) == len(house.rooms)  # nothing was left half made
    page = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert 'garden: "garden"' in page and "setDrawing(true, DRAWS[id])" in page and "arrange.area_${id}" in page

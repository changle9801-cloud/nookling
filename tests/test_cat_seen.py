"""The cat is seen (lively.md, 70): the owner gives the home a model of it and writes how it looks; the page is told
where it is and until when it eats; and nobody is told any longer that the camera does not catch it."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient
from test_avatars import glb

from nookling import budget, connections, homeclock, ledger, members, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
CAMERA = "家里的相机拍不到它"


def give_model(db, data_dir, clips, name="cat.glb"):
    """One of the cats' models into the library, and the cat takes it."""
    made = catmodels.add(db, data_dir, glb(clips=clips), name)
    cat.take_model(db, made["id"])
    return made


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    for each in happenings.ALL:  # as a home where each of them has been added: the cat let come, the weather by itself
        happenings.switch(db, each, True)
    for weather in ("rain", "snow"):
        happenings.switch(db, weather, False)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    house.wander(a["id"], "stand", "living")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if prompt.startswith("你走到花园。"):
            does = {"text": "它吃得很快", "feed": True, "name": "", "share": "", "felt": ""}
            return json.dumps(does, ensure_ascii=False)
        return "{}"

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask, tell=lambda event: None, now=clock)
    yield db, house, life, a, clock, house.room(new["id"]), prompts, tmp_path
    db.close()


def test_without_a_model_it_is_in_words_only_and_the_page_is_told_nothing_to_draw(home):
    db, house, _, _, clock, _, _, _ = home
    happenings.start(db, house, "cat", clock())
    assert happenings.drawn(db, clock()) is None and happenings.view(db, house, clock())["cat"] is None
    card = happenings.view(db, house, clock())["happenings"][0]
    assert card["model"] is None and card["look"] in cat.LOOKS and card["look_max"] == 40
    assert "model" not in happenings.view(db, house, clock())["happenings"][1]  # rain has none to give


def test_the_cat_takes_a_model_of_the_library_and_the_page_is_told_where_it_sits_and_what_it_can_do(home):
    db, house, _, _, clock, garden, _, data_dir = home
    with pytest.raises(ValueError, match="没有这只猫的模型"):
        cat.take_model(db, "nosuchmodel")
    made = give_model(db, data_dir, ("sit_idle", "lying_idle2", "eat", "walk", "hunt"), "  cat_red.glb ")
    card = happenings.view(db, house, clock())["happenings"][0]
    assert card["model"] == {"id": made["id"], "name": "cat_red.glb", "does": ["坐", "趴", "吃", "走"]}
    shown = happenings.drawn(db, clock())
    assert shown["there"] is None and shown["doing"] is None and shown["v"] == made["id"]
    assert shown["clips"] == {"sit": "sit_idle", "lie": "lying_idle2", "eat": "eat", "walk": "walk"}
    happenings.start(db, house, "cat", clock())
    there = store.state(db, "cat")["there"]
    shown = happenings.drawn(db, clock() + 5)
    assert shown["there"] == {
        "room": garden["id"], "piece": there["piece"], "at": there["at"], "since": clock(), "until": there["until"]
    }  # fmt: skip
    assert shown["now"] == clock() + 5
    happenings.switch(db, "cat", False, house, clock())  # switched off: nothing of it is drawn
    assert happenings.drawn(db, clock()) is None
    happenings.switch(db, "cat", True)
    cat.take_model(db, None)  # no model: it is in words only again
    assert happenings.drawn(db, clock()) is None
    assert happenings.view(db, house, clock())["happenings"][0]["model"] is None
    assert catmodels.get(db, made["id"])  # the model itself stays in the library



def test_with_a_model_nobody_is_told_the_camera_misses_it_and_fed_it_is_drawn_eating(home):
    db, house, life, a, clock, garden, prompts, data_dir = home
    cat.set_look(db, " 橘色的虎斑猫，  肚子是奶白的。")
    happenings.start(db, house, "cat", clock())
    assert store.state(db, "cat")["look"] == "橘色的虎斑猫， 肚子是奶白的"  # the owner's line is not drawn over
    house.wander(a["id"], "stand", garden["id"])
    head, line = happenings.told(db, house, a["id"], clock())
    assert CAMERA in head and "橘色的虎斑猫" in line  # no model: nothing to see it in, the words it came with
    assert CAMERA in happenings.in_room(db, house, garden["id"], a["id"], clock())[0]
    give_model(db, data_dir, ("sit_idle", "eat"), "cat.glb")
    head, _ = happenings.told(db, house, a["id"], clock())
    assert head == "[花园里]（就在你眼前，是真的）"
    seen = happenings.in_room(db, house, garden["id"], a["id"], clock())[0]
    assert CAMERA not in seen and seen.endswith("有一只猫（还没人看清它长什么样），坐着。")
    assert happenings.drawn(db, clock())["doing"]["what"] == "sit"  # it has only just come
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["status"] == "done" and "喂它" in done["summary"]
    asked = next(p for p in prompts if p.startswith("你走到花园。"))
    assert CAMERA not in asked and "这是真的在你眼前的事。附图是它此刻的样子。" in asked
    assert happenings.drawn(db, clock())["doing"] == {"what": "eat", "until": clock() + cat.EATS_FOR}
    assert happenings.drawn(db, clock() + cat.EATS_FOR + 1)["doing"]["what"] != "eat"  # it has eaten
    with pytest.raises(ValueError, match="写一句它的样子"):
        cat.set_look(db, "  。 ")


def test_the_owners_page_gives_the_cat_a_model_and_a_line_and_the_house_is_told_of_the_cat(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    plugins.switch(db, "happenings", True)
    happenings.switch(db, "cat", True)
    assert client.get("/api/house").json()["cat"] is None
    assert client.post("/api/happenings/cat/model", json={"model": "nosuchmodel"}).status_code == 400
    bad = client.post("/api/happenings/cats?name=x.glb", content=b"nothing")
    assert bad.status_code == 400 and bad.json()["detail"] == "这不是 .glb 文件"
    made = glb(clips=("sit_idle", "walk"))
    put = client.post("/api/happenings/cats?name=cat_grey.glb&look=灰色的虎斑猫", content=made).json()
    mid = put["added"]
    assert put["models"] == [{"id": mid, "name": "cat_grey.glb", "look": "灰色的虎斑猫", "does": ["坐", "走"],
                              "own": ["sit_idle", "walk"], "clips": {"sit": "sit_idle", "walk": "walk"}}]  # fmt: skip
    assert put["cat"] is None  # in the library, and no cat's yet
    shown = client.post("/api/happenings/cat/model", json={"model": mid}).json()
    assert shown["happenings"][0]["model"] == {"id": mid, "name": "cat_grey.glb", "does": ["坐", "走"]}
    assert shown["happenings"][0]["look"] == "灰色的虎斑猫"  # how it looks follows the model
    assert shown["cat"]["v"] == mid and shown["cat"]["clips"] == {"sit": "sit_idle", "walk": "walk"}
    got = client.get(f"/api/happenings/cats/{mid}/file")
    assert got.status_code == 200 and got.content[:4] == b"glTF"
    assert client.get("/api/house").json()["cat"]["v"] == mid
    assert client.post("/api/happenings/cat/look", json={"look": ""}).status_code == 400
    looked = client.post("/api/happenings/cat/look", json={"look": "灰虎斑，尾巴尖是白的"}).json()
    assert looked["happenings"][0]["look"] == "灰虎斑，尾巴尖是白的"
    gone = client.post("/api/happenings/cat/model", json={"model": ""}).json()
    assert gone["happenings"][0]["model"] is None and gone["cat"] is None
    assert client.post("/api/happenings/cat/now").status_code == 400  # still no garden: "now" is still its own word
    db.close()

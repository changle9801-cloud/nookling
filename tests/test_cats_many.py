"""Several cats, and the 事件 page in groups (lively.md, 77): each cat the owner lets come is a cat of its own, beside
any there are; the cats' actions are kept apart from the models, as the family's are; she says which cat she goes
to; the page is told of the groups, each with what may be added to it, its cards and its record."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_avatars import glb

from nookling import avatars, budget, connections, homeclock, ledger, members, owner, photos, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Eyes:
    def __init__(self, folder):
        self.folder, self.prompts, self.shots = folder, [], []
        self.does = {"do": "watch", "text": "看了它一会儿", "name": "", "share": "", "felt": ""}

    async def capture(self, folder, member, room, who=""):
        self.shots.append((room, who))
        path = self.folder / f"shot-{len(self.shots)}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.does if prompt.startswith("你走到") else {}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    monkeypatch.setattr(cat, "EACH_A_DAY", 9)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    house.wander(a["id"], "stand", "living")
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    yield db, house, life, a, clock, eyes, house.room(new["id"]), tmp_path
    db.close()


def models(db, data_dir):
    red = catmodels.add(db, data_dir, glb(clips=("sit_idle", "walk")), "橘猫", "橘色的虎斑猫")
    grey = catmodels.add(db, data_dir, glb(clips=("sit_idle", "eat")), "灰猫", "灰色的虎斑猫")
    return red, grey


def test_each_cat_let_come_is_a_cat_of_its_own_beside_those_there_are(home):
    db, house, _, a, clock, _, garden, data_dir = home
    red, grey = models(db, data_dir)
    assert happenings.add(db, house, "cat", clock(), model=red["id"]).startswith("一只橘猫来到了花园，在")
    assert happenings.add(db, house, "cat", clock(), model=grey["id"], text="  一只灰猫翻过了栅栏  ").startswith(
        "一只灰猫翻过了栅栏，在"
    )
    first, second = store.cats(db)
    assert first == "cat" and second.startswith("cat-") and len(second) == 10
    one, two = store.state(db, first), store.state(db, second)
    assert (one["model"], one["look"], one["title"]) == (red["id"], "橘色的虎斑猫", "一只橘猫来到了花园")
    assert (two["model"], two["look"], two["title"]) == (grey["id"], "灰色的虎斑猫", "一只灰猫翻过了栅栏")
    assert one["there"]["room"] == two["there"]["room"] == garden["id"] and "opening" not in one
    (x1, z1), (x2, z2) = one["there"]["at"], two["there"]["at"]
    assert ((x1 - x2) ** 2 + (z1 - z2) ** 2) ** 0.5 > cat.APART  # not on top of each other
    drawn = happenings.drawn_all(db, clock())
    assert [(d["id"], d["v"]) for d in drawn] == [(first, red["id"]), (second, grey["id"])]
    house.wander(a["id"], "stand", garden["id"])
    told = happenings.told(db, house, a["id"], clock())
    assert sum(line.startswith("[花园里]") for line in told) == 2  # she sees both
    assert "".join(told).count("还没人看清它长什么样") == 2 and "虎斑" not in "".join(told)  # (lively.md, 107)
    view = happenings.view(db, house, clock())
    assert [g["id"] for g in view["groups"]] == ["animal", "weather"]
    kinds = [(k["id"], k["group"]) for k in view["kinds"]]
    assert kinds == [("cat", "animal"), ("rain", "weather"), ("snow", "weather")]
    cards = {c["id"]: c for c in view["happenings"]}
    assert [c["group"] for c in view["happenings"]] == ["animal", "animal", "weather", "weather"]
    assert cards[second]["title"] == "一只灰猫翻过了栅栏" and cards[second]["kind"] == "cat" and cards[second]["shows"]
    assert {row["group"] for row in view["log"]} == {"animal"}
    happenings.add(db, house, "rain", clock(), minutes=30)
    assert happenings.view(db, house, clock())["log"][0]["group"] == "weather"
    # One of them sent away: the other is untouched; the next one let come takes the first free id.
    happenings.dismiss(db, house, clock(), cid=first)
    assert store.cats(db) == [second] and store.state(db, second)["visits"] == 1
    happenings.add(db, house, "cat", clock() + 60, model=red["id"])
    assert store.cats(db) == [first, second] and store.state(db, first)["visits"] == 1  # a new cat in the old place


def test_the_words_a_cat_comes_with_by_default_are_by_what_its_model_is_called():
    assert happenings.default_title({"name": "橘猫"}) == "一只橘猫来到了花园"
    assert happenings.default_title({"name": "一只三花.glb"}) == "一只三花来到了花园"
    assert happenings.default_title({"name": "cat_red.glb"}) == "一只猫来到了花园"
    assert happenings.default_title(None) == "一只猫来到了花园"


def test_she_says_which_cat_she_goes_to_and_without_saying_goes_to_the_one_in_her_room(home):
    db, house, life, a, clock, eyes, garden, data_dir = home
    red, grey = models(db, data_dir)
    happenings.add(db, house, "cat", clock(), model=red["id"])
    happenings.add(db, house, "cat", clock(), model=grey["id"])
    first, second = store.cats(db)
    happenings.lives(db, house, True, clock(), cid=second)  # the grey one lives here: in the living room
    assert store.state(db, second)["there"]["room"] == "living"
    menu = cat.line(db, members.get(db, a["id"]))
    assert menu.startswith('去看看猫：不止一只。JSON 里加上 "cat": 那只猫的编号（引号里的）。')
    assert f"「{second}」去客厅看看那只猫" in menu
    eyes.does = {"do": "pet", "text": "摸了摸", "name": "", "share": "", "felt": ""}
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去看看猫"))
    assert done["status"] == "done" and done["summary"].startswith("去客厅看了")  # the one in her room
    assert store.state(db, second)["bond"][a["id"]] and "bond" not in store.state(db, first)
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去看看猫", details={"cat": first}))
    assert done["status"] == "done" and done["summary"].startswith("去花园看了")
    assert eyes.shots[-1] == (garden["id"], first)  # the camera on that cat
    assert store.state(db, first)["bond"][a["id"]]


def test_the_cats_actions_are_kept_apart_and_a_model_without_some_has_them_from_there(home):
    db, _, _, _, _, _, _, data_dir = home
    bare = catmodels.add(db, data_dir, glb(clips=("sit_idle",)), "灰猫")
    assert catmodels.resolved(db, bare) == {"sit": "sit_idle"}
    with pytest.raises(avatars.BadModel, match="这个文件里没有动作"):
        catmodels.add_actions(db, data_dir, glb(), "nothing.glb")
    batch = catmodels.add_actions(db, data_dir, glb(clips=("walk", "eat", "sit_idle", "hunt")), "猫的动作.glb")
    assert catmodels.add_actions(db, data_dir, glb(clips=("walk", "eat", "sit_idle", "hunt")), "again.glb") == batch
    assert catmodels.actions_path(data_dir, batch["id"]).is_file()
    assert catmodels.resolved(db, bare) == {"sit": "sit_idle", "eat": "eat", "walk": "walk"}  # its own sit first
    assert catmodels.for_page(db, bare) == {
        "id": bare["id"], "clips": {"sit": "sit_idle", "eat": "eat", "walk": "walk"}, "actions": [batch["id"]]
    }  # fmt: skip
    assert catmodels.view(db)[0]["does"] == ["坐", "吃", "走"]
    listed = {"id": batch["id"], "name": "猫的动作.glb", "count": 4, "does": ["坐", "吃", "走"],
              "clips": ["walk", "eat", "sit_idle", "hunt"]}  # fmt: skip
    assert catmodels.actions_view(db) == [listed]
    full = catmodels.add(db, data_dir, glb(clips=("sit_idle", "walk", "eat")), "橘猫")
    assert catmodels.for_page(db, full)["actions"] == []  # it has them all itself
    assert catmodels.change(db, bare["id"], {"name": "  小灰  ", "look": "灰色的"})["name"] == "小灰"
    assert catmodels.change(db, bare["id"], {"name": "   "})["name"] == "小灰"  # a name cannot be taken away
    catmodels.remove_actions(db, data_dir, batch["id"])
    assert catmodels.actions(db) == [] and catmodels.resolved(db, bare) == {"sit": "sit_idle"}
    with pytest.raises(catmodels.BadCat, match="没有这批动作"):
        catmodels.remove_actions(db, data_dir, batch["id"])


def test_the_owners_page_has_each_cat_by_its_id_and_the_cats_actions(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    plugins.switch(db, "happenings", True)
    client.post("/api/house/rooms", json={"purpose": "garden", "unnamed": True, "size": [8, 6], "at": [40, 0]})
    red = client.post("/api/happenings/cats?name=橘猫", content=glb(clips=("sit_idle",))).json()["added"]
    first = client.post("/api/happenings", json={"kind": "cat", "model": red}).json()
    second = client.post("/api/happenings", json={"kind": "cat", "model": red, "text": "又一只"}).json()
    one, two = first["added"], second["added"]
    assert one == "cat" and two.startswith("cat-") and [c["id"] for c in second["cats"]] == [one, two]
    assert [c["id"] for c in client.get("/api/house").json()["cats"]] == [one, two]  # the house draws both
    looked = client.post(f"/api/happenings/{two}/look", json={"look": "灰扑扑的"}).json()
    assert next(c for c in looked["happenings"] if c["id"] == two)["look"] == "灰扑扑的"
    assert client.post(f"/api/happenings/{two}/model", json={"model": ""}).json()["cats"][0]["id"] == one
    assert client.post(f"/api/happenings/{two}/lives", json={"on": True}).status_code == 200
    assert client.post("/api/happenings/cat-nosuch/look", json={"look": "x"}).status_code == 404
    assert client.post("/api/happenings/rain/look", json={"look": "x"}).status_code == 404  # rain is not a cat
    gone = client.delete(f"/api/happenings/{two}").json()
    assert [c["id"] for c in gone["happenings"] if c["group"] == "animal"] == [one]
    assert client.patch(f"/api/happenings/cats/{red}", json={"name": "大橘"}).json()["models"][0]["name"] == "大橘"
    batch = client.post("/api/happenings/cat-actions?name=动作", content=glb(clips=("walk",))).json()
    assert batch["actions"] == [{"id": batch["added"], "name": "动作", "count": 1, "does": ["走"], "clips": ["walk"]}]
    assert client.get(f"/api/happenings/cat-actions/{batch['added']}/file").content[:4] == b"glTF"
    assert client.post("/api/happenings/cat-actions?name=x", content=glb()).status_code == 400
    assert client.delete(f"/api/happenings/cat-actions/{batch['added']}").json()["actions"] == []
    assert client.delete(f"/api/happenings/cat-actions/{batch['added']}").status_code == 404
    db.close()


def test_the_hidden_camera_may_fetch_the_cats_actions_too(tmp_path):
    photos.start(tmp_path, 8790)
    key = photos.key(tmp_path)
    assert photos.may(tmp_path, key, "GET", "/api/happenings/cat-actions/0123456789/file")
    assert not photos.may(tmp_path, key, "DELETE", "/api/happenings/cat-actions/0123456789")


def test_two_that_look_the_same_are_told_apart_by_name_and_where_they_are(home):
    db, house, _, a, clock, _, garden, data_dir = home
    red, grey = models(db, data_dir)
    happenings.add(db, house, "cat", clock(), model=red["id"])
    happenings.add(db, house, "cat", clock(), model=red["id"])  # the same model again (lively.md, 99)
    happenings.add(db, house, "cat", clock(), model=grey["id"])
    first, second, third = store.cats(db)
    for cid, name in ((first, "缺月"), (second, "橘团"), (third, "灰灰")):
        st = store.state(db, cid)
        st["name"] = name
        st.setdefault("known", {})[a["id"]] = clock()
        store.keep(db, cid, st)
    (line,) = cat.alike(db, house, a["id"])
    assert line.startswith("[长得一样的猫] 缺月和橘团长得一模一样，光看分不出来，不是一只猫两个名字。")
    assert "缺月在花园" in line and "橘团在花园" in line and "灰灰" not in line
    assert happenings.told(db, house, a["id"], clock())[0] == line  # said first, where she hears of them
    assert cat.alike(db, house, "m-nobody") == []  # one who knows neither is not told

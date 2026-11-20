"""Plants the owner makes from models in the folder: a model for each stage of growing (lively.md, 40)."""

import asyncio
import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import connections, homeclock, library, members, memory, owner, plugins, things
from nookling.app import create_app
from nookling.db import Database
from nookling.plugins import plants
from nookling.plugins.plants import own

DAY = 86400.0
T0 = 1_800_000_000.0


def glb(lo, hi, skin=False):
    g = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [{"min": list(lo), "max": list(hi), "count": 8, "type": "VEC3", "componentType": 5126}],
    }
    if skin:
        g["skins"] = [{"joints": [0]}]
    body = json.dumps(g).encode()
    body += b" " * (-len(body) % 4)
    return struct.pack("<III", 0x46546C67, 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body


class Life:
    def __init__(self, db, house):
        self.db, self.house, self.told = db, house, []

    def tell(self, event):
        self.told.append(event)

    def _doing(self, mid, text):
        pass

    def _remember(self, mid, text, source, felt=""):
        memory.add(
            self.db, mid, "experience", text, scope="private", source=source, felt=felt or "", now=things.clock()
        )


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = {"now": T0}
    monkeypatch.setattr(things, "clock", lambda: clock["now"])
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "plants", True)
    farm = library.root(tmp_path) / "Garden"
    farm.mkdir()
    for i, tall in enumerate((0.1, 0.3, 0.6, 0.9)):
        (farm / f"Tomato {i}.glb").write_bytes(glb((-0.2, 0, -0.2), (0.2, tall, 0.2)))
    (farm / "Tomato Fruit.glb").write_bytes(glb((-0.1, 0, -0.1), (0.1, 0.1, 0.1)))
    (farm / "Corn_1.glb").write_bytes(glb((-0.1, 0, -0.1), (0.1, 0.5, 0.1)))
    (farm / "Corn_2.glb").write_bytes(glb((-0.1, 0, -0.1), (0.1, 1.2, 0.1)))
    (farm / "Gnome.glb").write_bytes(glb((-0.2, 0, -0.2), (0.2, 0.9, 0.2)))
    (farm / "Walker 1.glb").write_bytes(glb((-0.2, 0, -0.2), (0.2, 1.5, 0.2), skin=True))
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    yield db, app.state.house, a, c, clock
    db.close()


def tomato(c, **more):
    seen = c.get("/api/plants/own").json()
    group = next(g for g in seen["groups"] if g["name"] == "Tomato")
    body = {
        "name": "番茄",
        "stages": group["stages"],
        "days": [1, 2, 3],
        "thirst": 2,
        "lasts": 5,
        "grown": "结果了",
        **more,
    }
    return c.post("/api/plants/own", json=body)


def test_models_named_alike_with_a_number_are_offered_as_one_plant(home):
    db, house, a, c, clock = home
    seen = c.get("/api/plants/own").json()
    assert seen["plants"] == [] and seen["limits"]["stages"] == [2, 6]
    groups = {g["name"]: g for g in seen["groups"]}
    assert set(groups) == {"Tomato", "Corn"}  # the fruit is not a stage, a lone model is no group, a figure no plant
    by = {m["id"]: m["name"] for m in c.get("/api/library").json()["models"]}
    assert [by[i] for i in groups["Tomato"]["stages"]] == ["Tomato 0", "Tomato 1", "Tomato 2", "Tomato 3"]
    assert [by[i] for i in groups["Corn"]["stages"]] == ["Corn 1", "Corn 2"] and groups["Corn"]["folder"] == "Garden"


def test_the_owner_makes_changes_and_removes_a_plant(home):
    db, house, a, c, clock = home
    r = tomato(c)
    assert r.status_code == 200, r.text
    (made,) = r.json()["plants"]
    assert (made["name"], made["days"], made["thirst"], made["lasts"], made["grown"]) == (
        "番茄",
        [1, 2, 3],
        2,
        5,
        "结果了",
    )
    assert [m["name"] for m in made["models"]] == ["Tomato 0", "Tomato 1", "Tomato 2", "Tomato 3"]
    assert made["about"] == "约 6 天结果了，2 天浇一次" and made["missing"] == []
    # Not told how big: sized to the pot. The tallest stage is 0.9 m of model, and 1.3 m is as tall as it may be.
    assert made["size"] == 1.44 and made["models"][0]["scale"] == 1.44
    assert tomato(c, size=0.5).json()["plants"][0]["models"][0]["scale"] == 0.5  # the same name: changed, not a second
    ids = c.get("/api/plants/own").json()["groups"][0]["stages"]
    library_ids = {m["name"]: m["id"] for m in c.get("/api/library").json()["models"]}
    for body, why in (
        ({"name": "", "stages": ids, "days": [1]}, "起个名字"),
        ({"name": "向日葵", "stages": ids, "days": [1]}, "本来就有"),
        ({"name": "豆", "stages": ids[:1], "days": []}, "2 到 6 个模型"),
        ({"name": "豆", "stages": [*ids, "nothing"], "days": [1, 1]}, "找不到"),
        ({"name": "豆", "stages": [ids[0], library_ids["Walker 1"]], "days": [1]}, "带骨骼的人物"),
        ({"name": "豆", "stages": ids, "days": []}, "长几天"),
        ({"name": "豆", "stages": ids, "days": [0]}, "0.25 到 30"),
        ({"name": "豆", "stages": ids, "days": [1], "thirst": 100}, "几天浇一次"),
    ):
        r = c.post("/api/plants/own", json=body)
        assert r.status_code == 400 and why in r.json()["detail"], (body, r.text)
    assert [p["name"] for p in c.get("/api/plants/own").json()["plants"]] == ["番茄"]
    # A model taken out of the folder: the plant is kept, and the page is told what it is missing.
    (library.root(db.path.parent) / "Garden" / "Tomato 2.glb").unlink()
    assert c.get("/api/plants/own").json()["plants"][0]["missing"] == ["Tomato 2"]
    assert c.delete("/api/plants/own", params={"name": "番茄"}).json()["plants"] == []


def test_it_grows_stage_by_stage_each_with_its_own_model(home):
    db, house, a, c, clock = home
    tomato(c)
    made = own.as_planted(own.get(db, "番茄"))
    s = plants.planted("番茄", T0, "m-a", made)
    models = [m["path"] for m in made["models"]]

    def at(days, state=None):
        st = state or s
        return plants.look(st, T0 + days * DAY), plants.say(st, T0 + days * DAY)

    look, said = at(0)
    assert (look["model"]["path"], look["icon"], look["scale"], said) == (
        models[0],
        "🌰",
        1.0,
        "番茄，刚种下，今天浇过水",
    )
    grown = plants.grow(s, T0, T0 + 1.5 * DAY)  # a day and a half with water: the second stage
    look, said = at(1.5, grown)
    assert look["model"]["path"] == models[1] and said.startswith("番茄，冒头了")
    # Watered on the way: after six days of growing it is full grown, and says so in the owner's word.
    state, t = s, T0
    for _ in range(7):
        state = plants.grow(state, t, t + DAY)
        t += DAY
        state = plants.watered(state, t, "m-a")
    c7 = plants.condition(state, t)
    assert c7["stage"] == 3 and state["bloomed"] == pytest.approx(T0 + 6 * DAY)
    assert plants.look(state, t)["model"]["path"] == models[3] and plants.look(state, t)["icon"] == "🪴"
    assert plants.say(state, t).startswith("番茄，结果了")
    over = plants.condition(state, T0 + 12 * DAY)
    assert over["over"] and plants.plantable(state, T0 + 12 * DAY)
    assert (
        plants.say(state, T0 + 12 * DAY) == "番茄，过季了，可以重新种"
        and plants.look(state, T0 + 12 * DAY)["icon"] == "🍂"
    )
    # Left dry it stops, wilts and dies, like any plant.
    assert plants.condition(s, T0 + 3.5 * DAY)["wilted"] and plants.look(s, T0 + 3.5 * DAY)["scale"] == 0.85
    dry = plants.grow(s, T0, T0 + 6 * DAY)  # it grew the two days its one watering lasted
    assert plants.condition(dry, T0 + 6 * DAY)["dead"] and plants.look(dry, T0 + 6 * DAY)["model"]["path"] == models[1]
    # The flowers that came with the home are as they were: no model, only a size.
    rose = plants.planted("月季", T0, "m-a")
    assert "own" not in rose and "model" not in plants.look(rose, T0 + DAY)
    assert plants.look({}, T0) == {"icon": "", "scale": 1.0, "bare": True}


def test_she_plants_it_in_a_bed_and_the_page_is_given_the_model(home):
    db, house, a, c, clock = home
    tomato(c)
    garden = house.add_room("", [16, 17], at=[max(r["at"][0] + r["size"][0] for r in house.rooms) + 1, 0])
    house.dress_room(garden["id"], {"purpose": "garden"})
    bed = house.put("base/flower-bed", garden["id"])
    pot = house.put("base/clay-pot", "living")
    things.sync(db, house)
    by_piece = {t["piece"]: t for t in things.all_(db)}
    old = next(t for t in things.all_(db) if t["piece"] not in (bed["id"], pot["id"]) and t["kind"] == "plant")
    line = plants.PLUGIN.activities["plant"].line(db, a)
    assert "还有家里自己的：番茄（约 6 天结果了，2 天浇一次）" in line and "只能种在花坛、陶花盆里" in line
    assert f"[{by_piece[bed['id']]['id']}] 花园的花坛" in line and f"[{by_piece[pot['id']]['id']}] 客厅的陶花盆" in line
    # Empty, the bed is bare earth to the page, without a sign.
    view = things.view(db, house)
    assert view[bed["id"]]["bare"] is True and view[bed["id"]]["icon"] == ""
    life = Life(db, house)
    run = plants.PLUGIN.activities["plant"].run
    with pytest.raises(ValueError, match="要种在花坛、陶花盆里"):  # the old pot is one model: it cannot change
        asyncio.run(run(life, a, {"thing": old["id"], "species": "番茄"}))
    summary, _ = asyncio.run(run(life, a, {"thing": by_piece[bed["id"]]["id"], "species": "番茄", "name": "小红"}))
    assert summary == "在花园种了一盆番茄《小红》"
    seen = things.view(db, house)[bed["id"]]
    assert seen["model"]["path"] == "Garden/Tomato 0.glb" and seen["icon"] == "🌰" and "bare" not in seen
    assert seen["say"].startswith("番茄，刚种下")
    # The owner changes the plant afterwards: the one in the bed goes on as it was planted.
    tomato(c, days=[9, 9, 9])
    clock["now"] += 1.5 * DAY
    assert things.view(db, house)[bed["id"]]["model"]["path"] == "Garden/Tomato 1.glb"
    c.delete("/api/plants/own", params={"name": "番茄"})
    assert "番茄" not in plants.PLUGIN.activities["plant"].line(db, a)
    assert things.view(db, house)[bed["id"]]["model"]["path"] == "Garden/Tomato 1.glb"
    # One of the home's own flowers goes into the clay pot like into any pot.
    asyncio.run(run(life, a, {"thing": by_piece[pot["id"]]["id"], "species": "薄荷"}))
    assert "model" not in things.view(db, house)[pot["id"]]


def test_the_page_makes_plants_and_draws_them():
    web = Path(nookling.__file__).parent / "web"
    page, view = (web / "models.js").read_text(encoding="utf-8"), (web / "house3d.js").read_text(encoding="utf-8")
    assert "/api/plants/own" in page and "plant.make" in page and ".catch(() => null)" in page
    assert "dressPlant" in view and "t?.bare" in view and "libraryModel" in view
    for lang in ("zh", "en"):
        words = json.loads((web / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        assert words["plant.make"] and words["plant.note_first"] and words["kind.base/clay-pot"], lang
        assert words["models.tab.plants"] and words["library.tag_add"] and words["plant.per_row"], lang
    # Plants have a tab of their own, as cards; tags are put on in the library.
    assert "plantsList" in page and "plantEditor" in page and "/api/library/tags" in page and "notes:" in page
    # Making one is three columns: tags to tick, the models with any of them, and its stages (2026-11-12).
    assert "mp-pe-tag-side" in page and "pickTags" in page and "plant.saving" in page and "plant.groups" not in page


def test_the_last_model_may_be_how_it_looks_withered(home):
    db, house, a, c, clock = home
    made = tomato(c, days=[1, 2], withered=True).json()["plants"][0]
    assert [m["name"] for m in made["models"]] == ["Tomato 0", "Tomato 1", "Tomato 2"]
    assert made["withered"]["name"] == "Tomato 3" and made["about"] == "约 3 天结果了，2 天浇一次"
    s = plants.planted("番茄", T0, "m-a", own.as_planted(own.get(db, "番茄")))
    dry = plants.grow(s, T0, T0 + 6 * DAY)
    dead = plants.look(dry, T0 + 6 * DAY)
    assert (
        plants.condition(dry, T0 + 6 * DAY)["dead"]
        and dead["model"]["path"] == "Garden/Tomato 3.glb"
        and dead["scale"] == 1.0
    )
    state, t = s, T0
    for _ in range(4):
        state = plants.watered(plants.grow(state, t, t + DAY), t + DAY, "m-a")
        t += DAY
    assert plants.look(state, t)["model"]["path"] == "Garden/Tomato 2.glb"  # full grown: the last stage of growing
    assert plants.look(state, T0 + 20 * DAY)["model"]["path"] == "Garden/Tomato 3.glb"  # over: withered
    assert (
        "还要至少两个生长阶段"
        in tomato(
            c,
            stages=made and [m for m in c.get("/api/plants/own").json()["groups"][0]["stages"][:2]],
            days=[],
            withered=True,
        ).json()["detail"]
    )
    assert "长几天" in tomato(c, days=[1, 2, 3], withered=True).json()["detail"]
    (library.root(db.path.parent) / "Garden" / "Tomato 3.glb").unlink()
    assert c.get("/api/plants/own").json()["plants"][0]["missing"] == ["Tomato 3"]


# ---- tags on the library's models, and a line for each stage (lively.md, 43) ----


def test_the_owner_tags_models_and_finds_them_by_tag(home):
    db, house, a, c, clock = home
    seen = c.get("/api/library").json()
    assert seen["tags"] == [] and "植物" in seen["suggested"] and all(m["tags"] == [] for m in seen["models"])
    ids = {m["name"]: m["id"] for m in seen["models"]}
    # A whole folder at once, then one taken off one model, and another on two.
    seen = c.put("/api/library/tags", json={"folder": "Garden", "add": ["植物"]}).json()
    assert {x["name"]: x["n"] for x in seen["tags"]} == {"植物": 9}
    seen = c.put("/api/library/tags", json={"ids": [ids["Gnome"]], "remove": ["植物"]}).json()
    both = [ids["Gnome"], ids["Walker 1"]]
    seen = c.put("/api/library/tags", json={"ids": both, "add": [" 装  饰 ", "装 饰"]}).json()
    tags = {m["name"]: m["tags"] for m in seen["models"]}
    assert tags["Gnome"] == ["装 饰"] and tags["Walker 1"] == ["植物", "装 饰"] and tags["Tomato 0"] == ["植物"]
    assert seen["tags"] == [{"name": "植物", "n": 8}, {"name": "装 饰", "n": 2}]  # the most used first
    # The files are not touched: the tags are the home's own note, by path, and stay when the model is away.
    kept = json.loads(db.one("SELECT value FROM home WHERE key = 'model_tags'")["value"])
    assert kept["Garden/Gnome.glb"] == ["装 饰"]
    for body, why in (
        ({"ids": [ids["Gnome"]], "add": ["  "]}, "要写一个标签"),
        ({"ids": ["nothing"], "add": ["植物"]}, "没有选中模型"),
        ({"ids": [ids["Gnome"]], "add": [f"t{i}" for i in range(12)]}, "最多 12 个"),
    ):
        r = c.put("/api/library/tags", json=body)
        assert r.status_code == 400 and why in r.json()["detail"], (body, r.text)
    assert library.tag_word("一个很长很长的标签名字") == "一个很长很长的标"  # eight at most
    seen = c.put("/api/library/tags", json={"ids": [ids["Gnome"]], "remove": ["装 饰"]}).json()
    assert next(m for m in seen["models"] if m["name"] == "Gnome")["tags"] == []


def test_each_stage_says_what_the_owner_wrote(home):
    db, house, a, c, clock = home
    notes = ["种下了一张凳子", "凳子腿发芽了？", "", "长出了一张沙发！"]
    made = tomato(c, notes=notes).json()["plants"][0]
    assert made["notes"] == notes and made["withered_note"] == ""
    assert made["about"] == "「种下了一张凳子」，约 6 天结果了，2 天浇一次"
    s = plants.planted("番茄", T0, "m-a", own.as_planted(own.get(db, "番茄")))
    assert plants.say(s, T0) == "番茄，种下了一张凳子，今天浇过水"
    assert plants.say(plants.grow(s, T0, T0 + 1.5 * DAY), T0 + 1.5 * DAY).startswith("番茄，凳子腿发芽了？")
    state, t = s, T0
    for _ in range(4):
        state = plants.watered(plants.grow(state, t, t + DAY), t + DAY, "m-a")
        t += DAY
    # Nothing written for this one: the home's word.
    assert plants.condition(state, t)["stage"] == 2 and plants.say(state, t).startswith("番茄，快长成了")
    for _ in range(3):
        state = plants.watered(plants.grow(state, t, t + DAY), t + DAY, "m-a")
        t += DAY
    assert plants.say(state, t).startswith("番茄，长出了一张沙发！")
    # She hears it in her own things too, and in what can be planted.
    line = plants.PLUGIN.activities["plant"].line
    garden = house.add_room("", [16, 17], at=[max(r["at"][0] + r["size"][0] for r in house.rooms) + 1, 0])
    house.dress_room(garden["id"], {"purpose": "garden"})
    house.put("base/flower-bed", garden["id"])
    things.sync(db, house)
    assert "番茄（「种下了一张凳子」，约 6 天结果了" in line(db, a)
    # The withered look has a line of its own: said when it has died or is over. Too long is cut.
    long = "沙发散架了" + "啊" * 60
    made = tomato(c, days=[1, 2], withered=True, notes=["凳子", "", "沙发", long]).json()["plants"][0]
    assert made["notes"] == ["凳子", "", "沙发"] and made["withered_note"] == long[:40]
    s = plants.planted("番茄", T0, "m-a", own.as_planted(own.get(db, "番茄")))
    dry = plants.grow(s, T0, T0 + 6 * DAY)
    assert plants.say(dry, T0 + 6 * DAY).startswith("番茄，太久没浇水，枯死了：沙发散架了啊")
    # One planted before lines could be written goes on with the home's words.
    old = {k: v for k, v in own.as_planted(own.get(db, "番茄")).items() if k not in ("notes", "withered_note")}
    assert plants.say(plants.planted("番茄", T0, "m-a", old), T0) == "番茄，刚种下，今天浇过水"


def test_numbered_models_differing_only_in_case_are_one_plant(tmp_path):
    rows = [
        {"id": "a", "name": "Pumpkin 0", "folder": "G", "figure": False},
        {"id": "b", "name": "PumpKin 1", "folder": "G", "figure": False},
        {"id": "c", "name": "PumpKin 2", "folder": "G", "figure": False},
        {"id": "d", "name": "Bean 1", "folder": "G", "figure": False},
        {"id": "e", "name": "Bean_1", "folder": "G", "figure": False},  # two of one number: not sure, not offered
    ]
    assert own.groups(rows) == [{"folder": "G", "name": "PumpKin", "stages": ["a", "b", "c"]}]

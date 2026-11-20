"""Engines (plug-points.md, 5): a step the home does its own way, done another way when the owner picks a
plugin's engine; and the home's own way again whenever that one fails."""

import asyncio
import json
import random

import pytest
from test_telegram import CONTROLLER, GROUP, OSAKA_BOT, bridge_for, home, tg  # noqa: F401 - fixtures

from nookling import connections, engines, gateway, members, memory, owner, plugins, reading
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import Engine, Plugin, drawing
from nookling.plugins.drawing import codex

PNG = b"\x89PNG\r\n\x1a\n" + b"picture"


class Calls:
    """What the test plugin's engines were asked, and how they answer."""

    def __init__(self, tmp_path):
        self.tmp_path, self.seen, self.fail = tmp_path, [], set()

    def recall(self, db, member_id, about, rows):
        self.seen.append(("recall", member_id, about, [m["id"] for m in rows]))
        if "recall" in self.fail:
            return [999999]  # not one of hers
        return [m["id"] for m in sorted(rows, key=lambda m: m["id"])][:2]  # the oldest two

    async def brush(self, db, prompt, *, member, by_owner):
        self.seen.append(("brush", prompt, member))
        if "brush" in self.fail:
            raise RuntimeError("画笔坏了")
        picture = self.tmp_path / "engine.png"
        picture.write_bytes(PNG)
        return picture

    async def read(self, url):
        self.seen.append(("read", url))
        return {"title": "它读的", "text": "短" if "read" in self.fail else "它读到的正文。" * 20}

    async def look(self, db, image, prompt, *, member):
        self.seen.append(("look", image.name, member))
        return "" if "look" in self.fail else "  一只   橘猫  "


@pytest.fixture
def calls(tmp_path):
    c = Calls(tmp_path)
    plugins._outside["aids"] = Plugin(
        name="aids", title="帮手引擎", about="测试用",
        engines={
            "oldest": Engine("recall", "先想起最早的", "最早记下的两条", c.recall),
            "paint": Engine("brush", "另一支画笔", "画一张", c.brush, where="会上传到 paint.test"),
            "reader": Engine("read", "另一个读网页的", "读", c.read),
            "eyes": Engine("look", "另一双眼睛", "看", c.look),
        },
    )  # fmt: skip
    told = []
    engines.tell, engines._told = told.append, {}
    c.told = told
    yield c
    plugins._outside.pop("aids", None)
    engines.tell = None


@pytest.fixture
def db(tmp_path, calls):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    plugins.switch(d, "aids", True)
    yield d
    d.close()


def test_each_kind_has_the_homes_own_way_and_what_plugins_bring(db):
    kinds = {k["kind"]: k for k in engines.view(db)}
    assert list(kinds) == ["recall", "brush", "read", "look"]
    assert all(k["chosen"] == "home" for k in kinds.values())
    assert [o["id"] for o in kinds["brush"]["options"]] == ["home", "paint"]
    assert (
        kinds["brush"]["options"][1]["where"] == "会上传到 paint.test"
        and kinds["brush"]["options"][1]["plugin"] == "帮手引擎"
    )
    # stays on this computer or not, as a flag the page colours by (本机 / local / this computer)
    assert kinds["recall"]["options"][0]["local"] and not kinds["brush"]["options"][1]["local"]
    assert engines.is_local("Local (127.0.0.1)") and engines.is_local("this computer") and not engines.is_local("")
    for kind, eid in (("recall", "paint"), ("smell", "home"), ("read", "nothing")):
        with pytest.raises(ValueError):
            engines.choose(db, kind, eid)  # a brush can't recall, and so on
    engines.choose(db, "recall", "oldest")
    assert engines.current(db, "recall")[0] == "oldest"
    plugins.switch(db, "aids", False)  # its plugin off: the home's own way, and the page says why
    kinds = {k["kind"]: k for k in engines.view(db)}
    assert engines.current(db, "recall") == ("home", None) and kinds["recall"]["picked_gone"]


def test_a_recall_engine_picks_from_what_she_may_remember(db, calls):
    a = members.add(db, {"name": "大阪"})
    b = members.add(db, {"name": "阿紫"})
    old = memory.add(db, a["id"], "knowledge", "主人喜欢爬山", now=1000)
    memory.add(db, a["id"], "experience", "和主人聊了周末去哪", now=2000)
    memory.add(db, b["id"], "experience", "阿紫自己的事，大阪不知道", now=500)  # private to 阿紫
    pinned = memory.add(db, a["id"], "knowledge", "主人的生日是三月", now=3000, pinned=True)
    mine = [m["text"] for m in memory.recall(db, a["id"], "周末去哪玩", names=["大阪"])]
    assert "和主人聊了周末去哪" in mine and "主人喜欢爬山" not in mine  # the home's own way: words in common
    engines.choose(db, "recall", "oldest")
    picked = asyncio.run(memory.remember(db, a["id"], "周末去哪玩", names=["大阪"]))
    assert [m["id"] for m in picked][:2] == [pinned["id"], old["id"]]  # always-remembered first, then its picks
    (_, who, about, given), *_ = calls.seen
    assert who == a["id"] and about == "周末去哪玩" and "阿紫自己的事" not in json.dumps(given)
    assert all(db.one("SELECT member FROM memories WHERE id = ?", (i,))["member"] == a["id"] for i in given)
    calls.fail.add("recall")  # hands back an id that isn't hers: the home's own way, and the owner told once
    for _ in range(2):
        again = [m["text"] for m in asyncio.run(memory.remember(db, a["id"], "周末去哪玩", names=["大阪"]))]
    assert again == mine
    assert engines.troubles(db)["recall"]["engine"] == "oldest" and len(calls.told) == 1
    assert "「想起来」用的引擎出错了" in calls.told[0]


def test_a_brush_engine_draws_without_codex_and_codex_steps_in_when_it_fails(db, calls, monkeypatch, tmp_path):
    zi = members.add(db, {"name": "阿紫"})
    plugins.switch(db, "drawing", True)
    drawing.Settings.change(db, {"members": [zi["id"]]})
    assert not drawing.can_draw(db, zi["id"])  # no Codex connection, no brush
    engines.choose(db, "brush", "paint")
    assert drawing.can_draw(db, zi["id"]) and "[画:" in drawing.Chat.prompt(db, members.get(db, zi["id"]))
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        return "[PASS]"

    life = Life(db, house, Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001)), ask=ask)
    asked = {"label": "猫", "description": "一只猫", "in_chat": True, "asked_by": "owner"}
    done = asyncio.run(life.do(members.get(db, zi["id"]), "draw", trigger="群里有人请她", details=asked))
    assert done["status"] == "done" and calls.seen[0][0] == "brush" and "一只猫" in calls.seen[0][1]
    assert (db.path.parent / "images" / db.one("SELECT file FROM drawings")["file"]).read_bytes() == PNG
    # It fails: Codex draws it, if there is a Codex brush.
    plugins.switch(db, "cli", True)
    connections.add(db, {"name": "cx", "kind": "codex_cli", "model": ""})
    by_codex = []

    async def codex_draw(db_, conn, prompt, *, member, by_owner):
        by_codex.append(prompt)
        (tmp_path / "codex.png").write_bytes(PNG)
        return tmp_path / "codex.png"

    monkeypatch.setattr(codex, "draw", codex_draw)
    calls.fail.add("brush")
    done = asyncio.run(life.do(members.get(db, zi["id"]), "draw", trigger="群里有人请她", details=asked))
    assert done["status"] == "done" and len(by_codex) == 1 and engines.troubles(db)["brush"]["error"] == "画笔坏了"


def test_a_reading_engine_reads_her_page_and_a_thin_one_is_read_the_homes_way(db, calls, monkeypatch):
    house = House(db, rng=random.Random(1))

    async def ask(member, system, prompt):
        return "{}"

    life = Life(db, house, Conversation(db, ask=ask), ask=ask)

    async def ours(url):
        return {"url": url, "title": "家里读的", "text": "家里读到的正文。" * 20, "read": "全文"}

    monkeypatch.setattr(reading, "read", ours)
    assert asyncio.run(life.read_article("https://a.test/x"))["title"] == "家里读的"
    engines.choose(db, "read", "reader")
    got = asyncio.run(life.read_article("https://a.test/x"))
    assert (got["title"], got["url"], got["read"]) == ("它读的", "https://a.test/x", "全文")
    calls.fail.add("read")
    assert asyncio.run(life.read_article("https://a.test/x"))["title"] == "家里读的"


def test_a_look_engine_sees_the_owners_picture(home, tg, calls, monkeypatch, tmp_path):  # noqa: F811
    h, osaka, _ = home
    plugins.switch(h.db, "aids", True)
    b = bridge_for(h, osaka)
    picture = tmp_path / "cat.jpg"
    picture.write_bytes(b"\xff\xd8 a picture")

    async def own_eyes(db, conn, image, prompt, *, by_owner=True, member=None):
        return gateway.Answer("家里人看到一只猫", "m")

    monkeypatch.setattr(gateway, "look", own_eyes)
    engines.choose(h.db, "look", "eyes")
    assert asyncio.run(b._look(picture, "看我家猫")) == "一只 橘猫"
    assert calls.seen[-1] == ("look", "cat.jpg", None)
    calls.fail.add("look")  # says nothing: the family looks
    assert asyncio.run(b._look(picture, "看我家猫")) == "家里人看到一只猫"


def test_the_page_lists_and_picks(db):
    from fastapi.testclient import TestClient

    from nookling.app import create_app

    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    kinds = {k["kind"]: k for k in c.get("/api/engines").json()["kinds"]}
    assert kinds["look"]["options"][1]["id"] == "eyes"
    assert c.put("/api/engines", json={"kind": "look", "engine": "paint"}).status_code == 400
    picked = {k["kind"]: k for k in c.put("/api/engines", json={"kind": "look", "engine": "eyes"}).json()["kinds"]}
    assert picked["look"]["chosen"] == "eyes"


def test_the_example_engine_comes_in_from_the_extensions_folder(db):
    import shutil
    from pathlib import Path

    from nookling import extensions

    example = Path(__file__).parent.parent / "examples" / "engine-recent"
    shutil.copytree(example, extensions.folder(db.path.parent) / "engine-recent")
    plugins.switch(db, "engine_recent", True, trusted=True)
    try:
        a = members.add(db, {"name": "大阪"})
        for i in range(8):
            memory.add(db, a["id"], "experience", f"第{i}件事", now=1000 + i)
        engines.choose(db, "recall", "latest")
        picked = [m["text"] for m in asyncio.run(memory.remember(db, a["id"], "随便聊聊"))]
        assert picked == [f"第{i}件事" for i in range(7, 1, -1)]  # the latest six, whatever is said
    finally:
        plugins.switch(db, "engine_recent", False)
        plugins._outside.pop("engine_recent", None)

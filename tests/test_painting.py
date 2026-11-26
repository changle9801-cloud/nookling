"""画笔: she paints with her own hand, stroke by stroke, in a few passes (lively.md, 129; plugins/drawing/hand.py)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner, plugins, transcript
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import drawing
from nookling.plugins.drawing import hand

PAPER = (0xFB, 0xF8, 0xF1)


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def household(db):
    api = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": api["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": api["id"]})
    plugins.switch(db, "drawing", True)
    return a, b


def test_what_she_writes_is_cleaned_into_strokes():
    s = hand.stroke({"t": "crayon", "c": "red", "p": [[-5, 10], [600, 20], ["x", 3], [30, 40]]})
    assert s == {"t": "pen", "c": "#333333", "p": [0.0, 10.0, 512.0, 20.0, 30.0, 40.0], "w": 4, "o": 1.0}
    s = hand.stroke({"t": "watercolor", "c": "#AbC", "w": 500, "o": 0, "p": [1, 2, 3, 4, 5, 6], "fill": True,
                     "straight": True})  # fmt: skip
    assert (s["c"], s["w"], s["o"], s["fill"], s["straight"]) == ("#aabbcc", 80, 0.05, True, True)
    assert "fill" not in hand.stroke({"t": "brush", "p": [1, 2, 3, 4], "fill": True})  # two points enclose nothing
    assert hand.stroke({"t": "bucket", "c": "#ffffff", "p": [10, 20, 30, 40]}) == {"t": "bucket", "c": "#ffffff",
                                                                                   "p": [10.0, 20.0]}  # fmt: skip
    assert hand.stroke({"t": "pen", "p": []}) is None and hand.stroke("a line") is None
    many = [{"t": "pen", "p": [i, i, i + 1, i + 1]} for i in range(200)]
    assert len(hand.strokes(many)) == hand.STROKES_PER_PASS and len(hand.strokes(many, room=3)) == 3
    assert hand.strokes("strokes") == []


def test_the_sheet_takes_the_strokes_as_a_painter_would_lay_them():
    px = lambda img, x, y: img.getpixel((x * hand.SCALE, y * hand.SCALE))  # noqa: E731
    square = [100, 100, 300, 100, 300, 300, 100, 300]
    red = {"t": "brush", "c": "#ff0000", "o": 1, "p": square, "fill": True}
    img = hand.render([[hand.stroke({**red, "straight": True})]])
    assert px(img, 200, 200) == (255, 0, 0) and px(img, 105, 105) == (255, 0, 0)  # straight: the corners stay
    assert px(img, 50, 50) == PAPER
    rounded = hand.render([[hand.stroke(red)]])
    assert px(rounded, 200, 85) == (255, 0, 0) and px(img, 200, 85) == PAPER  # a curve swells out between them
    wash = hand.render([[hand.stroke({"t": "watercolor", "c": "#0000ff", "p": square, "fill": True})]])
    r, g, b = px(wash, 200, 200)
    assert b > r and r > 100  # see-through: the paper shows under it
    ring = hand.stroke({"t": "pen", "c": "#000000", "w": 4, "p": square, "straight": True, "fill": False})
    ring["p"] += square[:2]
    filled = hand.render([[ring, hand.stroke({"t": "bucket", "c": "#00ff00", "p": [200, 200]})]])
    assert px(filled, 200, 200) == (0, 255, 0) and px(filled, 50, 50) == PAPER  # inside the line only
    rubbed = hand.render(
        [[hand.stroke({**red, "straight": True}), hand.stroke({"t": "eraser", "w": 20, "p": [150, 200, 250, 200]})]]
    )
    assert px(rubbed, 200, 200) == PAPER


def test_a_painting_is_kept_with_how_it_was_painted(tmp_path):
    file = hand.new_file()
    assert hand.FILE.fullmatch(file)
    passes = [{"note": "天空", "strokes": hand.strokes([{"t": "pen", "p": [1, 1, 50, 50]}])}]
    picture = hand.keep(tmp_path, file, passes)
    assert picture.is_file() and picture.read_bytes().startswith(b"\x89PNG")
    assert hand.strokes_of(tmp_path, file)["passes"] == passes
    assert hand.strokes_of(tmp_path, "dr-0123456789.png") is None  # one the Codex brush drew
    assert hand.strokes_of(tmp_path, "../secrets.png") is None


SKY = {"t": "watercolor", "c": "#9cc8e8", "p": [0, 0, 512, 0, 512, 300, 0, 300], "fill": True, "straight": True}
CAT = {"t": "brush", "c": "#e8a33d", "p": [200, 330, 260, 300, 330, 320, 340, 380, 300, 420, 230, 420], "fill": True}
LINE = {"t": "pen", "c": "#3a2a1a", "p": [200, 330, 260, 300, 330, 320]}


def painter(passes):
    """A stand-in model for her: each pass of the painting from ``passes``, in turn; anything else, nothing."""

    async def ask(member, system, prompt):
        if "遍（最多" not in prompt:
            return "{}"
        ask.prompts.append(prompt)
        got = passes[min(len(ask.prompts), len(passes)) - 1]
        return got if isinstance(got, str) else json.dumps(got, ensure_ascii=False)

    ask.prompts = []
    return ask


def at_home(db, ask):
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    told = []
    life = Life(db, house, chat, ask=ask, tell=told.append)
    return life, chat, told


FINISHED = {"note": "勾了轮廓，签了名", "strokes": [LINE], "done": True, "title": "晒太阳的猫",
            "description": "草地上趴着一只橘猫", "text": "橘团中午趴在窗边，想把它画下来。", "share": True,
            "message": "画了橘团"}  # fmt: skip


def test_she_paints_it_pass_by_pass_and_the_pages_watch(db):
    a, b = household(db)
    drawing.Settings.change(db, {"passes": 3})
    ask = painter([
        {"title": "猫", "plan": "草地上一只橘猫，上面是天", "note": "上半铺了天", "strokes": [SKY]},
        {"note": "画了猫的身子", "strokes": [CAT], "done": False},
        FINISHED,
    ])  # fmt: skip
    life, chat, told = at_home(db, ask)

    async def go():
        her = members.get(db, b["id"])
        done = await life.do(her, "paint", trigger="主人让她拿画笔画一张", details={"topic": "橘团"})
        await chat.wait_idle()
        return done

    done = asyncio.run(go())
    assert done["status"] == "done" and done["summary"] == "拿画笔画了一张画「晒太阳的猫」（3 遍），发到了群里"
    first, second, last = ask.prompts
    assert "你决定拿画笔画一张画：橘团" in first and "这是第 1 遍（最多 3 遍）" in first and '"fill": true' in first
    assert "你想的是：草地上一只橘猫，上面是天" in second and "- 第 1 遍：上半铺了天" in second
    assert hand.BLIND in second  # her model is not shown the sheet here
    assert "这是最后一遍" in last and "- 第 2 遍：画了猫的身子" in last
    shown = [e for e in told if e.get("type") == "painting"]
    assert [(e["pass"], e["done"], len(e["strokes"])) for e in shown] == [(1, False, 1), (2, False, 1), (3, False, 1),
                                                                         (3, True, 0)]  # fmt: skip
    assert shown[0]["name"] == "阿紫" and shown[0]["title"] == "猫" and shown[-1]["title"] == "晒太阳的猫"
    row = db.one("SELECT * FROM drawings")
    assert (row["ok"], row["hand"], row["label"], row["description"]) == (1, 1, "晒太阳的猫", "草地上趴着一只橘猫")
    assert hand.FILE.fullmatch(row["file"]) and (db.path.parent / "images" / row["file"]).is_file()
    kept = hand.strokes_of(db.path.parent / "images", row["file"])
    assert [p["note"] for p in kept["passes"]] == ["上半铺了天", "画了猫的身子", "勾了轮廓，签了名"]
    note = db.one("SELECT * FROM notes")
    assert (note["kind"], note["title"], note["image"]) == ("drawing", "晒太阳的猫", row["file"])
    (said,) = [m for m in transcript.load(db, 10) if m.speaker_id == b["id"]]
    assert (said.text, said.image) == ("画了橘团", row["file"])
    assert drawing.hand_left(db, b["id"]) == drawing.settings(db)["hand_per_day"] - 1


def test_done_early_or_stopped_halfway_what_is_on_the_sheet_is_the_painting(db):
    a, b = household(db)
    life, chat, _ = at_home(db, painter([
        {"title": "天", "plan": "一片天", "note": "天", "strokes": [SKY]},
        {**FINISHED, "title": "一片天", "share": False},
    ]))  # fmt: skip
    done = asyncio.run(life.do(members.get(db, b["id"]), "paint", trigger="t"))
    assert done["summary"] == "拿画笔画了一张画「一片天」（2 遍）"  # she said she was done after two of four
    cat = {"title": "猫", "plan": "一只猫", "note": "猫", "strokes": [CAT]}
    life, chat, _ = at_home(db, painter([cat, "我画不下去了"]))
    done = asyncio.run(life.do(members.get(db, a["id"]), "paint", trigger="t"))
    assert done["status"] == "done" and done["summary"] == "拿画笔画了一张画「猫」（1 遍）"
    assert db.one("SELECT description FROM drawings WHERE member = ?", (a["id"],))["description"] == "一只猫"


def test_nothing_on_the_sheet_or_not_allowed_is_said_so(db):
    a, b = household(db)
    life, _, _ = at_home(db, painter([{"title": "猫", "plan": "猫", "note": "", "strokes": "画了"}, {"strokes": []}]))
    done = asyncio.run(life.do(members.get(db, a["id"]), "paint", trigger="t"))
    assert (done["status"], done["reason"]) == ("failed", "拿起画笔，一笔也没画上")
    assert not db.all("SELECT id FROM notes")
    drawing.Settings.change(db, {"hand": [b["id"]], "hand_per_day": 1})
    done = asyncio.run(life.do(members.get(db, a["id"]), "paint", trigger="t"))
    assert done["reason"] == "她没有被允许拿画笔画画"
    assert drawing._hand_line(db, members.get(db, a["id"])) is None
    assert "今天还能画 1 张" in drawing._hand_line(db, members.get(db, b["id"]))


def test_the_page_starts_one_and_shows_it_again(db):
    a, b = household(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    view = c.get("/api/plugins/drawing/settings").json()
    assert set(view["hand"]) == {a["id"], b["id"]} and view["passes"] == 4  # everyone, until the owner chooses
    got = c.put("/api/plugins/drawing/settings", json={"hand": [b["id"]], "passes": 9})
    assert got.status_code == 400 and "一张画几遍" in got.json()["detail"]
    c.put("/api/plugins/drawing/settings", json={"hand": [b["id"]]})
    said = c.post("/api/drawings/start", json={"member": a["id"], "hand": True})
    assert said.status_code == 400 and "允许大阪拿画笔画画" in said.json()["detail"]
    assert c.get("/api/drawings/strokes/dr-0123456789.png").status_code == 404
    life, _, _ = at_home(db, painter([{"title": "天", "plan": "天", "note": "天", "strokes": [SKY]}, FINISHED]))
    asyncio.run(life.do(members.get(db, b["id"]), "paint", trigger="t"))
    file = db.one("SELECT file FROM drawings")["file"]
    shown = c.get(f"/api/drawings/strokes/{file}").json()
    assert (shown["name"], shown["title"], len(shown["passes"])) == ("阿紫", "晒太阳的猫", 2)
    (item,) = c.get("/api/feed").json()["items"]
    assert item["image"] == file and item["label"] == "拿画笔画画"

"""Looking at how one of them looks, from the picture of her model (lively.md, 95)."""

import asyncio
import io
import json
import random
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from nookling import budget, chat_prompts, connections, figures, homeclock, ledger, looks, members, owner, photos
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import ALBUM_PER_DAY, Life

NOW = 1_800_000_000.0


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, "PNG")
    return out.getvalue()


class Model:
    """Decides what the test says; given a picture, says what the test says she saw."""

    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.decides = {"action": "rest", "reason": "累了"}
        self.sees = {"noticed": "白色长发，一对小角，白紫色的衣服", "share": "", "felt": "好看"}
        self.prompts, self.pictures, self.drawn, self.camera = [], [], [], True

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        return json.dumps(self.decides, ensure_ascii=False)

    async def image(self, member, system, prompt, picture):
        assert Path(picture).is_file()
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        self.pictures.append((member["name"], prompt, Path(picture)))
        return json.dumps(self.sees, ensure_ascii=False)

    async def capture(self, data_dir, member_id, room_id, who=""):
        picture = Path(data_dir) / f"shot-{random.random()}.png"
        picture.write_bytes(b"png")
        return picture

    async def portrait(self, data_dir, member_id, version):
        if not self.camera:
            raise photos.BadPhoto("拍照浏览器提前退出了")
        self.drawn.append((member_id, version))
        picture = Path(data_dir) / "images" / f"{photos.portrait_name(member_id, version)}.png"
        picture.parent.mkdir(exist_ok=True)
        picture.write_bytes(png())
        return picture


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = lambda: NOW  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    photos.start(db.path.parent, 8795)  # the home's camera is set up
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    wears = {a["id"]: "f1.100", b["id"]: "f2.100"}
    monkeypatch.setattr(figures, "member_version", lambda data_dir, mid: wears.get(mid))
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock, capture=model.capture,
                ask_image=model.image, portrait=model.portrait)  # fmt: skip
    yield db, life, members.get(db, a["id"]), members.get(db, b["id"]), model, wears
    db.close()


def decide(life, member, **decision):
    life.ask.decides = decision

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def memories(db, member):
    return [r["text"] for r in db.all("SELECT text FROM memories WHERE member = ? ORDER BY id", (member["id"],))]


def test_she_looks_at_how_another_looks_without_going_over_even_when_that_one_is_out(home):
    db, life, a, b, model, wears = home
    db.execute("UPDATE members SET at_home = 0 WHERE id = ?", (b["id"],))  # out: there is still a picture of her
    looks.saw(db, b["id"], "白色长发，一对小角", "f2.100", NOW)
    before = dict(life.house.where[a["id"]])
    done = decide(life, a, action="album", reason="想知道她长什么样", who="阿紫")
    assert (done["status"], done["action"]) == ("done", "album")
    assert done["summary"] == "看了看阿紫的样子：白色长发，一对小角，白紫色的衣服"
    assert model.drawn == [(b["id"], "f2.100")]  # the picture of her model, the one she wears now
    ((who, seen, picture),) = model.pictures
    assert who == "大阪" and picture.is_file()  # kept: looking again draws nothing
    assert "[样子] 附图是阿紫在小窝里的样子" in seen and "这不是此刻的画面" in seen
    assert "她写的是：「白色长发，一对小角」" in seen and '"looks"' not in seen
    assert life.house.where[a["id"]]["room"] == before["room"]  # she did not walk anywhere
    assert memories(db, a) == ["看了看阿紫的样子，看到：白色长发，一对小角，白紫色的衣服"]
    assert memories(db, b) == []  # nothing happened to her: it is a picture
    assert life.albums_today(a["id"]) == 1 and life.looks_today(a["id"]) == 0


def test_herself_not_yet_written_down_she_writes_it_and_the_mirror_is_not_due(home):
    db, life, a, b, model, wears = home
    model.sees = {"noticed": "挺精神的", "looks": "浅金色双马尾，深紫色连衣裙", "share": "", "felt": ""}
    assert looks.due(db, a, NOW) is not None
    done = decide(life, a, action="album", reason="照照", who="自己")
    assert done["summary"] == "看了看自己的样子：挺精神的"
    ((_, seen, _),) = model.pictures
    assert "附图是你自己在小窝里的样子" in seen and "写在 looks 里" in seen and '"looks": ""' in seen
    assert looks.current(db, a) == "浅金色双马尾，深紫色连衣裙" and looks.due(db, a, NOW) is None
    assert model.drawn == [(a["id"], "f1.100")]

    model.pictures.clear()  # written down already: what she wrote stands, she is not asked again
    model.sees = {"noticed": "还是这身", "looks": "别的写法", "share": "", "felt": ""}
    decide(life, a, action="album", reason="再看看", who="大阪")
    ((_, seen, _),) = model.pictures
    assert "写下过：「浅金色双马尾，深紫色连衣裙」" in seen and '"looks"' not in seen
    assert looks.current(db, a) == "浅金色双马尾，深紫色连衣裙"


def test_a_new_model_is_a_new_picture(home):
    db, life, a, b, model, wears = home
    decide(life, a, action="album", reason="看看", who="阿紫")
    wears[b["id"]] = "f7.300"
    decide(life, a, action="album", reason="她换了样子", who="阿紫")
    assert model.drawn == [(b["id"], "f2.100"), (b["id"], "f7.300")]


def test_nobody_by_that_name_or_no_picture_is_not_a_look(home):
    db, life, a, b, model, wears = home
    done = decide(life, a, action="album", reason="?", who="小樱")
    assert (done["status"], done["reason"]) == ("failed", "想看看小樱的样子，可家里没有叫这个的人或猫")
    model.camera = False
    done = decide(life, a, action="album", reason="?", who="阿紫")
    assert done["status"] == "failed" and done["reason"].startswith("想看看阿紫的样子，没看成：")
    assert life.albums_today(a["id"]) == 0 and model.pictures == []


def test_the_question_offers_it_while_there_are_looks_left_and_a_camera(home):
    db, life, a, b, model, wears = home
    decide(life, a, action="rest", reason="累了")
    asked = asyncio.run(life._context(members.get(db, a["id"]), members.all_(db), []))
    assert "- album：看看谁现在在小窝里的样子，不用走过去" in asked and f"今天还能看 {ALBUM_PER_DAY} 回" in asked
    assert "|album|" in asked
    for _ in range(ALBUM_PER_DAY):
        decide(life, a, action="album", reason="看看", who="阿紫")
    asked = asyncio.run(life._context(members.get(db, a["id"]), members.all_(db), []))
    assert "- album：" not in asked and "|album|" not in asked
    (db.path.parent / photos.FILE).unlink()  # no camera: nothing to look at
    asked = asyncio.run(life._context(members.get(db, b["id"]), members.all_(db), []))
    assert "- album：" not in asked


def test_said_in_the_chat_it_is_taken_out_of_her_words_and_she_looks(home):
    db, life, a, b, model, wears = home
    assert chat_prompts.take_views("我看看 [看样子:阿紫]") == ("我看看", ["阿紫"])
    assert chat_prompts.take_views("嗯 [看样子：自己]") == ("嗯", ["自己"])
    assert chat_prompts.take_looks("我看看 [看样子:阿紫]") == ("我看看 [看样子:阿紫]", [])  # not going over
    assert "[看样子:名字]" in chat_prompts.CHAT_RULES
    seen = []
    life.chat.views = lambda member, name: seen.append((member["name"], name))

    async def says():
        return await life.chat._publish(members.get(db, a["id"]), "我看看你长啥样\n[看样子:阿紫]", members.all_(db))

    posted = asyncio.run(says())
    assert posted.text == "我看看你长啥样" and seen == [("大阪", "阿紫")]

    done = asyncio.run(life.do(a, "album", trigger="在群里说要看看阿紫的样子", details={"who": "阿紫"}))
    assert (done["status"], done["action"], done["reason"]) == ("done", "album", "在群里说要看看阿紫的样子")
    assert done["summary"].startswith("看了看阿紫的样子") and model.prompts == []  # no deciding: she had said so


def test_the_picture_is_drawn_once_for_each_model_and_the_old_one_goes(tmp_path, monkeypatch):
    photos.start(tmp_path, 8790)
    monkeypatch.setattr(photos, "_browser", lambda: "browser")
    opened = []

    class Browser:
        def poll(self):
            return None

    def launch(args, **kwargs):
        opened.append(parse_qs(urlsplit(args[-1]).query))
        photos.keep(tmp_path, opened[-1]["name"][0], png())
        return Browser()

    monkeypatch.setattr(photos.subprocess, "Popen", launch)
    monkeypatch.setattr(photos, "_stop_browser", lambda process: None)
    first = asyncio.run(photos.portrait(tmp_path, "m-1", "f1.100"))
    again = asyncio.run(photos.portrait(tmp_path, "m-1", "f1.100"))
    assert first == again and first.is_file() and len(opened) == 1
    assert opened[0]["portrait"] == ["1"] and opened[0]["member"] == ["m-1"] and "room" not in opened[0]
    other = asyncio.run(photos.portrait(tmp_path, "m-1", "f9.200"))
    assert other.is_file() and not first.exists() and len(opened) == 2
    with pytest.raises(photos.BadPhoto):
        asyncio.run(photos.portrait(tmp_path, "m-1,m-2", "f1.100"))


def test_she_may_send_what_she_saw_to_the_chat_and_the_others_read_it_in_words(home):
    db, life, a, b, model, wears = home
    looks.saw(db, b["id"], "白色长发，一对小角", "f2.100", NOW)
    model.sees = {"noticed": "流苏垂到靴口", "share": "你们看，她的流苏", "post": True, "felt": ""}
    done = decide(life, a, action="album", reason="她们想看", who="阿紫")
    assert done["summary"] == "看了看阿紫的样子：流苏垂到靴口，把图发到了群里：你们看，她的流苏"
    (message,) = db.all("SELECT speaker, text, image FROM messages WHERE image != ''")
    assert message["speaker"] == a["id"] and message["text"] == "你们看，她的流苏"
    assert message["image"].startswith("ph-view-") and (db.path.parent / "images" / message["image"]).is_file()
    said = looks.picture_words(db, message["image"])
    assert said == (
        "附图：大阪发的阿紫在小窝里的样子，家里拍的正面全身，素色的底，只有她一个人"
        "；她自己写下的样子：白色长发，一对小角；大阪看了说：流苏垂到靴口"
    )
    assert "没写 [去看] 或 [看样子] 真去看过，就别说自己凑近看了" in chat_prompts.CHAT_RULES

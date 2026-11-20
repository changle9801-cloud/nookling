"""How she looks in the house, as she has seen it herself (lively.md, 47)."""

import asyncio
import json
import random
from pathlib import Path

import pytest

from nookling import (
    budget,
    cards,
    connections,
    figures,
    homeclock,
    house_now,
    ledger,
    looks,
    members,
    owner,
    photos,
)
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import Scheduler

NOW = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t


class Model:
    """Decides to rest; shown herself, writes what the test says she saw."""

    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.sees = {"looks": "浅金色双马尾，深紫色连衣裙，头上有一对猫耳", "share": "", "felt": "新鲜"}
        self.prompts, self.pictures, self.shots, self.camera = [], [], [], True

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        return json.dumps({"action": "rest", "reason": "累了"}, ensure_ascii=False)

    async def image(self, member, system, prompt, picture):
        assert Path(picture).is_file()
        if "现在想做什么" in prompt:
            return json.dumps({"action": "rest", "reason": "累了"}, ensure_ascii=False)
        self.pictures.append((system, prompt))
        return json.dumps(self.sees, ensure_ascii=False)

    async def capture(self, data_dir, member_id, room_id, who=""):
        if not self.camera:
            raise photos.BadPhoto("这次没拍到房间画面，稍后可以再看看")
        if who:
            self.shots.append((member_id, room_id, who))
        picture = Path(data_dir) / f"shot-{random.random()}.png"
        picture.write_bytes(b"png")
        return picture


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"], "appearance": "金发双马尾，红色水手服"})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    wears = {a["id"]: "f1.100", b["id"]: "f2.100"}  # the model each wears: what the owner changes
    monkeypatch.setattr(figures, "member_version", lambda data_dir, mid: wears.get(mid))
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock, capture=model.capture,
                ask_image=model.image)  # fmt: skip
    yield db, life, members.get(db, a["id"]), members.get(db, b["id"]), model, clock, wears
    db.close()


def mirror(life, member, trigger=looks.FIRST):
    return asyncio.run(life.do(member, looks.WORD, trigger=trigger))


def test_a_model_she_has_not_seen_herself_in_is_due_once_the_home_has_a_camera(home):
    db, life, a, b, model, clock, wears = home
    assert looks.due(db, a, clock()) is None  # no camera set up: nothing to look at
    photos.start(db.path.parent, 8795)
    assert looks.due(db, a, clock()) == {"word": "mirror", "trigger": "还没看过自己在小窝里的样子"}
    assert looks.current(db, a) == "" and looks.named(db, a, [a, b]) == []


def test_she_looks_at_herself_and_what_she_writes_is_kept(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    done = mirror(life, a)
    assert (done["status"], done["action"]) == ("done", "look")
    assert done["summary"] == "看了看自己现在的样子：浅金色双马尾，深紫色连衣裙，头上有一对猫耳"
    assert model.shots == [(a["id"], life.house.where[a["id"]]["room"], a["id"])]  # close, on herself
    ((system, seen),) = model.pictures
    assert seen.startswith("你还没好好看过自己在小窝里的样子。你在自己的卧室，停下来好好看了看自己。")
    assert "你原来的外形写的是：「金发双马尾，红色水手服」" in seen and "不要照着原来写的补" in seen
    assert "镜头对着你自己，从正面看过去" in seen and "图里的人形是此刻在这间屋里的家里人：你自己" in seen
    assert "你的外形：金发双马尾，红色水手服" in system  # until she has looked, only what was written for her
    assert looks.current(db, a) == "浅金色双马尾，深紫色连衣裙，头上有一对猫耳"
    assert looks.due(db, a, clock()) is None and looks.due(db, b, clock()) is not None
    kept = db.one("SELECT text, felt FROM memories WHERE member = ?", (a["id"],))
    assert kept["text"] == "看了看自己在小窝里的样子：浅金色双马尾，深紫色连衣裙，头上有一对猫耳"
    assert kept["felt"] == "新鲜"
    assert life.looks_today(a["id"]) == 1


def test_the_owner_changes_her_model_and_she_looks_again(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    mirror(life, a)
    wears[a["id"]] = "f9.200"  # another model
    assert looks.current(db, a) == ""  # words about the model she no longer wears are said to nobody
    assert looks.due(db, a, clock()) == {"word": "mirror", "trigger": "换了个样子，还没看过"}
    model.pictures.clear()
    model.sees = {"looks": "白色长发，深紫色外套", "share": "头发成白的了", "felt": ""}
    done = mirror(life, a, looks.CHANGED)
    assert done["summary"] == "看了看自己现在的样子：白色长发，深紫色外套，在群里提了一句"
    ((_, seen),) = model.pictures
    assert seen.startswith("小林给你换了在小窝里的样子。") and "浅金色双马尾" not in seen
    assert looks.current(db, a) == "白色长发，深紫色外套" and looks.due(db, a, clock()) is None


def test_with_no_picture_nothing_is_kept_and_she_is_not_asked_again_at_once(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    model.camera = False
    done = mirror(life, a)
    assert (done["status"], done["reason"]) == ("failed", "想看看自己现在的样子，但这会儿看不到画面")
    assert looks.current(db, a) == "" and model.pictures == []
    assert looks.due(db, a, clock()) is None
    clock.t += looks.AGAIN + 1
    assert looks.due(db, a, clock()) is not None
    model.camera, model.sees = True, {"looks": "", "share": "", "felt": ""}
    assert mirror(life, a)["reason"] == "看了看自己，但没说出是什么样子" and looks.current(db, a) == ""


def test_her_card_says_both_and_the_owners_line_stays_as_he_wrote_it(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    family = members.all_(db)
    assert "你的外形：金发双马尾，红色水手服" in life._system(a, family)
    mirror(life, a)
    for system in (life._system(a, family), life.chat._system(a, family)):
        assert "你的外形：金发双马尾，红色水手服" in system
        assert "你现在这身打扮（小林给你换的模型，你自己照过、自己写下的，家里人看到的你就是这样）：浅金色" in system
    assert members.get(db, a["id"])["appearance"] == "金发双马尾，红色水手服"
    assert "这身打扮" not in cards.render_role(a, "小林", ["大阪", "阿紫"])  # the game's card, say: as before
    wears[a["id"]] = "f9.200"
    assert "你的外形：金发双马尾，红色水手服" in life._system(a, family)


def test_every_picture_and_the_home_as_it_is_now_say_who_looks_like_what(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    mirror(life, a)
    model.sees = {"looks": "黑色短发，蓝白运动服", "share": "", "felt": ""}
    mirror(life, b)
    life.house.gather([a["id"], b["id"]])
    room = life.house.where[a["id"]]["room"]
    said = life._in_picture(a, room)
    assert "你自己（浅金色双马尾，深紫色连衣裙，头上有一对猫耳；" in said and "阿紫（黑色短发，蓝白运动服；" in said
    family = members.all_(db)
    seen = house_now.see(db, life.house, b, family, set(), now=clock())
    block = seen.split("[大家在小窝里的样子]")[1].split("[家里有什么]")[0]
    assert "- 你：黑色短发，蓝白运动服" in block and "- 大阪：浅金色双马尾，深紫色连衣裙，头上有一对猫耳" in block
    wears[a["id"]] = "f9.200"  # hers changed and she has not looked yet: nothing is said of her looks
    seen = house_now.see(db, life.house, b, family, set(), now=clock())
    block = seen.split("[大家在小窝里的样子]")[1].split("[家里有什么]")[0]
    assert "浅金色" not in life._in_picture(b, room) and "大阪" not in block and "- 你：黑色短发" in block


def test_a_plain_turn_goes_to_looking_and_a_turn_with_a_reason_is_left_alone(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    looks.saw(db, b["id"], "黑色短发", wears[b["id"]], clock())  # she has seen herself
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)

    async def go(chances):
        s.due = lambda: chances
        await asyncio.gather(*s.step())

    asyncio.run(go([(a, "有人提到你了")]))
    assert looks.current(db, a) == "" and model.shots == []
    asyncio.run(go([(a, "该她了"), (b, "该她了")]))
    assert looks.current(db, a) == "浅金色双马尾，深紫色连衣裙，头上有一对猫耳"
    assert model.shots == [(a["id"], life.house.where[a["id"]]["room"], a["id"])]  # the other one decided as always
    row = db.one("SELECT action, trigger FROM activities WHERE member = ? AND status = 'done'", (a["id"],))
    assert (row["action"], row["trigger"]) == ("look", "还没看过自己在小窝里的样子")


def test_her_model_is_said_as_dress_and_not_as_something_to_settle(home):
    """lively.md, 53: with 「和设定对不上时…以这个为准」 in every prompt, 「对不上」 was in one line in thirteen of
    theirs, and one of them could not put down 「到底以哪个为准」."""
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    family = members.all_(db)
    mirror(life, a)
    dress = next(line for line in life._system(a, family).splitlines() if line.startswith("你现在这身打扮"))
    assert "以后还会换" in dress and "你还是你" in dress
    assert not any(word in dress for word in ("对不上", "为准", "设定"))
    (_, seen), = model.pictures
    assert "对不上" not in seen and "不用去比哪里变了" in seen
    assert "聊天不是对账" in life.chat._system(a, family)


def test_looking_at_herself_again_starts_from_what_she_wrote(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    mirror(life, a)
    model.pictures.clear()
    model.sees = {"noticed": "", "share": "", "felt": ""}
    done = asyncio.run(life.do(a, "look", trigger="想再看一眼", details={"who": "自己"}))
    assert done["status"] == "done" and done["summary"] == "看了看自己现在的样子"
    (_, seen), = model.pictures
    assert "你已经好好看过自己这身打扮，写下过：「浅金色双马尾，深紫色连衣裙，头上有一对猫耳」" in seen
    assert "那不是变了，也不用再从头写一遍" in seen and "没有就不提" in seen
    # Nothing new to say of it: nothing more is remembered, and what she wrote stands.
    kept = [r["text"] for r in db.all("SELECT text FROM memories WHERE member = ? ORDER BY id", (a["id"],))]
    assert sum("自己" in text and "样子" in text for text in kept) == 1
    assert looks.current(db, a) == "浅金色双马尾，深紫色连衣裙，头上有一对猫耳"


def test_looking_at_someone_she_is_told_how_that_one_wrote_herself(home):
    db, life, a, b, model, clock, wears = home
    photos.start(db.path.parent, 8795)
    mirror(life, a)
    life.house.gather([a["id"], b["id"]])
    model.pictures.clear()
    model.sees = {"noticed": "她坐着，在看窗外", "share": "", "felt": ""}
    asyncio.run(life.do(b, "look", trigger="看看她", details={"who": "大阪"}))
    (_, seen), = model.pictures
    assert "大阪现在这身打扮，她自己写过：「浅金色双马尾，深紫色连衣裙，头上有一对猫耳」" in seen
    assert "家里人的样子是小林给换的打扮" in seen and "对不上" not in seen
    model.pictures.clear()
    asyncio.run(life.do(a, "look", trigger="看看她", details={"who": "阿紫"}))  # she has not written hers yet
    (_, seen), = model.pictures
    assert "她自己写过" not in seen and "家里人的样子是小林给换的打扮" in seen

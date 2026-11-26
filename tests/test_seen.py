"""Being seen: the others come across what she did to the home, and she hears when the owner saw something of hers
(seen.py)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import members, owner, seen
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life

HOUR, DAY = 3600.0, 86400.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def did(db, member, action, summary, at):
    return db.execute(
        "INSERT INTO activities (at, member, action, status, summary) VALUES (?, ?, ?, 'done', ?)",
        (at, member, action, summary),
    ).lastrowid


def test_she_comes_across_what_the_others_did_to_the_home_once(db):
    a, b = members.add(db, {"name": "甲"})["id"], members.add(db, {"name": "乙"})["id"]
    names = {a: "甲", b: "乙"}
    did(db, b, "home", "动了自己的卧室：挂了窗帘", 0)
    assert seen.come_across(db, a, names, DAY) == []  # the first time she looks: from now on
    did(db, b, "water", "给《胖胖》浇了水", 10 * HOUR)
    did(db, a, "home", "动了自己的卧室：换了床", 10 * HOUR)  # her own
    did(db, b, "use", "在客厅用Bilibili", 10 * HOUR)  # not something done to the home
    did(db, b, "plant", "在书房种了一盆向日葵《小橘》", 11 * HOUR)
    said = seen.come_across(db, a, names, 12 * HOUR)
    assert said[1:] == ["- 乙 1 小时前在书房种了一盆向日葵《小橘》", "- 乙 2 小时前给《胖胖》浇了水"]
    assert seen.come_across(db, a, names, 12 * HOUR) == []  # seen now
    did(db, b, "home", "动了自己的卧室：搬走了书架", 13 * HOUR)
    assert seen.come_across(db, a, names, 13 * HOUR + 3 * DAY) == []  # too long ago to be news


def wrote(db, member, kind, title, text, at, sources=None):
    return db.execute(
        "INSERT INTO notes (at, member, kind, title, text, sources) VALUES (?, ?, ?, ?, ?, ?)",
        (at, member, kind, title, text, json.dumps(sources or [])),
    ).lastrowid


def test_she_comes_across_what_the_others_wrote_once_and_not_their_diaries(db):
    """Fifty-one reading notes in two days, and nobody but the owner read one (lively.md, 123)."""
    a, b, c = (members.add(db, {"name": n})["id"] for n in ("甲", "乙", "丙"))
    names = {a: "甲", b: "乙", c: "丙"}
    wrote(db, b, "reading", "早先的", "以前写的", 0)
    assert seen.notes_across(db, a, names, DAY) == []  # the first time she looks: from now on
    read = "木星云顶的颜色从哪儿来：朱诺第十四次近飞的图像里到底看得出什么来"
    text = "## 先说结论\n\n哈 氢和氦在木星云顶那种冷里根本没颜色，云却花花的。谁在染色？没人确定。"
    wrote(db, b, "reading", "木星云的颜色没定", text, 10 * HOUR, [{"url": "https://example.test/1", "title": read}])
    wrote(db, c, "diary", "11月21日", "今天谁也没理我", 10 * HOUR)  # hers alone
    wrote(db, a, "reading", "自己的", "我自己写的", 10 * HOUR)  # her own
    wrote(db, c, "drawing", "歪拐角", "", 11 * HOUR)
    said = seen.notes_across(db, a, names, 12 * HOUR)
    assert said[0].startswith("[家人最近写的]")
    assert said[1:] == [
        "- 丙 1 小时前画了《歪拐角》",
        "- 乙 2 小时前写了读书笔记《木星云的颜色没定》"
        "（读的是《木星云顶的颜色从哪儿来：朱诺第十四次近飞的图像里到底看得出什…》）"
        "：哈 氢和氦在木星云顶那种冷里根本没颜色，云却花花的。谁在染色？没人确定。",
    ]
    assert seen.notes_across(db, a, names, 12 * HOUR) == []  # come across now
    assert seen.notes_across(db, b, names, 12 * HOUR) == []  # each her own first look
    for i in range(5):
        wrote(db, b, "reading", f"第{i}篇", "x" * 80, 13 * HOUR + i)
    many = seen.notes_across(db, a, names, 14 * HOUR)
    assert len(many) == 1 + 3 + 1 and many[1].startswith("- 乙 1 小时前写了读书笔记《第4篇》：" + "x" * 50 + "…")
    assert many[-1] == "- 还有 2 篇更早的，没细看"
    wrote(db, b, "reading", "太久了", "旧", 14 * HOUR)
    assert seen.notes_across(db, a, names, 14 * HOUR + 3 * DAY) == []  # too long ago to be news


def test_when_the_owner_saw_something_of_hers_she_hears_it_once_and_keeps_it(db):
    a = members.add(db, {"name": "甲"})["id"]
    one = did(db, a, "home", "动了自己的卧室：挂了窗帘", 0)
    assert seen.told(db, a, "小林", HOUR) == []
    first = seen.owner_saw(db, one, HOUR)["owner_saw"]
    assert seen.owner_saw(db, one, 2 * HOUR)["owner_saw"] == first  # once
    assert seen.owner_saw(db, 999) is None
    said = seen.told(db, a, "小林", 3 * HOUR)
    assert said == ["[小林看到了]（你做的事，小林在动态里说看到了）", "- 动了自己的卧室：挂了窗帘（2 小时前看到的）"]
    assert seen.told(db, a, "小林", 4 * HOUR) == []
    assert db.one("SELECT text FROM memories WHERE member = ?", (a,))["text"] == "小林看到了我动了自己的卧室：挂了窗帘"


def test_she_is_shown_both_when_she_stops_to_think(db):
    a, b = members.add(db, {"name": "甲"}), members.add(db, {"name": "乙"})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    life = Life(db, house, Conversation(db, ask=None, config=RoundConfig()), ask=None)
    family = members.all_(db)
    asyncio.run(life._context(members.get(db, a["id"]), family, []))  # the first time: from now on
    did(db, b["id"], "water", "给《胖胖》浇了水", life.now())
    seen.owner_saw(db, did(db, a["id"], "home", "动了自己的卧室：挂了窗帘", life.now()))
    said = asyncio.run(life._context(members.get(db, a["id"]), family, []))
    assert "[家里有人动过的]" in said and "乙 1 分钟前给《胖胖》浇了水" in said
    assert "看到了]" in said and "动了自己的卧室：挂了窗帘（1 分钟前看到的）" in said


def test_the_owner_says_so_in_the_feed(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    made = client.post("/api/members", json={"name": "大阪"}).json()
    one = did(db, made["id"], "home", "动了自己的卧室：挂了窗帘", 0)
    got = client.post(f"/api/feed/{one}/saw").json()
    assert got["id"] == one and got["owner_saw"]
    assert next(i for i in client.get("/api/feed").json()["items"] if i["id"] == one)["owner_saw"] == got["owner_saw"]
    assert client.post("/api/feed/999/saw").status_code == 404
    db.close()

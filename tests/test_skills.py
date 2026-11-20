"""学会的事: what she worked out how to do, kept as hers; heard from someone, untried until she has done it."""

import asyncio

import pytest

from nookling import members, owner, skills
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def test_what_she_worked_out_stays_hers_and_how_she_did_it_comes_back(db):
    a = members.add(db, {"name": "大阪"})
    got = skills.learn(db, a["id"], "小黑盒搜索", "点键盘右下角蓝色键", "手机", now=100.0)
    assert got["tried"] == 1 and got["place"] == "手机"
    assert "小黑盒搜索：点键盘右下角蓝色键" in skills.how_words(db, a["id"])
    assert skills.names(db, a["id"]) == ["[你会的事] 小黑盒搜索"]
    assert db.one("SELECT importance FROM memories WHERE text LIKE '学会了小黑盒搜索%'")["importance"] == 3
    assert skills.learn(db, a["id"], "小黑盒 搜索", "现在要先点放大镜", now=200.0) is None  # no news, a better way
    assert "现在要先点放大镜" in skills.how_words(db, a["id"])
    assert db.one("SELECT count(*) AS n FROM skills")["n"] == 1
    assert skills.learn(db, a["id"], "", "没写是什么") is None


def test_heard_from_someone_it_is_not_hers_until_she_has_done_it(db):
    a = members.add(db, {"name": "阿紫"})
    assert skills.hear(db, a["id"], "Claude", "发帖", "先点右下角加号", now=100.0)["tried"] == 0
    assert "（听Claude讲的，还没试过）" in skills.how_words(db, a["id"])
    assert skills.names(db, a["id"]) == ["[你会的事] 发帖（听来的）"]
    assert skills.hear(db, a["id"], "Codex", "发帖", "别的讲法") is None
    got = skills.learn(db, a["id"], "发帖", "先点加号再选图文", now=200.0)
    assert got["tried"] == 1 and "还没试过" not in skills.how_words(db, a["id"])
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '之前听Claude讲过怎么发帖%'")


def test_a_way_that_stopped_working_is_changed_or_given_up_and_only_by_her(db):
    a, b = members.add(db, {"name": "大阪"}), members.add(db, {"name": "阿紫"})
    sid = skills.learn(db, a["id"], "发帖", "点加号")["id"]
    assert skills.fix(db, b["id"], sid, "别人改的") is None and skills.fix(db, a["id"], "x", "乱写") is None
    assert skills.fix(db, a["id"], sid, "现在要长按加号")["how"] == "现在要长按加号"
    assert skills.fix(db, a["id"], sid, "")["status"] == "gone"
    assert skills.how_words(db, a["id"]) == "" and skills.view(db, a["id"]) == []


def test_the_marks_in_a_reply_are_taken_out():
    said, done, told = skills.take_tags("搞定了 [学会:发帖|先点加号] 谢啦 [听会:Claude|搜索|点蓝色键]")
    assert said == "搞定了  谢啦" and done == [("发帖", "先点加号")] and told == [("Claude", "搜索", "点蓝色键")]


def test_the_chat_keeps_what_she_says_she_learned_and_never_shows_the_mark(db):
    a = members.add(db, {"name": "大阪"})
    members.add(db, {"name": "阿紫"})

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(follow_up_chance=0.0001, line_pause=(0, 0)))
        family = chat._family()
        return await chat._publish(family[0], "原来如此 [听会:阿紫|发帖|先点加号]", family)

    posted = asyncio.run(go())
    assert posted.text == "原来如此"
    assert skills.view(db, a["id"])[0]["taught_by"] == "阿紫"

"""Teasing one another, and the funny moments kept to tease with (lively.md, 101)."""

import asyncio
import random

import pytest

from nookling import chat_prompts, connections, homeclock, house_now, jokes, members, owner
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import TALK

NOW = 1_800_000_000.0
DAY = 86400.0


async def nobody(*args, **kwargs):
    raise AssertionError("no model is asked")


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    made = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in ("大阪", "阿紫", "小满")]
    yield db, *made
    db.close()


def test_the_marker_is_taken_out_of_what_the_chat_sees():
    said, kept = jokes.take("不是吧 刚才还说手不累\n[梗:阿紫|说手不累，转头就说摸手酸了]")
    assert said == "不是吧 刚才还说手不累" and kept == [("阿紫", "说手不累，转头就说摸手酸了")]
    assert jokes.take("[梗：小满｜把两只猫当成一只]")[1] == [("小满", "把两只猫当成一只")]
    assert jokes.take("没有梗")[1] == []


def test_kept_once_of_someone_else_and_not_too_many_a_day(home):
    db, a, b, c = home
    family = members.all_(db)
    assert jokes.keep(db, a["id"], "阿紫", "说手不累，转头就说摸手酸了", family, NOW)
    assert jokes.keep(db, a["id"], "阿紫", "说手不累，转头就说摸手酸了", family, NOW + 1) is None  # the same again
    assert jokes.keep(db, a["id"], "大阪", "自己的不记", family, NOW) is None
    assert jokes.keep(db, a["id"], "小樱", "没有这个人", family, NOW) is None
    for i in range(jokes.PER_DAY - 1):
        assert jokes.keep(db, a["id"], "小满", f"第{i}件糗事", family, NOW + 10 + i)
    assert jokes.keep(db, a["id"], "小满", "一天够了", family, NOW + 20) is None
    assert jokes.keep(db, b["id"], "小满", "别人还能记", family, NOW + 20)


def test_shown_to_the_others_with_who_kept_it_for_a_week_and_not_to_her(home):
    db, a, b, c = home
    family = members.all_(db)
    jokes.keep(db, a["id"], "阿紫", "盯半天把学姐认岔了", family, NOW)
    seen_by_c = jokes.lines(db, members.get(db, c["id"]), family, NOW + 60)
    assert seen_by_c[0].startswith("[这几天的梗]") and seen_by_c[1] == "- 阿紫：盯半天把学姐认岔了（大阪记的）"
    assert jokes.lines(db, members.get(db, a["id"]), family, NOW + 60)[1] == "- 阿紫：盯半天把学姐认岔了"
    assert jokes.lines(db, members.get(db, b["id"]), family, NOW + 60) == []  # her own is not put to her
    assert jokes.lines(db, members.get(db, c["id"]), family, NOW + jokes.KEPT_FOR + 1) == []  # a week on
    house = House(db, now=lambda: NOW, rng=random.Random(1))
    house.ensure(family)
    told = house_now.see(db, house, members.get(db, c["id"]), family, set(), now=NOW + 60)
    assert "[这几天的梗]" in told and "盯半天把学姐认岔了" in told


def test_said_in_the_chat_it_is_kept(home):
    db, a, b, c = home
    chat = Conversation(db, ask=nobody, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))

    async def says():
        return await chat._publish(members.get(db, a["id"]), "哈 你刚才还说手不累 [梗:阿紫|说手不累转头就喊手酸]",
                                   members.all_(db))  # fmt: skip

    posted = asyncio.run(says())
    assert posted.text == "哈 你刚才还说手不累"
    (one,) = jokes._read(db)
    assert (one["by"], one["about"], one["text"]) == (a["id"], b["id"], "说手不累转头就喊手酸")


def test_the_rules_let_them_tease_and_argue():
    rules = chat_prompts.CHAT_RULES + chat_prompts.FRIEND_RULES
    assert "可以互相打趣" in rules and "直接怼一句「你这说法不对吧」也行" in rules and "[梗:谁|什么事]" in rules
    assert "不用每回都分个对错、表态信不信" not in rules
    assert "硬凑问题或玩笑" not in TALK and "想逗她、损她两句、开个玩笑就开" in TALK

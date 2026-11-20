"""What she thinks of things, in her own words: hers once said on two occasions (lively.md, 69)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner, selves, tidy, transcript, views
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.life import Life

AT = 1_800_000_000.0
HOUR = 3600


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def family(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    return a, b


def test_said_once_is_only_said_and_said_again_on_another_occasion_is_hers(db):
    a, _ = family(db)
    v = views.said(db, a["id"], "那个结局太草率了，前面铺了那么多", "《寻找者》", "book:x:1", AT)
    assert (v["status"], v["said"]) == ("once", 1)
    assert views.block(db, a["id"]) == ""  # said once: nothing is told her as hers yet
    # The same talk, or an hour later, is the same occasion: not a second time.
    assert views.said(db, a["id"], "还是觉得结局草率", "", "book:x:1", AT + 3 * HOUR, same=v["id"])["said"] == 1
    assert views.said(db, a["id"], "还是觉得结局草率", "", "talk:4", AT + HOUR, same=v["id"])["said"] == 1
    again = views.said(db, a["id"], "还是觉得结局草率", "", "talk:4", AT + 3 * HOUR, same=v["id"])
    assert (again["id"], again["status"], again["said"], again["text"]) == (v["id"], "held", 2, "还是觉得结局草率")
    told = views.block(db, a["id"])
    assert "[你自己的看法]" in told and "- 关于寻找者：还是觉得结局草率" in told and "不用为了和气改口" in told


def test_word_for_word_is_the_same_view_and_nothing_much_is_nothing(db):
    a, b = family(db)
    v = views.said(db, a["id"], "沙发不该冲着墙", "客厅", "message:1", AT)
    assert views.said(db, a["id"], "沙发 不该冲着墙", "客厅", "message:9", AT + 3 * HOUR)["id"] == v["id"]
    assert views.held(db, a["id"])[0]["id"] == v["id"]
    assert views.said(db, a["id"], "嗯", "客厅", "message:20", AT) is None
    # Someone else's view cannot be said again by her, nor turned round.
    other = views.said(db, b["id"], "沙发冲墙挺好", "客厅", "message:2", AT)
    mine = views.said(db, a["id"], "冲墙也行吧其实", "客厅", "message:30", AT + 5 * HOUR, same=other["id"])
    assert mine["id"] != other["id"] and views.get(db, b["id"], other["id"])["said"] == 1


def test_she_turns_one_round(db):
    a, _ = family(db)
    old = views.said(db, a["id"], "猫不该喂，喂了就赖着不走", "那只猫", "message:1", AT)
    new = views.said(db, a["id"], "喂一点也没什么", "那只猫", "message:40", AT + 5 * HOUR, turned=old["id"])
    assert (new["status"], new["was"]) == ("once", old["id"])
    gone = db.one("SELECT * FROM views WHERE id = ?", (old["id"],))
    assert gone["status"] == "dropped" and gone["why"] == "改主意了：喂一点也没什么"


def test_at_most_so_many_are_hers(db):
    a, _ = family(db)
    for i in range(views.HELD_MOST + 2):
        v = views.said(db, a["id"], f"第{i}件事就该这样", f"事{i}", f"message:{i}", AT + i)
        views.said(db, a["id"], f"第{i}件事就该这样", "", f"message:{i + 100}", AT + i + 3 * HOUR, same=v["id"])
    mine = views.held(db, a["id"])
    assert len(mine) == views.HELD_MOST and mine[-1]["about"] == "事2"  # the two longest unsaid were let go
    let_go = db.all("SELECT about, why FROM views WHERE status = 'dropped' ORDER BY id")
    assert let_go == [{"about": "事0", "why": views.LET_GO}, {"about": "事1", "why": views.LET_GO}]


def test_from_the_chat_only_her_own_line_copied_is_kept(db):
    a, b = family(db)
    hers = ["哈哈 这个我不同意，结局明明是故意留白的"]
    found = {"name": "大阪", "about": "结局", "quote": "结局明明是故意留白的"}
    assert views.copied(db, a["id"], found, hers, "message:1", AT)["text"] == "结局明明是故意留白的"
    assert views.copied(db, a["id"], {**found, "quote": "她觉得结局是留白"}, hers, "message:1", AT) is None
    assert views.copied(db, a["id"], {**found, "quote": "不同意"}, hers, "message:1", AT) is None  # a nod is short
    assert views.copied(db, b["id"], found, [], "message:1", AT) is None  # not something she said


def test_tidying_the_chat_and_a_private_talk_finds_views_in_her_words(db):
    a, b = family(db)
    for i, (who, text) in enumerate(
        [(a, "那本书我不太喜欢，主角太被动了"), (b, "我倒觉得被动才吓人"), (a, "可能吧"), (None, "你们聊")]
    ):
        sid, name = (transcript.OWNER, "小林") if who is None else (who["id"], who["name"])
        transcript.save(db, sid, name, text, [], AT + 60 * i)
    earlier = views.said(db, b["id"], "被动的主角才吓人", "那本书", "talk:1", AT - 5 * HOUR)
    prompts = []

    async def helper(conn, system, prompt):
        prompts.append(prompt)
        return json.dumps(
            {
                "members": [],
                "views": [
                    {"name": "大阪", "about": "那本书", "quote": "主角太被动了", "same": 0, "turned": 0},
                    {"name": "阿紫", "about": "那本书", "quote": "我倒觉得被动才吓人", "same": earlier["id"]},
                    {"name": "大阪", "about": "那本书", "quote": "她其实挺喜欢那本书", "same": 0},  # not hers
                ],
            },
            ensure_ascii=False,
        )

    t = tidy.Tidier(db, ask=helper, present=lambda: True, now=lambda: AT + 180 + tidy.QUIET + 1)
    asyncio.run(t.step())
    assert [v["text"] for v in views.standing(db, a["id"])] == ["主角太被动了"]
    assert views.held(db, b["id"])[0]["text"] == "我倒觉得被动才吓人"
    assert "[家人说过的看法]" in prompts[0] and f"阿紫 #{earlier['id']} 关于那本书：被动的主角才吓人" in prompts[0]
    assert "只回一句「对」「是啊」的附和" in prompts[0]


def test_she_is_told_hers_in_the_chat_and_in_her_own_time(db):
    a, b = family(db)
    v = views.said(db, a["id"], "客厅太挤了", "客厅", "message:1", AT)
    views.said(db, a["id"], "客厅太挤了", "", "message:2", AT + 3 * HOUR, same=v["id"])
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    life = Life(db, house, Conversation(db), ask=None)
    me = members.get(db, a["id"])
    assert "- 关于客厅：客厅太挤了" in life._system(me, members.all_(db))
    assert "- 关于客厅：客厅太挤了" in Conversation(db)._system(me, members.all_(db))
    assert "[你自己的看法]" not in Conversation(db)._system(members.get(db, b["id"]), members.all_(db))
    assert "不用有问必答" in Conversation(db)._system(me, members.all_(db))


def test_after_reading_she_is_asked_and_a_view_she_gives_is_kept(db):
    a, _ = family(db)
    asked = views.ask(db, a["id"])
    assert '"view"' in asked and '"about"' in asked and '"again"' not in asked
    first = views.take(db, a["id"], {"view": "这人就不该去撬那块石头", "about": ""}, "read:u1", AT, "外来之物")
    assert (first["about"], first["status"]) == ("外来之物", "once")
    assert f"#{first['id']} 关于外来之物：这人就不该去撬那块石头（说过一回）" in views.ask(db, a["id"])
    again = views.take(db, a["id"], {"view": "撬石头就是找死", "again": first["id"]}, "read:u2", AT + 3 * HOUR)
    assert (again["id"], again["status"]) == (first["id"], "held")
    assert views.take(db, a["id"], {"view": ""}, "read:u3", AT) is None


def test_looking_back_she_sees_them_and_may_let_one_go(db):
    a, _ = family(db)
    v = views.said(db, a["id"], "客厅太挤了", "客厅", "message:1", AT)
    views.said(db, a["id"], "客厅太挤了", "", "message:2", AT + 3 * HOUR, same=v["id"])
    asked = selves.question(db, members.get(db, a["id"]), AT + 4 * HOUR, owner_name="小林")
    assert "[你说过的看法]" in asked and f"#{v['id']} 关于客厅：客厅太挤了" in asked and '"views_off": []' in asked

    async def ask(member, system, prompt):
        return json.dumps({"changes": {}, "views_off": [v["id"]], "why": "挪过沙发以后不挤了"})

    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    life = Life(db, house, Conversation(db), ask=ask)
    words, _ = asyncio.run(life._change_self(members.get(db, a["id"]), members.all_(db), back=True))
    assert words == "回头看了看自己，不再那么看了：关于客厅：挪过沙发以后不挤了"
    assert views.held(db, a["id"]) == [] and views.block(db, a["id"]) == ""


def test_the_family_page_shows_them(db):
    a, _ = family(db)
    v = views.said(db, a["id"], "客厅太挤了", "客厅", "message:1", AT)
    views.said(db, a["id"], "客厅太挤了", "", "message:2", AT + 3 * HOUR, same=v["id"])
    views.said(db, a["id"], "猫挺可爱", "猫", "message:3", AT)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    got = next(m for m in c.get("/api/members").json()["members"] if m["id"] == a["id"])["views"]
    assert [x["about"] for x in got["held"]] == ["客厅"] and [x["about"] for x in got["once"]] == ["猫"]

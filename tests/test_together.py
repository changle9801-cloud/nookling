"""Everyone sitting about: one of them may think of something for all of them, and say so (lively.md, 22)."""

import asyncio
import json
import random

import pytest

from nookling import connections, homeclock, ledger, members, owner, together
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.house_now import see
from nookling.life import Life

NOON = 1_800_000_000.0  # noon in the home: nobody is asleep


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def home(db, names=("大阪", "阿紫", "小夏")):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    who = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in names]
    house = House(db, now=lambda: NOON, rng=random.Random(1))
    house.ensure(members.all_(db))
    return house, who


def did(db, member, action, at, summary="待着"):
    db.execute(
        "INSERT INTO activities (at, ended, member, action, status, summary) VALUES (?, ?, ?, ?, 'done', ?)",
        (at, at + 5, member["id"], action, summary),
    )


def sat_about(db, *who, at=NOON - 600):
    for m in who:
        did(db, m, "stay", at - 900)
        did(db, m, "stay", at)


def said(db, member, text, at):
    db.execute(
        "INSERT INTO messages (chat, at, speaker, name, text) VALUES ('home', ?, ?, ?, ?)",
        (at, member["id"], member["name"], text),
    )


def test_the_thought_comes_when_nearly_everyone_has_only_been_sitting_about(db):
    house, (a, b, c) = home(db)
    # Just arrived, nothing done yet: nobody is bored.
    assert together.thought(db, house, a, NOON) == ""
    sat_about(db, a, b, c)
    asked = together.thought(db, house, a, NOON)
    assert asked.startswith("大家都闲了好一阵了：阿紫、小夏也都只是待着") and "这种时候你也许会问自己" in asked
    assert "没想到、不想张罗都没事" in asked  # hers to take up or not
    # It has come to her: not again for a while. It may still come to someone else, until one of them speaks.
    assert together.thought(db, house, a, NOON + 60) == ""
    assert together.thought(db, house, b, NOON + 60).startswith("大家都闲了好一阵了：大阪、小夏")
    assert together.thought(db, house, a, NOON + together.AGAIN - 600) == ""
    # Still where they sat down, none of them having stirred: an hour and a half on she may ask herself again.
    assert together.thought(db, house, a, NOON + together.AGAIN + 60) != ""
    # Nothing heard of any of them since the morning: they are not sitting about bored, they are not about.
    assert together.thought(db, house, c, NOON + together.LATELY + 60) == ""


def test_sat_down_a_while_ago_and_not_stirred_is_as_idle_as_anyone(db):
    house, (a, b, c) = home(db)
    sat_about(db, a, b)
    did(db, c, "stay", NOON - 34 * 60)  # on the sofa since then: no turn of hers in the last half hour
    assert together.sitting_about(db, c["id"], NOON)
    assert together.thought(db, house, a, NOON).startswith("大家都闲了好一阵了：阿紫、小夏")
    # Something else twenty minutes ago and she is not; an hour ago, with sitting about since, and she is.
    did(db, b, "water", NOON - 20 * 60, "给《胖胖》浇了水")
    assert not together.sitting_about(db, b["id"], NOON)
    did(db, c, "note", NOON - 60 * 60, "写了《窗外》")
    assert together.sitting_about(db, c["id"], NOON)


def test_not_when_someone_is_talking_or_she_herself_is_busy(db):
    house, (a, b, c) = home(db)
    sat_about(db, a, b, c)
    said(db, b, "有人在吗", NOON - 300)  # the chat is not quiet
    assert together.thought(db, house, a, NOON) == ""
    assert together.thought(db, house, a, NOON - 300 + together.SILENT + 1) != ""


def test_who_counts_as_around_and_as_bored(db):
    house, (a, b, c) = home(db)
    sat_about(db, a, b)
    did(db, c, "note", NOON - 700, "写了《窗外》")
    did(db, c, "stay", NOON - 600)
    # One of them busy with something of her own does not stop the other two being bored...
    assert together.thought(db, house, a, NOON).startswith("大家都闲了好一阵了：阿紫也都只是待着")
    # ...but she herself, having just done something, is not.
    assert together.thought(db, house, c, NOON) == ""
    # Asleep, out, or with her plan run out: not someone to start anything with.
    house.where[b["id"]]["why"] = "sleep"
    assert [m["name"] for m in together.around(db, house)] == ["大阪", "小夏"]
    did(db, c, "note", NOON + together.AGAIN - 300, "又写了一篇")
    assert together.thought(db, house, a, NOON + together.AGAIN + 1) == ""  # the only other one around is busy
    house.where[b["id"]].pop("why")
    conn = connections.add(db, {"name": "套餐", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.change(db, b["id"], {**members.get(db, b["id"]), "aliases": [], "connection_id": conn["id"]})
    error = "API error (status 402 Payment Required): usage balance exhausted"
    ledger.record(db, conn, "m", ledger.Usage(), purpose="chat", by_owner=False, ms=1, member=b["id"], error=error)
    assert [m["name"] for m in together.around(db, house)] == ["大阪", "小夏"]


def test_alone_at_home_there_is_nobody_to_do_anything_with(db):
    house, (only,) = home(db, names=("大阪",))
    sat_about(db, only)
    assert together.thought(db, house, only, NOON) == ""


def test_what_she_starts_is_in_front_of_everyone_while_they_keep_at_it(db):
    house, (a, b, c) = home(db)
    names = {m["id"]: m["name"] for m in (a, b, c)}
    assert together.start(db, a["id"], "  ", NOON) is None and together.going(db, NOON) is None
    begun = together.start(db, a["id"], "成语接龙：我说一个，下一个人接最后一个字", NOON)
    assert begun["by"] == a["id"] and together.going(db, NOON + 60)["what"].startswith("成语接龙")
    [mine] = together.told(db, a["id"], names, NOON + 120)
    assert mine.startswith("[大家正在一起做的事] 你 2 分钟前起的头：成语接龙：我说一个，下一个人接最后一个字。")
    assert mine.endswith("有人接就接着来，没人接也没事。")
    [theirs] = together.told(db, b["id"], names, NOON + 120)
    assert theirs.startswith("[大家正在一起做的事] 大阪 2 分钟前起的头：成语接龙")
    assert "手头有自己的事就忙自己的" in theirs
    # It is the first thing each of them is told, in the chat as in her own time; and nobody is asked to think
    # of something else meanwhile, nor can a second thing be started on top of it.
    family = members.all_(db)
    assert see(db, house, members.get(db, b["id"]), family, set(), now=NOON + 120).startswith("[大家正在一起做的事]")
    sat_about(db, a, b, c)
    assert together.thought(db, house, b, NOON + 120) == ""
    assert together.start(db, b["id"], "猜东西", NOON + 120) is None
    # Nobody takes it up: it lapses half an hour on. They keep at it: it goes on, ten minutes past the last line,
    # but not for ever.
    assert together.going(db, NOON + together.LASTS + 1) is None
    said(db, b, "一马当先", NOON + together.LASTS - 60)
    assert together.going(db, NOON + together.LASTS + 1) and together.going(db, NOON + together.LASTS + 600) is None
    said(db, c, "先见之明", NOON + together.AT_MOST - 30)
    assert together.going(db, NOON + together.AT_MOST + 1) is None
    assert together.told(db, b["id"], names, NOON + together.AT_MOST + 1) == []


def test_she_thinks_of_a_game_tells_the_others_and_it_is_kept(db):
    house, (a, b, c) = home(db)
    sat_about(db, a, b, c)
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if "现在想做什么" not in prompt:
            return "{}"
        return json.dumps(
            {
                "action": "share",
                "message": "大家都闲着，来玩故事接龙吧，我先起个头：昨晚客厅的灯自己亮了",
                "together": "故事接龙：每人接一句，把故事往下编",
                "reason": "大家都发呆，想找点事一起玩",
            },
            ensure_ascii=False,
        )

    async def talk(member, system, prompt):
        return "嗯"

    chat = Conversation(db, ask=talk, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask, now=lambda: NOON)

    async def go():
        done = await life.run(members.get(db, a["id"]))
        await chat.wait_idle()
        return done

    done = asyncio.run(go())
    # The question was put to her as a stray thought, with where to write what she starts.
    assert "[随便想到的] 大家都闲了好一阵了：阿紫、小夏也都只是待着" in prompts[0]
    assert ', "together": ""}' in prompts[0]
    assert done["action"] == "share" and done["summary"].endswith("，想拉大家一起：故事接龙：每人接一句，把故事往下编")
    assert [m.text for m in chat.messages if m.speaker_id == a["id"]][0].startswith("大家都闲着，来玩故事接龙吧")
    assert together.going(db, NOON + 60)["by"] == a["id"]
    # Someone who was not bored is not asked, and is not offered the field.
    prompts.clear()
    did(db, b, "note", NOON + 30, "写了《窗外》")
    asyncio.run(life.run(members.get(db, b["id"])))
    assert "大家都闲了好一阵了" not in prompts[0] and '"together"' not in prompts[0]
    assert "[大家正在一起做的事] 大阪" in prompts[0]  # but she knows what is going on


def test_with_the_game_table_there_the_thought_says_so(db):
    """Sent to the chat for a game that needs nothing, nobody had sat down at the table (lively.md, 116)."""
    house, (a, b, c) = home(db)
    sat_about(db, a, b, c)
    asked = together.thought(db, house, a, NOON, table=True)
    assert together.TABLE in asked and "不用东西就能玩" not in asked
    assert "不用东西就能玩的小游戏" in together.thought(db, house, b, NOON)

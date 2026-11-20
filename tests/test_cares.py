"""What she cannot put down: it stays, it builds, it gets her going, and only she closes it (cares.py)."""

import asyncio
import random

import pytest
from fastapi.testclient import TestClient

from nookling import cares, members, owner, urge
from nookling.app import HOME_CHAT, create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database

HOUR, DAY = 3600.0, 86400.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def row(at=0.0, touched=None, tries=0):
    return {"at": at, "touched": at if touched is None else touched, "tries": tries}


def test_it_builds_the_longer_it_is_left_and_lets_up_when_she_goes_after_it():
    assert cares.pull(row(), 0) == pytest.approx(0.3)  # on her mind at once
    assert cares.pull(row(), 3 * HOUR) == pytest.approx(0.65)
    assert cares.pull(row(), 6 * HOUR) == pytest.approx(1.0)
    assert cares.pull(row(), 4 * HOUR) < cares.URGE < cares.pull(row(), 5 * HOUR)  # then she does not wait her turn
    assert cares.pull(row(touched=6 * HOUR, tries=1), 6 * HOUR) == pytest.approx(0.3 * 0.85)  # she just tried
    assert cares.pull(row(touched=6 * HOUR, tries=1), 12 * HOUR) == pytest.approx(0.85)
    assert cares.pull(row(tries=2), DAY) < cares.URGE  # twice for nothing: it no longer gets her going


def test_left_alone_for_days_it_fades_and_is_gone(db):
    assert cares.pull(row(), DAY) == pytest.approx(1.0)
    assert cares.pull(row(), 5 * DAY) == pytest.approx(0.5)
    cares.add(db, "m-a", "松绳后关节靠什么回弹", "video", now=0.0)
    assert cares.open_(db, "m-a", 10 * DAY)
    assert cares.open_(db, "m-a", 13 * DAY) == []
    cares.sweep(db, 13 * DAY)
    assert db.one("SELECT status FROM cares")["status"] == "faded"


def test_the_same_thing_again_is_not_two_and_too_many_push_out_the_weakest(db):
    first = cares.add(db, "m-a", "松绳后关节靠什么回弹", "video", now=0.0)
    assert cares.add(db, "m-a", "松绳以后关节靠什么回弹", "video", now=10.0) == first
    assert cares.add(db, "m-a", "嗯", now=0.0) is None and cares.add(db, "m-a", "", now=0.0) is None
    for i, other in enumerate(
        ("那台街机到底存不存在", "脏冰化出来的水能不能喝", "旧电信楼怎么改冷却", "猫为什么会写作文")
    ):
        cares.add(db, "m-a", other, now=HOUR * (i + 1))
    assert len(cares.open_(db, "m-a", 6 * HOUR)) == 5
    cares.add(db, "m-a", "又来了一件新的想知道的", now=6 * HOUR)
    still = [r["text"] for r in cares.open_(db, "m-a", 6 * HOUR)]
    assert len(still) == 5 and "又来了一件新的想知道的" in still
    assert "猫为什么会写作文" not in still  # the one that had built up least
    assert cares.add(db, "m-b", "松绳后关节靠什么回弹", now=0.0) != first  # each her own


def test_only_she_closes_it(db):
    one = cares.add(db, "m-a", "松绳后关节靠什么回弹", now=0.0)
    assert cares.settle(db, "m-b", one, "不是我的", now=1.0) is None
    assert cares.settle(db, "m-a", one, "  ", now=1.0) is None  # nothing found out, nothing closed
    assert cares.settle(db, "m-a", "不是编号", "x") is None
    assert cares.tried(db, "m-a", one, now=HOUR)["id"] == one
    assert db.one("SELECT tries, touched FROM cares")["tries"] == 1
    got = cares.settle(db, "m-a", str(one), "靠另一根钢丝拉回来", now=2 * HOUR)
    assert got["answer"] == "靠另一根钢丝拉回来" and cares.open_(db, "m-a", 2 * HOUR) == []
    assert cares.settle(db, "m-a", one, "再说一遍", now=3 * HOUR) is None
    two = cares.add(db, "m-a", "那台街机到底存不存在", now=0.0)
    assert cares.let_go(db, "m-a", two, now=HOUR)["id"] == two
    assert [r["status"] for r in cares.view(db, "m-a", 3 * HOUR)["closed"]] == ["settled", "dropped"]


def test_she_is_told_what_she_left_open_as_it_stands(db):
    one = cares.add(db, "m-a", "松绳后关节靠什么回弹", now=0.0)
    cares.tried(db, "m-a", one, now=DAY)
    cares.tried(db, "m-a", one, now=2 * DAY)
    head, line = cares.words(db, "m-a", 3 * DAY)
    assert "接着弄、先放一放、到此为止，都由你说" in head
    assert line == f"- [{one}] 3 天前：松绳后关节靠什么回弹（去找过 2 回，还没弄明白）"
    assert cares.listed(db, "m-a", 3 * DAY) == f"[{one}] 松绳后关节靠什么回弹"
    assert cares.words(db, "m-b", 3 * DAY) == []


def test_what_is_said_can_touch_it(db):
    cares.add(db, "m-a", "松绳后关节靠什么回弹", now=0.0)
    assert cares.touches(db, "m-a", "作者说关节是靠弹片回弹的", now=1.0)
    assert not cares.touches(db, "m-a", "今天的拉面好咸", now=1.0)
    assert not cares.touches(db, "m-a", "这个到底是什么", now=1.0)  # words that say nothing
    assert not cares.touches(db, "m-b", "作者说关节是靠弹片回弹的", now=1.0)
    said = urge.wants_to_speak(
        {"name": "甲"}, pending=False, replies=0, answering=False, to_all=False, named=False, follows=False,
        interested=False, said=0, liveliness=1, crowding=0.4, owner="小林", care=True,
    )  # fmt: skip
    assert "说到她放不下的事" in said.explain()


def test_the_tag_in_the_chat():
    text, found = cares.take_tags("原来是这样 [弄明白:3|靠另一根线拉回来] 哈哈[弄明白：12｜就是个传说]")
    assert text == "原来是这样  哈哈" and found == [(3, "靠另一根线拉回来"), (12, "就是个传说")]
    assert cares.take_tags("没有标记") == ("没有标记", [])


# ---- in the chat ----


def test_found_out_in_the_chat_it_is_closed_and_the_tag_is_not_shown(db):
    a = members.add(db, {"name": "甲"})
    one = cares.add(db, a["id"], "松绳后关节靠什么回弹", "video")

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(line_pause=(0, 0)), rng=random.Random(1))
        family = chat._family()
        return await chat._publish(family[0], f"原来是这样 [弄明白:{one}|靠另一根钢丝拉回来]", family)

    posted = asyncio.run(go())
    assert posted.text == "原来是这样"
    assert db.one("SELECT status, answer FROM cares")["answer"] == "靠另一根钢丝拉回来"
    kept = db.one("SELECT importance, pinned FROM memories WHERE text LIKE '弄明白了%'")
    assert (kept["importance"], kept["pinned"]) == (3, 0)  # it weighs more when it comes up; it doesn't always come up


def test_something_of_her_own_waits_for_a_gap_and_is_dropped_if_none_comes(db):
    a, b = members.add(db, {"name": "甲"}), members.add(db, {"name": "乙"})
    waits = RoundConfig(follow_up_chance=0.0001, gap=120.0, held_for=1800.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=None, config=waits, rng=random.Random(1))
        chat._append(b["id"], "乙", "这面好咸", [])
        assert chat.offer(a["id"], "火箭又推迟了") is True and len(chat.messages) == 1  # others are mid-talk
        assert chat.offer(a["id"], "  ") is False
        now = chat.messages[-1].ts
        chat.glance(now=now + 60)
        assert len(chat.messages) == 1
        chat.glance(now=now + 121)
        assert [m.text for m in chat.messages] == ["这面好咸", "火箭又推迟了"] and chat.held == []
        await chat.wait_idle()
        chat._append(b["id"], "乙", "还在聊", [])
        assert chat.offer(a["id"], "等不到的话") is True
        chat.glance(now=chat.messages[-1].ts + 1801)  # nobody stopped for half an hour: let it go
        assert chat.held == [] and "等不到的话" not in [m.text for m in chat.messages]

    asyncio.run(go())
    assert HOME_CHAT.gap == 120


def test_without_the_setting_it_is_said_at_once_as_before(db):
    a, b = members.add(db, {"name": "甲"}), members.add(db, {"name": "乙"})

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(follow_up_chance=0.0001), rng=random.Random(1))
        chat._append(b["id"], "乙", "这面好咸", [])
        said = chat.offer(a["id"], "火箭又推迟了")
        await chat.wait_idle()
        return said

    assert asyncio.run(go()).text == "火箭又推迟了"


def test_the_family_page_shows_them(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    made = client.post("/api/members", json={"name": "大阪", "interests": "下围棋、神话传说"}).json()
    cares.add(db, made["id"], "松绳后关节靠什么回弹", "video")
    done = cares.add(db, made["id"], "那台街机到底存不存在", "video")
    cares.settle(db, made["id"], done, "不存在，是后来的人编的")
    shown = next(m for m in client.get("/api/members").json()["members"] if m["id"] == made["id"])
    assert [c["text"] for c in shown["cares"]["open"]] == ["松绳后关节靠什么回弹"]
    assert shown["cares"]["closed"][0]["answer"] == "不存在，是后来的人编的"
    assert [x["name"] for x in shown["taste"]["start"]] == ["下围棋", "神话传说"]
    db.close()


# ---- something to show outside, and waiting to hear back ----


def test_something_to_show_waits_its_turn_and_is_closed_by_posting_it(db):
    a = members.add(db, {"name": "甲"})["id"]
    out = cares.add(db, a, "城堡的墙会顺着路自己长出拱门", "chat", 0, kind="out")
    assert cares.add(db, a, "刚收拾好的卧室（换了窗帘）", "home", 1, kind="out") is None  # the first is kept
    assert cares.add(db, a, "松绳后关节靠什么回弹", "video", 2)  # what she wonders is apart from it
    assert cares.settle(db, a, out, "发了") is None  # saying so does not post it
    back = cares.posted(db, a, "小黑盒", "我家城堡的墙会自己长出拱门", 10)
    assert db.one("SELECT status, answer FROM cares WHERE id = ?", (out,)) == {
        "status": "settled",
        "answer": "在小黑盒发了：我家城堡的墙会自己长出拱门",
    }
    assert db.one("SELECT kind, text FROM cares WHERE id = ?", (back,)) == {
        "kind": "back",
        "text": "在小黑盒说的「我家城堡的墙会自己长出拱门」",
    }
    assert cares.heard(db, a, "路过的人", "好可爱，求地址", 20)["answer"] == "路过的人回了：好可爱，求地址"
    assert cares.heard(db, a, "又一个", "再说一句", 30) is None  # nothing left waiting
    assert [r["kind"] for r in cares.open_(db, a, 40)] == ["wonder"]


def test_an_answer_is_waited_on_for_hours_and_given_up_on_in_days():
    back, out, wonder = row() | {"kind": "back"}, row() | {"kind": "out"}, row()
    assert cares.pull(back, 3 * HOUR) == pytest.approx(1.0)  # the replies have had time to come
    assert cares.pull(out, 4 * HOUR) == pytest.approx(1.0)
    assert cares.pull(wonder, 3 * HOUR) < 1.0
    assert cares._most(back, 3 * DAY) > cares.FADED > cares._most(back, 4 * DAY)  # nobody answered: that's all
    assert cares._most(wonder, 4 * DAY) > cares.FADED


def test_she_is_told_each_kind_as_it_is(db):
    a = members.add(db, {"name": "甲"})["id"]
    cares.add(db, a, "城堡的墙会顺着路自己长出拱门", "chat", 0, kind="out")
    cares.posted(db, a, "小黑盒", "我家的猫会开门", 0)
    cares.add(db, a, "松绳后关节靠什么回弹", "video", 0)
    said = "\n".join(cares.words(db, a, 2 * HOUR))
    assert "想拿平板发出去给外面的人看看：城堡的墙" not in said  # posted: done
    assert "2 小时前在小黑盒说的「我家的猫会开门」，想看看有没有人回" in said
    assert cares.listed(db, a, 2 * HOUR).endswith("松绳后关节靠什么回弹")  # what she can find out, only
    back = cares.open_(db, a, 2 * HOUR, "back")[0]
    assert cares.what_pulls(back) == "想看看在小黑盒说的「我家的猫会开门」有没有人回"
    assert "heard" in cares.purpose(back) and cares.purpose(None) == ""


def test_what_she_sends_out_and_hears_on_the_tablet_closes_them(db):
    from nookling import repairs

    a = members.add(db, {"name": "甲"})["id"]
    cares.add(db, a, "城堡的墙会顺着路自己长出拱门", "chat", 0, kind="out")
    repairs._remember_echo(db, {"kind": "posted", "who": a, "at": 10, "where": "小黑盒", "what": "我家城堡会长门"})
    assert [r["kind"] for r in cares.open_(db, a, 20)] == ["back"]
    repairs._remember_echo(db, {"kind": "heard", "who": a, "at": 30, "from_who": "路人", "what": "真好看"})
    assert cares.open_(db, a, 40) == []


def test_something_she_brought_up_and_someone_took_up_is_told_once(db):
    a, b = members.add(db, {"name": "甲"}), members.add(db, {"name": "乙"})
    taken = []

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(follow_up_chance=0.0001, line_pause=(0, 0)))
        chat.taken_up = lambda who, what, by: taken.append((who, what, by["name"]))
        said = chat.post(a["id"], "那个林间小世界\n墙会自己长出拱门")
        await chat.wait_idle()
        assert chat.own[said.id] == (a["id"], "那个林间小世界\n墙会自己长出拱门")
        family = {m["id"]: m for m in chat._family()}
        await chat._publish(family[b["id"]], "哈哈", list(family.values()), said)  # takes nothing up
        await chat._publish(family[a["id"]], "真的会长出来", list(family.values()), said)  # nor does she herself
        assert taken == []
        await chat._publish(family[b["id"]], "建歪了它也能接上吗", list(family.values()), said)
        await chat._publish(family[b["id"]], "我也想试试", list(family.values()), said)

    asyncio.run(go())
    assert taken == [(a["id"], "那个林间小世界\n墙会自己长出拱门", "乙")]


def test_an_answer_to_someone_is_not_hers_to_show(db):
    a = members.add(db, {"name": "甲"})
    members.add(db, {"name": "乙"})

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(follow_up_chance=0.0001, line_pause=(0, 0)))
        said = chat.post(a["id"], "乙，回你那句：躺着也能看，发来吧")
        await chat.wait_idle()
        return said.id in chat.own

    assert asyncio.run(go()) is False


def test_what_she_brings_up_herself_is_marked_hers_and_an_answer_is_not(db):
    from nookling import transcript

    a = members.add(db, {"name": "甲"})
    members.add(db, {"name": "乙"})

    async def go():
        chat = Conversation(db, ask=None, config=RoundConfig(follow_up_chance=0.0001, line_pause=(0, 0)))
        chat.post(a["id"], "白鲸会吹口哨\n声音还挺尖")
        await chat.wait_idle()
        chat.post(a["id"], "乙，回你那句：躺着也能看，发来吧")
        await chat.wait_idle()

    asyncio.run(go())
    (go_,) = transcript.brought_up(db, a["id"], 0.0, 10)
    assert [m.text for m in go_] == ["白鲸会吹口哨", "声音还挺尖"]  # one go, two lines; the answer isn't in it


def test_english_is_matched_by_whole_words_and_chinese_by_two_characters(db):
    assert cares._pairs("SpaceX的Starship第5次试飞") == {"spacex", "starship", "次试", "试飞"}
    cares.add(db, "m-a", "Starship 第五次试飞为什么推迟", now=0.0)
    assert not cares.touches(db, "m-a", "star wars 和 start 都不相干", now=1.0)  # two letters in common is nothing
    assert cares.touches(db, "m-a", "starship 又推迟了", now=1.0)  # a whole word and a Chinese piece
    cares.add(db, "m-b", "rocket lab 的 neutron 什么时候首飞", now=0.0)
    assert cares.touches(db, "m-b", "Rocket Lab 说 Neutron 明年", now=1.0)  # English alone
    assert not cares.touches(db, "m-b", "rock music 和 neutral 的颜色", now=1.0)
    assert cares._pairs("ai 和 go") == set()  # too short to say what it is about


def test_once_they_have_talked_what_waited_for_her_waits_till_tomorrow(db):
    """It woke each time they were in one room, sent her to say it again, and woke again (lively.md, 116)."""
    now = 1_800_000_000.0
    waiting = cares.add(db, "m-a", "想问问阿紫那本书读到哪了", "", now)
    cares.step(db, "m-a", waiting, "pause", waits="member:m-b", now=now)
    woke = cares.add(db, "m-a", "想跟阿紫说说那只猫怎么不吃", "", now)
    cares.step(db, "m-a", woke, "pause", waits="member:m-b", now=now)
    db.execute("UPDATE cares SET status = 'open', woke = ? WHERE id = ?", (now + 30, woke))  # she came in
    other = cares.add(db, "m-a", "想问问小满下回拍照站哪", "", now)
    cares.step(db, "m-a", other, "pause", waits="member:m-c", now=now)
    cares.talked(db, "m-a", "m-b", now + 60)
    got = {r["id"]: r for r in db.all("SELECT id, status, waits, waits_since, woke FROM cares")}
    for cid in (waiting, woke):
        assert got[cid] == {"id": cid, "status": "paused", "waits": "tomorrow", "waits_since": now + 60, "woke": 0}
    assert got[other]["waits"] == "member:m-c"  # someone else's

"""What she cannot go after now is set aside: it gets her no turn, it does not fade, she is told of it in one line,
and it is where it was when the outside comes back (lively.md, 64)."""

import json
import random

import pytest

from nookling import budget, cares, connections, homeclock, ledger, members, owner, reach
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import PULLED, Scheduler

HOUR, DAY = 3600.0, 86400.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


@pytest.fixture
def outside(monkeypatch):
    """What of the outside can be reached, as the test says: ``outside.tools``, ``outside.reading``."""

    class Reach:
        tools, reading = False, False

    monkeypatch.setattr(reach, "any_tools", lambda db: Reach.tools)
    monkeypatch.setattr(reach, "reading_on", lambda db: Reach.reading)
    return Reach


def test_what_going_after_it_takes():
    assert cares.needs({"kind": "wonder", "source": "bilibili"}) == "outside"
    assert cares.needs({"kind": "wonder", "source": "read"}) == "outside"
    assert cares.needs({"kind": "wonder", "source": "look"}) == ""
    assert cares.needs({"kind": "wonder", "source": "chat"}) == "" and cares.needs({"source": ""}) == ""
    assert cares.needs({"kind": "out", "source": "chat"}) == "tools"  # posting takes the tablet, wherever it came up
    assert cares.needs({"kind": "back", "source": "phone"}) == "tools"
    assert cares.needs({"kind": "tell", "source": "tell:m-b"}) == ""


def test_with_the_outside_off_it_is_set_aside_and_what_can_be_done_at_home_is_not(db, outside):
    far = cares.add(db, "m-a", "81年那封信到底登在哪本杂志上", "browse", now=0.0)
    near = cares.add(db, "m-a", "空着的四个框是不是还等着放照片", "look", now=5 * HOUR)
    cares.sweep(db, 6 * HOUR)
    rows = cares.open_(db, "m-a", 6 * HOUR)
    assert [(r["id"], r["aside"]) for r in rows] == [(near, False), (far, True)]  # though the far one pulls harder
    assert rows[1]["pull"] == pytest.approx(1.0) and rows[0]["pull"] < cares.URGE
    assert cares.strongest(db, "m-a", 6 * HOUR)["id"] == near
    assert [r["id"] for r in cares.on_mind(db, "m-a", 6 * HOUR)] == [near]
    assert cares.listed(db, "m-a", 6 * HOUR) == f"[{near}] 空着的四个框是不是还等着放照片"
    cares.let_go(db, "m-a", near)
    assert cares.strongest(db, "m-a", 6 * HOUR) is None and cares.on_mind(db, "m-a", 6 * HOUR) == []
    assert cares.view(db, "m-a", 6 * HOUR)["open"][0]["aside"] is True


def test_set_aside_it_does_not_fade_and_is_where_it_was_when_the_outside_is_back(db, outside):
    one = cares.add(db, "m-a", "MeerKAT 到底测没测它", "browse", now=0.0)
    cares.sweep(db, 3 * HOUR)  # set aside three hours in: pulling 0.65
    assert cares.open_(db, "m-a", 3 * HOUR)[0]["pull"] == pytest.approx(0.65)
    cares.sweep(db, 20 * DAY)  # long past when it would have gone
    (row,) = cares.open_(db, "m-a", 20 * DAY)
    assert db.one("SELECT status FROM cares")["status"] == "open" and row["pull"] == pytest.approx(0.65)
    assert json.loads(db.one("SELECT value FROM home WHERE key = 'cares_aside'")["value"]) == {str(one): 3 * HOUR}

    outside.tools = True
    back = 20 * DAY
    cares.sweep(db, back)
    (row,) = cares.open_(db, "m-a", back)
    assert not row["aside"] and row["pull"] == pytest.approx(0.65)  # where it was
    assert row["at"] == pytest.approx(back - 3 * HOUR) and row["touched"] == pytest.approx(back - 3 * HOUR)
    assert json.loads(db.one("SELECT value FROM home WHERE key = 'cares_aside'")["value"]) == {}
    assert cares.open_(db, "m-a", back + 3 * HOUR)[0]["pull"] == pytest.approx(1.0)  # and it builds from there
    cares.sweep(db, back + 13 * DAY)
    assert db.one("SELECT status FROM cares")["status"] == "faded"  # left alone, it goes as before


def test_the_reading_list_alone_is_enough_to_go_after_a_question_but_not_to_post(db, outside):
    outside.reading = True
    cares.add(db, "m-a", "这篇没写租金到底涨到多少", "read", now=0.0)
    cares.add(db, "m-a", "家里新挂的那张合照", "chat", now=0.0, kind="out")
    cares.sweep(db, HOUR)
    assert {r["kind"]: r["aside"] for r in cares.open_(db, "m-a", HOUR)} == {"wonder": False, "out": True}
    outside.reading = False
    cares.sweep(db, 2 * HOUR)
    assert all(r["aside"] for r in cares.open_(db, "m-a", 2 * HOUR))


def test_she_is_told_of_them_in_one_line_and_not_as_something_on_her_mind(db, outside):
    assert cares.words(db, "m-a", 0.0) == []
    texts = ("小岛的随笔到底提没提过城与城，得找日文原书的目录", "81年那封信到底登在哪本杂志上", "MeerKAT 到底测没测它",
             "现役那32个里到底谁会排上那一趟")  # fmt: skip
    ids = [cares.add(db, "m-a", text, "browse", now=float(i)) for i, text in enumerate(texts)]
    cares.sweep(db, HOUR)
    head, line = cares.words(db, "m-a", HOUR)
    assert head.startswith("[放不下的事]")
    assert line.startswith("- 先放着的（要等外面能打开才查得了。没丢，到时候接着查；现在不用为它们做什么）：")
    assert f"[{ids[0]}] 小岛的随笔到底提没提过城与城，得找日…" in line and line.endswith("，一共 4 件")
    assert line.count("[") == 3  # three of them named
    near = cares.add(db, "m-a", "空着的四个框是不是还等着放照片", "look", now=HOUR)
    cares.sweep(db, 2 * HOUR)
    lines = cares.words(db, "m-a", 2 * HOUR)
    assert len(lines) == 3 and lines[1].startswith(f"- [{near}] ") and lines[2].startswith("- 先放着的")
    assert cares.touches(db, "m-a", "那个 MeerKAT 到底测了没有")  # she may still talk of them


def test_what_is_set_aside_does_not_make_room_for_what_comes_up_at_home(db, outside):
    out_there = ("那台街机到底存不存在", "脏冰化出来的水能不能喝", "旧电信楼怎么改冷却", "猫为什么会写作文",
                 "松绳后关节靠什么回弹")  # fmt: skip
    far = [cares.add(db, "m-a", text, "browse", now=float(i)) for i, text in enumerate(out_there)]
    cares.sweep(db, HOUR)
    at_home = ("沙发是谁挪过来的", "台灯怎么换了个颜色", "地毯上那块印子哪来的", "座钟为什么停了",
               "镜子里扎法怎么看出三样", "书架最上层放的是什么")  # fmt: skip
    for i, text in enumerate(at_home):
        cares.add(db, "m-a", text, "look", now=HOUR + i)
    rows = cares.open_(db, "m-a", 2 * HOUR)
    assert len([r for r in rows if not r["aside"]]) == 5  # of those at home, the weakest gave way
    assert {r["id"] for r in rows if r["aside"]} == set(far)  # none of those waiting was pushed out


# ---- it gets her no turn ----


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_it_gets_her_no_turn_while_it_is_set_aside_and_does_again_after(tmp_path, monkeypatch, outside):
    clock = Clock()
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        return "{}"

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask, tell=lambda event: None, now=clock)
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)
    assert s.due() == []  # just started
    cares.add(db, a["id"], "松绳后关节靠什么回弹", "bilibili", clock())
    s.next_at = {a["id"]: clock.t + 100 * HOUR}  # her own turn is days off
    clock.t += 6 * HOUR
    assert s.due() == []  # it would have pulled her by now: the outside is off
    assert cares.open_(db, a["id"], clock())[0]["aside"]
    home = cares.add(db, a["id"], "座钟是谁挪到这儿来的", "look", clock())
    clock.t += 6 * HOUR
    assert [why for _, why in s.due()] == [f"{PULLED}座钟是谁挪到这儿来的"]  # what she can go and see still does
    cares.let_go(db, a["id"], home)
    outside.tools = True
    s.pulled.clear()
    clock.t += 60
    # Back, and where it was when it was set aside: pulling all it could, so it has her at once.
    assert [why for _, why in s.due()] == [f"{PULLED}松绳后关节靠什么回弹"]
    assert not cares.open_(db, a["id"], clock())[0]["aside"]
    db.close()


def test_tired_what_she_carries_waits_for_her_own_turn(tmp_path, monkeypatch):
    """lively.md, 128: called up by what was on her mind, she lay down; the next time it was something else."""
    clock = Clock()
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        return "{}"

    life = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=lambda event: None, now=clock)
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)
    s.due()
    cares.add(db, a["id"], "座钟是谁挪到这儿来的", "look", clock())
    s.next_at = {a["id"]: clock.t + 100 * HOUR}
    clock.t += 6 * HOUR
    left = [budget.TIRED_AT - 1]
    monkeypatch.setattr(budget, "energy", lambda db, m, now=None: {"left": left[0]})
    assert s.due() == []
    left[0] = budget.TIRED_AT
    assert [why for _, why in s.due()] == [f"{PULLED}座钟是谁挪到这儿来的"]
    db.close()

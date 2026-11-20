"""Open threads (n3-memory.md, 3): found when tidying or tagged in a reply, taken up when their day comes."""

import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from test_life import Clock, home, run, scheduler
from test_tidy import Model, chat

from nookling import budget, homeclock, ledger, memory, owner, tidy
from nookling.db import Database

ZONE = ZoneInfo("Asia/Shanghai")
SATURDAY = datetime(2026, 10, 31, 15, 0, tzinfo=ZONE).timestamp()


def local(ts):
    return datetime.fromtimestamp(ts, ZONE).strftime("%m-%d %a %H:%M")


@pytest.fixture
def clock(monkeypatch):
    c = Clock(SATURDAY)
    monkeypatch.setattr(budget, "clock", c)
    monkeypatch.setattr(ledger, "clock", c)
    monkeypatch.setattr(memory, "clock", c)
    return c


@pytest.fixture
def db(tmp_path, clock):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


@pytest.mark.parametrize(
    ("words", "meant"),
    [
        ("明天", "11-01 Sun 10:00"),
        ("后天", "11-02 Mon 10:00"),
        ("大后天", "11-03 Tue 10:00"),
        ("周三", "11-04 Wed 10:00"),
        ("下周三 15:00", "11-04 Wed 15:00"),
        ("下下周一", "11-09 Mon 10:00"),
        ("3天后", "11-03 Tue 10:00"),
        ("两周后", "11-14 Sat 10:00"),
        ("11月3日晚上", "11-03 Tue 20:00"),
        ("2026-11-05 09:30", "11-05 Thu 09:30"),
        ("1月3日", "01-03 Sun 10:00"),  # next year's
        ("今晚8点", "10-31 Sat 20:00"),
        ("说不清", "11-01 Sun 10:00"),
    ],
)
def test_when_is_read_in_the_homes_time(db, words, meant):
    assert local(memory.when(db, words, SATURDAY)) == meant


def test_a_follow_up_tag_becomes_her_thread_and_is_not_shown(db, clock):
    life, a, _, _, script = home(db, clock)

    async def go():
        life.chat.ask = lambda member, system, prompt: asyncio.sleep(
            0, "加油！[跟进:后天|问问主人面试怎么样]" if member["name"] == "大阪" else "[PASS]"
        )
        life.chat.say("@大阪 我明天面试")
        await life.chat.wait_idle()

    asyncio.run(go())
    said = [m for m in life.chat.messages if m.speaker_id == a["id"]]
    assert said[0].text == "加油！"
    (thread,) = memory.open_threads(db)
    assert (thread["member"], thread["text"], thread["scope"]) == (a["id"], "问问主人面试怎么样", "family")
    assert local(thread["due"]) == "11-02 Mon 10:00" and thread["source"] == f"message:{said[0].id}"


def test_tidying_finds_threads_and_closes_settled_ones(db, clock):
    _, a, b, _, _ = home(db, clock)
    said = chat(db, a, ("owner", "我明天面试，有点紧张"), ("a", "你一定行的！"), ("owner", "对了，搬家很顺利"))
    settled = memory.add(db, b["id"], "thread", "问主人搬家顺不顺利", scope="family", due=said[0].ts)
    model = Model(
        {
            "owner": [],
            "members": [],
            "threads": [
                {"who": "大阪", "text": "问问主人面试怎么样", "when": "后天 19:00"},
                {"who": "阿紫", "text": "阿紫没说话，不该由她接", "when": "明天"},
            ],
            "closes": [settled["id"]],
        }
    )
    t = tidy.Tidier(db, ask=model, present=lambda: True, now=lambda: chat_end(db) + tidy.QUIET + 1)
    asyncio.run(t.step())
    assert f"#{settled['id']} 问主人搬家顺不顺利（阿紫来接" in model.prompts[0] and "（现在是" in model.prompts[0]
    assert memory.get(db, settled["id"])["status"] == "closed"
    (thread,) = memory.open_threads(db)
    assert (thread["member"], thread["text"], local(thread["due"])) == (
        a["id"],
        "问问主人面试怎么样",
        "01-17 Sun 19:00",
    )
    assert thread["source"] == f"message:{said[0].id}"


def chat_end(db):
    return db.one("SELECT max(at) AS at FROM messages")["at"]


def test_when_its_day_comes_she_takes_it_up_and_it_is_closed(db, clock):
    asks = {"action": "share", "reason": "想起来要问", "message": "主人，面试怎么样？"}
    life, a, b, _, script = home(db, clock, 大阪=asks)
    thread = memory.add(db, a["id"], "thread", "问问主人面试怎么样", scope="family", due=SATURDAY + 86400)
    s = scheduler(life, clock)
    s.due()  # everyone's first chance is a while off
    assert [why for _, why in s.due()] == []  # not yet
    clock.t = SATURDAY + 86400 + 60
    picks = s.due()
    assert picks[0][0]["id"] == a["id"] and picks[0][1] == "想起来要接着说：问问主人面试怎么样"  # before plain turns
    why = picks[0][1]
    clock.t += 60
    assert memory.due_thread(db, a["id"], clock.t) is None  # reminded once, not every minute
    done = run(life, a, trigger=why, thread=s.threads.pop(a["id"]))
    assert done["action"] == "share" and "想起来要接着说" in script.calls[0][1]
    assert memory.get(db, thread["id"])["status"] == "closed"


def test_put_off_it_comes_back_a_day_later_and_after_two_weeks_it_is_let_go(db, clock):
    life, a, _, _, _ = home(db, clock)  # she rests: puts it off
    thread = memory.add(db, a["id"], "thread", "问问主人面试怎么样", scope="family", due=SATURDAY)
    s = scheduler(life, clock)
    ((who, why),) = s.due()  # her thread is due already: her turn now, before her first plain chance
    assert who["id"] == a["id"] and why.startswith("想起来")
    run(life, a, trigger=why, thread=s.threads.pop(a["id"]))
    assert memory.get(db, thread["id"])["status"] == "active"
    clock.t += 3600
    assert memory.due_thread(db, a["id"], clock.t) is None
    clock.t += memory.SNOOZE
    assert memory.due_thread(db, a["id"], clock.t)["id"] == thread["id"]
    assert memory.expire(db, SATURDAY + 13 * 86400) == 0
    assert memory.expire(db, SATURDAY + 15 * 86400) == 1
    assert memory.get(db, thread["id"])["status"] == "closed"


def test_her_threads_come_to_mind_with_their_day(db):
    m = memory.add(db, "m-a", "thread", "问问主人面试怎么样", scope="family", due=SATURDAY + 2 * 86400, now=SATURDAY)
    assert "没聊完的：问问主人面试怎么样（10月31日，说好11月2日接着说）" in memory.block(db, [m], "小林")


def test_a_private_talk_can_leave_a_thread_for_one_of_them(db, clock):
    _, a, b, _, _ = home(db, clock)
    lines = [{"member": a["id"], "text": "周末一起看电影？", "at": SATURDAY}]
    tid = db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (SATURDAY, json.dumps([a["id"], b["id"]]), "看电影", json.dumps(lines, ensure_ascii=False)),
    ).lastrowid
    model = Model({"members": [], "threads": [{"who": "阿紫", "text": "约大阪看电影", "when": "周日晚上"}]})
    asyncio.run(tidy.Tidier(db, ask=model, present=lambda: True, now=lambda: SATURDAY).step())
    (thread,) = memory.open_threads(db)
    assert (thread["member"], thread["scope"], thread["source"]) == (b["id"], "private", f"talk:{tid}")
    assert local(thread["due"]) == "11-01 Sun 20:00"


# ---- one that came to nothing comes back later each time (lively.md, 65) ----

DAY = 86400


def came_to(db, member, text, at, action="stay"):
    """A turn the thread got her, and what she did with it."""
    db.execute(
        "INSERT INTO activities (at, member, action, status, trigger) VALUES (?, ?, ?, 'done', ?)",
        (at, member["id"], action, f"想起来要接着说：{text}"),
    )


def test_put_off_with_nothing_done_it_comes_back_later_each_time(db, clock):
    life, a, _, _, _ = home(db, clock)  # she rests: puts it off
    thread = memory.add(db, a["id"], "thread", "去搜搜那台街机有没有人录过", scope="family", due=SATURDAY)
    s = scheduler(life, clock)
    ((_, why),) = s.due()
    first = clock.t
    run(life, a, trigger=why, thread=s.threads.pop(a["id"]))
    clock.t = first + DAY + 3600
    assert memory.due_thread(db, a["id"], clock.t)["id"] == thread["id"]  # its day has come round again...
    assert s._thread(a) is None  # ...and it got her nothing the last time: not yet
    clock.t = first + 2 * DAY + 60
    assert s._thread(a)["id"] == thread["id"]  # two days after
    came_to(db, a, thread["text"], clock.t)  # a second time, and she stayed where she was
    again = clock.t
    clock.t = again + 3 * DAY
    assert s._thread(a) is None
    clock.t = again + 4 * DAY + 60
    assert s._thread(a)["id"] == thread["id"]  # four days after
    for _ in range(3):  # and three times more
        came_to(db, a, thread["text"], clock.t)
    last = clock.t
    clock.t = last + 7 * DAY
    assert s._thread(a) is None
    clock.t = last + 8 * DAY + 60
    assert s._thread(a)["id"] == thread["id"]  # eight days, and no further apart than that


def test_doing_something_about_it_is_not_nothing_and_another_thread_is_not_kept_waiting(db, clock):
    life, a, b, _, _ = home(db, clock)
    read = memory.add(db, a["id"], "thread", "读完那一篇告诉大家讲了什么", scope="family", due=SATURDAY - 60)
    ask = memory.add(db, a["id"], "thread", "问问主人面试怎么样", scope="family", due=SATURDAY)
    s = scheduler(life, clock)
    came_to(db, a, read["text"], clock.t - 3600, action="book")  # she went and read: something came of it
    came_to(db, b, read["text"], clock.t - 3600)  # someone else staying over the same words is not her
    assert s._thread(a)["id"] == read["id"]
    came_to(db, a, read["text"], clock.t - 1800)  # then a turn of it spent staying
    assert s._thread(a)["id"] == ask["id"]  # the one behind it is not kept waiting
    came_to(db, a, ask["text"], clock.t - 60, action="rest")
    assert s._thread(a) is None

"""What she writes at her desk is the diary of her day, from the day as the home recorded it (lively.md, 44)."""

import asyncio
import json
import random

import pytest

from nookling import budget, connections, diary, homeclock, ledger, members, memory, owner, transcript
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import Scheduler

AFTERNOON = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR = 3600


class Clock:
    def __init__(self, t=AFTERNOON):
        self.t = t

    def __call__(self):
        return self.t


class Model:
    """Decides what the test says, and writes what the test says when it is handed a day to write about."""

    def __init__(self, db, conn):
        self.db, self.conn, self.prompts = db, conn, []
        self.decides = {"action": "rest", "reason": "累了"}
        self.writes = {"text": "下午和阿紫猜了半天谜，她一个也没猜对。", "share": "", "felt": "好笑"}

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        if "的日记" in prompt and "今天的记录" in prompt:
            return json.dumps(self.writes, ensure_ascii=False)
        return "嗯"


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
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    yield db, life, a, b, model, clock
    db.close()


def did(db, member, at, summary, action="use", status="done", reason=""):
    db.execute(
        "INSERT INTO activities (at, member, action, status, summary, reason) VALUES (?, ?, ?, ?, ?, ?)",
        (at, member["id"], action, status, summary, reason),
    )


def a_day(db, a, b, now):
    """An afternoon of hers: the net was down, they guessed riddles, she watered a plant three times over."""
    did(db, a, now - 5 * HOUR, "", action="use", status="failed", reason="B站连不上")
    did(db, a, now - 4 * HOUR, "和阿紫玩了猜谜", action="play")
    for i in range(3):
        did(db, a, now - 3 * HOUR + i * 60, "给窗台的绿萝浇了水", action="water")
    did(db, a, now - 2 * HOUR, "", action="tool")  # the home's own bookkeeping, not something she did
    did(db, a, now - HOUR, "坐着发呆", action="rest", status="rest")
    did(db, a, now - 30 * HOUR, "昨天看了一部电影", action="use")  # yesterday's
    db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, '谜底到底是什么', '[]')",
        (now - 3.5 * HOUR, json.dumps([a["id"], b["id"]])),
    )
    transcript.save(db, a["id"], a["name"], "今天还是连不上网", (), now - 4.5 * HOUR)
    transcript.save(db, b["id"], b["name"], "那来猜谜吧", (), now - 4.4 * HOUR)
    memory.add(db, a["id"], "experience", "阿紫给你看了一个有意思的帖子", scope="private", now=now - 2 * HOUR)
    memory.add(db, a["id"], "experience", "和阿紫玩了猜谜", scope="private", felt="好笑", now=now - 4 * HOUR)


def write(life, member, **decision):
    life.ask.decides = {"action": "note", "reason": "想记一下", **decision}

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def test_the_day_as_the_home_recorded_it_is_what_she_is_handed(home):
    db, life, a, b, _, clock = home
    a_day(db, a, b, clock())
    record = diary.record(db, a, members.all_(db), clock())
    assert "12:00 和阿紫玩了猜谜" in record and "15:00 坐着发呆" in record
    assert record.count("给窗台的绿萝浇了水") == 1 and "（这样有 3 回）" in record  # said once, with how often
    assert "11:00 想用家里的东西，没成：B站连不上" in record  # what did not work is part of a day
    assert "12:30 和阿紫私下聊了：谜底到底是什么" in record
    assert "今天你在家里的群聊说了 1 句" in record and "今天还是连不上网" in record and "那来猜谜吧" not in record
    assert "阿紫给你看了一个有意思的帖子" in record.split("别人做的、和你有关的：")[1]
    assert "和阿紫玩了猜谜（当时觉得：好笑）" in record
    assert "昨天看了一部电影" not in record  # the day she lived, no more
    assert diary.record(db, b, members.all_(db), clock()).startswith("和人私下聊的：")  # hers is her own
    assert diary.record(db, a, members.all_(db), clock() - 12 * HOUR) == ""  # before any of it


def test_a_long_day_keeps_its_start_and_its_end(home):
    db, _, a, b, _, clock = home
    for i in range(60):
        did(db, a, clock() - 7 * HOUR + i * 300, f"做了第 {i} 件事")
    lines = diary.record(db, a, members.all_(db), clock()).splitlines()
    assert len(lines) == 1 + diary.DONE_LINES
    assert "做了第 0 件事" in lines[1] and "做了第 59 件事" in lines[-1] and any("中间还有 39 件" in x for x in lines)


def test_she_writes_the_days_entry_and_writing_again_adds_to_it(home):
    db, life, a, b, model, clock = home
    a_day(db, a, b, clock())
    done = write(life, a, topic="猜谜")
    assert (done["status"], done["action"], done["summary"]) == ("done", "note", "写了今天的日记")
    wrote = next(p for p in model.prompts if "今天的记录" in p)
    assert "你想记下：猜谜" in wrote and "写今天（1月15日）的日记" in wrote and "和阿紫玩了猜谜" in wrote
    assert "记录里没有的，不要写成发生过" in wrote and "今天已经写过" not in wrote
    note = db.one("SELECT * FROM notes")
    assert (note["kind"], note["title"], note["member"]) == ("diary", "1月15日", a["id"]) and note["piece"]
    kept = db.one("SELECT text, felt, source FROM memories WHERE text LIKE '写了今天的日记%'")
    assert kept["text"] == "写了今天的日记：下午和阿紫猜了半天谜，她一个也没猜对。" and kept["felt"] == "好笑"

    clock.t += 2 * HOUR
    model.prompts.clear()
    model.writes = {"text": "晚上网还是没好。", "share": "我把今天记下来了", "felt": ""}
    again = write(life, a)
    assert again["summary"] == "在今天的日记里又记了一段，在群里提了一句" and again["ref"] == done["ref"]
    assert "今天已经写过一段" in next(p for p in model.prompts if "今天的记录" in p)
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 1
    assert db.one("SELECT text FROM notes")["text"] == "下午和阿紫猜了半天谜，她一个也没猜对。\n\n晚上网还是没好。"

    clock.t += 24 * HOUR  # the next day has its own
    assert write(life, a)["summary"] == "写了今天的日记，在群里提了一句"
    assert [r["title"] for r in db.all("SELECT title FROM notes ORDER BY id")] == ["1月15日", "1月16日"]


def test_an_evening_not_yet_written_about_is_due_once_and_only_after_a_day_of_something(home):
    db, life, a, b, model, clock = home
    a_day(db, a, b, clock())
    assert diary.due(db, a, clock()) is None  # four in the afternoon
    clock.t += 5 * HOUR  # nine in the evening
    assert diary.due(db, a, clock()) == {"word": "diary", "trigger": "今天的日记还没写"}
    assert diary.due(db, b, clock()) is None  # a day with nothing in it has nothing to write

    done = asyncio.run(life.do(members.get(db, a["id"]), "diary", trigger=diary.TRIGGER, present=False))
    assert (done["status"], done["action"], done["summary"]) == ("done", "note", "写了今天的日记")
    (prompt,) = model.prompts  # no deciding: the one call is the writing
    assert prompt.startswith("天晚了，今天的日记还没写。") and "你决定写" not in prompt
    assert diary.due(db, a, clock()) is None  # written


def test_an_evening_she_sat_down_and_wrote_nothing_is_not_asked_again(home):
    db, life, a, b, model, clock = home
    a_day(db, a, b, clock())
    clock.t += 5 * HOUR
    model.writes = {"text": "", "share": "", "felt": ""}
    done = asyncio.run(life.do(members.get(db, a["id"]), "diary", trigger=diary.TRIGGER))
    assert (done["status"], done["summary"]) == ("done", "在书桌前坐了一会儿，没写")
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0 and diary.due(db, a, clock()) is None


def test_the_evening_goes_by_the_time_the_family_lives_by(home):
    db, _, a, b, _, clock = home
    a_day(db, a, b, clock())
    lived = {"mode": "custom", "timezone": "Asia/Shanghai", "offset": 5 * HOUR}  # they live five hours on
    db.execute("INSERT OR REPLACE INTO home (key, value) VALUES (?, ?)", (homeclock.CLOCK_KEY, json.dumps(lived)))
    assert homeclock.world_at(db, clock()).hour == 21
    assert diary.due(db, a, clock()) is not None and diary.date_of(db, clock()) == "1月15日"
    assert diary.day_start(db, clock()) == pytest.approx(clock() - 21 * HOUR)


def test_a_plain_turn_in_the_evening_goes_to_the_diary_and_anything_else_is_left_alone(home):
    db, life, a, b, model, clock = home
    a_day(db, a, b, clock())
    clock.t += 5 * HOUR
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)

    async def go(chances):
        s.due = lambda: chances
        await asyncio.gather(*s.step())

    asyncio.run(go([(members.get(db, a["id"]), "有人提到你了")]))
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0 and any("现在想做什么" in p for p in model.prompts)
    model.prompts.clear()
    asyncio.run(go([(members.get(db, a["id"]), "该她了"), (members.get(db, b["id"]), "该她了")]))
    assert db.one("SELECT member, kind FROM notes") == {"member": a["id"], "kind": "diary"}
    assert sum("现在想做什么" in p for p in model.prompts) == 1  # the other one decided for herself, as always

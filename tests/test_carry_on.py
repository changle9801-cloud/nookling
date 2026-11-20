"""Carrying something on over days (lively.md, 102): where she got to, putting it off till something comes, ending
it; doing it with others, and not telling the owner yet; what two of them have been through together."""

import asyncio
import json
import random

import pytest

from nookling import budget, cares, connections, homeclock, house_now, ledger, members, owner, threads
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life

NOW = 1_800_000_000.0  # 16:00 in Shanghai
HOUR = 3600.0
DAY = 86400.0


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t


class Model:
    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.decides = {"action": "rest", "reason": "累了"}
        self.prompts = []

    async def __call__(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        return json.dumps(self.decides if "现在想做什么" in prompt else {}, ensure_ascii=False)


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
    made = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in ("大阪", "阿紫", "小满")]
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    yield db, house, life, clock, model, *made
    db.close()


def decide(life, member, **decision):
    life.ask.decides = {"action": "stay", "reason": "想", "doing": "待着", "minutes": 20, **decision}

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def test_she_carries_on_puts_off_till_it_rains_and_it_is_first_on_her_mind_when_it_does(home, monkeypatch):
    db, house, life, clock, model, a, b, c = home
    one = cares.add(db, a["id"], "猫是不是下雨天更爱睡", "look", now=clock())
    decide(life, a, doing="看缺月睡觉", care=one,
           care_step={"how": "继续", "did": "看了它一下午", "stuck": "只看了一次", "next": "再看一次"})  # fmt: skip
    row = db.one("SELECT * FROM cares WHERE id = ?", (one,))
    assert row["status"] == "open" and row["progress"].startswith("看了它一下午（看缺月睡觉")
    assert (row["stuck"], row["next"]) == ("只看了一次", "再看一次")
    clock.t += HOUR
    put_off = {"how": "暂缓", "wait": "下雨的时候", "next": "下雨再看一次，告诉阿紫"}
    decide(life, a, doing="发呆", care=one, care_step=put_off)
    row = db.one("SELECT * FROM cares WHERE id = ?", (one,))
    assert (row["status"], row["waits"], row["next"]) == ("paused", "rain", "下雨再看一次，告诉阿紫")
    assert cares.on_mind(db, a["id"], clock()) == []  # put off: no turn, no pull
    head, *rest = cares.words(db, a["id"], clock())
    assert rest[-1] == f"- 先放一放、等着的（等到了会再想起来）：[{one}] 猫是不是下雨天更爱睡（等下雨）"
    clock.t += 10 * DAY
    cares.sweep(db, clock())
    assert db.one("SELECT status FROM cares WHERE id = ?", (one,))["status"] == "paused"  # it does not fade waiting
    assert threads.wake(db, house, clock()) == []  # not raining
    from nookling.plugins.happenings import simple

    monkeypatch.setattr(simple, "falling", lambda db: "rain")
    assert threads.wake(db, house, clock()) == [(a["id"], one, "下雨了")]
    (top,) = cares.on_mind(db, a["id"], clock())
    assert top["id"] == one and top["pull"] == 1.0 and cares.strongest(db, a["id"], clock())["id"] == one
    _, line = cares.words(db, a["id"], clock())
    assert line.startswith(f"- [{one}] （等的时候到了）")
    assert "下一步：下雨再看一次，告诉阿紫" in line and "经过：" in line and "等到了：下雨了" in line


def test_she_ends_it_with_what_she_came_to(home):
    db, house, life, clock, model, a, b, c = home
    one = cares.add(db, a["id"], "猫是不是下雨天更爱睡", "look", now=clock())
    decide(life, a, care=one, care_step={"how": "结束", "end": "看了三回，下雨不下雨它都睡，是巧合"})
    row = db.one("SELECT * FROM cares WHERE id = ?", (one,))
    assert (row["status"], row["answer"]) == ("settled", "看了三回，下雨不下雨它都睡，是巧合")
    kept = [m["text"] for m in db.all("SELECT text FROM memories WHERE member = ?", (a["id"],))]
    assert "「猫是不是下雨天更爱睡」这件到此为止：看了三回，下雨不下雨它都睡，是巧合" in kept


def test_she_starts_something_with_another_and_not_to_tell_the_owner_yet(home):
    db, house, life, clock, model, a, b, c = home
    decide(life, a, start={"what": "给小林准备个惊喜", "next": "先想送什么", "with": "阿紫", "secret": True})
    (row,) = db.all("SELECT * FROM cares WHERE kind = 'doing'")
    assert (row["member"], json.loads(row["people"]), row["secret"]) == (a["id"], [b["id"]], 1)
    assert row["next"] == "先想送什么"
    mine = cares.words(db, a["id"], clock())
    theirs = cares.words(db, b["id"], clock())
    assert f"- [{row['id']}] 在弄：给小林准备个惊喜（和阿紫一起）（说好先别告诉小林）" in mine[1]
    assert f"- [{row['id']}] 在弄：给小林准备个惊喜（和大阪一起）（说好先别告诉小林）" in theirs[1]
    assert cares.words(db, c["id"], clock()) == []
    # she carries it on too, in her own time: it is hers as much
    decide(life, b, doing="想礼物", care=row["id"], care_step={"how": "继续", "did": "想到送一盆花", "next": "问大阪"})
    log = json.loads(db.one("SELECT log FROM cares WHERE id = ?", (row["id"],))["log"])
    assert log[-1]["by"] == b["id"] and log[-1]["text"].startswith("想到送一盆花")


def test_in_the_chat_one_takes_a_hand_and_another_starts_one(home):
    db, house, life, clock, model, a, b, c = home
    one = cares.start(db, a["id"], "这几天看猫下雨天是不是更爱睡", now=clock())
    family = members.all_(db)
    said = threads.said_in_chat(db, c["id"], family, f"我觉得就是巧合 [接着:{one}|小满觉得只是巧合]", clock())
    assert said == "我觉得就是巧合"
    row = db.one("SELECT * FROM cares WHERE id = ?", (one,))
    assert json.loads(row["people"]) == [c["id"]] and json.loads(row["log"])[-1]["text"] == "小满觉得只是巧合"
    threads.said_in_chat(db, b["id"], family, "好啊 [想做:给小林做个蛋糕|大阪，保密]", clock())
    cake = db.one("SELECT * FROM cares WHERE text = '给小林做个蛋糕'")
    assert cake["member"] == b["id"] and json.loads(cake["people"]) == [a["id"]] and cake["secret"] == 1


def test_waiting_for_one_of_the_family_wakes_it_when_she_is_there(home):
    db, house, life, clock, model, a, b, c = home
    family = members.all_(db)
    one = cares.add(db, a["id"], "想问阿紫那本书的结尾", "chat", now=clock())
    cares.step(db, a["id"], one, "pause", waits=threads.waits("阿紫", family), now=clock())
    house.wander(a["id"], "stand", "kitchen")
    house.wander(b["id"], "stand", "living")
    assert threads.wake(db, house, clock()) == []
    house.wander(b["id"], "stand", "kitchen")
    assert threads.wake(db, house, clock() + 60) == [(a["id"], one, "阿紫这会儿就在你这屋，有空")]
    two = cares.add(db, a["id"], "明天再看看那盆花", "look", now=clock())
    cares.step(db, a["id"], two, "pause", waits=threads.waits("", family), now=clock())  # nothing said: tomorrow
    assert threads.wake(db, house, clock() + HOUR) == []
    assert threads.wake(db, house, clock() + DAY) == [(a["id"], two, "过了一天")]


def test_what_two_of_them_went_through_is_put_in_front_of_them(home):
    db, house, life, clock, model, a, b, c = home
    db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (clock() - HOUR, json.dumps([a["id"], b["id"]]), "玩猜词",
         json.dumps([{"member": "", "text": "这局大阪赢了（大阪 2，阿紫 1）"}])),
    )  # fmt: skip
    db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (clock() - 2 * HOUR, json.dumps([b["id"], a["id"]]), "缺月为什么不让我摸", "[]"),
    )
    cares.start(db, a["id"], "给小林准备个惊喜", people=[b["id"]], now=clock() - 30 * 60)
    shared = threads.between(db, a["id"], b["id"], clock())
    assert shared[0] == "一起在弄「给小林准备个惊喜」"
    assert shared[1] == "一起玩猜词，大阪赢了（大阪 2，阿紫 1）" and shared[2] == "私下聊过「缺月为什么不让我摸」"
    assert threads.between(db, a["id"], c["id"], clock()) == []
    told = house_now.see(db, house, members.get(db, a["id"]), members.all_(db), set(), now=clock())
    assert "[这几天一起经历的]" in told and "- 和阿紫：一起在弄「给小林准备个惊喜」；一起玩猜词" in told
    assert "你们俩这几天一起经历过：一起在弄" in life._been_through(members.get(db, b["id"]), members.get(db, a["id"]))


def test_the_question_says_how_to_carry_on_and_how_to_start(home):
    db, house, life, clock, model, a, b, c = home
    cares.add(db, a["id"], "猫是不是下雨天更爱睡", "look", now=clock())
    decide(life, a)
    (asked,) = [p for n, p in model.prompts if "现在想做什么" in p]
    assert "how 写 继续 / 暂缓 / 结束" in asked and "- start：有件这几天想接着做的事" in asked
    assert '"care_step": {"how": "", "did": "", "stuck": "", "next": "", "wait": "", "end": ""}' in asked

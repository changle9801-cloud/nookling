"""What members do on their own, and who gets to when (n2-alive.md, 1, 2 and 5). Models are scripted fakes."""

import asyncio
import json
import random
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nookling import (
    budget,
    cares,
    chat_prompts,
    connections,
    diary,
    homeclock,
    house_now,
    ledger,
    members,
    memory,
    notes,
    owner,
    plugins,
    tastes,
    traces,
)
from nookling import life as life_mod
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import Life
from nookling.scheduler import PULLED, Scheduler

NOON = 1_800_000_000.0


class Clock:
    def __init__(self, t=NOON):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(budget, "clock", c)
    monkeypatch.setattr(ledger, "clock", c)
    return c


@pytest.fixture
def db(tmp_path, clock):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


class Script:
    """A fake model: decisions by member name, then whatever each prompt asks for. Bills each call as life."""

    def __init__(self, db, conn, **decisions):
        self.db, self.conn, self.decisions = db, conn, decisions
        self.calls = []
        self.chat = None
        self.chat_turns = []  # whether each chat turn was background
        self.note = '```json\n{"title": "窗外的雨", "text": "下午一直在下雨，我想起……"}\n```'
        self.tool_used = True  # when she uses a tool on the furniture, the call is made (and written down)
        self.looked = {}  # what she says after going round a room
        self.used = {"title": "火箭", "text": "看了一段发射直播，倒计时那一下真紧张。"}  # what she says after using it

    async def __call__(self, member, system, prompt):
        self.calls.append((member["name"], prompt))
        ledger.record(
            self.db,
            self.conn,
            "m",
            ledger.Usage(output_tokens=10_000),
            purpose="life",
            by_owner=False,
            member=member["id"],
            ms=1,
        )
        if "现在想做什么" in prompt:
            d = self.decisions.get(member["name"], {"action": "rest", "reason": "累了"})
            return d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)
        if "写给自己" in prompt:
            return self.note
        if "转了转" in prompt:
            return json.dumps(self.looked, ensure_ascii=False)
        if "打开「" in prompt:  # using a tool on the furniture: did she really call it?
            if self.tool_used:
                self.db.execute(
                    "INSERT INTO activities (at, member, action, status, summary) VALUES (?, ?, 'tool', 'done', '')",
                    (0, member["id"]),
                )
            return json.dumps(self.used, ensure_ascii=False)
        if "私聊" in prompt:
            said = sum(1 for line in prompt.splitlines() if line.startswith(("大阪：", "阿紫：")))
            return json.dumps({"message": f"第{said + 1}句", "done": said >= 3}, ensure_ascii=False)
        if self.chat is not None:  # a turn in the family chat
            self.chat_turns.append(self.chat._background)
            return "嗯"
        return "{}"


def home(db, clock, **decisions):
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    script = Script(db, conn, **decisions)
    chat = Conversation(db, ask=script, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    script.chat = chat
    told = []
    life = Life(db, house, chat, ask=script, tell=told.append, now=clock)
    return life, a, b, told, script


def run(life, member, **kw):
    async def go():
        result = await life.run(members.get(life.db, member["id"]), **kw)
        await life.chat.wait_idle()
        return result

    return asyncio.run(go())


def test_she_writes_a_note_at_her_desk_and_it_is_kept(db, clock):
    life, a, _, told, _ = home(db, clock, 大阪={"action": "note", "reason": "想记下今天的雨", "topic": "下雨"})
    done = run(life, a)
    assert (done["status"], done["action"], done["summary"]) == ("done", "note", "写了今天的日记")
    assert done["reason"] == "想记下今天的雨" and done["cost"] == pytest.approx(0.02)  # two calls
    note = db.one("SELECT * FROM notes WHERE id = ?", (int(done["ref"].split(":")[1]),))
    assert note["member"] == a["id"] and note["text"].startswith("下午")
    w = life.house.where[a["id"]]
    assert w["room"] == bedroom(a["id"]) and w["piece"] and "why" not in w  # at her desk, free again
    assert told[-1]["type"] == "activity" and a["id"] not in life.active


def test_autonomous_context_dates_old_chat_without_recalling_it_as_current(db, clock, monkeypatch):
    from nookling import memory, transcript

    life, a, _, _, _ = home(db, clock)
    old_time = clock() - 86400
    old = transcript.save(db, a["id"], a["name"], "刚睡醒", (), old_time)
    life.chat.messages.append(old)
    queries = []

    async def remember(db, member, query, **kw):
        queries.append(query)
        return []

    monkeypatch.setattr(memory, "remember", remember)
    prompt = asyncio.run(life._context(a, members.all_(db), []))
    stamp = homeclock.at(db, old_time).strftime("%Y-%m-%d %H:%M")
    assert f"[{stamp}] 大阪（你自己）: 刚睡醒" in prompt
    assert all("刚睡醒" not in q for q in queries)


def test_two_talk_in_private_in_the_living_room(db, clock):
    life, a, b, told, _ = home(
        db,
        clock,
        大阪={"action": "chat", "peer": "阿紫", "topic": "周末", "message": "周末想干嘛？", "reason": "想她了"},
    )
    done = run(life, a)
    assert done["status"] == "done" and done["summary"] == "和阿紫聊了「周末」（4 句）"
    talk = db.one("SELECT * FROM talks WHERE id = ?", (int(done["ref"].split(":")[1]),))
    lines = json.loads(talk["messages"])
    assert [x["member"] for x in lines] == [a["id"], b["id"], a["id"], b["id"]] and lines[0]["text"] == "周末想干嘛？"
    assert [e["member"] for e in told if e["type"] == "say"] == [a["id"], b["id"], a["id"], b["id"]]  # bubbles
    assert life.house.where[a["id"]]["room"] == life.house.where[b["id"]]["room"] == "living"
    assert done["cost"] == pytest.approx(0.04)  # her decision, and the three lines after hers


def test_she_cannot_talk_to_someone_asleep_or_away(db, clock):
    life, a, b, _, _ = home(db, clock, 大阪={"action": "chat", "peer": "阿紫", "topic": "x", "message": "在吗"})
    life.house.lie_down(b["id"])
    asleep = run(life, a)  # not a failure: she leaves it for now (came_by.py)
    assert asleep["status"] == "done" and asleep["summary"] == "想找阿紫聊「x」，她在睡觉，先没说"
    life.house.where[b["id"]] = {"room": None, "pose": "out", "since": 0}
    members.change(db, b["id"], {**members.get(db, b["id"]), "aliases": [], "at_home": False})
    assert run(life, a)["reason"] == "想找阿紫聊，但她不在家"


def test_the_same_two_do_not_talk_over_the_same_thing_again_so_soon(db, clock):
    """DeepSeek went to Codex about one game three times in nine hours (lively.md, 116)."""
    talk = {"action": "chat", "reason": "想说", "peer": "阿紫", "topic": "林间小世界的墙",
            "message": "林间小世界里墙画歪了会怎样？"}  # fmt: skip
    life, a, b, _, script = home(db, clock, 大阪=talk)
    assert run(life, a)["summary"].startswith("和阿紫聊了「林间小世界的墙」")
    clock.t += 3600
    again = run(life, a)
    assert again["status"] == "done"
    assert again["summary"] == (
        "想找阿紫聊「林间小世界的墙」，1 小时前刚和她聊过「林间小世界的墙」，没有新的，这回就没去"
    )
    assert db.one("SELECT count(*) AS n FROM talks")["n"] == 1
    script.decisions["大阪"] = {**talk, "topic": "周末", "message": "周末想干嘛？"}
    assert run(life, a)["summary"].startswith("和阿紫聊了「周末」")  # something else
    deciding = next(c[1] for c in reversed(script.calls) if "现在想做什么" in c[1])
    assert "[这两天你私下聊过的]" in deciding and "和阿紫：「林间小世界的墙」（你起的头）" in deciding
    script.decisions["大阪"] = talk
    clock.t += life_mod.TALK_AGAIN
    assert run(life, a)["summary"].startswith("和阿紫聊了「林间小世界的墙」")  # a while after, it may come up again


def test_one_she_has_just_talked_with_is_not_pointed_out_again(db, clock):
    talk = {"action": "chat", "peer": "阿紫", "topic": "周末", "message": "周末想干嘛？"}
    life, a, b, _, _ = home(db, clock, 大阪=talk)
    family = members.all_(db)
    life.house.wander(a["id"], "stand", "living")
    life.house.wander(b["id"], "stand", "living")
    assert life._met(members.get(db, a["id"]), family, "living")
    run(life, a)
    assert life._met(members.get(db, a["id"]), family, "living") == []
    clock.t += life_mod.MET_TALKED + 60
    assert life._met(members.get(db, a["id"]), family, "living")


def test_she_speaks_up_in_the_chat_three_times_a_day_at_most(db, clock, monkeypatch):
    life, a, b, _, script = home(
        db, clock, 大阪={"action": "share", "message": "你们觉得猫会做梦吗？", "reason": "好奇"}
    )
    for _ in range(3):
        done = run(life, a)
        assert done["status"] == "done" and done["summary"] == "在群里说：你们觉得猫会做梦吗？"
    said = [m for m in life.chat.messages if m.speaker_id == a["id"]]
    assert len(said) == 3
    monkeypatch.setattr(life_mod, "SHARES_PER_DAY", 3)  # only something gone wrong meets the stop
    assert run(life, a)["reason"] == "今天已经主动说了 3 次"
    assert script.chat_turns and all(script.chat_turns)  # whoever answered her did it in the background


def test_resting_and_nonsense_leave_nothing_behind(db, clock):
    life, a, b, _, _ = home(db, clock, 阿紫="我想想……")
    assert run(life, a)["status"] == "rest"
    failed = run(life, b)
    assert failed["status"] == "failed" and "JSON" in failed["reason"]
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0


def test_the_budget_running_out_is_said_once_a_day(db, clock):
    life, *_ = home(db, clock)
    life.stopped("今天的后台预算用完了")
    life.stopped("今天的后台预算用完了")
    assert db.one("SELECT count(*) AS n FROM activities WHERE action = 'stopped'")["n"] == 1


# ---- the scheduler ----


def scheduler(life, clock, present=True):
    return Scheduler(life.db, life, present=lambda: present, rng=random.Random(4), now=clock)


def test_with_the_owner_home_each_gets_a_chance_now_and_then(db, clock):
    life, a, b, *_ = home(db, clock)
    s = scheduler(life, clock)
    assert s.due() == []  # just started: everyone's first chance is a little later
    clock.t += 21 * 60
    due = s.due()
    assert {m["name"] for m, _ in due} == {"大阪", "阿紫"} and all(why == "该她了" for _, why in due)
    assert s.due() == []  # next chances are a quarter of an hour or more away
    clock.t += 10 * 60
    assert s.due() == []
    clock.t += 25 * 60
    assert len(s.due()) == 2


def test_at_most_two_at_once_and_whoever_spent_least_first(db, clock):
    life, a, b, *_ = home(db, clock)
    c = members.add(db, {"name": "小蓝", "connection_id": a["connection_id"]})
    life.house.ensure(members.all_(db))
    conn = connections.get(db, a["connection_id"])
    ledger.record(
        db, conn, "m", ledger.Usage(output_tokens=50_000), purpose="life", by_owner=False, member=a["id"], ms=1
    )
    s = Scheduler(life.db, life, present=lambda: True, rng=random.Random(4), now=clock, max_active=2)
    s.due()
    clock.t += 21 * 60
    assert [m["name"] for m, _ in s.due()] == ["阿紫", "小蓝"]  # 大阪 already spent today: she waits
    life.active.update({b["id"], c["id"]})
    clock.t += 90 * 60
    assert s.due() == []  # two busy: nobody else starts


def test_offline_and_away_nothing_semi_and_away_a_little(db, clock):
    life, a, b, *_ = home(db, clock)
    budget.change(db, {"mode": "offline"}, set())
    s = scheduler(life, clock, present=False)
    clock.t += 3600
    assert s.due() == []
    budget.change(db, {"mode": "semi"}, set())
    s = scheduler(life, clock, present=False)
    assert s.due() == []  # the first chance comes an hour and a half to two and a half hours later
    clock.t += 151 * 60
    due = s.due()
    assert len(due) == 1
    for _ in range(8):  # a full day's worth away
        db.execute(
            "INSERT INTO activities (at, member, action, status, present) VALUES (?, ?, 'rest', 'rest', 0)",
            (clock.t, a["id"]),
        )
    clock.t += 151 * 60
    assert s.due() == []


def test_a_mention_nobody_answered_makes_it_her_turn(db, clock):
    life, a, b, *_ = home(db, clock)
    s = scheduler(life, clock)
    s.due()

    async def say():
        life.chat.ask = lambda *x: asyncio.sleep(0, "[PASS]")
        life.chat.say("@阿紫 晚上吃什么？")
        await life.chat.wait_idle()

    asyncio.run(say())
    clock.t = life.chat.messages[-1].ts  # said just now
    assert s.due() == []  # the chat may still answer
    clock.t += 3 * 60
    ((who, why),) = s.due()
    assert who["name"] == "阿紫" and why.startswith("小林在群里提到你")


def test_nothing_starts_past_the_budget_and_it_says_so(db, clock):
    life, a, *_ = home(db, clock)
    budget.change(db, {"daily": 0}, set())
    s = scheduler(life, clock)
    s.due()
    clock.t += 21 * 60
    assert s.due() == []
    row = db.one("SELECT * FROM activities WHERE action = 'stopped'")
    assert row["summary"] == "今天的后台预算用完了，家人们先歇着"


def test_asleep_or_thinking_in_the_chat_sits_it_out(db, clock):
    life, a, b, *_ = home(db, clock)
    life.house.lie_down(a["id"])
    life.chat.thinking[b["id"]] = ("阿紫", clock.t)
    s = scheduler(life, clock)
    s.due()
    clock.t += 21 * 60
    assert s.due() == []


# ---- through the page ----


def test_the_page_reads_the_feed_and_what_is_behind_it(tmp_path, clock):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    life, a, b, _, _ = home(db, clock, 大阪={"action": "note", "topic": "雨"}, 阿紫={"action": "rest"})
    note = run(life, a)
    run(life, members.get(db, b["id"]))
    life.stopped("今天的后台预算用完了")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    feed = c.get("/api/feed").json()
    assert [i["action"] for i in feed["items"]] == ["stopped", "note"] and feed["seen"] == 0  # resting isn't news
    assert feed["items"][1]["name"] == "大阪" and feed["items"][0]["name"] == "家里"
    nid = note["ref"].split(":")[1]
    assert c.get(f"/api/notes/{nid}").status_code in (404, 405)  # no way to it but opening it
    assert c.get(f"/api/notes/{nid}/cover").json() == {"id": int(nid), "title": "1月15日", "read": False}
    desk = db.one("SELECT piece FROM notes WHERE id = ?", (nid,))["piece"]
    listed = c.get(f"/api/pieces/{desk}/notes").json()
    assert (
        listed["writes"] and [n["title"] for n in listed["notes"]] == ["1月15日"] and "text" not in listed["notes"][0]
    )
    assert listed["owner"] == "大阪" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", listed["notes"][0]["when"])
    assert db.one("SELECT owner_read FROM notes WHERE id = ?", (nid,))["owner_read"] is None  # a list isn't reading
    assert c.post(f"/api/notes/{nid}/open").json()["text"].startswith("下午")
    first = db.one("SELECT owner_read FROM notes WHERE id = ?", (nid,))["owner_read"]
    assert first and c.get(f"/api/notes/{nid}/cover").json()["read"] is True
    c.post(f"/api/notes/{nid}/open")
    assert db.one("SELECT owner_read FROM notes WHERE id = ?", (nid,))["owner_read"] == first
    sofa = next(p for p in life.house.pieces if p["type"] == "base/sofa")
    assert c.get(f"/api/pieces/{sofa['id']}/notes").json() == {"writes": False}
    assert c.post("/api/feed/seen", json={"id": feed["items"][0]["id"]}).json()["seen"] == feed["items"][0]["id"]
    log = c.get("/api/activities").json()["activities"]
    assert [x["status"] for x in log] == ["stopped", "rest", "done"]
    db.close()


def test_a_plugin_brings_something_she_can_choose_to_do(db, clock):
    from nookling import plugins
    from nookling.plugins import Activity, Plugin

    done_with = []

    async def play(life, member, decision):
        done_with.append(decision["reason"])
        if decision.get("item") == 9:
            raise ValueError("游戏没开起来")
        return "玩了一会儿，打到第 3 层", "game:1"

    can = {"now": True}
    toy = Plugin(
        name="toy",
        title="玩具",
        about="",
        activities={
            "toy": Activity(label="玩玩具", line=lambda db, m: "玩一会儿玩具。" if can["now"] else None, run=play)
        },
    )
    plugins._outside["toy"] = toy
    try:
        plugins.switch(db, "toy", True)
        life, a, _, told, script = home(db, clock, 大阪={"action": "toy", "reason": "想放松一下"})
        done = run(life, a)
        assert (done["status"], done["action"], done["summary"], done["label"]) == (
            "done",
            "toy",
            "玩了一会儿，打到第 3 层",
            "玩玩具",
        )
        assert "- toy：玩一会儿玩具。" in script.calls[0][1] and "|wish|toy" in script.calls[0][1]
        assert done_with == ["想放松一下"]
        script.decisions["大阪"] = {"action": "toy", "reason": "再玩", "item": 9}
        assert run(life, a)["reason"] == "游戏没开起来"  # the plugin says why it didn't happen
        can["now"] = False  # can't now: not offered, and choosing it anyway is nonsense
        script.calls.clear()
        assert run(life, a)["status"] == "failed" and "- toy：" not in script.calls[0][1]
    finally:
        plugins._outside.pop("toy", None)


# ---- a livelier home ----


def test_after_resting_twice_a_plain_chance_mostly_passes_her_by_without_asking(db, clock):
    life, a, b, *_ = home(db, clock)
    for _ in range(2):
        run(life, a)  # 大阪 has nothing scripted: she rests
    assert life.rests_in_row(a["id"]) == 2 and life.rests_in_row(b["id"]) == 0
    s = scheduler(life, clock)
    asked = {"大阪": 0, "阿紫": 0}
    for _ in range(20):
        s.next_at = {}
        s.due()
        clock.t += 21 * 60
        for m, _ in s.due():
            asked[m["name"]] += 1
    assert asked["阿紫"] == 20 and 0 < asked["大阪"] < 15


def test_what_her_card_says_she_likes_is_where_she_started_and_fades(db, clock):
    member = {"interests": "神话传说（北欧、山海经）、科幻小说，好吃的。也可以随兴趣看别的。"}
    assert [x["name"] for x in tastes.card_likes(member)] == ["神话传说", "科幻小说", "好吃的"]
    assert tastes.card_likes(member)[0]["words"] == ["神话传说", "北欧", "山海经"]
    life, a, _, _, script = home(db, clock)
    card = {**members.get(db, a["id"]), "aliases": [], "interests": "下围棋、神话传说（北欧、山海经）"}
    members.change(db, a["id"], card)
    tastes.seed(db, clock())
    me = members.get(db, a["id"])
    assert "你一开始喜欢的：下围棋、神话传说（只是起点" in life._system(me, [])
    assert "你感兴趣的东西" not in life._system(me, [])
    run(life, a)
    assert "你喜欢的「" not in script.calls[0][1]  # her card no longer sets what comes to mind
    tastes.add(db, a["id"], "山海经考据", "上头", now=clock(), tag="神话考据", feel="上头")
    told = tastes.likes_line(db, me, clock())  # what she really looks at takes up what it is about
    assert told == "你这阵子在看：神话考据。一开始喜欢的还有：下围棋（那是起点，会变）"
    assert "下围" not in "".join(tastes.like_words(db, me, clock() + 20 * 86400))  # left alone, it has gone
    assert tastes.likes_line(db, me, clock() + 20 * 86400) == ""
    members.change(db, a["id"], {**card, "interests": "种花"})  # written anew, it starts again from then
    tastes.seed(db, clock() + 20 * 86400)
    again = tastes.likes_line(db, members.get(db, a["id"]), clock() + 20 * 86400)
    assert again == "你一开始喜欢的：种花（只是起点，会变，看什么随你）"


def test_she_says_a_word_about_her_note_in_the_chat_and_it_counts_as_speaking_up(db, clock):
    life, a, _, told, script = home(db, clock, 大阪={"action": "note", "reason": "想写", "topic": "下雨"})
    script.note = '{"title": "雨", "text": "下了一下午的雨。", "share": "我写了篇下雨的，你们那边下了没"}'
    done = run(life, a)
    assert done["summary"] == "写了今天的日记，在群里提了一句"
    assert any(m.text == "我写了篇下雨的，你们那边下了没" for m in life.chat.messages)
    assert any(e["type"] == "doing" and e["member"] == a["id"] and "下雨" in e["text"] for e in told)
    assert life.shares_today(a["id"]) == 1


# ---- her menu from what is in the house (living-things.md, 4) ----


def tv_with_videos(life):
    """看视频 on the house's TV, for everyone."""
    from nookling import tools

    tools._save(
        life.db,
        [
            {
                "id": "video",
                "name": "看视频",
                "description": "搜视频、看视频",
                "enabled": True,
                "transport": "stdio",
                "command": "x",
                "args": [],
                "env": {},
                "headers": {},
                "tools": [{"name": "watch", "mode": "read", "description": "看", "schema": {"type": "object"}}],
            }
        ],
    )
    house = life.house
    tv = next(p for p in house.pieces if house.all_kinds()[p["type"]].get("category") == "tv")
    house.set_kind_tools(tv["type"], ["video"])
    tv["tools"] = {"video": {"users": None}}
    return tv


def test_a_tool_on_the_furniture_is_on_her_menu_and_she_goes_and_uses_it(db, clock, monkeypatch):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭发射"}
    life, a, _, _, script = home(db, clock, 大阪=use)
    tv = tv_with_videos(life)
    done = run(life, a)
    assert "- use：去用家里的东西" in script.calls[0][1] and "[video] " in script.calls[0][1]
    assert done["status"] == "done" and done["summary"].startswith("在") and "用看视频，看了《火箭》" in done["summary"]
    assert db.one("SELECT tool FROM activities WHERE id = ?", (done["id"],))["tool"] == "video"
    assert life.house.where[a["id"]]["room"] == tv["room"]  # she went over to it
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0 and done["ref"] == ""  # what she thought stays with her
    assert any("看了一段发射直播" in m["text"] for m in db.all("SELECT text FROM memories"))
    assert "每天" not in script.calls[0][1].split("- use：")[1].split("\n")[0]  # no ration to keep to
    again = run(life, a)
    assert again["status"] == "done" and "- use：" in script.calls[2][1]  # she can go back as often as she likes
    assert life.uses_today(a["id"], "video") == 2
    monkeypatch.setattr(life_mod, "USES_PER_DAY", 2)  # only something gone wrong meets the stop
    stopped = run(life, a)
    assert "- use：" not in script.calls[4][1] and stopped["status"] == "failed" and "用够了" in stopped["reason"]


def test_saying_she_used_a_tool_without_calling_it_does_not_count(db, clock):
    life, a, _, _, script = home(db, clock, 大阪={"action": "use", "tool": "video", "topic": "随便看看"})
    tv_with_videos(life)
    script.tool_used = False
    done = run(life, a)
    assert done["status"] == "failed" and "没真的用上" in done["reason"]
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0


def test_browsing_can_end_without_a_note_memory_or_share(db, clock):
    life, a, _, _, script = home(db, clock, 大阪={"action": "use", "tool": "video", "topic": ""})
    tv_with_videos(life)
    previous = life.ask

    async def browse(member, system, prompt):
        if "打开「" in prompt:
            assert "没什么特别的" in prompt and "随便看看" in prompt
            db.execute(
                "INSERT INTO activities (at, member, action, status, summary) VALUES (?, ?, 'tool', 'done', '')",
                (clock.t, member["id"]),
            )
            return '{"title":"","text":"","share":""}'
        return await previous(member, system, prompt)

    life.ask = browse
    before = db.one("SELECT count(*) AS n FROM memories")["n"]
    done = run(life, a)
    assert done["status"] == "done" and "随便看了看" in done["summary"] and not done["ref"]
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0
    assert db.one("SELECT count(*) AS n FROM memories")["n"] == before
    assert life.uses_today(a["id"], "video") == 1


def test_when_the_money_runs_out_those_on_a_free_connection_go_on(db, clock):
    life, a, b, *_ = home(db, clock)
    sub = connections.add(db, {"name": "sub", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    c = members.add(db, {"name": "小蓝", "connection_id": sub["id"]})
    life.house.ensure(members.all_(db))
    budget.change(db, {"daily": 0}, set())
    s = scheduler(life, clock)
    s.due()
    clock.t += 21 * 60
    assert [m["id"] for m, _ in s.due()] == [c["id"]]
    row = db.one("SELECT * FROM activities WHERE action = 'stopped'")
    assert row["summary"] == "今天的后台预算用完了，要花钱的连接先歇着"


# ---- she decides where she goes and how long she stays (lively.md, 3) ----


def test_she_goes_where_she_said_and_stays_as_long_as_she_said(db, clock):
    life, a, *_ = home(db, clock)
    sofa = next(p for p in life.house.pieces if p["room"] == "living" and p["type"] == "base/sofa")
    life.ask.decisions["大阪"] = {
        "action": "stay", "where": sofa["id"], "minutes": 25, "doing": "发呆", "then": "去吃点东西",
    }  # fmt: skip
    done = run(life, a)
    assert (done["status"], done["action"], done["summary"]) == ("done", "stay", "发呆")
    here = life.house.where[a["id"]]
    assert (here["room"], here["piece"], here["doing"], here["then"]) == ("living", sofa["id"], "发呆", "去吃点东西")
    assert here["until"] == clock.t + 25 * 60 and life.next_up[a["id"]] == clock.t + 25 * 60
    seen = house_now.see(db, life.house, members.get(db, a["id"]), members.all_(db), set(), now=clock.t)
    assert "发呆，打算再待 25 分钟" in seen and "去吃点东西" in seen


def test_she_thinks_again_when_she_said_she_would(db, clock):
    life, a, b, *_ = home(db, clock)
    life.ask.decisions["大阪"] = {"action": "stay", "minutes": 100, "doing": "看书"}
    s = scheduler(life, clock)
    s.due()
    clock.t += 31 * 60
    assert a["id"] in [m["id"] for m, _ in s.due()]
    run(life, a)
    s.due()
    clock.t += 90 * 60  # long past a plain chance, but she said a hundred minutes
    assert a["id"] not in [m["id"] for m, _ in s.due()]
    clock.t += 11 * 60
    assert a["id"] in [m["id"] for m, _ in s.due()]


@pytest.mark.parametrize("minutes, stays", [(0, 3), (1000, 120), ("abc", None), (None, None)])
def test_how_long_she_stays_has_bounds(db, clock, minutes, stays):
    life, a, *_ = home(db, clock)
    life.ask.decisions["大阪"] = {"action": "stay", "minutes": minutes, "doing": "看窗外"}
    run(life, a)
    if stays is None:
        assert a["id"] not in life.next_up and "doing" not in life.house.where[a["id"]]
    else:
        assert life.next_up[a["id"]] == clock.t + stays * 60


def test_somewhere_that_is_not_there_leaves_her_where_she_is(db, clock):
    life, a, b, *_ = home(db, clock)
    before = life.house.where[a["id"]]["room"]
    for where in ("nowhere", f"bed-{b['id']}", ""):
        life.ask.decisions["大阪"] = {"action": "stay", "where": where, "minutes": 5, "doing": "站着"}
        assert run(life, a)["status"] == "done"
        assert life.house.where[a["id"]]["room"] == before


def test_she_writes_at_a_desk_wherever_she_said_she_would_be(db, clock):
    life, a, *_ = home(db, clock)
    life.ask.decisions["大阪"] = {"action": "note", "topic": "下雨", "where": "kitchen", "minutes": 10}
    assert run(life, a)["status"] == "done"
    where = life.house.where[a["id"]]
    note = db.one("SELECT piece FROM notes")
    assert where["piece"] == note["piece"] and where["room"] == bedroom(a["id"])


def test_she_can_only_write_where_the_owner_lets_her(db, clock):
    life, a, *_ = home(db, clock, 大阪={"action": "note", "topic": "雨"})
    assert life.house.writing_places(a["id"])
    life.house.set_interactions("base/desk", ["sit"])
    assert life.house.writing_places(a["id"]) == []
    done = run(life, a)
    assert done["status"] == "failed" and db.one("SELECT count(*) AS n FROM notes")["n"] == 0

    sofa = next(p for p in life.house.pieces if p["type"] == "base/sofa")
    life.house.set_interactions("base/sofa", ["sit", "call", "write"])
    assert run(life, a)["status"] == "done"
    assert life.house.where[a["id"]]["piece"] in {p["id"] for p in life.house.pieces if p["type"] == sofa["type"]}


def test_she_does_not_write_in_someone_elses_bedroom(db, clock):
    life, a, b, *_ = home(db, clock)
    rooms = {p["room"] for p in life.house.writing_places(a["id"])}
    assert bedroom(a["id"]) in rooms and bedroom(b["id"]) not in rooms


def test_playing_at_a_computer_she_is_seen_playing(db, clock):
    life, a, *_ = home(db, clock)
    computer = next(p for p in life.house.pieces if "play" in life.house.all_kinds()[p["type"]].get("interactions", []))
    life.ask.decisions["大阪"] = {"action": "stay", "where": computer["id"], "minutes": 30, "doing": "打游戏"}
    run(life, a)
    assert life.house.where[a["id"]]["does"] == "play"


def test_she_decides_knowing_where_she_can_go(db, clock):
    life, a, _, _, script = home(db, clock)
    run(life, a)
    assert "[能去的地方]" in script.calls[0][1] and "[living]" in script.calls[0][1]
    assert "minutes" in script.calls[0][1] and "- stay：" in script.calls[0][1]


def test_she_thinks_over_the_day_once_when_she_gets_up(db, clock):
    life, a, _, _, script = home(db, clock)
    life.plans = True
    asked = []
    previous = life.ask

    async def ask(member, system, prompt):
        if "今天刚开始" in prompt:
            asked.append(member["name"])
            return json.dumps({"plan": ["种花", "看视频"]}, ensure_ascii=False)
        return await previous(member, system, prompt)

    life.ask = ask
    run(life, a)
    run(life, a)
    assert asked == ["大阪"]
    assert db.one("SELECT text FROM plans")["text"] == "种花；看视频"
    assert "[你今天大概想做的] 种花；看视频" in script.calls[-1][1]
    clock.t += 86400
    run(life, a)
    assert asked == ["大阪", "大阪"]


def test_saying_she_is_on_the_bed_puts_her_on_it(db, clock):
    life, a, *_ = home(db, clock)
    life.ask.decisions["大阪"] = {"action": "stay", "where": f"bed-{a['id']}", "minutes": 30, "doing": "窝在床上看书"}
    run(life, a)
    here = life.house.where[a["id"]]
    assert next(p for p in life.house.pieces if p["id"] == here["piece"])["type"].endswith("bed")


def test_she_can_report_something_broken_and_everyone_sees_it(db, clock):
    decision = {"action": "report", "reason": "老是打不开", "thing": "电视", "topic": "没声音", "minutes": 10}
    life, a, b, told, script = home(db, clock, 大阪=decision)
    done = run(life, a)
    assert (done["status"], done["action"], done["summary"]) == ("done", "report", "报修了电视：没声音")
    assert {"type": "wishes"} in told
    assert "- report：" in script.calls[0][1] and "|report|" in script.calls[0][1]
    family = [members.get(db, a["id"]), members.get(db, b["id"])]
    seen = house_now.see(db, life.house, family[1], family, set(), now=clock())
    assert "[家里报修的东西]" in seen and "电视：没声音" in seen


def test_saying_nothing_about_what_is_wrong_reports_nothing(db, clock):
    life, a, *_ = home(db, clock, 大阪={"action": "report", "reason": "嗯", "thing": "电视"})
    assert run(life, a)["status"] == "failed"
    assert db.one("SELECT count(*) AS n FROM repairs")["n"] == 0


def test_what_she_runs_into_while_using_a_tool_is_reported(db, clock):
    life, a, _, told, script = home(db, clock, 大阪={"action": "use", "tool": "video", "topic": "随便看看"})
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "broken": "视频打不开"}
    assert run(life, a)["status"] == "done"
    row = db.one("SELECT * FROM repairs")
    assert (row["thing"], row["what"], row["server"]) == ("看视频", "视频打不开", "video")
    assert json.loads(row["who"]) == [a["id"]] and {"type": "wishes"} in told


def test_what_she_wrote_after_a_tool_is_no_longer_among_her_notes(db, clock):
    life, a, _, _, script = home(db, clock, 大阪={"action": "note", "topic": "雨"})
    written = run(life, a)
    desk = db.one("SELECT piece FROM notes")["piece"]
    db.execute(
        "INSERT INTO notes (at, member, kind, title, text, piece) VALUES (1, ?, 'viewing', ?, '听了一期', ?)",
        (a["id"], "敌人追着旧位置跑", desk),
    )
    piece = next(p for p in life.house.pieces if p["id"] == desk)
    assert [n["title"] for n in notes.on_piece(db, life.house, piece)] == ["1月15日"]
    run(life, a)
    deciding = next(c[1] for c in reversed(script.calls) if "现在想做什么" in c[1])
    assert "1月15日的日记" in deciding and "敌人追着旧位置跑" not in deciding
    assert written["ref"].startswith("note:")


def test_old_write_ups_after_a_tool_become_viewing_and_stay(tmp_path):
    db = Database.open(tmp_path)
    old = db.execute(
        "INSERT INTO notes (at, member, kind, title, text) VALUES (1, 'm', 'note', '观看', '听了')"
    ).lastrowid
    kept = db.execute(
        "INSERT INTO notes (at, member, kind, title, text) VALUES (1, 'm', 'note', '笔记', '想了')"
    ).lastrowid
    db.execute(
        "INSERT INTO activities (at, member, action, status, summary, ref) VALUES (1, 'm', 'use', 'done', 's', ?)",
        (f"note:{old}",),
    )
    sql = (Path(life_mod.__file__).parent / "migrations" / "0025_notes_viewing.sql").read_text(encoding="utf-8")
    db.execute(sql.split(";")[0].split("\n", 2)[2])
    kinds = dict((r["id"], r["kind"]) for r in db.all("SELECT id, kind FROM notes"))
    assert kinds == {old: "viewing", kept: "note"}
    db.close()


def test_the_prompts_ask_for_a_note_to_oneself_and_plain_words():
    assert "日记是写给自己的" in diary.PROMPT and "记录里没有的，不要写成发生过" in diary.PROMPT
    assert "别提转写、抽帧" in life_mod.USE and "没看全就说没看全" in life_mod.USE


# ---- what she has come to like (lively.md, 13) ----


def test_what_she_felt_stays_and_is_there_when_she_next_thinks(db, clock, monkeypatch):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    life, a, _, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "felt_thing": "数织", "felt": "广告太烦，一不小心就点进去了"}
    run(life, a)
    row = db.one("SELECT * FROM tastes")
    assert (row["member"], row["thing"], row["tool"]) == (a["id"], "数织", "video")
    run(life, a)
    deciding = next(c[1] for c in reversed(script.calls) if "现在想做什么" in c[1])
    assert "[你的口味]" in deciding and "数织（1 回" in deciding and "广告太烦" in deciding


def test_no_feeling_leaves_no_mark(db, clock):
    life, a, _, _, script = home(
        db, clock, 大阪={"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    )
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "felt_thing": "数织", "felt": ""}
    run(life, a)
    assert db.one("SELECT count(*) AS n FROM tastes")["n"] == 0


def test_a_taste_can_change_and_the_same_thing_is_one_thing(db):
    a = "m-a"
    tastes.add(db, a, "数织", "挺上头", now=1000.0)
    tastes.add(db, a, "那个数织游戏", "广告太多，腻了", now=2000.0)
    tastes.add(db, "m-b", "数织", "别人的", now=2000.0)
    lines = tastes.words(db, a, random.Random(1), now=2000.0 + 3600)
    assert len(lines) == 2
    assert lines[1] == "- 数织（2 回，上回 1 小时前）：先是「挺上头」，后来「广告太多，腻了」"


def test_kinds_of_thing_add_up_in_what_she_is_into(db):
    a, day = "m-a", 86400.0
    now = 100 * day
    tastes.add(db, a, "火箭发射", "上头", now=now - 3600, tag="太空", feel="上头", shared=True)
    tastes.add(db, a, "脏冰", "", now=now - 7200, tag="太空新闻", feel="上头")  # the same kind, said another way
    tastes.add(db, a, "烧鸟", "看饿了", now=now - 3600, tag="吃的", feel="还行")
    tastes.add(db, a, "八卦", "吵", now=now - 5 * day, tag="AI八卦", feel="上头")
    tastes.add(db, a, "八卦", "吵腻了", now=now - 3600, tag="AI八卦", feel="腻了")
    tastes.add(db, a, "老东西", "当时喜欢", now=now - 90 * day, tag="老爱好", feel="上头")
    tastes.add(db, "m-b", "别人的", "上头", now=now, tag="别人的", feel="上头")
    got = {x["tag"]: x for x in tastes.interests(db, a, now)}
    assert got["太空"]["times"] == 2 and 5.9 < got["太空"]["score"] < 6.3  # the second so soon counts for less
    assert got["太空"]["new"] and got["太空"]["trend"] == "up"
    assert got["AI八卦"]["tired"] and got["AI八卦"]["trend"] == "down"
    assert "别人的" not in got
    assert "老爱好" not in got  # what she left alone has faded
    assert tastes.tags_used(db, a)[0] in ("太空", "AI八卦")
    said = tastes.into_lately(db, a, now)
    assert "挺迷太空" in said and "也看吃的" in said and "AI八卦有点腻了" in said
    assert not any(ch.isdigit() for ch in said)  # words, not numbers


def test_more_of_the_same_counts_for_less_and_she_is_told_how_often(db):
    a, day = "m-a", 86400.0
    for i in range(5):
        tastes.add(db, a, f"视频{i}", "", now=10 * day + i * 7 * 3600, tag="都市传说", feel="上头")
    now = 10 * day + 5 * 7 * 3600
    (got,) = tastes.interests(db, a, now)
    assert got["lately"] == 5 and got["score"] < 12  # five times 上头 and coming back would have been near 19
    assert "都市传说这几天看了 5 回" in tastes.into_lately(db, a, now)
    tastes.add(db, a, "x", "", now=now, tag="萌宠、鲸鱼", feel="还行")
    assert db.one("SELECT tag FROM tastes WHERE thing = 'x'")["tag"] == "萌宠"  # one kind at a time


def test_going_back_later_counts_and_a_made_up_feeling_does_not(db):
    a, day = "m-a", 86400.0
    tastes.add(db, a, "x", "", now=0.0, tag="甲", feel="没感觉")
    tastes.add(db, a, "x", "", now=day, tag="甲", feel="没感觉")
    assert tastes.interests(db, a, day)[0]["score"] == 0.7  # came back by herself; the second counts for less
    tastes.add(db, a, "y", "", now=day, tag="乙", feel="超级喜欢")
    assert db.one("SELECT feel FROM tastes WHERE tag = '乙'")["feel"] == ""
    assert [x["tag"] for x in tastes.interests(db, a, day)] == ["甲"]  # nothing felt, nothing to add up


def test_what_she_has_been_on_about_lately(db):
    a, day = "m-a", 86400.0
    now = 100 * day
    tastes.add(db, a, "多洛可小镇", "想玩", now=now - 2 * day, tag="游戏")
    tastes.add(db, a, "多洛克小镇", "躺着收成最舒服", now=now - 3600, tag="游戏")
    tastes.add(db, a, "小黑盒首页", "没劲", now=now - 60, tool="xiaoheihe")
    tastes.add(db, a, "手机评测", "挺细", now=now - 60)
    tastes.add(db, a, "去年的事", "还行", now=now - 30 * day)
    got = tastes.following(db, a, ["xiaoheihe", "小黑盒", "手机"], now)
    assert got[0] == {"thing": "多洛可小镇", "times": 2, "days": 2, "words": "躺着收成最舒服"}
    assert [x["thing"] for x in got] == ["多洛可小镇", "手机评测"]


def test_what_she_leaves_after_using_something_is_a_tag_and_a_feeling(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": ""}
    life, a, _, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "tag": "太空", "feel": "上头", "share": "快看"}
    run(life, a)
    row = db.one("SELECT * FROM tastes")
    assert (row["tag"], row["feel"], row["shared"], row["words"]) == ("太空", "上头", 1, "")
    run(life, a)
    using = next(c[1] for c in reversed(script.calls) if "你走到" in c[1])
    assert "你用过的有：太空" in using
    deciding = next(c[1] for c in reversed(script.calls) if "现在想做什么" in c[1])
    assert "[你这阵子] " in deciding and "太空" in deciding


def test_something_from_long_ago_still_comes_back(db):
    a = "m-a"
    tastes.add(db, a, "老游戏", "当时很喜欢", now=1000.0)
    for i in range(8):
        tastes.add(db, a, f"新东西{i}", "还行", now=2_000_000.0 + i)
    rng, seen = random.Random(3), set()
    for _ in range(40):
        seen.add(any("老游戏" in x for x in tastes.words(db, a, rng, now=2_000_100.0)))
    assert seen == {True, False}  # not always, but it isn't lost
    assert "老游戏" in "".join(
        tastes.thought_of(db, a, random.Random(i), now=2_000_100.0 + 2 * 86400) for i in range(30)
    )


def test_what_comes_to_mind_is_her_own_or_something_untried_never_her_card(db, clock):
    life, a, *_ = home(db, clock)
    tv_with_videos(life)
    member = {**members.get(db, a["id"]), "interests": "下围棋"}
    said = [life._thought_of(member) for _ in range(200)]
    assert not any("下围棋" in s for s in said) and "" in said
    assert any("家里的「看视频」你还没用过" in s for s in said)
    tastes.add(db, a["id"], "数织", "广告太烦", now=1.0)
    assert any("数织" in life._thought_of(member) for _ in range(200))
    cares.add(db, a["id"], "数织的广告到底能不能关", "video", clock())
    assert {life._thought_of(member) for _ in range(50)} == {""}  # what she cannot put down is on her mind


def test_a_thing_of_the_home_she_has_not_done_for_days_may_come_to_mind(db, clock):
    """The game table and the selfie were offered every turn and never came to mind (lively.md, 116)."""
    life, a, *_ = home(db, clock)
    plugins.switch(db, "drawing", True)
    plugins.switch(db, "hearth", True)
    member = members.get(db, a["id"])
    menu = {"draw": "画画", "eat": "吃一点"}
    said = {life._thought_of(member, menu) for _ in range(200)}
    assert "家里能「画画」，你这几天都没做过，想不想试试？（只是个由头，不想就算）" in said and "" in said
    assert not any("吃一点" in s for s in said)  # hunger brings that up itself
    db.execute(
        "INSERT INTO activities (at, member, action, status, summary) VALUES (?, ?, 'draw', 'done', '画了猫')",
        (clock() - 86400, a["id"]),
    )
    assert not any("画画" in life._thought_of(member, menu) for _ in range(200))


def test_a_days_plan_knows_what_is_really_here_and_what_she_thought(db, clock):
    life, a, *_ = home(db, clock)
    tv_with_videos(life)
    tastes.add(db, a["id"], "数织", "广告太烦", now=1.0)
    knows = life._what_she_knows_today(members.get(db, a["id"]))
    assert "看视频" in knows and "数织" in knows
    assert "翻翻书" not in life_mod.DECIDE and "没列的就是没有" in life_mod.DECIDE
    assert "只想真能做的" in life_mod.PLAN


def test_the_owners_letter_is_with_her_when_she_thinks(db, clock):
    life, a, *_ = home(db, clock)
    assert "写给你们的话" not in life._system(members.get(db, a["id"]), [])
    owner.set_letter(db, "这个家是我做的。")
    assert "这个家是我做的。" in life._system(members.get(db, a["id"]), [])


# ---- what she worked out how to do (lively.md, 13) ----


def test_what_she_worked_out_with_a_tool_is_hers_and_there_the_next_time(db, clock):
    from nookling import skills

    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "怎么搜"}
    life, a, _, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "learned": "搜视频", "how": "写关键词再点第一个"}
    run(life, a)
    (kept,) = skills.view(db, a["id"])
    assert (kept["what"], kept["how"], kept["place"], kept["tried"]) == ("搜视频", "写关键词再点第一个", "看视频", 1)
    done = db.one("SELECT summary FROM activities WHERE action = 'use' ORDER BY id DESC LIMIT 1")["summary"]
    assert "学会了搜视频" in done
    script.used = {"title": "", "text": "", "fix": kept["id"], "how": "现在要先点放大镜"}
    run(life, a)
    deciding = next(c[1] for c in script.calls if "现在想做什么" in c[1] and "[你会的事] 搜视频" in c[1])
    using = next(c[1] for c in reversed(script.calls) if "learned" in c[1] and "你会的事" in c[1])
    assert "[你会的事] 搜视频" in deciding and f"{kept['id']}. 搜视频：写关键词再点第一个" in using
    assert skills.view(db, a["id"])[0]["how"] == "现在要先点放大镜"


# ---- going round the house, and what a room remembers (lively.md, 13) ----


def test_she_goes_round_the_house_and_the_next_one_comes_across_what_she_left(db, clock):
    from nookling import traces

    life, a, b, _, script = home(db, clock, 大阪={"action": "look", "reason": "转转", "where": "living", "minutes": 5})
    script.looked = {"noticed": "沙发上全是猫毛", "leave": "谁把沙发弄成这样了"}
    done = run(life, a)
    assert done["status"] == "done" and "在客厅转了转：沙发上全是猫毛，留了句话" in done["summary"]
    assert any("这间屋最近没发生什么" in c[1] for c in script.calls)
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '在客厅转了转，留意到：沙发上全是猫毛'")
    names = {a["id"]: "大阪", b["id"]: "阿紫"}
    shown = traces.come_into(db, b["id"], "living", names, clock())
    assert "留了句话：「谁把沙发弄成这样了」" in shown[1]


def test_how_going_round_felt_is_kept_with_what_she_noticed(db, clock):
    from nookling.life import FELT

    life, a, _, _, script = home(db, clock, 大阪={"action": "look", "reason": "转转", "where": "living", "minutes": 5})
    script.looked = {"noticed": "沙发上全是猫毛", "felt": "嫌弃，又有点想笑"}
    assert run(life, a)["status"] == "done"
    kept = db.one("SELECT felt FROM memories WHERE text LIKE '在客厅转了转，留意到：%'")
    assert kept["felt"] == "嫌弃"  # her own word, the first of it (lively.md, 29)
    looked = next(p for who, p in script.calls if "转了转" in p)
    assert FELT in looked and '"felt": ""' in looked


def test_what_she_does_in_a_room_is_there_for_the_next_one_in_it(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    life, a, b, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    assert run(life, a)["status"] == "done"
    room = life.house.where[a["id"]]["room"]
    row = db.one("SELECT * FROM traces")
    assert (row["member"], row["room"], row["kind"]) == (a["id"], room, "did") and "看了《火箭》" in row["what"]
    life.house.where[b["id"]]["room"] = room
    run(life, b)
    deciding = next(c[1] for c in reversed(script.calls) if c[0] == "阿紫" and "现在想做什么" in c[1])
    assert "[这间屋记得的]" in deciding and "大阪" in deciding.split("[这间屋记得的]")[1] and "看了《火箭》" in deciding
    assert "- look：在家里转转" in deciding


# ---- less of outside, more of each other (lively.md, 13) ----


def test_a_tool_limited_to_a_few_goes_a_day_is_gone_when_she_has_been_enough(db, clock, monkeypatch):
    import time

    from nookling import tools

    monkeypatch.setattr(tools, "PER_DAY", {"video": 2})
    clock.t = time.time()  # the limit counts by the real day
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    life, a, b, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    assert [run(life, a)["status"] for _ in range(3)] == ["done", "done", "failed"]
    assert not any(s["id"] == "video" for s, _ in tools.usable(db, a["id"], life.house))
    assert any(s["id"] == "video" for s, _ in tools.usable(db, b["id"], life.house))  # hers alone


def test_whoever_is_in_the_room_with_her_is_told_and_they_talk_right_there(db, clock):
    talk = {"action": "chat", "reason": "想说", "peer": "阿紫", "topic": "这沙发", "message": "这沙发谁买的"}
    life, a, b, _, script = home(db, clock, 大阪=talk)
    shared = [r for r in life.house.rooms if r["id"] != "living" and r.get("kind") != "hall" and not r.get("owner")]
    room = shared[0]["id"]
    for m in (a, b):
        life.house.gather([m["id"]], room)
    done = run(life, a)
    deciding = next(c[1] for c in script.calls if "现在想做什么" in c[1])
    assert "[碰面] 阿紫也在这屋" in deciding
    assert done["status"] == "done" and life.house.where[a["id"]]["room"] == room  # not off to the living room
    assert "和阿紫在这儿私下聊了一会儿" in db.one("SELECT what FROM traces")["what"]


def test_she_calls_someone_over_to_see_what_she_found(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    life, a, b, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    script.used = {"title": "火箭", "text": "看了发射", "invite": "阿紫", "invite_line": "快来看，这火箭回收了"}
    done = run(life, a)
    assert "喊阿紫一起看了" in done["summary"] and done["status"] == "done"
    assert life.house.where[b["id"]]["room"] == life.house.where[a["id"]]["room"]
    told = next(c[1] for c in script.calls if c[0] == "阿紫" and "私聊" in c[1])
    assert "大阪喊你过去一起看" in told and "快来看，这火箭回收了" in told
    assert db.one("SELECT subject FROM talks")["subject"] == "火箭"
    assert b["id"] not in life.active


def test_someone_busy_is_not_called_over_and_she_carries_on(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭"}
    life, a, b, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    life.active.add(b["id"])
    script.used = {"title": "火箭", "text": "看了发射", "invite": "阿紫", "invite_line": "快来看"}
    done = run(life, a)
    assert done["status"] == "done" and "一起看" not in done["summary"] and not db.one("SELECT 1 FROM talks")


# ---- what she cannot put down (lively.md, 13) ----


def test_what_she_is_left_wondering_stays_and_is_there_when_she_next_decides(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "机械手"}
    life, a, _, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    script.used = {"title": "", "text": "", "wonder": "松绳后关节靠什么回弹"}
    run(life, a)
    (kept,) = cares.open_(db, a["id"], clock())
    assert (kept["text"], kept["source"], kept["tries"]) == ("松绳后关节靠什么回弹", "video", 0)
    assert "wonder" in script.calls[1][1] and "你放不下的事" not in script.calls[1][1]  # nothing open yet
    clock.t += 3 * 3600
    run(life, a)
    deciding, using = script.calls[2][1], script.calls[3][1]
    assert f"- [{kept['id']}] 3 小时前：松绳后关节靠什么回弹" in deciding and "- care：" in deciding
    assert '"care": 0, "let_go": 0' in deciding and "[随便想到的]" not in deciding
    assert f"你放不下的事：[{kept['id']}] 松绳后关节靠什么回弹。" in using


def test_she_goes_after_it_and_finds_out_or_does_not(db, clock):
    life, a, _, _, script = home(db, clock)
    tv_with_videos(life)
    one = cares.add(db, a["id"], "松绳后关节靠什么回弹", "video", clock())
    script.decisions["大阪"] = {"action": "use", "reason": "还惦记着", "tool": "video", "topic": "回弹", "care": one}
    script.used = {"title": "", "text": "", "settled": 0, "answer": ""}
    clock.t += 3600
    run(life, a)
    assert db.one("SELECT tries, touched FROM cares")["tries"] == 1  # went after it, did not find out
    script.used = {"title": "", "text": "", "settled": one, "answer": "靠另一根钢丝拉回来"}
    clock.t += 3600
    done = run(life, a)
    assert done["summary"].endswith("随便看了看，弄明白了：靠另一根钢丝拉回来")
    closed = db.one("SELECT status, answer, tries FROM cares")
    assert (closed["status"], closed["answer"], closed["tries"]) == ("settled", "靠另一根钢丝拉回来", 1)
    kept = db.one("SELECT text, importance FROM memories WHERE text LIKE '弄明白了%'")
    assert kept["text"] == "弄明白了「松绳后关节靠什么回弹」：靠另一根钢丝拉回来" and kept["importance"] == 3


def test_she_lets_one_go(db, clock):
    life, a, _, _, script = home(db, clock)
    one = cares.add(db, a["id"], "那台街机到底存不存在", "video", clock())
    script.decisions["大阪"] = {"action": "stay", "reason": "不想了", "let_go": one}
    run(life, a)
    assert db.one("SELECT status FROM cares")["status"] == "dropped"
    assert db.one("SELECT 1 FROM memories WHERE text = '放下了一件想弄明白的事：那台街机到底存不存在'")


def test_built_up_enough_it_gets_her_a_turn_before_hers_comes_and_then_starts_over(db, clock):
    life, a, b, _, _ = home(db, clock)
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)
    assert s.due() == []  # just started
    one = cares.add(db, a["id"], "松绳后关节靠什么回弹", "video", clock())
    clock.t += 60
    assert s.due() == []  # only just on her mind
    s.next_at = {a["id"]: clock.t + 10 * 3600, b["id"]: clock.t + 10 * 3600}  # nobody's turn for hours
    clock.t += 5 * 3600
    ((who, why),) = s.due()
    assert who["id"] == a["id"] and why == f"{PULLED}松绳后关节靠什么回弹"
    assert db.one("SELECT touched FROM cares WHERE id = ?", (one,))["touched"] == clock.t
    s.next_at = {a["id"]: clock.t + 20 * 3600, b["id"]: clock.t + 20 * 3600}
    clock.t += 1800
    assert s.due() == []  # it let up, and no more than once an hour
    clock.t += 5 * 3600
    assert [why for _, why in s.due()] == [f"{PULLED}松绳后关节靠什么回弹"]


def test_she_sees_what_they_are_saying_before_she_drops_her_own_in(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": ""}
    life, a, b, _, script = home(db, clock, 大阪=use)
    tv_with_videos(life)
    run(life, a)
    assert "群里刚才在聊" not in script.calls[1][1]  # nobody is saying anything
    life.chat._append(b["id"], "阿紫", "两根都是钢丝", [])
    run(life, a)
    using = script.calls[3][1]
    assert "群里刚才在聊：" in using and "阿紫: 两根都是钢丝" in using and "会等他们聊完再发出去" in using


def test_she_is_shown_what_she_already_told_the_family(db, clock, monkeypatch):
    import time

    from nookling import memory, transcript

    async def remember(db, member, query, **kw):
        return []

    monkeypatch.setattr(memory, "remember", remember)
    life, a, b, _, _ = home(db, clock)
    now, own = time.time(), transcript.OWN
    transcript.save(db, a["id"], "大阪", "Polybius 那台洗脑街机，查到最后没找到原机", (), now - 3600, via=own)
    transcript.save(db, a["id"], "大阪", "后来倒真有人照着传说做出来了", (), now - 3599, via=own)  # the same go
    transcript.save(db, a["id"], "大阪", "阿紫，回你那句：发来吧", (), now - 600)  # an answer, not hers to show
    transcript.save(db, b["id"], "阿紫", "白鲸会吐泡泡圈", (), now - 500, via=own)  # someone else's
    transcript.save(db, a["id"], "大阪", "上个星期讲过的", (), now - 4 * 86400, via=own)  # long ago
    deciding = asyncio.run(life._context(a, members.all_(db), []))
    told = deciding.split("[这几天你在群里主动说起过的]")[1].split("不用从头再讲一遍")[0]
    assert "「Polybius 那台洗脑街机，查到最后没找到原机」「后来倒真有人照着传说做出来了」" in told
    assert all(x not in told for x in ("回你那句", "泡泡圈", "上个星期"))
    assert "又查到的" in life._chat_lately(a)  # and when she is about to say something about what she watched
    # What she says from her own time is written like the chat, not like a note (lively.md, 85).
    assert chat_prompts.SAY_IN_CHAT in deciding


# ---- wanting to show it outside ----


def test_only_she_who_has_the_tablet_wants_to_post_and_a_room_she_did_up_counts(db, clock):
    from nookling import tools

    life, a, b, _, _ = home(db, clock)
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    piece = next(p for p in life.house.pieces if p["type"] == "base/computer")
    life.house.set_kind_tools("base/computer", [*life.house.all_kinds()["base/computer"].get("tools", []), "phone"])
    life.house.edit_piece(piece["id"], {"tool": "phone", "on": True, "users": [a["id"]]})
    assert life.has_tablet(a["id"]) and not life.has_tablet(b["id"])
    assert life.wants_out(b["id"], "她没有平板，想发也发不了") is None
    first = life.wants_out(a["id"], "墙会顺着路自己长出拱门", b)
    assert db.one("SELECT kind, source FROM cares WHERE id = ?", (first,)) == {"kind": "out", "source": "chat"}
    assert life.wants_out(a["id"], "刚收拾好的卧室（换了窗帘）", source="home") is None  # one at a time


# ---- 写笔记的习惯 (plugins/notebook) ----


def test_the_writing_habit_sends_her_to_her_desk_once_a_day_about_what_stayed_with_her(db, clock):
    life, a, b, _, script = home(db, clock)
    memory.add(db, a["id"], "experience", "在书房用B站：白鲸吐的圈圈，看了很久", source="activity:1", now=clock())
    assert plugins.turn(db, a, clock()) is None  # off: she decides as always
    plugins.switch(db, "notebook", True)
    assert plugins.turn(db, b, clock()) is None  # nothing stayed with her
    asked = plugins.turn(db, a, clock())
    assert asked["word"] == "notebook" and "白鲸" in asked["details"]["what"]
    assert "notebook" not in life.plugin_menu(members.get(db, a["id"]))  # it isn't something she picks from a menu

    done = asyncio.run(life.do(members.get(db, a["id"]), asked["word"], trigger=asked["trigger"],
                               details=asked["details"], present=False))  # fmt: skip
    assert (done["status"], done["action"], done["summary"]) == ("done", "note", "写了今天的日记")
    assert (done["reason"], done["present"]) == (asked["trigger"], 0)
    assert db.one("SELECT kind FROM notes")["kind"] == "diary"
    ((_, prompt),) = script.calls  # no deciding: the one call is the writing
    assert "白鲸" in prompt and "留空" in prompt and "你决定写" not in prompt
    assert plugins.turn(db, a, clock()) is None  # once a day

    clock.t += 86400
    assert plugins.turn(db, a, clock()) is None  # by the next day it has gone
    memory.add(db, a["id"], "experience", "在书房用B站：又看了抹香鲸", source="activity:2", now=clock())
    assert "抹香鲸" in plugins.turn(db, a, clock())["details"]["what"]


def test_a_note_she_wrote_by_herself_counts_and_she_is_not_asked_again_that_day(db, clock):
    life, a, _, _, _ = home(db, clock, 大阪={"action": "note", "topic": "雨"})
    plugins.switch(db, "notebook", True)
    run(life, a)
    memory.add(db, a["id"], "experience", "在书房用B站：白鲸", source="activity:1", now=clock())
    assert plugins.turn(db, a, clock()) is None


def test_what_she_found_out_stays_most_and_only_some_things_count(db, clock):
    life, a, _, _, _ = home(db, clock)
    plugins.switch(db, "notebook", True)
    memory.add(db, a["id"], "experience", "和阿紫私下聊了「雨」", source="talk:1", now=clock())
    memory.add(db, a["id"], "experience", "动了自己的卧室：加了书架", source="activity", now=clock())
    memory.add(db, a["id"], "experience", "群里说的一件事", source="message:1", now=clock())
    assert plugins.turn(db, a, clock()) is None
    memory.add(db, a["id"], "experience", "读了《大海》（全文），讲得不错", source="note:1", now=clock())
    assert "大海" in plugins.turn(db, a, clock())["details"]["what"]
    memory.add(db, a["id"], "experience", "在书房用B站：白鲸", source="activity:1", now=clock())
    assert "白鲸" in plugins.turn(db, a, clock())["details"]["what"]
    memory.add(db, a["id"], "experience", "弄明白了「鲸鱼怎么睡」：竖着睡", source="message:2", now=clock())
    assert "竖着睡" in plugins.turn(db, a, clock())["details"]["what"]
    memory.add(db, a["id"], "experience", "在书房用B站：抹香鲸", source="activity:3", now=clock())
    assert "竖着睡" in plugins.turn(db, a, clock())["details"]["what"]


def test_with_nothing_to_write_she_writes_nothing_and_that_is_fine(db, clock):
    life, a, _, _, script = home(db, clock)
    plugins.switch(db, "notebook", True)
    script.note = json.dumps({"title": "", "text": ""})
    her = members.get(db, a["id"])
    done = asyncio.run(life.do(her, "notebook", trigger="刚才的事还在想", details={"what": "白鲸"}))
    assert (done["status"], done["action"], done["summary"]) == ("done", "note", "在书桌前坐了一会儿，没写")
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0
    assert traces.of_activity("note", done["summary"]) == "在这儿坐了一会儿"
    assert traces.of_activity("note", "写了笔记《白鲸》") == "在这儿写了点东西"
    assert plugins.turn(db, a, clock()) is None  # she has been, today


def test_deciding_to_write_and_finding_nothing_still_fails(db, clock):
    life, a, _, _, script = home(db, clock, 大阪={"action": "note", "topic": "雨"})
    script.note = json.dumps({"title": "", "text": ""})
    assert run(life, a)["status"] == "failed"


def test_only_a_plain_turn_goes_to_the_desk_and_the_rest_are_left_to_decide(db, clock):
    life, a, b, _, script = home(db, clock)
    s = scheduler(life, clock)
    s.due()
    plugins.switch(db, "notebook", True)
    clock.t += 21 * 60
    memory.add(db, a["id"], "experience", "在书房用B站：白鲸", source="activity:1", now=clock())

    async def go(chances):
        s.due = lambda: chances
        await asyncio.gather(*s.step())

    asyncio.run(go([(members.get(db, a["id"]), "有人提到你了")]))
    assert db.one("SELECT count(*) AS n FROM notes")["n"] == 0  # asked for something: she decides
    assert any("现在想做什么" in p for _, p in script.calls)
    script.calls.clear()
    asyncio.run(go([(members.get(db, a["id"]), "该她了"), (members.get(db, b["id"]), "该她了")]))
    assert db.one("SELECT member FROM notes")["member"] == a["id"]
    assert [who for who, p in script.calls if "现在想做什么" in p] == ["阿紫"]  # she had nothing on her mind


def test_what_she_kept_of_a_tool_is_what_the_habit_asks_her_about(db, clock):
    use = {"action": "use", "reason": "想看看", "tool": "video", "topic": "火箭发射"}
    life, a, _, _, _ = home(db, clock, 大阪=use)
    tv_with_videos(life)
    plugins.switch(db, "notebook", True)
    done = run(life, a)
    kept = db.one("SELECT * FROM memories WHERE text LIKE '%看了一段发射直播%'")
    assert kept["source"] == f"activity:{done['id']}" and memory.source_words(kept) == "自己做的事"
    assert "看了一段发射直播" in plugins.turn(db, a, clock())["details"]["what"]


# ---- what she says she is doing ----


@pytest.mark.parametrize("claim", ["瘫在沙发上刷吃播", "看鲸鱼视频", "刷小黑盒看新游戏", "玩手机", "看 YouTube"])
def test_staying_put_she_is_not_shown_doing_what_takes_a_tool(db, clock, claim):
    life, a, _, told, _ = home(db, clock)
    kinds = life.house.all_kinds()
    seats = [p for p in life.house.pieces if "sit" in kinds[p["type"]].get("interactions", [])]
    sofa = next(p for p in seats if p["room"] == "living")
    life.ask.decisions["大阪"] = {"action": "stay", "where": sofa["id"], "minutes": 20, "doing": claim, "then": ""}
    done = run(life, a)
    assert (done["status"], done["summary"]) == ("done", "待着")
    here = life.house.where[a["id"]]
    assert here["doing"] == "待着" and here["piece"] == sofa["id"]  # she still went and sat there
    assert claim not in json.dumps(told, ensure_ascii=False)


@pytest.mark.parametrize("real", ["发呆", "刷牙", "窝在沙发上看窗外"])
def test_what_she_really_is_doing_stays_over_her_head(db, clock, real):
    life, a, *_ = home(db, clock)
    sofa = next(s for s in life.house.free_seats("living", a["id"]) if "sofa" in s[0]["type"])
    life.house.wander(a["id"], "seat", *sofa)  # where she says she is, else what she is goes up (lively.md, 116)
    life.ask.decisions["大阪"] = {"action": "stay", "minutes": 20, "doing": real}
    assert run(life, a)["summary"] == real
    assert life.house.where[a["id"]]["doing"] == real


def test_with_no_tool_she_can_use_she_is_told_so_and_with_one_she_is_not(db, clock):
    life, a, _, _, script = home(db, clock)
    run(life, a)
    prompt = script.calls[-1][1]
    assert "都打不开" in prompt and "- use：" not in prompt and "|use|" not in prompt
    tv_with_videos(life)
    run(life, a)
    prompt = next(p for _, p in reversed(script.calls) if "现在想做什么" in p)
    assert "都打不开" not in prompt and "- use：" in prompt and "|use|" in prompt


def test_the_prompt_does_not_show_her_a_tool_as_what_to_be_doing():
    assert "刷小黑盒" not in life_mod.DECIDE


def test_she_is_told_what_she_can_reach_and_reading_is_not_offered_with_nothing_to_read(db, clock):
    life, a, _, _, script = home(db, clock)
    run(life, a)
    prompt = next(p for _, p in reversed(script.calls) if "现在想做什么" in p)
    assert "[外面]" in prompt and "[你这一天半真做过的]" in prompt
    assert "|read|" not in prompt and "- read：" not in prompt


def test_a_private_talk_asks_plainly_and_the_opener_says_what_she_means():
    """11-10: Codex echoed Grok's own shorthand (「黄那个」「悬着」) without knowing what it was (lively.md, 26)."""
    from nookling import life as life_mod

    for prompt in (life_mod.TALK, life_mod.APPROACHED):
        said = prompt.format(other="Grok", owner="小林", subject="s", about="", lines="", doing="", first="x",
                             plain=life_mod.TALK_PLAIN, shared="")  # fmt: skip
        assert "直接问一句" in said and "不用搬过来用" in said
    assert "别用只有你自己懂的简称" in life_mod.DECIDE

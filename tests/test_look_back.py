"""Looking back at herself: her card beside how she has really been lately, at a turn that comes to her
(lively.md, 62)."""

import asyncio
import json
import random

import pytest

from nookling import budget, connections, homeclock, ledger, members, memory, owner, selves, transcript
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import Scheduler

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR, DAY = 3600, 86400


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Model:
    """Decides what the test says, and answers what the test says when she is asked about her card."""

    def __init__(self, db, conn):
        self.db, self.conn, self.prompts = db, conn, []
        self.decides = {"action": "rest", "reason": "累了"}
        self.changes = {"changes": {"interests": "一个人待着想事情"}, "why": "这阵子就是这样过的"}

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        if "[写着的你]" in prompt:
            return json.dumps(self.changes, ensure_ascii=False)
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
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"], "persona": "爱看书的学姐", "interests": "神话"})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"], "persona": "爱睡"})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    yield db, life, a, b, model, clock
    db.close()


def did(db, member, at, summary, action="stay", status="done", trigger=""):
    db.execute(
        "INSERT INTO activities (at, member, action, status, summary, trigger) VALUES (?, ?, ?, ?, ?, ?)",
        (at, member["id"], action, status, summary, trigger),
    )


def lived(db, a, now, stays=40):
    """Some days of hers: mostly staying, watering now and then, a few lines in the chat, a diary."""
    for i in range(stays):
        did(db, a, now - 2 * DAY + i * 600, "窝在床上想事情" if i % 4 else "看窗外")
    for i in range(3):
        did(db, a, now - DAY + i * 60, "给窗台的绿萝浇了水", action="water")
    did(db, a, now - DAY, "", action="tool")  # the home's own bookkeeping, not something she did
    did(db, a, now - 20 * DAY, "很久以前看了部电影", action="use")  # before what is looked back over
    for i in range(30):
        transcript.save(db, a["id"], a["name"], f"今天第 {i} 回说连不上网", (), now - DAY + i * 60)
    transcript.save(db, a["id"], a["name"], "嗯", (), now - HOUR)  # too short to say anything of her
    transcript.save(db, a["id"], a["name"], "[表情:猫猫问号]", (), now - HOUR)  # a sticker is not a line of hers
    memory.add(db, a["id"], "experience", "和阿紫玩了猜谜", scope="private", felt="好笑", now=now - DAY)
    db.execute(
        "INSERT INTO notes (at, member, kind, title, text) VALUES (?, ?, 'diary', '1月14日', '今天哪儿也没去。')",
        (now - DAY, a["id"]),
    )


def test_it_comes_to_her_after_a_while_lived_and_not_before(home):
    db, _, a, b, _, clock = home
    assert selves.due(db, a, clock()) is None  # nothing lived yet
    lived(db, a, clock(), stays=30)
    assert selves.due(db, a, clock()) is None  # 33 things done: not enough
    lived(db, a, clock(), stays=10)
    assert selves.due(db, a, clock()) == {"word": "lookback", "trigger": "隔了一阵，回头看看自己"}
    assert selves.due(db, b, clock()) is None  # the other one has done nothing
    did(db, a, clock() - HOUR, "", action="", status="failed", trigger=selves.TRIGGER)  # tried, got no answer
    assert selves.due(db, a, clock()) is None
    clock.t += 7 * HOUR
    assert selves.due(db, a, clock()) is not None  # ...and tried again later


def test_a_change_she_chose_herself_counts_as_having_looked(home):
    db, _, a, _, _, clock = home
    lived(db, a, clock())
    did(db, a, clock() - DAY, "改了关于自己的描述（兴趣）", action="self")
    assert selves.due(db, a, clock()) is None  # a day ago
    clock.t += 3 * DAY
    assert selves.due(db, a, clock()) is None  # long enough, but nothing lived since
    for i in range(40):
        did(db, a, clock() - HOUR + i, "看窗外")
    assert selves.due(db, a, clock()) is not None


def test_her_card_with_whose_words_it_is_beside_what_the_home_recorded(home):
    db, _, a, _, _, clock = home
    lived(db, a, clock())
    selves.change(db, a, {"interests": "修东西"}, "老看拆解", clock() - 5 * HOUR)
    a = members.get(db, a["id"])
    asked = selves.question(db, a, clock(), owner_name="小林", into=["[你的口味] 数织"], labels={"water": "浇水"})
    assert "[persona] 身份和性格（小林写的，你没改过）：爱看书的学姐" in asked
    assert "[interests] 兴趣（你自己改的，5 小时前）：修东西" in asked
    assert "[style] 说话风格（小林写的，你没改过）：（空的）" in asked
    assert "[这阵子的你]（最近 14 天家里记下的真事" in asked
    assert "  待着 40 回（常是：窝在床上想事情、看窗外）" in asked and "  浇水 3 回" in asked
    assert "tool" not in asked.split("[这阵子的你]")[1].split("[/这阵子的你]")[0] and "电影" not in asked
    assert "你在家里的群聊说了 30 句，隔着挑几句原话：" in asked and "\n  嗯\n" not in asked
    assert "[表情:猫猫问号]" not in asked
    said = [line.strip() for line in asked.splitlines() if "回说连不上网" in line]
    assert len(said) == 8 and said[0] == "今天第 0 回说连不上网" and said[-1] == "今天第 29 回说连不上网"
    assert "和阿紫玩了猜谜（当时觉得：好笑）" in asked and "1月14日：今天哪儿也没去。" in asked
    assert "[你的口味] 数织" in asked and not asked.startswith("隔了一阵")
    assert "都还像你，就让 changes 为空" in asked and "只是这阵子碰上的情况" in asked


def test_what_is_looked_back_over_starts_where_she_last_looked(home):
    db, _, a, _, _, clock = home
    lived(db, a, clock())
    did(db, a, clock() - 12 * HOUR, "回头看了看自己，写着的还像自己，没改", action="self")
    did(db, a, clock() - HOUR, "给窗台的绿萝浇了水", action="water")
    asked = selves.question(db, a, clock(), owner_name="小林")
    assert "最近这一天家里记下的真事" in asked and "  water 1 回" in asked and "待着" not in asked
    nothing = selves.question(db, members.get(db, home[3]["id"]), clock(), owner_name="小林")
    assert "（这阵子家里还没记下你的什么事）" in nothing


def test_she_looks_back_and_changes_what_is_no_longer_her(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    done = asyncio.run(life.do(members.get(db, a["id"]), "lookback", trigger=selves.TRIGGER, present=False))
    assert (done["status"], done["action"]) == ("done", "self")
    assert done["summary"] == "回头看了看自己，改了关于自己的描述（兴趣）：这阵子就是这样过的"
    (prompt,) = model.prompts  # no deciding: the one call is the looking back
    assert prompt.startswith("隔了一阵了，停下来回头看看自己。\n") and "待着 40 回" in prompt
    now = members.get(db, a["id"])
    assert now["interests"] == "一个人待着想事情" and now["persona"] == "爱看书的学姐"
    (kept,) = selves.changes(db, a["id"])
    assert (kept["before"], kept["after"], kept["why"]) == ("神话", now["interests"], "这阵子就是这样过的")
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '回头看了看自己，改了关于自己的描述%'")
    assert selves.due(db, a, clock()) is None  # she has looked


def test_leaving_it_as_it_is_is_something_done_and_is_not_asked_again_at_once(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    model.changes = {"changes": {}, "why": ""}
    done = asyncio.run(life.do(members.get(db, a["id"]), "lookback", trigger=selves.TRIGGER))
    assert (done["status"], done["summary"]) == ("done", "回头看了看自己，写着的还像自己，没改")
    assert members.get(db, a["id"])["persona"] == "爱看书的学姐" and not selves.changes(db, a["id"])
    assert selves.due(db, a, clock()) is None
    model.changes = {"changes": "全改", "why": ""}  # an answer that says nothing: failed, and tried again later
    clock.t += 4 * DAY
    for i in range(40):
        did(db, a, clock() - HOUR + i, "看窗外")
    done = asyncio.run(life.do(members.get(db, a["id"]), "lookback", trigger=selves.TRIGGER))
    assert done["status"] == "failed" and "没说要改什么" in done["reason"]
    assert selves.due(db, a, clock()) is None
    clock.t += 7 * HOUR
    assert selves.due(db, a, clock()) is not None


def test_it_does_not_count_against_what_she_may_change_by_herself_in_a_day(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    for i in range(3):
        did(db, a, clock() - 60 + i, "改了关于自己的描述（兴趣）", action="self")
    assert life.selves_left(a["id"]) == 0
    done = asyncio.run(life.do(members.get(db, a["id"]), "lookback", trigger=selves.TRIGGER))
    assert done["status"] == "done" and members.get(db, a["id"])["interests"] == "一个人待着想事情"


def test_a_plain_turn_goes_to_it_and_a_turn_for_something_else_does_not(home):
    db, life, a, b, model, clock = home
    lived(db, a, clock())
    s = Scheduler(db, life, present=lambda: True, rng=random.Random(4), now=clock)

    async def go(chances):
        s.due = lambda: chances
        await asyncio.gather(*s.step())

    asyncio.run(go([(members.get(db, a["id"]), "有人提到你了")]))
    assert not selves.changes(db, a["id"]) and any("现在想做什么" in p for p in model.prompts)
    model.prompts.clear()
    asyncio.run(go([(members.get(db, a["id"]), "该她了"), (members.get(db, b["id"]), "该她了")]))
    assert [c["label"] for c in selves.changes(db, a["id"])] == ["兴趣"]
    assert sum("现在想做什么" in p for p in model.prompts) == 1  # the other one decided for herself, as always
    assert sum("[写着的你]" in p for p in model.prompts) == 1


# ---- what she is underneath changes slowly (lively.md, 63) ----


def again(db, a, clock, days=3):
    """Some days on, with enough lived in them for another look."""
    clock.t += days * DAY
    for i in range(40):
        did(db, a, clock() - HOUR + i, "看窗外")


def look(life, a):
    return asyncio.run(life.do(members.get(life.db, a["id"]), "lookback", trigger=selves.TRIGGER))


def test_a_change_to_who_she_is_is_held_and_lands_when_she_still_says_so(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    model.changes = {
        "changes": {"persona": "话少，爱一个人待着", "style": "猜的留着余地", "tagline": "爱待着的学姐"},
        "why": "这阵子就是这样",
    }
    done = look(life, a)
    assert done["status"] == "done" and done["summary"] == (
        "回头看了看自己，改了关于自己的描述（一句话介绍）；身份和性格、说话风格想改一改，先放着，过几天还这么觉得再改：这阵子就是这样"
    )
    now = members.get(db, a["id"])
    assert (now["tagline"], now["persona"], now["style"]) == ("爱待着的学姐", "爱看书的学姐", "")  # only the quick one
    assert set(selves.held(db, a["id"])) == {"persona", "style"}
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '%想改一改，先放着%'")
    assert "先放着，不马上改" in model.prompts[-1] and "[你之前想改" not in model.prompts[-1]

    again(db, a, clock)
    assert selves.due(db, a, clock()) is not None
    model.changes = {"changes": {}, "keep": ["persona", "tagline", "examples"], "why": ""}  # the style: not a word
    done = look(life, a)
    asked = model.prompts[-1]
    assert "[你之前想改、还放着的]\n[persona] 身份和性格（3 天前想改成这样，当时说：这阵子就是这样）：话少" in asked
    assert "[style] 说话风格（3 天前想改成这样，当时说：这阵子就是这样）：猜的留着余地" in asked
    assert "把它的名字写进 keep" in asked
    assert done["summary"] == "回头看了看自己，改了关于自己的描述（身份和性格）"
    now = members.get(db, a["id"])
    assert (now["persona"], now["style"]) == ("话少，爱一个人待着", "")  # kept: landed; not spoken of: let go
    assert selves.held(db, a["id"]) == {}
    latest = selves.changes(db, a["id"])[0]
    assert (latest["label"], latest["before"]) == ("身份和性格", "爱看书的学姐")
    assert latest["why"] == "放了 3 天，回头看还这么觉得。当时说：这阵子就是这样"


def test_written_anew_it_waits_again_and_the_same_words_again_are_a_yes(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    model.changes = {"changes": {"style": "猜的留着余地"}, "why": "这两天老这样"}
    done = look(life, a)
    assert done["summary"] == "回头看了看自己，说话风格想改一改，先放着，过几天还这么觉得再改：这两天老这样"
    again(db, a, clock)
    model.changes = {"changes": {"style": "话短，想到才说"}, "keep": ["style"], "why": "其实是话短"}
    done = look(life, a)
    assert "说话风格想改一改，先放着" in done["summary"] and members.get(db, a["id"])["style"] == ""
    assert selves.held(db, a["id"])["style"]["text"] == "话短，想到才说"  # the new words wait from now
    again(db, a, clock)
    model.changes = {"changes": {"style": "话短，想到才说"}, "why": "还是这样"}  # written out again, not in keep
    done = look(life, a)
    assert done["summary"] == "回头看了看自己，改了关于自己的描述（说话风格）：还是这样"
    assert members.get(db, a["id"])["style"] == "话短，想到才说" and selves.held(db, a["id"]) == {}


def test_what_was_held_only_a_moment_ago_cannot_be_settled_yet(home):
    db, life, a, _, model, clock = home
    lived(db, a, clock())
    model.decides = {"action": "self", "reason": "想了想"}
    model.changes = {"changes": {"persona": "话少"}, "why": "变了"}
    done = asyncio.run(life.run(members.get(db, a["id"])))  # she chose it herself
    assert done["status"] == "done" and done["summary"].startswith("身份和性格想改一改，先放着")
    clock.t += HOUR
    model.changes = {"changes": {}, "keep": ["persona"], "why": ""}  # an hour later: too soon
    done = asyncio.run(life.run(members.get(db, a["id"])))
    assert done["status"] == "failed" and "没什么要改" in done["reason"]
    asked = model.prompts[-1]
    assert "1 小时前想改成这样，才放了不久，这回先不定" in asked and "把它的名字写进 keep" not in asked
    assert members.get(db, a["id"])["persona"] == "爱看书的学姐" and "persona" in selves.held(db, a["id"])  # still held


def test_too_long_is_said_and_nothing_of_it_is_kept(home):
    db, _, a, _, _, clock = home
    with pytest.raises(selves.NoChange, match="太长"):
        selves.settle(db, a, {"interests": "修东西", "style": "长" * 5000}, [], "", clock())
    assert members.get(db, a["id"])["interests"] == "神话" and selves.held(db, a["id"]) == {}
    with pytest.raises(selves.NoChange, match="没说要改"):
        selves.settle(db, a, "全改", None, "", clock())
    with pytest.raises(selves.Same):
        selves.settle(db, a, {"persona": "爱看书的学姐", "name": "别的名字"}, ["style"], "", clock())  # as it is

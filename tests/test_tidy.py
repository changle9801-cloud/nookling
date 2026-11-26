"""Tidying up after a quiet chat and a private talk (n3-memory.md, 2): what is kept, what is not, what it costs."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from nookling import budget, connections, gateway, homeclock, members, memory, owner, tidy, transcript
from nookling.app import create_app
from nookling.db import Database
from nookling.transcript import OWNER

T0 = 1_800_000_000.0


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
    return conn, a, b


class Model:
    """Answers with what it was given, and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    async def __call__(self, conn, system, prompt):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)


def tidier(db, model, *, at, busy=False, present=True):
    return tidy.Tidier(db, ask=model, busy=lambda: busy, present=lambda: present, now=lambda: at)


def chat(db, a, *lines):
    """(speaker, text) pairs, a minute apart from T0; returns the messages."""
    said = []
    for i, (who, text) in enumerate(lines):
        sid, name = (OWNER, "小林") if who == "owner" else (a["id"], a["name"])
        said.append(transcript.save(db, sid, name, text, [], T0 + 60 * i))
    return said


def test_the_owners_words_are_found_or_the_memory_is_not_kept():
    said = [transcript.Message(7, OWNER, "小林", "我下周三要去面试，有点紧张", (), T0)]
    assert tidy.find_quote("下周三要去 面试", said).id == 7
    assert tidy.find_quote("「我下周三要去面试」", said).id == 7
    assert tidy.find_quote("下周四要去面试", said) is None  # not what they said
    assert tidy.find_quote("面试", said) is None  # too little to rest on
    assert tidy.find_quote("怕冷", [transcript.Message(8, OWNER, "小林", "怕冷", (), T0)]).id == 8


def test_a_quiet_chat_becomes_memories_about_the_owner_and_her_experience(db):
    _, a, b = family(db)
    old = memory.add(db, "", "knowledge", "主人在找工作", scope="family", about="owner", source="owner")
    said = chat(db, a, ("owner", "我下周三要去面试，有点紧张"), ("a", "别紧张！要我陪你练练吗？"), ("owner", "好啊"))
    model = Model(
        {
            "owner": [
                {"text": "主人下周三面试，有点紧张", "quote": "我下周三要去面试，有点紧张", "replaces": [old["id"]]},
                {"text": "主人养了一只猫", "quote": "我家的猫叫豆豆"},  # never said: not kept
            ],
            "members": [{"name": "大阪", "text": "主人下周三面试，我说要陪他练练"}, {"name": "阿紫", "text": "x"}],
        }
    )
    t = tidier(db, model, at=T0 + 120 + tidy.QUIET + 1)
    asyncio.run(t.step())
    assert "[已经记得的]" in model.prompts[0] and f"#{old['id']} 主人在找工作" in model.prompts[0]
    kept = [m for m in memory.listing(db, member="family") if m["about"] == "owner" and m["status"] == "active"]
    assert [(m["text"], m["quote"], m["source"]) for m in kept] == [
        ("主人下周三面试，有点紧张", "我下周三要去面试，有点紧张", f"message:{said[0].id}")
    ]
    assert memory.get(db, old["id"])["status"] == "merged"
    assert memory.get(db, old["id"])["replaced_by"] == kept[0]["id"]
    mine = [m for m in memory.visible(db, a["id"]) if m["layer"] == "experience"]
    assert [(m["text"], m["scope"], m["source"]) for m in mine] == [
        ("主人下周三面试，我说要陪他练练", "private", f"message:{said[1].id}")
    ]
    assert not [m for m in memory.visible(db, b["id"]) if m["layer"] == "experience"]  # 阿紫 said nothing
    s = tidy.state(db)
    assert s["chat_upto"] == said[-1].id and s["last"]["added"] == 2 and "1 条对不上" in s["last"]["error"]
    asyncio.run(t.step())  # nothing new: no second call
    assert len(model.prompts) == 1


def test_it_waits_for_the_chat_to_go_quiet(db):
    _, a, _ = family(db)
    chat(db, a, ("owner", "今天好累"))
    model = Model({"owner": [], "members": []})
    asyncio.run(tidier(db, model, at=T0 + tidy.QUIET - 5).step())
    asyncio.run(tidier(db, model, at=T0 + tidy.QUIET + 5, busy=True).step())
    assert model.prompts == []
    asyncio.run(tidier(db, model, at=T0 + 5).step(now_please=True))  # 现在整理
    assert len(model.prompts) == 1


def test_a_short_stretch_without_the_owner_costs_nothing(db):
    _, a, _ = family(db)
    said = chat(db, a, ("a", "今天下雨了"), ("a", "好想出去玩"))
    model = Model()
    asyncio.run(tidier(db, model, at=T0 + tidy.QUIET * 2).step())
    assert model.prompts == [] and tidy.state(db)["chat_upto"] == said[-1].id


def test_with_no_budget_it_waits_and_tidies_later(db):
    _, a, _ = family(db)
    said = chat(db, a, ("owner", "我明天要搬家"))
    budget.change(db, {"mode": "offline"}, set())
    model = Model({"owner": [], "members": []})
    asyncio.run(tidier(db, model, at=T0 + tidy.QUIET * 2, present=False).step())
    s = tidy.state(db)
    assert model.prompts == [] and s["chat_upto"] == 0 and "离线" in s["last"]["waiting"]
    asyncio.run(tidier(db, model, at=T0 + tidy.QUIET * 2, present=True).step())
    assert len(model.prompts) == 1 and tidy.state(db)["chat_upto"] == said[-1].id


def test_when_the_model_fails_it_tries_again_later_and_a_bad_answer_is_let_go(db):
    _, a, _ = family(db)
    said = chat(db, a, ("owner", "我明天要搬家"))
    at = T0 + tidy.QUIET * 2
    model = Model(gateway.ModelError("timeout"), "not json")
    asyncio.run(tidier(db, model, at=at).step())
    assert tidy.state(db)["chat_upto"] == 0 and "模型没回" in tidy.state(db)["last"]["error"]
    asyncio.run(tidier(db, model, at=at + 60).step())  # too soon
    assert len(model.prompts) == 1
    asyncio.run(tidier(db, model, at=at + tidy.RETRY + 1).step())
    assert tidy.state(db)["chat_upto"] == said[-1].id and "JSON" in tidy.state(db)["last"]["error"]


def test_a_private_talk_is_told_better_for_each_of_them(db):
    _, a, b = family(db)
    lines = [{"member": a["id"], "text": "你看过罗马假日吗", "at": T0}, {"member": b["id"], "text": "看过！", "at": T0}]
    tid = db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (T0, json.dumps([a["id"], b["id"]]), "老电影", json.dumps(lines, ensure_ascii=False)),
    ).lastrowid
    bare = memory.add(db, a["id"], "experience", "和阿紫私下聊了「老电影」", source=f"talk:{tid}")
    model = Model(
        {
            "members": [
                {"name": "大阪", "text": "和阿紫聊了老电影，她也看过罗马假日"},
                {"name": "阿紫", "text": "和大阪聊老电影"},
            ]
        }
    )
    asyncio.run(tidier(db, model, at=T0 + 5).step())
    assert "大阪：你看过罗马假日吗" in model.prompts[0]
    mine = [m["text"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"]
    assert mine == ["和阿紫聊了老电影，她也看过罗马假日"]
    assert memory.get(db, bare["id"])["status"] == "merged"
    assert tidy.state(db)["talks_upto"] == tid


def test_the_owner_picks_the_model_it_tidies_with(db):
    assert tidy.runs_on(db) is None
    first, _, _ = family(db)
    cheap = connections.add(db, {"name": "y", "kind": "openai", "base_url": "https://llm2.test/v1", "model": "big"})
    assert tidy.runs_on(db)["id"] == first["id"]  # the first connection, its own model
    tidy.change(db, {"connection_id": cheap["id"], "model": "small"})
    assert (tidy.runs_on(db)["id"], tidy.runs_on(db)["model"]) == (cheap["id"], "small")
    with pytest.raises(tidy.BadTidy):
        tidy.change(db, {"connection_id": 999})


def test_the_page_sets_it_and_tidies_now(db):
    family(db)
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    view = c.get("/api/tidy").json()
    assert view["connection_id"] is None and view["uses"]["model"] == "m" and view["last"] is None
    assert c.put("/api/tidy", json={"model": "m-mini"}).json()["uses"]["model"] == "m-mini"
    assert c.put("/api/tidy", json={"connection_id": 999}).status_code == 400
    app.state.tidier.ask = Model({"owner": [], "members": []})
    c.post("/api/chat", json={"text": "今天好累"})
    assert c.post("/api/tidy/now").json()["last"]["what"] == "群聊"


def test_everyone_who_spoke_keeps_something_of_it_her_own_words_if_left_out(db):
    """(lively.md, 126) DeepSeek brought up a piece of news and was left out of the one line each the others got."""
    _, a, b = family(db)
    news = "刚才看到个标题说 Anthropic 上市了"
    lines = [("owner", "你们今天都在干嘛"), ("a", "喂猫"), ("b", news), ("b", "[表情:吃瓜]"), ("a", "没看到这条")]
    said = []
    for i, (who, text) in enumerate(lines):
        sid, name = {"owner": (OWNER, "小林"), "a": (a["id"], a["name"]), "b": (b["id"], b["name"])}[who]
        said.append(transcript.save(db, sid, name, text, [], T0 + 60 * i))
    many = [{"name": "大阪", "text": f"第{i}件事"} for i in range(5)]
    model = Model({"owner": [], "members": many})
    asyncio.run(tidier(db, model, at=T0 + 300 + tidy.QUIET + 1).step())
    assert "每位都要写" in model.prompts[0]
    mine = [m["text"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"]
    assert sorted(mine) == ["第0件事", "第1件事", "第2件事"]  # at most EACH_MOST each
    [hers] = [m for m in memory.visible(db, b["id"]) if m["layer"] == "experience"]
    assert hers["text"] == "在群里说了：刚才看到个标题说 Anthropic 上市了" and hers["source"] == f"message:{said[2].id}"

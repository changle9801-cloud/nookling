"""How it felt, in her own word, kept with what she remembers (lively.md, 27)."""

import asyncio
import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import connections, homeclock, members, memory, owner
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.life import FELT, Life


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


def test_her_own_word_cut_short_and_nothing_when_she_says_there_was_nothing():
    assert memory.feeling("好笑") == "好笑"
    assert memory.feeling("  「有点冤」 ") == "有点冤"
    assert memory.feeling("没想到，他居然认了。后面还有一大段") == "没想到"  # the first clause is the word
    assert len(memory.feeling("这回真的是看得非常非常非常非常非常爽")) == memory.FELT_MAX
    for nothing in ("", None, "无", "没什么", "没什么感觉", "还行", "一般", "没感觉。", 0):
        assert memory.feeling(nothing) == ""


def test_it_is_kept_with_the_memory_and_comes_to_mind_with_it(db):
    a, _ = family(db)
    kept = memory.add(db, a["id"], "experience", "读了《雨》", scope="private", felt="看得很爽")
    plain = memory.add(db, a["id"], "experience", "写了一篇笔记《伞》", scope="private")
    assert (kept["felt"], plain["felt"]) == ("看得很爽", "")
    read = memory.block(db, [kept, plain], "小林").splitlines()
    assert read[1].endswith("，大阪记录，当时的感觉：看得很爽）")
    assert "当时的感觉" not in read[2]
    # Remembered again the same way, with a feeling this time: one memory still, now with the feeling.
    again = memory.add(db, a["id"], "experience", "写了一篇笔记《伞》", scope="private", felt="有点冤")
    assert (again["id"], again["felt"]) == (plain["id"], "有点冤")
    # A feeling already there is hers from the time: saying the same thing again does not rewrite it.
    assert memory.add(db, a["id"], "experience", "读了《雨》", scope="private", felt="腻了")["felt"] == "看得很爽"


def test_said_again_by_someone_tidying_it_keeps_how_it_felt(db):
    a, b = family(db)
    old = memory.add(db, a["id"], "experience", "和阿紫私下聊了「下雨」", scope="private", felt="好笑")
    new = memory.add(db, a["id"], "experience", "和阿紫聊下雨，她说伞又丢了", scope="private")
    memory.merge(db, old["id"], new["id"])
    assert memory.get(db, new["id"])["felt"] == "好笑"
    # One that says its own keeps its own; and nobody is handed another member's feeling.
    own = memory.add(db, a["id"], "experience", "又聊了一回下雨", scope="private", felt="腻了")
    memory.merge(db, new["id"], own["id"])
    assert memory.get(db, own["id"])["felt"] == "腻了"
    hers = memory.add(db, b["id"], "experience", "和大阪聊下雨", scope="private")
    memory.merge(db, own["id"], hers["id"])
    assert memory.get(db, hers["id"])["felt"] == ""


def test_she_says_it_where_she_already_speaks_for_herself(db):
    a, b = family(db)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if "现在想做什么" in prompt and member["name"] == "大阪":
            return json.dumps({"action": "chat", "peer": "阿紫", "topic": "下雨", "message": "又下雨了"})
        if "现在想做什么" in prompt:
            return json.dumps({"action": "note", "topic": "雨"})
        if "写给自己" in prompt:
            return json.dumps({"title": "雨天", "text": "雨下了一整天。", "felt": "闷，哪儿也去不了"})
        said = sum(1 for line in prompt.splitlines() if line.startswith(("大阪：", "阿紫：")))
        if member["name"] == "阿紫":  # she says how it feels as she talks; the last she said stays
            return json.dumps({"message": f"第{said + 1}句", "done": False, "felt": "好笑" if said > 1 else "没想到"})
        return json.dumps({"message": f"第{said + 1}句", "done": said >= 3, "felt": "没什么"})

    life = Life(db, house, Conversation(db, ask=ask), ask=ask)
    asyncio.run(life.run(members.get(db, a["id"])))
    asyncio.run(life.run(members.get(db, b["id"])))
    mine = {m["text"]: m["felt"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"}
    hers = {m["text"]: m["felt"] for m in memory.visible(db, b["id"]) if m["layer"] == "experience"}
    assert mine == {"和阿紫私下聊了「下雨」": ""}  # nothing in particular: nothing is put there for her
    assert hers == {"大阪找你私下聊了，她起的话头：「下雨」": "好笑", "写了今天的日记：雨下了一整天。": "闷"}
    # Asked in the same words wherever it is asked, with a blank to leave blank.
    wrote = next(p for p in prompts if "写给自己" in p)
    assert FELT in wrote and '"felt": ""' in wrote
    talked = next(p for p in prompts if "私聊" in p and "现在想做什么" not in p)
    assert '"felt": "聊到这儿你自己的感觉，一个词，没有就留空"' in talked


def test_the_old_homes_diary_feelings_come_back_onto_the_memory(db):
    a, b = family(db)
    sql = (Path(nookling.__file__).parent / "migrations" / "0040_memory_felt.sql").read_text(encoding="utf-8")
    restore = sql[sql.index("UPDATE memories") :]

    def diary(member, title, text):
        db.execute(
            "INSERT INTO notes (at, member, kind, title, text) VALUES (1, ?, 'note', ?, ?)", (member, title, text)
        )
        return memory.add(
            db, member, "experience", f"写了一篇日记《{title}》：{text[:20]}", scope="private", source="import:diary"
        )["id"]

    one = diary(a["id"], "便利店", "半夜的便利店（很亮）只有我一个人。（好笑、无语、好奇）")
    bare = diary(a["id"], "周一", "没什么可写的。")
    long = diary(a["id"], "长的", "写了很多。（这个括号里其实是一整句补充说明而不是感受的词）")
    other = diary(b["id"], "便利店", "她也去了便利店。")  # same title, another member, no feeling of her own
    lived = memory.add(db, a["id"], "experience", "写了一篇日记《便利店》的续篇", scope="private", source="note:9")
    db.execute(restore.strip().rstrip(";"))
    felt = {m: memory.get(db, m)["felt"] for m in (one, bare, long, other, lived["id"])}
    assert felt == {one: "好笑、无语、好奇", bare: "", long: "", other: "", lived["id"]: ""}


def test_the_page_is_given_it(db):
    a, _ = family(db)
    memory.add(db, a["id"], "experience", "读了《雨》", scope="private", felt="看得很爽")
    memory.add(db, a["id"], "experience", "写了一篇笔记《伞》", scope="private")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    rows = {m["text"]: m["felt"] for m in c.get(f"/api/memories?member={a['id']}").json()["memories"]}
    assert rows == {"读了《雨》": "看得很爽", "写了一篇笔记《伞》": ""}
    page = (Path(nookling.__file__).parent / "web" / "memory.js").read_text(encoding="utf-8")
    assert "m.felt" in page and "memory.with_a_feeling" in page


# ---- from the family chat: only a word she said herself (lively.md, 29) ----


def said_in_chat(db, *lines):
    """(member or None for the owner, text) a minute apart; returns the messages."""
    from nookling import transcript

    out = []
    for i, (who, text) in enumerate(lines):
        sid, name = (transcript.OWNER, "小林") if who is None else (who["id"], who["name"])
        out.append(transcript.save(db, sid, name, text, [], 1_800_000_000.0 + 60 * i))
    return out


def test_a_feeling_from_the_chat_is_kept_only_when_it_is_a_word_she_said_there(db):
    from nookling import tidy

    a, b = family(db)
    said = said_in_chat(db, (a, "这个评论区笑死我了，比正片好看"), (b, "我看完只觉得  有点冤"), (a, "哈哈哈哈"))
    mine, hers = [m for m in said if m.speaker_id == a["id"]], [m for m in said if m.speaker_id == b["id"]]
    assert tidy.own_words("笑死我了", mine) == "笑死我了"
    assert tidy.own_words("「笑死」", mine) == "笑死"  # quotes around it are the helper's, the word is hers
    assert tidy.own_words("有点冤", hers) == "有点冤" and tidy.own_words("有 点 冤。真的", hers) == "有 点 冤"
    assert tidy.own_words("觉得好笑", mine) == ""  # near enough in meaning, but not what she said
    assert tidy.own_words("有点冤", mine) == ""  # someone else's word
    assert tidy.own_words("冤", hers) == ""  # one character is in almost anything
    assert tidy.own_words("哈哈哈哈", mine) == ""  # a laugh by itself says nothing
    assert tidy.own_words("没什么", mine) == "" and tidy.own_words(None, mine) == "" and tidy.own_words(7, mine) == ""


def test_tidying_the_chat_takes_her_word_and_leaves_a_guess_blank(db):
    from nookling import tidy

    a, b = family(db)
    said_in_chat(db, (None, "你们看那个视频了吗"), (a, "看了，评论区笑死我了"), (b, "我没看完，困了"), (None, "行吧"))
    prompts = []

    async def helper(conn, system, prompt):
        prompts.append(prompt)
        return json.dumps(
            {
                "owner": [],
                "members": [
                    {"name": "大阪", "text": "我跟小林说那个视频的评论区比正片好看", "felt": "笑死我了"},
                    {"name": "阿紫", "text": "我说视频没看完就困了", "felt": "有点遗憾"},  # she never said so
                ],
            },
            ensure_ascii=False,
        )

    at = 1_800_000_000.0 + 180 + tidy.QUIET + 1
    t = tidy.Tidier(db, ask=helper, present=lambda: True, now=lambda: at)
    asyncio.run(t.step())
    kept = {m["text"]: m["felt"] for m in memory.listing(db, layer="experience")}
    assert kept == {"我跟小林说那个视频的评论区比正片好看": "笑死我了", "我说视频没看完就困了": ""}
    assert '"felt": ""}}],' not in prompts[0] and '"felt": ""}],' in prompts[0]
    assert "从她自己的那几句话里原样抄一个词或半句" in prompts[0] and "不要替她总结、推测" in prompts[0]

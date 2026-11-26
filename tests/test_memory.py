"""What the family remembers (n3-memory.md): keeping, bringing to mind, the 记忆 page."""

import asyncio
import json
import random
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, memory, owner
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life

QUIET = RoundConfig(follow_up_chance=0.001)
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


def test_a_memory_is_kept_once_and_can_be_corrected(db):
    m = memory.add(db, "m-a", "knowledge", "  主人  下周三面试 ", scope="family", source="owner", about="owner")
    assert m["text"] == "主人 下周三面试" and m["importance"] == 2 and m["status"] == "active"
    assert memory.add(db, "m-a", "knowledge", "主人 下周三面试", scope="family")["id"] == m["id"]  # not twice
    changed = memory.change(db, m["id"], {"text": "主人下周四面试", "importance": 3, "status": "stale"})
    assert (changed["text"], changed["importance"], changed["status"]) == ("主人下周四面试", 3, "stale")
    for bad in ({"text": " "}, {"scope": "everyone"}, {"status": "lost"}):
        with pytest.raises(memory.BadMemory):
            memory.change(db, m["id"], bad)
    with pytest.raises(memory.BadMemory):
        memory.add(db, "m-a", "dream", "x")


def test_she_sees_her_own_and_the_familys_never_another_members(db):
    memory.add(db, "m-a", "experience", "和主人聊了周末", scope="private")
    memory.add(db, "m-b", "experience", "偷偷吃了蛋糕", scope="private")
    memory.add(db, "m-b", "knowledge", "主人养了一只猫", scope="family")
    texts = {m["text"] for m in memory.visible(db, "m-a")}
    assert texts == {"和主人聊了周末", "主人养了一只猫"}


def test_what_touches_on_the_talk_comes_to_mind(db):
    memory.add(db, "", "knowledge", "主人下周三去面试", scope="family", about="owner")
    memory.add(db, "m-a", "experience", "读了一篇讲木星的文章", scope="private")
    memory.add(db, "m-a", "knowledge", "主人最喜欢吃火锅", scope="family", about="owner", pinned=True)
    picked = [m["text"] for m in memory.recall(db, "m-a", "我哪天面试来着？", names=["大阪"])]
    assert picked[0] == "主人最喜欢吃火锅"  # always remembered
    assert "主人下周三去面试" in picked and "读了一篇讲木星的文章" not in picked
    used = memory.visible(db, "m-a")
    assert {m["text"]: m["uses"] for m in used}["主人下周三去面试"] == 1
    words = memory.terms("大阪觉得这个面试怎么样", names=["大阪"])
    assert "面试" in words and not words & {"大阪", "觉得", "这个", "怎么"}


def test_a_few_lasting_things_about_the_owner_come_along_even_when_nothing_matches(db):
    memory.add(db, "", "knowledge", "主人在做后端开发", scope="family", about="owner")
    memory.add(db, "m-a", "experience", "写了一篇笔记", scope="private")
    picked = [m["text"] for m in memory.recall(db, "m-a", "今天天气真好")]
    assert picked == ["主人在做后端开发"]


def test_external_recall_can_explicitly_choose_no_memories(db):
    fact = memory.add(db, "", "knowledge", "主人在做后端开发", scope="family", about="owner")
    assert memory.recall(db, "m-a", "后端开发", theirs=[]) == []
    assert memory.get(db, fact["id"])["uses"] == 0


def test_external_recall_keeps_a_small_selection_without_unrelated_owner_facts(db):
    first = memory.add(db, "m-a", "experience", "一起修好了窗台边的花架")
    second = memory.add(db, "m-a", "experience", "把新买的薄荷放在花架上")
    noise = memory.add(db, "", "knowledge", "主人最喜欢蓝色", scope="family", about="owner")
    picked = memory.recall(db, "m-a", "上次布置阳台", theirs=[first, second])
    assert [m["id"] for m in picked] == [first["id"], second["id"]]
    assert memory.get(db, noise["id"])["uses"] == 0


def test_remember_falls_back_to_owner_facts_when_the_engine_returns_none(db, monkeypatch):
    fact = memory.add(db, "", "knowledge", "主人在做后端开发", scope="family", about="owner")

    async def unavailable(*args):
        return None

    monkeypatch.setattr(memory.engines, "recall", unavailable)
    picked = asyncio.run(memory.remember(db, "m-a", "想看木星"))
    assert [m["id"] for m in picked] == [fact["id"]]


@pytest.mark.parametrize("route", ["matched", "external", "fill", "pinned"])
@pytest.mark.parametrize("spare", [-1, 0])
def test_recall_budget_includes_each_memorys_context_overhead(db, route, spare):
    fact = memory.add(db, "m-a", "knowledge", "窗台上的薄荷长高了", about="owner", pinned=route == "pinned")
    cost = len(fact["text"]) + 20
    picked = memory.recall(
        db,
        "m-a",
        "薄荷" if route == "matched" else "木星",
        theirs=[fact] if route == "external" else [] if route == "pinned" else None,
        limit=cost + spare,
    )
    assert [m["id"] for m in picked] == ([fact["id"]] if spare == 0 else [])
    assert sum(len(m["text"]) + 20 for m in picked) <= cost + spare


def test_builtin_fill_skips_oversized_records_and_fits_only_the_remaining_budget(db):
    small = memory.add(db, "m-a", "knowledge", "主人喜欢香草", about="owner")
    large = memory.add(db, "m-a", "knowledge", "主人喜欢观察花园里的各种植物" * 5, about="owner")
    matched = memory.add(db, "m-a", "experience", "上次一起看了木星")
    limit = len(small["text"]) + len(matched["text"]) + 40
    picked = memory.recall(db, "m-a", "木星", limit=limit)
    assert [m["id"] for m in picked] == [matched["id"], small["id"]]
    assert sum(len(m["text"]) + 20 for m in picked) == limit
    assert memory.get(db, large["id"])["uses"] == 0


def test_pinned_memories_keep_priority_and_visibility_when_an_external_engine_selects(db):
    pinned = memory.add(db, "m-a", "experience", "约好每周照看薄荷", pinned=True)
    shared = memory.add(db, "m-b", "knowledge", "周末一起浇花", scope="family", pinned=True)
    secret = memory.add(db, "m-b", "knowledge", "私下写下的心愿", pinned=True)
    retired = memory.add(db, "m-a", "knowledge", "已经取消的旧约定", pinned=True)
    memory.change(db, retired["id"], {"status": "stale"})
    selected = memory.add(db, "m-a", "experience", "刚才聊到了木星")
    limit = sum(len(m["text"]) + 20 for m in (pinned, shared))
    for external in ([], [selected, pinned]):
        picked = memory.recall(db, "m-a", "木星", theirs=external, limit=limit)
        assert [m["id"] for m in picked] == [shared["id"], pinned["id"]]
        assert sum(len(m["text"]) + 20 for m in picked) == limit
    assert memory.get(db, secret["id"])["uses"] == memory.get(db, retired["id"])["uses"] == 0
    assert memory.get(db, selected["id"])["uses"] == 0


def test_browsing_actions_alone_do_not_recall_an_unrelated_article(db):
    old = memory.add(db, "m-a", "experience", "在首页刷到一篇关于古代神话的文章")
    assert memory.recall(db, "m-a", "想看视频却一直在首页划，什么也没点开") == []
    assert [m["id"] for m in memory.recall(db, "m-a", "上次那篇古代神话讲了什么")] == [old["id"]]


def test_grammatical_fragments_do_not_drag_old_scenes_into_casual_chat(db):
    memory.add(db, "m-a", "experience", "问学姐还有没有别的东西可以记进怪谈笔记")
    memory.add(db, "m-a", "experience", "写了一篇笔记：我只是慢了半拍而已")
    query = "收拾桌子，拿起一个旧东西看了半天。你有没有特别舍不得扔的东西？"
    assert memory.recall(db, "m-a", query) == []
    # Real subjects still match, including the two-character nouns the small lexical engine relies on.
    assert len(memory.recall(db, "m-a", "怪谈")) == 1


def test_relevant_scenes_and_explicitly_pinned_scenes_keep_their_different_behavior(db):
    fact = memory.add(db, "m-a", "knowledge", "主人周末要去面试", pinned=True)
    scene = memory.add(db, "m-a", "experience", "上次一起聊木星，争得很开心", importance=2)
    assert [m["id"] for m in memory.recall(db, "m-a", "想看猫咪")] == [fact["id"]]
    assert [m["id"] for m in memory.recall(db, "m-a", "木星")] == [fact["id"], scene["id"]]
    # A recall engine may also bring back a scene even without literal word overlap.
    assert [m["id"] for m in memory.recall(db, "m-a", "我们争论那回", theirs=[scene])] == [fact["id"], scene["id"]]
    # The owner's explicit "常驻" on an experience is still honored, even when unrelated to this topic.
    memory.change(db, scene["id"], {"pinned": True})
    assert {m["id"] for m in memory.recall(db, "m-a", "想看猫咪")} == {fact["id"], scene["id"]}
    memory.change(db, scene["id"], {"pinned": False})
    assert [m["id"] for m in memory.recall(db, "m-a", "想看猫咪")] == [fact["id"]]


def test_what_matters_comes_first_when_it_touches_on_the_talk_and_takes_no_room_when_it_doesnt(db):
    for i in range(30):  # enough to fill all she can bring to mind, if they came every time
        memory.add(db, "m-a", "experience", f"弄明白了第{i}个问题：" + "海怪传说的来历" * 12, importance=3)
    scene = memory.add(db, "m-a", "experience", "上次一起聊木星的卫星")
    found = memory.add(db, "m-a", "experience", "弄明白了木星的大红斑为什么不散", importance=3)
    assert memory.recall(db, "m-a", "想看猫咪") == []
    assert [m["id"] for m in memory.recall(db, "m-a", "木星")] == [found["id"], scene["id"]]


def test_what_was_pinned_by_itself_is_no_longer_always_remembered():
    here = Path(memory.__file__).parent / "migrations"
    old = sqlite3.connect(":memory:")
    old.executescript((here / "0012_memories.sql").read_text(encoding="utf-8"))
    rows = [  # words, source, importance, status, updated; created at 1
        ("你写的", "owner", 3, "active", 1.0, 1),
        ("旧家的核心", "import:memory", 3, "active", 1.0, 1),
        ("后来你标的", "message:1", 3, "active", 2.0, 1),
        ("弄明白了", "activity", 3, "active", 1.0, 0),
        ("聊天里弄明白了", "message:2", 3, "active", 1.0, 0),
        ("学会了", "skill:1", 3, "active", 1.0, 0),
        ("第一次有人回", "tablet:heard", 3, "active", 1.0, 0),
        ("整理时合并的", "merge", 3, "active", 1.0, 0),
        ("被合并掉的", "activity", 3, "merged", 2.0, 0),
        ("你写的，没勾常驻", "owner", 2, "active", 1.0, 0),
    ]
    old.executemany(
        "INSERT INTO memories (member, layer, text, source, importance, status, created, updated) "
        "VALUES ('m-a', 'experience', ?, ?, ?, ?, 1.0, ?)",
        [row[:5] for row in rows],
    )
    old.executescript((here / "0035_memory_pinned.sql").read_text(encoding="utf-8"))
    got = dict(old.execute("SELECT text, pinned FROM memories"))
    assert got == {row[0]: row[5] for row in rows}
    assert old.execute("SELECT count(*) FROM memories WHERE importance != 3 AND source != 'owner'").fetchone()[0] == 0
    old.close()


def test_shared_first_person_memory_retains_its_recorder(db):
    _, a, b = family(db)
    original = "我在书房写完了一篇小说介绍"  # not something seen out there (reach.py)
    memory.add(db, a["id"], "experience", original, scope="family", source="message:12")
    shown = memory.block(db, memory.visible(db, b["id"]), "小林")
    assert original in shown and "大阪记录" in shown and "群聊里" in shown
    assert "阿紫记录" not in shown


def test_a_memory_with_no_known_recorder_does_not_get_assigned_to_someone_else(db):
    family(db)
    old = memory.add(db, "former-member", "experience", "一段以前的见闻", scope="family")
    shown = memory.block(db, [old], "小林")
    assert "一段以前的见闻" in shown and "大阪记录" not in shown and "阿紫记录" not in shown


def test_what_she_remembers_is_capped(db):
    for i in range(80):
        memory.add(db, "", "knowledge", f"主人第{i}次说起面试的事，" + "细节" * 20, scope="family", about="owner")
    picked = memory.recall(db, "m-a", "面试")
    assert 0 < sum(len(m["text"]) for m in picked) <= memory.RECALL_CHARS


def test_remember_tags_are_taken_out_of_a_reply():
    assert memory.take_tags("好呀，那周三加油！[记住:主人周三面试]") == ("好呀，那周三加油！", ["主人周三面试"])
    assert memory.take_tags("【记住：主人怕冷】") == ("", ["主人怕冷"])


def test_in_the_chat_she_remembers_and_keeps_what_she_was_told(db):
    _, a, b = family(db)
    memory.add(db, "", "knowledge", "主人下周三去面试", scope="family", about="owner", source="owner")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "周三！加油～[记住:主人面试那天要穿新衬衫]" if member["name"] == "大阪" else "[PASS]"

    async def go():
        chat = Conversation(db, ask=ask, config=QUIET, rng=random.Random(1))
        chat.say("@大阪 我哪天面试来着？")
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    assert "[你记得的事]" in prompts[0] and "主人下周三去面试" in prompts[0]
    said = [m for m in chat.messages if m.speaker_id == a["id"]]
    assert said[0].text == "周三！加油～"  # the tag is not shown
    kept = next(m for m in memory.visible(db, b["id"]) if m["text"] == "主人面试那天要穿新衬衫")
    assert (kept["member"], kept["scope"], kept["source"]) == (a["id"], "family", f"message:{said[0].id}")


def test_what_she_does_becomes_her_own_experience(db):
    _, a, b = family(db)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    memory.add(db, "", "knowledge", "主人喜欢下雨天", scope="family", about="owner")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if "现在想做什么" in prompt and member["name"] == "大阪":
            return json.dumps({"action": "chat", "peer": "阿紫", "topic": "下雨", "message": "又下雨了"})
        if "现在想做什么" in prompt:
            return json.dumps({"action": "note", "topic": "雨"})
        if "写给自己" in prompt:
            return json.dumps({"title": "雨天", "text": "雨下了一整天。"})
        return json.dumps({"message": "", "done": True})

    life = Life(db, house, Conversation(db, ask=ask), ask=ask)
    asyncio.run(life.run(members.get(db, a["id"])))
    asyncio.run(life.run(members.get(db, b["id"])))
    assert "主人喜欢下雨天" in prompts[0]  # she remembers when she decides
    mine = {m["text"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"}
    hers = {m["text"] for m in memory.visible(db, b["id"]) if m["layer"] == "experience"}
    assert mine == {"和阿紫私下聊了「下雨」"}
    assert hers == {"大阪找你私下聊了，她起的话头：「下雨」", "写了今天的日记：雨下了一整天。"}


def test_she_still_remembers_after_a_restart_and_a_new_model(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    conn, a, _ = family(db)
    memory.add(db, a["id"], "experience", "和主人聊了木星", scope="private")
    other = connections.add(db, {"name": "y", "kind": "openai", "base_url": "https://llm2.test/v1", "model": "n"})
    members.change(db, a["id"], {**members.get(db, a["id"]), "aliases": [], "connection_id": other["id"]})
    db.close()
    again = Database.open(tmp_path)
    assert [m["text"] for m in memory.recall(again, a["id"], "木星")] == ["和主人聊了木星"]
    again.close()


def test_the_page_shows_corrects_adds_and_exports(db):
    _, a, b = family(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    told = c.post(
        "/api/memories", json={"text": "我下周三面试", "member": "", "layer": "knowledge", "pinned": True}
    ).json()
    assert (told["scope"], told["pinned"], told["name"], told["source_words"]) == (
        "family",
        1,
        "你写的",
        "主人写下的",
    )
    assert c.put(f"/api/memories/{told['id']}", json={"pinned": False}).json()["pinned"] == 0
    assert c.put(f"/api/memories/{told['id']}", json={"pinned": True}).json()["pinned"] == 1
    secret = c.post("/api/memories", json={"text": "生日礼物是一本书", "member": a["id"]}).json()
    assert (secret["scope"], secret["pinned"]) == ("private", 0)
    assert {m["text"] for m in c.get(f"/api/memories?member={b['id']}").json()["memories"]} == {"我下周三面试"}
    assert {m["text"] for m in c.get(f"/api/memories?member={a['id']}").json()["memories"]} == {
        "我下周三面试",
        "生日礼物是一本书",
    }
    assert c.put(f"/api/memories/{secret['id']}", json={"status": "stale"}).json()["status"] == "stale"
    assert {m["text"] for m in c.get("/api/memories").json()["memories"]} == {
        "我下周三面试"
    }  # stale ones are set aside
    assert c.put(f"/api/memories/{secret['id']}", json={"scope": "everyone"}).status_code == 400
    assert c.post("/api/memories", json={"text": "  "}).status_code == 400
    exported = c.get("/api/memories/export")
    assert "attachment" in exported.headers["content-disposition"] and len(exported.json()["memories"]) == 2
    c.delete(f"/api/memories/{secret['id']}")
    assert len(c.get("/api/memories?status=").json()["memories"]) == 1


def test_what_she_answers_counts_more_and_one_kind_of_thing_comes_up_only_so_often(db):
    """(lively.md, 126) Feeding the cat, every day, took ten of the sixteen memories that came to Claude's mind, and the
    owner's line counted no more than the talk about rockets before it."""
    for i in range(6):
        cat = f"去书房看了橘团，从厨房拿了点吃的喂它，它埋头吃完翻肚皮{i}"
        memory.add(db, "m-1", "experience", cat, now=T0 - 3600 * i)
    rocket = memory.add(db, "m-1", "experience", "Grok 说火箭供油不足", now=T0 - 86400)
    ipo = memory.add(db, "m-1", "experience", "听 DeepSeek 说 Anthropic 上市了，要发大财", now=T0 - 2 * 86400)
    about = "火箭供油不足，还在查管路\n橘团埋头吃完翻肚皮\n你们家上市了，要发大财"
    got = memory.recall(db, "m-1", about, now=T0, touch=False, focus="你们家上市了，要发大财")
    assert got[0]["id"] == ipo["id"]  # what she is answering first
    assert sum("橘团" in m["text"] for m in got) == memory.ALIKE_MOST and rocket["id"] in [m["id"] for m in got]
    plain = memory.recall(db, "m-1", about, now=T0, touch=False)
    assert plain[0]["id"] != ipo["id"]  # without it, the newest cat comes first

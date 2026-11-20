"""多聊这个 / 少聊这个 (n3-memory.md, 5): the owner's likes, kept, and used in what members bring up and read."""

import asyncio
import random

from fastapi.testclient import TestClient
from test_life import Clock, home, run
from test_memory import QUIET, db, family  # noqa: F401 - db is the fixture
from test_tidy import Model, chat

from nookling import members, memory, reading, tidy
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.transcript import OWNER, save


def test_a_mark_is_kept_with_its_topic_and_the_words_it_was_about(db):  # noqa: F811
    m = memory.interest(db, stance=-1, topic="火箭发射日期", quote="下周三有一次猎鹰发射哦", source="message:7")
    assert (m["text"], m["stance"], m["scope"], m["about"]) == ("主人不想多聊：火箭发射日期", -1, "family", "owner")
    again = memory.interest(db, stance=1, topic="", quote="下周三有一次猎鹰发射哦", source="message:7")
    assert again["id"] == m["id"] and again["text"] == "主人爱聊这类话：「下周三有一次猎鹰发射哦」"
    assert memory.rated(db, [7, 8]) == {7: 1}


def test_she_reads_the_owners_likes_not_mixed_into_what_she_remembers(db):  # noqa: F811
    memory.interest(db, stance=1, topic="推进技术", quote="离子推进器真有意思", source="message:1")
    memory.interest(db, stance=-1, topic="火箭发射日期", quote="下周三有一次发射", source="message:2")
    block = memory.interest_block(db, "小林")
    assert "小林爱聊的：\n- 推进技术（那次说的是：「离子推进器真有意思」）" in block
    assert "小林不想多聊的（你自己想可以，但别主动提起" in block and "- 火箭发射日期" in block
    assert memory.recall(db, "m-a", "火箭发射日期和推进技术") == []
    assert memory.interest_words(db) == (["推进技术"], ["火箭发射日期"])


def test_the_owner_marks_a_members_message_in_the_chat(db):  # noqa: F811
    _, a, _ = family(db)
    hers = save(db, a["id"], a["name"], "下周三有一次猎鹰发射哦", [], 1.0)
    theirs = save(db, OWNER, "小林", "哦", [], 2.0)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    url = f"/api/chat/{hers.id}/interest"
    marked = c.post(url, json={"stance": -1, "topic": "火箭发射日期"}).json()
    assert (marked["text"], marked["name"], marked["quote"]) == ("主人不想多聊：火箭发射日期", "你的喜好", hers.text)
    assert c.get("/api/chat").json()["rated"] == {str(hers.id): -1}
    assert c.post(f"/api/chat/{theirs.id}/interest", json={"stance": 1}).status_code == 400
    assert c.post(url, json={"stance": 0}).status_code == 400
    assert c.post("/api/chat/999/interest", json={"stance": 1}).status_code == 400
    assert members.get(db, a["id"])["interests"] == a["interests"]  # her own interests stay hers


def test_when_she_decides_what_to_do_she_knows_what_not_to_bring_up(db):  # noqa: F811
    life, a, *_, script = home(db, Clock())
    memory.interest(db, stance=-1, topic="火箭发射日期", quote="下周三有一次发射", source="message:1")
    run(life, a)
    assert "小林不想多聊的" in script.calls[0][1] and "火箭发射日期" in script.calls[0][1]


def test_in_the_chat_she_knows_too(db):  # noqa: F811
    family(db)
    memory.interest(db, stance=1, topic="推进技术", quote="离子推进器真有意思", source="message:1")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "[PASS]"

    async def go():
        talk = Conversation(db, ask=ask, config=QUIET, rng=random.Random(1))
        talk.say("@大阪 在吗")
        await talk.wait_idle()

    asyncio.run(go())
    assert "小林爱聊的：\n- 推进技术" in prompts[0]


def test_the_reading_list_puts_what_the_owner_would_rather_not_talk_about_last(db):  # noqa: F811
    _, a, _ = family(db)
    feed = db.execute("INSERT INTO feeds (url, title, added) VALUES ('https://f.test/rss', 'f', 0)").lastrowid
    for i, title in enumerate(["猎鹰火箭发射日期公布", "离子推进技术的新进展", "秋天的银杏"]):
        db.execute(
            "INSERT INTO items (feed, url, title, published, fetched) VALUES (?, ?, ?, ?, 0)",
            (feed, f"https://f.test/{i}", title, 100 - i),
        )
    memory.interest(db, stance=-1, topic="发射日期", quote="x", source="message:1")
    memory.interest(db, stance=1, topic="推进技术", quote="y", source="message:2")
    picked = [r["title"] for r in reading.for_her(db, members.get(db, a["id"]))]
    assert picked == ["离子推进技术的新进展", "秋天的银杏", "猎鹰火箭发射日期公布"]


def test_tidying_notes_what_the_owner_kept_asking_about_if_they_said_it(db):  # noqa: F811
    _, a, _ = family(db)
    said = chat(db, a, ("owner", "离子推进器到底怎么工作的？"), ("a", "用电场加速离子"), ("owner", "那推力有多大？"))
    model = Model(
        {
            "owner": [],
            "members": [],
            "interests": [
                {"topic": "推进技术", "stance": 1, "quote": "离子推进器到底怎么工作的"},
                {"topic": "天气", "stance": -1, "quote": "别聊天气了"},  # never said: not kept
                {"topic": "没回话", "stance": 0, "quote": "那推力有多大"},  # not a mark
            ],
        }
    )
    asyncio.run(tidy.Tidier(db, ask=model, present=lambda: True, now=lambda: said[-1].ts + tidy.QUIET + 1).step())
    assert "interests" in model.prompts[0] and "没回话、回得短都不算不喜欢" in model.prompts[0]
    marks = memory.interests(db)
    assert [(m["topic"], m["source"]) for m in marks["more"]] == [("推进技术", f"message:{said[0].id}")]
    assert marks["less"] == []

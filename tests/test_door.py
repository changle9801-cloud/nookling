"""Started with the computer, the home waits for its owner: nothing goes out until she comes (door.py)."""

import asyncio
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, door, gateway, members, owner, tidy
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import Scheduler


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def conn(db):
    return connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})


def test_it_is_shut_only_when_started_so_and_starting_again_clears_it(db):
    assert not door.shut(db)
    door.start(db, True)
    assert door.shut(db)
    door.start(db, False)
    assert not door.shut(db)


def test_opening_says_whether_it_opened(db):
    door.start(db, True)
    assert door.open_up(db) and not door.shut(db)
    assert not door.open_up(db)


def test_no_model_is_asked_while_it_is_shut_and_nothing_is_written_down(db):
    c = conn(db)
    door.start(db, True)
    with pytest.raises(gateway.ModelError, match="家门还没开"):
        asyncio.run(gateway.ask(db, c, "s", [{"role": "user", "content": "hi"}], purpose="life", by_owner=False))
    assert db.one("SELECT count(*) AS n FROM calls")["n"] == 0


def test_nobody_is_started_while_it_is_shut(db):
    c = conn(db)
    members.add(db, {"name": "甲", "connection_id": c["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    asked = []

    async def ask(member, system, prompt):
        asked.append(member["name"])
        return '{"action": "stay", "reason": "歇会儿"}'

    async def go():
        life = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=lambda _: None)
        scheduler = Scheduler(db, life, present=lambda: False)
        scheduler.due = lambda: [(members.all_(db)[0], "该她了")]
        door.start(db, True)
        assert scheduler.step() == []
        door.open_up(db)
        await asyncio.gather(*scheduler.step())

    asyncio.run(go())
    assert asked  # once the door is open, she gets going


def test_nobody_looks_in_on_the_chat_while_it_is_shut(db):
    c = conn(db)
    a = members.add(db, {"name": "甲", "connection_id": c["id"]})
    asked = []

    async def ask(member, system, prompt):
        asked.append(member["name"])
        return "[PASS]"

    async def go():
        sure = RoundConfig(follow_up_chance=1.0, follow_up_decay=1.0)
        chat = Conversation(db, ask=ask, config=sure, rng=random.Random(1))
        chat._append("owner", "小林", "在吗", [])
        chat.look_at[a["id"]] = 0.0
        door.start(db, True)
        chat.glance(now=1.0)
        assert not chat.busy
        door.open_up(db)
        chat.glance(now=1.0)
        await chat.wait_idle()

    asyncio.run(go())
    assert asked == ["甲"]


def test_tidying_waits_too(db):
    door.start(db, True)
    calls = []

    async def ask(*a):
        calls.append(a)
        return "{}"

    tidier = tidy.Tidier(db, ask=ask)
    asyncio.run(tidier.step(now_please=True))
    assert calls == []


def test_the_owner_saying_something_opens_it(db):
    door.start(db, True)

    async def ask(*a):
        return "[PASS]"

    async def go():
        chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        chat.say("我回来了")
        await chat.wait_idle()

    asyncio.run(go())
    assert not door.shut(db)


def test_a_signed_in_page_opens_it_and_one_that_is_not_does_not(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    door.start(db, True)
    assert client.get("/").status_code == 200 and door.shut(db)  # only the page itself: anyone could
    with client.websocket_connect("/api/ws") as socket:
        socket.receive_json()
    assert not door.shut(db)
    door.start(db, True)
    client.post("/api/logout")
    client.cookies.clear()
    with pytest.raises(Exception), client.websocket_connect("/api/ws") as socket:  # noqa: B017, PT011 - refused
        socket.receive_json()
    assert door.shut(db)
    db.close()

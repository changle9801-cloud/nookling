"""The page is told what happens as it happens: over a WebSocket, and the family walking over to talk."""

import random
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nookling import app as app_module
from nookling import connections, members, owner
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database

QUIET = RoundConfig(follow_up_chance=0.001)


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def osaka(db):
    conn = connections.add(db, {"name": "假的", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    return members.add(db, {"name": "大阪", "connection_id": conn["id"]})


async def answer(member, system, prompt):
    return "欢迎回来"


def test_a_page_signed_out_is_turned_away(db):
    c = TestClient(create_app(db, "123456"))
    with pytest.raises(WebSocketDisconnect) as closed, c.websocket_connect("/api/ws") as ws:
        ws.receive_json()
    assert closed.value.code == 4401


def test_the_page_hears_the_chat_and_nobody_gets_up_to_talk(db):
    m = osaka(db)
    chat = Conversation(db, ask=answer, config=QUIET, rng=random.Random(1))
    app = create_app(db, "123456", chat=chat)
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        with c.websocket_connect("/api/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello" and hello["chat"]["messages"] == []
            assert hello["where"][m["id"]]["room"] == f"bed-{m['id']}" and hello["people"][0]["name"] == "大阪"
            c.post("/api/chat", json={"text": "@大阪 我回来了"})
            seen = []
            while not any(e["type"] == "message" and e["message"]["speaker"] == m["id"] for e in seen):
                seen.append(ws.receive_json())
            kinds = [e["type"] for e in seen]
            assert kinds[0] == "message" and seen[0]["message"]["text"] == "@大阪 我回来了"
            assert "thinking" in kinds and "people" not in kinds
        assert app.state.house.where[m["id"]]["room"] == f"bed-{m['id']}"  # she answered from where she was


def test_the_chat_knows_the_house(db):
    chat = Conversation(db, ask=answer, config=QUIET, rng=random.Random(1))
    app = create_app(db, "123456", chat=chat)
    assert chat.house is app.state.house and chat.tell is not None


def test_who_was_called_over_by_hand_stays_when_it_goes_quiet(db):
    m = osaka(db)
    app = create_app(db, "123456")
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        c.post("/api/house/gather", json={})
        app.state.quiet(10**10)
        assert app.state.house.where[m["id"]]["room"] == "living"


def test_the_old_house_page_leads_home(db):
    c = TestClient(create_app(db, "123456"))
    page = c.get("/house", follow_redirects=False)
    assert page.status_code in (302, 307) and page.headers["location"] == "/"


def test_a_home_with_a_conversation_already_opens(db):
    from nookling import transcript

    transcript.save(db, transcript.OWNER, "小林", "早", [], 1000.0)
    app = create_app(db, "123456")
    app.state.quiet(1000.0 + app_module.QUIET + 1)  # nobody came to talk: nothing to do


def test_every_update_about_people_says_which_actions_file_to_use(db):
    from nookling import avatars

    osaka(db)
    app = create_app(db, "123456")
    from test_avatars import glb

    avatars.add_batch(db.path.parent, glb(clips=("idle", "walk", "sit")), "动作")
    events = []
    app.state.hub.publish = events.append
    app.state.house.ensure(members.all_(db))
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        c.post("/api/house/gather", json={})
    people = [e for e in events if e["type"] == "people"]
    assert people and all(e["actions"] for e in people)  # never missing: the page would drop everyone's model


def test_she_is_told_where_everyone_is(db):
    m = osaka(db)
    other = members.add(db, {"name": "阿紫"})
    prompts = []

    async def listen(member, system, prompt):
        prompts.append(prompt)
        return "在呢"

    chat = Conversation(db, ask=listen, config=QUIET, rng=random.Random(1))
    app = create_app(db, "123456", chat=chat)
    house = app.state.house
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        house.lie_down(other["id"])
        db.execute(
            "INSERT INTO activities (at, ended, member, action, status, summary, trigger) "
            "VALUES (?, ?, ?, 'read', 'done', '读了一篇讲木星的文章', '')",
            (time.time() - 600, time.time() - 300, m["id"]),
        )
        c.post("/api/chat", json={"text": "@大阪 你们都在做什么"})
        for _ in range(200):
            if prompts:
                break
            time.sleep(0.02)
    told = prompts[0].split("[群聊新消息]")[0]
    assert "- 你：在自己的卧室" in told and "过来聊天" not in told  # she answers from where she is
    assert "分钟前：读了一篇讲木星的文章" in told
    assert "- 阿紫：在阿紫的卧室，躺在" in told and "睡觉" in told
    assert "别编" in told


def test_a_place_is_said_in_words(db):
    m = osaka(db)
    app = create_app(db, "123456")
    house = app.state.house
    house.ensure(members.all_(db))
    assert house.describe(m["id"], me=True).startswith("在自己的卧室")
    house.gather([m["id"]], "living")
    assert house.describe(m["id"]).startswith("在客厅，坐在")
    pc = next(p for p in house.pieces if p["type"] == "base/computer")
    use = next(i for i, s in enumerate(house.spots(pc)) if s["pose"] == "sit")
    house.wander(m["id"], "seat", pc, use, "play")
    assert house.describe(m["id"]) == "在客厅，坐在家里的电脑前，在玩"
    house.where[m["id"]]["pose"] = "out"
    assert house.describe(m["id"]) == "不在家" and house.describe("m-nobody") == "不在家"

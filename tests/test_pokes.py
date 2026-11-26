"""What the owner does to her on the desktop, and she knows (lively.md, 117 and 120; pokes.py)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import budget, connections, door, homeclock, ledger, members, owner, pokes
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.scheduler import Scheduler

NOON = 1_800_000_000.0  # noon in the home: nobody is asleep
MIN = 60.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def placed(db, doing="窝在沙发上看书"):
    a = members.add(db, {"name": "大阪"})
    house = House(db, now=lambda: NOON, rng=random.Random(1))
    house.ensure(members.all_(db))
    house.where[a["id"]]["doing"] = doing
    return house, a


def test_clicks_close_together_are_one_poke_and_she_hears_of_it_once(db):
    house, a = placed(db)
    for i in range(3):
        pokes.poke(db, house, a["id"], NOON + i * MIN)
    house.where[a["id"]]["doing"] = "去厨房倒水"  # what she was doing when first poked is what she is told
    head, line = pokes.told(db, a["id"], "小林", NOON + 5 * MIN)
    assert head.startswith("[小林在桌面上找你]")
    assert line.startswith("- 小林5 分钟前在桌面上戳了戳你（3 下）。你那会儿正窝在沙发上看书。想回应就回应")
    assert pokes.told(db, a["id"], "小林", NOON + 6 * MIN) == []
    pokes.poke(db, house, a["id"], NOON + 7 * MIN)  # after she was told: a new one
    assert "3 下" not in pokes.told(db, a["id"], "小林", NOON + 8 * MIN)[1]


def test_what_was_done_close_together_is_told_together_in_the_order_it_was_done(db):
    house, a = placed(db)
    for i, what in enumerate(("wave", "pat", "pat", "tea")):
        pokes.poke(db, house, a["id"], NOON + i * MIN, act=what)
    assert pokes.turn(db, a["id"], "小林", NOON + 4 * MIN) == "小林在桌面上跟你打了个招呼"
    line = pokes.told(db, a["id"], "小林", NOON + 5 * MIN)[1]
    assert line.startswith(
        "- 小林5 分钟前在桌面上跟你打了个招呼，又拍了拍你的头（2 下），又给你递了杯热茶（桌面上的，是份心意）。"
    )
    with pytest.raises(ValueError):
        pokes.poke(db, house, a["id"], NOON, act="kiss")


def test_the_owners_own_send_their_words(db):
    house, a = placed(db)
    pokes.poke(db, house, a["id"], NOON, act="c-night", words="早点睡哦")
    pokes.poke(db, house, a["id"], NOON + MIN, act="wave")
    assert pokes.turn(db, a["id"], "小林", NOON + 2 * MIN) == "小林在桌面上发来：「早点睡哦」"
    line = pokes.told(db, a["id"], "小林", NOON + 3 * MIN)[1]
    assert line.startswith("- 小林3 分钟前在桌面上发来：「早点睡哦」，又跟你打了个招呼。")
    with pytest.raises(ValueError):
        pokes.poke(db, house, a["id"], NOON, act="c-night")  # one of theirs with no words


def test_clicking_one_of_the_owners_own_on_the_page_sends_its_words(db):
    a = members.add(db, {"name": "大阪"})
    app = create_app(db, "123456", chat=Conversation(db))
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    items = c.put("/api/pet", json={"items": [{"label": "晚安", "text": "早点睡哦", "on": True}]}).json()["items"]
    [night] = [i for i in items if not i["builtin"]]
    assert c.post("/api/pet/poke", json={"member": a["id"], "act": "c-nothere"}).status_code == 400
    assert c.post("/api/pet/poke", json={"member": a["id"], "act": night["id"]}).status_code == 200
    assert "在桌面上发来：「早点睡哦」。" in pokes.told(db, a["id"], "小林")[1]


def test_one_kept_before_there_were_kinds_is_told_as_pokes(db):
    house, a = placed(db)
    db.execute(
        "INSERT INTO home (key, value) VALUES ('pokes', ?)",
        (json.dumps({a["id"]: {"first": NOON, "last": NOON, "n": 2, "doing": "", "told": False, "brought": 0}}),),
    )
    assert "在桌面上戳了戳你（2 下）。" in pokes.told(db, a["id"], "小林", NOON + MIN)[1]


def test_asleep_or_out_she_hears_of_it_when_she_next_thinks(db):
    house, a = placed(db)
    house.where[a["id"]].update(pose="lie", why="sleep")
    pokes.poke(db, house, a["id"], NOON)
    asleep = pokes.told(db, a["id"], "小林", NOON + 8 * 3600)[1]
    assert asleep.startswith("- 你睡着的时候，小林8 小时前在桌面上戳了戳你。")
    house.where[a["id"]].update(pose="out", why="")
    pokes.poke(db, house, a["id"], NOON + 9 * 3600)
    assert pokes.told(db, a["id"], "小林", NOON + 10 * 3600)[1].startswith("- 你不在家的时候，小林1 小时前")
    pokes.poke(db, house, a["id"], NOON)
    assert pokes.told(db, a["id"], "小林", NOON + 3 * 86400) == []  # too long ago to be worth telling


def test_a_poke_brings_her_turn_forward_at_most_once_in_half_an_hour(db):
    house, a = placed(db)
    assert pokes.turn(db, a["id"], "小林", NOON) is None
    pokes.poke(db, house, a["id"], NOON)
    assert pokes.turn(db, a["id"], "小林", NOON + MIN) == "小林在桌面上戳了戳你"
    pokes.told(db, a["id"], "小林", NOON + 2 * MIN)
    assert pokes.turn(db, a["id"], "小林", NOON + 3 * MIN) is None  # told
    pokes.poke(db, house, a["id"], NOON + 20 * MIN)
    assert pokes.turn(db, a["id"], "小林", NOON + 21 * MIN) is None  # she was brought round 19 minutes ago
    assert pokes.turn(db, a["id"], "小林", NOON + 33 * MIN) == "小林在桌面上戳了戳你"  # she hears of it now


def test_poking_her_on_the_page_makes_it_her_turn_and_opens_the_door(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    app = create_app(db, "123456", chat=Conversation(db))
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    door.start(db, True)
    assert c.post("/api/pet/poke", json={"member": "m-nobody"}).status_code == 404
    assert c.post("/api/pet/poke", json={"member": a["id"], "act": "kiss"}).status_code == 400
    assert c.post("/api/pet/poke", json={"member": a["id"]}).json() == {"member": a["id"], "n": 1, "act": "poke"}
    assert c.post("/api/pet/poke", json={"member": a["id"], "act": "pat"}).json()["n"] == 2
    assert not door.shut(db)  # the owner is there
    sched = Scheduler(db, app.state.doing, present=lambda: True, rng=random.Random(1))
    sched.next_at[a["id"]] = 2 * NOON  # nowhere near her turn otherwise
    assert [(m["name"], why) for m, why in sched.due()] == [("大阪", "小林在桌面上戳了戳你")]


def test_the_page_on_the_desktop_neither_opens_the_door_nor_counts_as_the_owner_home(db):
    app = create_app(db, "123456", chat=Conversation(db))
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        door.start(db, True)
        with c.websocket_connect("/api/ws?pet=1") as ws:
            assert ws.receive_json()["type"] == "hello"
            assert not app.state.hub.watched
        assert door.shut(db)
        with c.websocket_connect("/api/ws") as ws:
            ws.receive_json()
            assert app.state.hub.watched
        assert not door.shut(db)


class Model:
    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.prompts = []

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        decided = {"action": "stay", "reason": "想", "doing": "看书", "minutes": 20}
        return json.dumps(decided if "现在想做什么" in prompt else {}, ensure_ascii=False)


def test_when_she_stops_to_think_she_is_told(db, monkeypatch):
    clock = lambda: NOON  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    made = {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"}
    made.update(price_in=1, price_out=1)
    conn = connections.add(db, made)
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    house.where[a["id"]]["doing"] = "在看书"
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    pokes.poke(db, house, a["id"], NOON - 2 * MIN)

    async def go():
        await life.run(members.get(db, a["id"]), trigger="小林在桌面上戳了戳你")
        await chat.wait_idle()

    asyncio.run(go())
    (asked,) = [p for p in model.prompts if "现在想做什么" in p]
    assert "[小林在桌面上找你]" in asked and "- 小林2 分钟前在桌面上戳了戳你。你那会儿正在看书。" in asked
    assert "小林在桌面上戳了戳你" in asked.split("[这次的由头]")[1]


def test_talking_she_knows_what_was_done_to_her_on_the_desktop_and_why_she_went_there(db):
    """lively.md, 128: patted, she went to the desktop to say "拍到了"; asked in the chat what she had been up to, she
    saw only that, and made it a photo."""
    from nookling import house_now

    house, a = placed(db)
    me = members.get(db, a["id"])
    pokes.poke(db, house, a["id"], NOON, act="pat")
    talking = house_now.see(db, house, me, [me], set(), now=NOON + 3 * MIN, chatting=True)
    assert "- 小林3 分钟前在桌面上拍了拍你的头（对小小的你）" in talking
    thinking = house_now.see(db, house, me, [me], set(), now=NOON + 3 * MIN)
    assert "拍了拍你的头" not in thinking  # her own thinking is told it by pokes.told, once
    later = house_now.see(db, house, me, [me], set(), now=NOON + pokes.IN_CHAT + MIN, chatting=True)
    assert "拍了拍你的头" not in later
    db.execute(
        "INSERT INTO activities (at, member, action, status, summary, trigger) VALUES (?, ?, 'desk', 'done', ?, ?)",
        (NOON + MIN, a["id"], "去桌面上找小林：小林，拍到了。", "小林在桌面上拍了拍你的头"),
    )
    talking = house_now.see(db, house, me, [me], set(), now=NOON + pokes.IN_CHAT + MIN, chatting=True)
    assert "：去桌面上找小林：小林，拍到了。（那是因为小林在桌面上拍了拍你的头）" in talking

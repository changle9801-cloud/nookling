import asyncio
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, ledger, members, memory, owner
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


def test_setting_up_and_signing_in_keep_the_owners_zone(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password", "timezone": "America/Chicago"})
    assert homeclock.zone(db) == ZoneInfo("America/Chicago")
    c.post("/api/login", json={"password": "a long password", "timezone": "Not/AZone"})  # nonsense: ignored
    assert homeclock.zone(db) == ZoneInfo("America/Chicago")
    c.post("/api/login", json={"password": "a long password", "timezone": "Asia/Shanghai"})  # moved
    assert homeclock.zone(db) == ZoneInfo("Asia/Shanghai")
    c.post("/api/login", json={"password": "wrong password", "timezone": "Europe/Paris"})
    assert homeclock.zone(db) == ZoneInfo("Asia/Shanghai")  # only a real sign-in moves the home


def test_today_is_the_owners_today(db, monkeypatch):
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    # 23:30 on the 1st in Chicago is already the 2nd in Shanghai.
    late = datetime(2026, 11, 1, 23, 30, tzinfo=ZoneInfo("America/Chicago")).timestamp()
    morning = datetime(2026, 11, 1, 9, 0, tzinfo=ZoneInfo("America/Chicago")).timestamp()
    for at in (morning, late):
        monkeypatch.setattr(ledger, "clock", lambda at=at: at)
        ledger.record(db, conn, "m", ledger.Usage(output_tokens=10), purpose="test", by_owner=True, ms=1)
    monkeypatch.setattr(ledger, "clock", lambda: late)
    homeclock.set_zone(db, "America/Chicago")
    assert ledger.summary(db)["today"]["calls"] == 2
    homeclock.set_zone(db, "Asia/Shanghai")
    assert ledger.summary(db)["today"]["calls"] == 1


def test_members_are_told_the_owners_time(db, monkeypatch):
    from nookling import owner

    owner.set_up(db, "小林", "a long password")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    homeclock.set_zone(db, "Pacific/Kiritimati")  # UTC+14: never the server's own zone
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "[PASS]"

    async def go():
        chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        chat.say("@大阪 几点了")
        await chat.wait_idle()

    asyncio.run(go())
    there = datetime.now(ZoneInfo("Pacific/Kiritimati"))
    assert f"{there.month}月{there.day}日" in prompts[0] and f" {there.hour}:" in prompts[0]


def test_custom_clock_keeps_running_and_survives_reopening_without_changing_real_days(db):
    homeclock.set_zone(db, "Asia/Shanghai")
    real = datetime(2026, 11, 2, 12, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()
    before = (homeclock.start_of_day(db, real), homeclock.start_of_month(db, real))
    saved = homeclock.change(db, {"mode": "custom", "local_time": "2030-05-08T23:30"}, real)
    assert saved["local_time"] == "2030-05-08T23:30:00"
    assert homeclock.world_at(db, real + 3600).strftime("%Y-%m-%d %H:%M") == "2030-05-09 00:30"
    assert (homeclock.start_of_day(db, real), homeclock.start_of_month(db, real)) == before
    reopened = Database(db.path)
    try:
        assert homeclock.view(reopened, real + 3600)["local_time"] == "2030-05-09T00:30:00"
    finally:
        reopened.close()
    homeclock.set_zone(db, "America/Chicago")  # another sign-in must not move the independent clock
    assert homeclock.view(db, real)["local_time"] == saved["local_time"]
    homeclock.change(db, {"mode": "system"}, real)
    assert homeclock.world_at(db, real) == homeclock.at(db, real)


@pytest.mark.parametrize(
    "body",
    [
        {"mode": "invalid"},
        {"mode": "custom", "local_time": "not a date"},
        {"mode": "custom", "local_time": "2030-01-01T12:00", "timezone": "Not/AZone"},
        {"mode": "custom", "local_time": "2026-03-08T02:30", "timezone": "America/Chicago"},
        {"mode": "custom", "local_time": "2030-01-01T12:00Z"},
    ],
)
def test_invalid_clock_setting_does_not_replace_current_clock(db, body):
    homeclock.change(db, {"mode": "custom", "local_time": "2030-01-01T20:00", "timezone": "UTC"}, 1000)
    saved = homeclock.settings(db)
    with pytest.raises(ValueError):
        homeclock.change(db, body, 2000)
    assert homeclock.settings(db) == saved


def test_custom_clock_is_used_for_prompts_without_making_fresh_messages_old(db):
    owner.set_up(db, "小林", "a long password")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    homeclock.change(db, {"mode": "custom", "local_time": "2030-05-08T20:30", "timezone": "Asia/Shanghai"})
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "[PASS]"

    async def go():
        chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        chat.say("@大阪 几点了")
        await chat.wait_idle()

    asyncio.run(go())
    assert "2030年5月8日" in prompts[0] and "20:30" in prompts[0]
    fresh = prompts[0].split("[群聊新消息]", 1)[1].split("[/群聊新消息]", 1)[0]
    assert "[2030-05-08 20:30]" in fresh and "@大阪 几点了" in fresh


def test_tomorrow_in_custom_time_is_scheduled_at_the_matching_real_instant(db):
    real = 1800000000
    homeclock.change(db, {"mode": "custom", "local_time": "2030-05-08T23:30", "timezone": "UTC"}, real)
    due = memory.when(db, "明天 10:00", now=real)
    assert due - real == 10.5 * 3600
    assert homeclock.world_at(db, due).strftime("%Y-%m-%d %H:%M") == "2030-05-09 10:00"


def test_clock_api_is_private_and_updates_sleep_and_connected_pages(db, monkeypatch):
    real = datetime(2026, 11, 2, 12, tzinfo=ZoneInfo("UTC")).timestamp()
    monkeypatch.setattr(homeclock, "clock", lambda: real)
    from nookling import ambient

    monkeypatch.setattr(ambient, "clock", lambda: real)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "UTC")
    person = members.add(db, {"name": "大阪", "sleep": "23:00-07:00"})
    app = create_app(db, "123456")
    c = TestClient(app)
    assert c.get("/api/clock").status_code == 401
    assert c.put("/api/clock", json={"mode": "system"}).status_code == 401
    c.post("/api/login", json={"password": "a long password"})
    assert c.get("/api/clock").json()["mode"] == "system"
    with c.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["clock"]["mode"] == "system"
        saved = c.put("/api/clock", json={"mode": "custom", "local_time": "2030-05-08T23:30"})
        assert saved.status_code == 200
        assert ws.receive_json()["type"] == "clock"
        assert ws.receive_json()["where"][person["id"]]["why"] == "sleep"
        assert c.get("/api/house").json()["clock"]["mode"] == "custom"
        assert c.put("/api/clock", json={"mode": "system"}).status_code == 200
        assert ws.receive_json()["clock"]["mode"] == "system"
        assert ws.receive_json()["where"][person["id"]].get("why") != "sleep"

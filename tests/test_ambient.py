"""Sleep: all that moves a member without her deciding (lively.md, 3)."""

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from nookling import connections, homeclock, ledger, members, owner
from nookling.ambient import Ambient
from nookling.db import Database
from nookling.house import House, bedroom

ZONE = ZoneInfo("Asia/Shanghai")
NOON = datetime(2026, 11, 2, 12, 0, tzinfo=ZONE).timestamp()
NIGHT = datetime(2026, 11, 2, 23, 30, tzinfo=ZONE).timestamp()


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def setup(db, **fields):
    made = [members.add(db, {"name": n, **fields.get(n, {})}) for n in ("大阪", "阿紫")]
    family = members.all_(db)
    house = House(db, rng=random.Random(3))
    house.ensure(family)
    return house, family, made


def places(house):
    return {mid: (w["room"], w.get("piece"), w.get("use"), tuple(w["at"])) for mid, w in house.where.items()}


def test_nothing_moves_her_but_sleep(db):
    house, family, _ = setup(db)
    life = Ambient(house)
    before = places(house)
    for minute in range(0, 180):
        assert not life.tick(family, busy=set(), now=NOON + minute * 60)
    assert places(house) == before


def test_a_busy_mark_left_from_before_a_restart_is_gone(db):
    house, _, (a, _) = setup(db)
    house.hold(a["id"], "activity")
    assert "why" not in House(db).where[a["id"]]


def test_she_sleeps_in_her_bed_and_gets_up_in_the_morning(db):
    house, family, (a, b) = setup(db, 大阪={"sleep": "23:00-07:00"})
    life = Ambient(house)
    family = members.all_(db)
    assert life.tick(family, busy=set(), now=NIGHT)
    w = house.where[a["id"]]
    bed = next(p for p in house.pieces if p["id"] == w["piece"])
    assert (w["pose"], w["why"], bed["type"], w["room"]) == ("lie", "sleep", "base/bed", bedroom(a["id"]))
    assert house.where[b["id"]]["pose"] != "lie"  # she doesn't sleep
    morning = datetime(2026, 11, 3, 7, 5, tzinfo=ZONE).timestamp()
    assert life.tick(family, busy=set(), now=morning)
    assert house.where[a["id"]]["pose"] != "lie" and house.where[a["id"]]["room"] == bedroom(a["id"])


def out_of_plan(db, member_id):
    conn = connections.add(db, {"name": "套餐", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.change(db, member_id, {**members.get(db, member_id), "aliases": [], "connection_id": conn["id"]})
    error = "API error (status 402 Payment Required): usage balance exhausted"
    ledger.record(db, conn, "m", ledger.Usage(), purpose="chat", by_owner=False, ms=1, member=member_id, error=error)
    return conn


def test_with_her_plan_out_she_lies_in_her_bed_until_it_fills_up(db):
    house, *rest = setup(db)
    mid = next(iter(house.where))
    family = members.all_(db)
    life = Ambient(house)
    life.tick(family, busy=set())
    assert house.where[mid].get("why") != "offline"
    conn = out_of_plan(db, mid)
    family = members.all_(db)
    assert life.tick(family, busy=set())
    w = house.where[mid]
    assert (w["why"], w["pose"], w["room"]) == ("offline", "lie", bedroom(mid))
    assert "睡觉" not in house.describe(mid)
    assert not life.tick(family, busy=set())  # she stays
    ledger.record(db, conn, "m", ledger.Usage(), purpose="chat", by_owner=False, ms=1, member=mid)  # it filled up
    assert life.tick(family, busy=set())
    assert house.where[mid].get("why") != "offline" and house.where[mid]["pose"] != "lie"


def test_a_failure_of_another_kind_leaves_her_where_she_is(db):
    house, *rest = setup(db)
    mid = next(iter(house.where))
    conn = connections.add(db, {"name": "API", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.change(db, mid, {**members.get(db, mid), "aliases": [], "connection_id": conn["id"]})
    error = "连不上 Anthropic：Connection error."
    ledger.record(db, conn, "m", ledger.Usage(), purpose="chat", by_owner=False, ms=1, member=mid, error=error)
    before = dict(house.where[mid])
    Ambient(house).tick(members.all_(db), busy=set())
    assert house.where[mid] == before


def test_sleep_time_is_written_as_from_to(db):
    m = members.add(db, {"name": "大阪", "sleep": "23:30 到 7:15"})
    assert m["sleep"] == "23:30-07:15"
    with pytest.raises(members.BadMember, match="睡觉时间"):
        members.add(db, {"name": "阿紫", "sleep": "晚上"})
    assert members.asleep(m, 0) and members.asleep(m, 23 * 60 + 45) and not members.asleep(m, 12 * 60)


def test_a_sleeper_without_a_bed_wakes_when_home_time_changes(db):
    house, family, (a, _) = setup(db, 大阪={"sleep": "23:00-07:00"})
    house.pieces = [p for p in house.pieces if p["room"] != bedroom(a["id"])]
    life = Ambient(house)
    homeclock.change(db, {"mode": "custom", "local_time": "2030-05-08T23:30"}, NOON)
    assert life.tick(family, busy=set(), now=NOON)
    assert house.where[a["id"]]["pose"] == "stand" and house.where[a["id"]]["why"] == "sleep"
    assert not life.tick(family, busy=set(), now=NOON + 60)
    homeclock.change(db, {"mode": "system"}, NOON)
    assert life.tick(family, busy=set(), now=NOON)
    assert house.where[a["id"]].get("why") != "sleep"


def test_a_sleeping_member_does_not_answer(db):
    import asyncio

    from fastapi.testclient import TestClient

    from nookling import connections
    from nookling.app import create_app
    from nookling.conversation import Conversation, RoundConfig

    c = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": c["id"]})
    asked = []

    async def ask(member, system, prompt):
        asked.append(member["name"])
        return "嗯"

    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    app = create_app(db, "123456", chat=chat)
    app.state.house.lie_down(a["id"])

    async def go():
        chat.say("@大阪 睡了吗")
        await chat.wait_idle()

    asyncio.run(go())
    assert asked == [] and TestClient(app)  # asleep: no answer, and no money spent

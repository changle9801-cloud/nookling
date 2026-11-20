"""Run modes and the background budget (docs/n2-alive.md, 3)."""

import asyncio
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from nookling import budget, connections, homeclock, ledger, members, owner
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database

QUIET = RoundConfig(follow_up_chance=0.001)
NOON = 1_800_000_000.0  # a fixed moment; "today" is the day around it


@pytest.fixture
def db(tmp_path, monkeypatch):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    monkeypatch.setattr(budget, "clock", lambda: NOON)
    monkeypatch.setattr(ledger, "clock", lambda: NOON)
    yield d
    d.close()


def conn(db, currency="USD", name="x"):
    return connections.add(
        db,
        {
            "name": name,
            "kind": "openai",
            "base_url": "https://llm.test/v1",
            "model": "m",
            "price_in": 1,
            "price_out": 1,
            "currency": currency,
        },
    )


def spend(db, c, dollars, *, by_owner=False, member=None, calls=1):
    for _ in range(calls):
        # price 1 per million tokens: this many output tokens cost `dollars` (per call)
        ledger.record(
            db,
            c,
            "m",
            ledger.Usage(output_tokens=int(dollars * 1_000_000 / calls)),
            purpose="life",
            by_owner=by_owner,
            member=member,
            ms=1,
        )


def test_the_settings_start_low_and_only_take_sensible_values(db):
    s = budget.settings(db)
    assert (s["mode"], s["daily"], s["currency"], s["calls"], s["chat"]) == ("semi", 0.30, "USD", 80, None)
    s = budget.change(db, {"mode": "always", "daily": "2", "currency": "CNY", "calls": 10, "chat": 5}, set())
    assert (s["mode"], s["daily"], s["currency"], s["calls"], s["chat"]) == ("always", 2.0, "CNY", 10, 5.0)
    assert budget.change(db, {"chat": ""}, set())["chat"] is None
    for bad, why in [
        ({"mode": "sometimes"}, "运行模式"),
        ({"daily": -1}, "之间"),
        ({"daily": "lots"}, "数字"),
        ({"shares": {"m-nobody": 0.5}}, "家人"),
    ]:
        with pytest.raises(budget.BadBudget, match=why):
            budget.change(db, bad, set())


def test_spending_is_counted_in_one_currency_for_the_owners_today(db):
    usd, cny = conn(db), conn(db, "CNY", "y")
    spend(db, usd, 0.10)
    spend(db, cny, 0.72)  # 0.10 dollars at 7.2
    spend(db, usd, 0.50, by_owner=True)  # the owner's chat: not background
    assert budget.spent(db, by_owner=False) == {"cost": pytest.approx(0.20), "calls": 2}
    budget.change(db, {"currency": "CNY"}, set())
    assert budget.spent(db, by_owner=False)["cost"] == pytest.approx(1.44)
    assert budget.spent(db, by_owner=False, now=NOON + 86400)["calls"] == 0  # tomorrow starts afresh


def test_background_stops_at_the_budget_the_call_cap_or_her_share(db):
    c = conn(db)
    assert budget.background_ok(db, "m-a", present=False) is None
    spend(db, c, 0.10, member="m-a")
    budget.change(db, {"shares": {"m-a": 0.25}}, {"m-a"})
    assert "她今天的那份" in budget.background_ok(db, "m-a", present=False)  # 0.10 of her 0.075
    assert budget.background_ok(db, "m-b", present=False) is None  # the others go on
    spend(db, c, 0.25, member="m-b")
    assert budget.background_ok(db, "m-b", present=False) == "今天的后台预算用完了"
    budget.change(db, {"daily": 10, "calls": 2}, set())
    assert "调用已经用完" in budget.background_ok(db, "m-b", present=False)
    budget.change(db, {"calls": 80, "mode": "offline"}, set())
    assert "离线模式" in budget.background_ok(db, "m-b", present=False)
    assert budget.background_ok(db, "m-b", present=True) is None  # offline only stops it while the owner is away


def test_the_owner_is_home_with_the_page_open_or_just_after_speaking():
    assert budget.present(True, 0, now=NOON)
    assert budget.present(False, NOON - 60, now=NOON)
    assert not budget.present(False, NOON - 601, now=NOON)


def family(db):
    c = conn(db)
    return [members.add(db, {"name": n, "connection_id": c["id"]}) for n in ("大阪", "阿紫")]


def test_a_round_a_member_starts_is_background_and_stops_at_the_budget(db):
    a, b = family(db)
    seen = []

    async def go():
        chat = Conversation(db, ask=None, config=QUIET, rng=random.Random(1))

        async def ask(member, system, prompt):
            seen.append((member["name"], chat._background))
            return "嗯，我也觉得"

        chat.ask = ask
        assert chat.post(a["id"], f"@{b['name']} 今天读到一篇讲猫的文章") is not None
        await chat.wait_idle()
        seen_member = list(seen)
        seen.clear()
        chat.gate = lambda mid, background: "今天的后台预算用完了" if background else None
        chat.post(a["id"], "还有一件事")
        await chat.wait_idle()
        blocked = list(seen)
        chat.say("我回来了")  # the owner: not background, and the budget doesn't stop it
        await chat.wait_idle()
        return chat, seen_member, blocked

    chat, by_member, blocked = asyncio.run(go())
    assert by_member and all(background for _, background in by_member)
    assert ("大阪", True) not in by_member  # she has had her say: someone else answers
    assert blocked == []  # over budget: nobody answers a member
    assert seen and not any(background for _, background in seen)


def test_the_owners_chat_stops_only_at_its_own_cap_and_says_so(db):
    family(db)

    async def go():
        chat = Conversation(
            db,
            ask=None,
            config=QUIET,
            rng=random.Random(1),
            gate=lambda mid, background: None if background else "今天聊天的预算用完了",
        )
        calls = []

        async def ask(member, system, prompt):
            calls.append(member["name"])
            return "好"

        chat.ask = ask
        chat.say("在吗")
        await chat.wait_idle()
        return chat, calls

    chat, calls = asyncio.run(go())
    assert calls == []
    assert [n["text"] for n in chat.notices] == ["今天聊天的预算用完了，家人们先不回了。"]


def test_a_member_never_speaks_up_in_the_middle_of_a_round(db):
    a, b = family(db)

    async def go():
        async def slow(member, system, prompt):
            await asyncio.sleep(0.05)
            return "嗯"

        chat = Conversation(db, ask=slow, config=QUIET, rng=random.Random(1))
        chat.say("大家好")
        interrupted = chat.post(a["id"], "插一句")
        await chat.wait_idle()
        return interrupted

    assert asyncio.run(go()) is None


def test_the_page_reads_and_changes_the_budget(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    status = c.get("/api/budget").json()
    assert status["mode"] == "semi" and status["background"] == {"cost": 0, "calls": 0} and status["stopped"] is None
    assert c.put("/api/budget", json={"mode": "offline", "daily": 1}).json()["mode"] == "offline"
    assert c.put("/api/budget", json={"daily": "很多"}).status_code == 400


# ---- each connection's own limits ----


def limited(db, name, **limits):
    return connections.add(
        db,
        {"name": name, "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1,
         **limits},
    )  # fmt: skip


def free(db, name="sub"):
    return connections.add(db, {"name": name, "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})


def test_a_monthly_limit_can_start_on_the_day_the_plan_renews(db, monkeypatch):
    capped = limited(db, "plan", limit_month="1", limit_day="27")
    assert capped["limit_day"] == 27
    shanghai = ZoneInfo("Asia/Shanghai")
    at = lambda month, day, hour=12: datetime(2026, month, day, hour, tzinfo=shanghai).timestamp()  # noqa: E731
    monkeypatch.setattr(ledger, "clock", lambda: at(11, 26))
    spend(db, capped, 1.0)
    assert "这个月的额度用完了" in budget.connection_ok(db, capped, now=at(11, 26, 23))
    assert budget.connection_ok(db, capped, now=at(11, 27, 0)) is None  # the new credit's month, at midnight
    assert budget.connection_ok(db, capped, now=at(12, 1)) is None  # not again on the 1st: still since the 27th
    assert homeclock.start_of_month(db, at(12, 20), 27) == at(11, 27, 0)
    assert homeclock.start_of_month(db, at(1, 5), 27) == datetime(2025, 12, 27, tzinfo=shanghai).timestamp()
    assert homeclock.start_of_month(db, at(3, 1), 31) == at(2, 28, 0)  # past the month's end: its last day
    assert homeclock.start_of_month(db, at(11, 15)) == at(11, 1, 0)  # unset: the 1st, as before


def test_spending_faster_than_the_month_allows_makes_her_quieter_until_it_fits(db, monkeypatch):
    from nookling import urge

    shanghai = ZoneInfo("Asia/Shanghai")
    now = datetime(2026, 11, 8, 9, tzinfo=shanghai).timestamp()  # 18.6 days before the 27th
    capped = limited(db, "plan", limit_month="100", limit_day="27")
    a = members.add(db, {"name": "大阪", "connection_id": capped["id"], "activity": "high"})
    free_one = members.add(db, {"name": "阿紫", "connection_id": free(db)["id"], "activity": "high"})
    monkeypatch.setattr(ledger, "clock", lambda: now - 3 * 86400)
    spend(db, capped, 30.0)  # days ago: counts against the month, not against the last day
    assert budget.paced(db, a, now=now) is a  # 70 left, under 4 a day lately: herself
    monkeypatch.setattr(ledger, "clock", lambda: now - 3600)
    spend(db, capped, 4.5)  # 65.5 left for 18.6 days is 3.5 a day: a little over
    assert budget.paced(db, a, now=now)["activity"] == "normal"
    spend(db, capped, 2.0)  # well over
    held = budget.paced(db, a, now=now)
    assert held["activity"] == "low" and a["activity"] == "high"  # what the owner set is not touched
    assert "活跃度低（省着花）" in urge.pick_weight(held, "").explain()
    assert budget.paced(db, a, now=now + 2 * 86400) is a  # a quiet day later it fits again
    assert budget.paced(db, free_one, now=now) is free_one  # no money limit, nothing to spread


@pytest.mark.parametrize("day", ["0", "32", "2.5", "x"])
def test_the_day_a_month_starts_is_a_day_of_the_month(db, day):
    with pytest.raises(connections.BadConnection):
        limited(db, "plan", limit_day=day)


def test_a_connections_monthly_limit_counts_chat_too_and_stops_only_those_on_it(db):
    capped, other = limited(db, "capped", limit_month="1"), limited(db, "other")
    a = members.add(db, {"name": "大阪", "connection_id": capped["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": other["id"]})
    budget.change(db, {"daily": 100}, set())
    spend(db, capped, 0.6, member=a["id"])
    spend(db, capped, 0.4, by_owner=True, member=a["id"])  # the owner's chat is the same money
    assert budget.connection_use(db, capped) == {"month": pytest.approx(1.0), "today_calls": 2}
    stop = budget.background_ok(db, a["id"], present=True)
    assert stop == "她的连接「capped」这个月的额度用完了"  # starts with 她: only hers
    assert budget.chat_ok(db, member=a["id"]) == "「capped」这个月的额度用完了"
    assert budget.background_ok(db, b["id"], present=True) is None and budget.chat_ok(db, member=b["id"]) is None
    next_month = NOON + 32 * 86400
    assert budget.connection_ok(db, capped, now=next_month) is None  # a new month starts afresh


def test_a_connections_daily_calls_stop_it_until_tomorrow(db):
    c = limited(db, "c", limit_calls="2")
    spend(db, c, 0.01)
    assert budget.connection_ok(db, c) is None
    spend(db, c, 0.01)
    assert budget.connection_ok(db, c) == "「c」今天的次数用完了"
    assert budget.connection_ok(db, c, now=NOON + 86400) is None


def test_a_connections_limits_are_checked_when_saved(db):
    with pytest.raises(connections.BadConnection, match="数字"):
        limited(db, "bad", limit_month="lots")
    c = limited(db, "c", limit_month="5", limit_calls="10")
    assert (c["limit_month"], c["limit_calls"]) == (5.0, 10)
    body = {**c, "limit_month": "", "limit_calls": ""}
    changed = connections.change(db, c["id"], body)
    assert (changed["limit_month"], changed["limit_calls"]) == (None, None)


def test_money_caps_leave_free_connections_alone_but_the_call_cap_counts_them(db):
    paid, sub = conn(db), free(db)
    a = members.add(db, {"name": "大阪", "connection_id": paid["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": sub["id"]})
    budget.change(db, {"daily": 0, "chat": 0, "calls": 2}, set())
    assert budget.background_ok(db, a["id"], present=True) == budget.MONEY_OUT
    assert budget.chat_ok(db, member=a["id"]) == "今天聊天的预算用完了"
    assert budget.background_ok(db, b["id"], present=True) is None and budget.chat_ok(db, member=b["id"]) is None
    spend(db, sub, 0, calls=2)
    assert "调用已经用完" in budget.background_ok(db, b["id"], present=True)


def test_the_home_wide_caps_can_be_left_empty(db):
    c = conn(db)
    a = members.add(db, {"name": "大阪", "connection_id": c["id"]})
    s = budget.change(db, {"daily": "", "calls": ""}, set())
    assert (s["daily"], s["calls"]) == (None, None)
    spend(db, c, 500, member=a["id"], calls=3)
    assert budget.background_ok(db, a["id"], present=True) is None
    assert budget.status(db, present=True)["stopped"] is None


def test_a_call_past_the_limit_is_not_made_but_trying_the_connection_still_is(db):
    from nookling import gateway

    c = limited(db, "c", limit_calls="0")
    with pytest.raises(gateway.ModelError, match="今天的次数用完了"):
        asyncio.run(gateway.ask(db, c, "s", [{"role": "user", "content": "hi"}], purpose="chat", by_owner=True))
    assert db.one("SELECT count(*) AS n FROM calls")["n"] == 0
    with pytest.raises(gateway.ModelError) as tried:  # no such server here, but it did try
        asyncio.run(gateway.ask(db, c, "s", [{"role": "user", "content": "hi"}], purpose="test", by_owner=True))
    assert "用完了" not in str(tried.value)


def test_when_only_some_are_stopped_the_chat_says_who(db):
    c = conn(db)
    a = members.add(db, {"name": "大阪", "connection_id": c["id"]})
    members.add(db, {"name": "阿紫", "connection_id": c["id"]})

    async def ask(member, system, prompt):
        return "嗯"

    def gate(mid, background):
        return "「c」这个月的额度用完了" if mid == a["id"] else None

    async def go():
        chat = Conversation(db, ask=ask, config=QUIET, rng=random.Random(1), gate=gate)
        chat.say("大家好")
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    assert [n["text"] for n in chat.notices] == ["「c」这个月的额度用完了，大阪先不回了。"]
    assert [m.speaker_name for m in chat.messages[1:]] == ["阿紫"]


def test_the_page_sees_each_connections_use(db):
    c = limited(db, "c", limit_month="9")
    spend(db, c, 1.5)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/login", json={"password": "a long password"})
    shown = client.get("/api/connections").json()["connections"][0]
    assert shown["limit_month"] == 9 and shown["use"] == {"month": 1.5, "today_calls": 1}

"""Her day's energy (lively.md, 93): the background calls she may make between waking and waking, told to her as how
tired she is; spent, she rests in her room until she has slept, and the home starts nothing for her meanwhile."""

import random
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from nookling import budget, connections, homeclock, house_now, ledger, members, owner
from nookling.ambient import Ambient
from nookling.db import Database
from nookling.house import House, bedroom

ZONE = ZoneInfo("Asia/Shanghai")


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=ZONE).timestamp()


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock(at(2, 12))
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    sub = connections.add(db, {"name": "sub", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": sub["id"], "sleep": "23:30-07:30"})
    b = members.add(db, {"name": "阿紫", "connection_id": sub["id"]})
    house = House(db, rng=random.Random(3))
    house.ensure(members.all_(db))
    budget.change(db, {"calls": ""}, set())  # no home-wide call cap: hers is what is tested
    yield db, house, clock, sub, members.get(db, a["id"]), members.get(db, b["id"])
    db.close()


def calls(db, conn, member, n, by_owner=False):
    for _ in range(n):
        ledger.record(db, conn, "m", ledger.Usage(), purpose="life", by_owner=by_owner, member=member["id"], ms=1)


def test_it_is_what_is_left_of_her_calls_since_she_got_up(home):
    db, house, clock, sub, a, b = home
    assert budget.settings(db)["energy"] == budget.DEFAULTS["energy"] == 150
    assert budget.energy(db, a)["left"] == 100
    clock.t = at(2, 7)  # before she got up: yesterday's
    calls(db, sub, a, 60)
    clock.t = at(2, 9)
    calls(db, sub, a, 30)
    calls(db, sub, a, 40, by_owner=True)  # talking with the owner does not tire her
    e = budget.energy(db, a)
    assert (e["used"], e["left"], e["since"], e["back"]) == (30, 80, at(2, 7, 30), at(3, 7, 30))
    assert budget.energy_words(e).startswith("精神不错（还剩8成）")
    # One with no sleep on her card: her day is the home's day.
    calls(db, sub, b, 90)
    e = budget.energy(db, b)
    assert e["since"] == at(2, 0) and e["left"] == 40 and budget.energy_words(e).startswith("还行")
    # The owner's number, for everyone or for her; none at all, none told.
    budget.change(db, {"energy": 60, "energy_of": {b["id"]: 300}}, {a["id"], b["id"]})
    assert budget.energy(db, a)["left"] == 50 and budget.energy(db, b)["left"] == 70
    with pytest.raises(budget.BadBudget, match="家人"):
        budget.change(db, {"energy_of": {"m-nobody": 5}}, set())
    budget.change(db, {"energy": "", "energy_of": {}}, set())
    assert budget.energy(db, a) is None
    assert "精力" not in house_now.see(db, house, a, members.all_(db), set(), now=clock())


def test_her_day_is_the_homes_day_when_the_owner_set_the_homes_clock(home):
    """(lively.md, 113) She sleeps by the home's clock, so her energy's day follows it too: the owner moving the
    home on past her getting up is a new day for her; the calls themselves stay real moments."""
    db, house, clock, sub, a, b = home
    clock.t = at(2, 9)
    calls(db, sub, a, 120)  # up since 07:30: by noon, tired
    clock.t = at(2, 12)
    assert budget.energy(db, a)["left"] == 20
    homeclock.change(db, {"mode": "custom", "local_time": "2026-11-03T08:00", "timezone": "Asia/Shanghai"}, clock())
    e = budget.energy(db, a)  # in the home she got up half an hour ago
    assert (e["left"], e["since"]) == (100, clock() - 1800)
    calls(db, sub, a, 15)
    assert budget.energy(db, a)["left"] == 90
    homeclock.change(db, {"mode": "custom", "local_time": "2026-11-03T07:00", "timezone": "Asia/Shanghai"}, clock())
    assert budget.energy(db, a)["used"] == 135  # back before she got up: yesterday's day, all of it


def test_she_is_told_how_tired_she_is_and_the_others_see_it(home):
    db, house, clock, sub, a, b = home
    calls(db, sub, a, 110)
    seen = house_now.see(db, house, a, members.all_(db), set(), now=clock())
    assert "- 你的精力：有点累了（还剩3成）。每想一回事、说一句话都要花一点精力" in seen
    theirs = house_now.see(db, house, b, members.all_(db), set(), now=clock())
    assert "大阪：" in theirs and "看着挺累的" in theirs
    calls(db, sub, a, 32)
    assert budget.energy_words(budget.energy(db, a)).startswith("很累了，快撑不住了（还剩1成）")
    assert budget.background_ok(db, a["id"], present=True) is None


def test_spent_she_rests_in_her_room_until_she_has_slept(home):
    db, house, clock, sub, a, b = home
    calls(db, sub, a, 150)
    assert budget.background_ok(db, a["id"], present=True) == budget.WORN_OUT
    assert budget.background_ok(db, b["id"], present=True) is None  # hers alone
    life = Ambient(house)
    family = members.all_(db)
    assert life.tick(family, busy=set(), now=clock())
    w = house.where[a["id"]]
    assert (w["pose"], w["why"], w["room"]) == ("lie", "tired", bedroom(a["id"]))
    assert "歇着，累坏了" in house.describe(a["id"], me=True)
    assert "累坏了，今天做不动了" in house_now.see(db, house, a, family, set(), now=clock())
    assert not life.tick(family, busy=set(), now=clock() + 60)  # she stays put
    clock.t = at(2, 23, 45)  # bedtime: asleep now, no longer just resting
    life.tick(family, busy=set(), now=clock())
    assert house.where[a["id"]]["why"] == "sleep"
    clock.t = at(3, 7, 31)  # up, and full again
    assert life.tick(family, busy=set(), now=clock())
    assert house.where[a["id"]]["pose"] != "lie" and budget.energy(db, a)["left"] == 100
    assert budget.background_ok(db, a["id"], present=True) is None


def test_on_a_priced_connection_her_share_of_the_money_is_her_energy_too(home):
    db, house, clock, sub, a, b = home
    priced = connections.add(
        db,
        {
            "name": "paid",
            "kind": "openai",
            "base_url": "https://llm.test/v1",
            "model": "m",
            "price_in": 1,
            "price_out": 1,
        },  # fmt: skip
    )
    members.change(db, a["id"], {**a, "aliases": [], "connection_id": priced["id"]})
    a = members.get(db, a["id"])
    budget.change(db, {"daily": 1, "shares": {a["id"]: 0.5}}, {a["id"]})
    ledger.record(db, priced, "m", ledger.Usage(output_tokens=400_000), purpose="life", by_owner=False,
                  member=a["id"], ms=1)  # fmt: skip
    assert budget.energy(db, a)["left"] == 20  # 0.4 of her 0.5, against 1 call of 150


def test_the_page_draws_her_energy_by_her_name(home):
    page = (Path(budget.__file__).parent / "web" / "house3d.js").read_text(encoding="utf-8")
    assert "person.energy" in page and 'className = "energy"' in page


def test_the_settings_page_shows_each_ones_energy_and_what_a_day_of_it_costs(home):
    """(lively.md, 125) Each one's number, what she has used of it, and on a paid connection what one call has cost her
    lately, in its own currency; a subscription costs nothing more."""
    db, house, clock, sub, a, b = home
    priced = connections.add(db, {"name": "paid", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m",
                                  "price_in": 1, "price_out": 1, "currency": "CNY"})  # fmt: skip
    members.change(db, b["id"], {**b, "aliases": [], "connection_id": priced["id"]})
    calls(db, sub, a, 10)
    for _ in range(4):
        ledger.record(db, priced, "m", ledger.Usage(output_tokens=1000), purpose="life", by_owner=False,
                      member=b["id"], ms=1)  # fmt: skip
    # The owner's own talk with her is not what her energy costs.
    ledger.record(db, priced, "m", ledger.Usage(output_tokens=9_000_000), purpose="chat", by_owner=True,
                  member=b["id"], ms=1)  # fmt: skip
    budget.change(db, {"energy_of": {b["id"]: 40}}, {a["id"], b["id"]})
    each = budget.status(db, present=True)["each"]
    assert each[a["id"]] == {"of": 150, "own": False, "used": 10, "priced": False, "per_call": None, "currency": "USD"}
    assert each[b["id"]] == {"of": 40, "own": True, "used": 4, "priced": True, "per_call": 0.001, "currency": "CNY"}
    page = (Path(budget.__file__).parent / "web" / "budget.js").read_text(encoding="utf-8")
    assert "energy_of:" in page and "budget.energy_money" in page

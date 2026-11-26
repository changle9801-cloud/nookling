"""A hungry cat is fed, and what she says she does to it while she stays with it is done (lively.md, 97)."""

import asyncio
import json
import math

import pytest
from test_cat_kept import MORNING, Eyes, close_to, go, home, hungry_at, piece  # noqa: F401 - home is a fixture

from nookling import members
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, store


class Deciding(Eyes):
    """Decides what the test says; at the cat, does what the test says."""

    decides: dict = {}

    async def ask(self, member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        return await super().ask(member, system, prompt)


@pytest.fixture
def kept(home, monkeypatch):  # noqa: F811 - the fixture imported above
    db, house, life, a, b, clock, eyes = home
    monkeypatch.setattr(cat, "EACH_A_DAY", 2)  # as in a real home
    deciding = Deciding(eyes.folder)
    life.ask = deciding.ask
    life.ask_image = deciding.ask_image
    st = store.state(db, "cat")
    st["name"] = "缺月"
    store.keep(db, "cat", st)
    return db, house, life, a, b, clock, deciding


def twice_today(db, member, clock):
    for minutes in (60, 30):
        db.execute(
            "INSERT INTO activities (at, member, action, status) VALUES (?, ?, 'cat', 'done')",
            (clock() - minutes * 60, member["id"]),
        )


def stay(life, eyes, member, doing):
    eyes.decides = {"action": "stay", "reason": "它饿了", "doing": doing, "minutes": 20}

    async def run():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(run())


def gap(house, member, there):
    hers = house.where[member["id"]]
    return math.hypot(hers["at"][0] - there["at"][0], hers["at"][1] - there["at"][1])


def test_hungry_it_is_answered_past_the_days_two_visits(kept):
    db, house, life, a, b, clock, eyes = kept
    close_to(db, a, 30.0, MORNING)
    house.wander(a["id"], "stand", "kitchen")
    hungry_at(db, clock)
    twice_today(db, a, clock)
    twice_today(db, b, clock)
    assert happenings.step(db, house, clock()) and store.state(db, "cat")["there"]["asks"] == a["id"]
    assert cat.line(db, members.get(db, a["id"])) is not None  # on her menu, though she went twice already
    done = go(life, eyes, a, "feed")
    assert done["status"] == "done" and done["summary"].endswith("从厨房拿了点吃的喂它")
    assert not cat.hungry(store.state(db, "cat"), clock())
    # Fed and not hungry, it is one of the day's visits again: past two, not on her menu, and not gone to.
    assert cat.line(db, members.get(db, b["id"])) is None
    done = go(life, eyes, b, "pet")
    assert (done["status"], done["reason"]) == ("failed", "今天已经去看过 2 回了")


def test_hungry_and_asking_nobody_in_particular_any_of_them_may_go(kept):
    db, house, life, a, b, clock, eyes = kept
    hungry_at(db, clock)
    twice_today(db, b, clock)
    assert cat.comes_for(store.state(db, "cat"), b["id"], clock())
    assert go(life, eyes, b, "feed")["status"] == "done"


def test_staying_she_feeds_it_and_steps_back_and_it_eats(kept):
    db, house, life, a, b, clock, eyes = kept
    close_to(db, a, 30.0, MORNING)
    house.wander(a["id"], "stand", "kitchen")
    hungry_at(db, clock)
    happenings.step(db, house, clock())
    done = stay(life, eyes, a, "蹲下来把碗里的面拨一点给缺月，然后退开两步看它吃")
    assert done["status"] == "done" and done["action"] == "stay"
    assert done["summary"].startswith("蹲下来把碗里的面拨一点给缺月，然后退开两步看它吃，从厨房拿了点吃的喂它（")
    st = store.state(db, "cat")
    bowl = piece(house, cat.BOWL)
    assert st["ate_at"] == clock() and "hunger" not in st and st["there"]["piece"] == bowl["id"]  # eating at its bowl
    assert abs(gap(house, a, st["there"]) - cat.BACK_BY) < 0.6  # she stepped back from it
    kept_ = db.one("SELECT text FROM memories WHERE member = ? AND text LIKE '%喂它%'", (a["id"],))["text"]
    assert kept_.startswith("蹲下来把碗里的面拨一点给缺月") and "你把吃的倒进它的碗里" in kept_


def test_said_to_a_cat_that_is_not_there_she_is_told_it_did_not_happen(kept):
    db, house, life, a, b, clock, eyes = kept
    hungry_at(db, clock)
    st = store.state(db, "cat")
    away = "study" if st["there"]["room"] != "study" else "kitchen"
    house.wander(a["id"], "stand", away)
    done = stay(life, eyes, a, "给缺月喂点吃的")
    assert done["summary"].startswith("给缺月喂点吃的（其实没喂成：缺月不在这屋）")
    assert cat.hungry(store.state(db, "cat"), clock())


def test_stepping_back_to_watch_it_or_only_watching_it(kept):
    db, house, life, a, b, clock, eyes = kept
    st = store.state(db, "cat")
    house.wander(a["id"], "stand", st["there"]["room"])
    done = stay(life, eyes, a, "退开几步看着缺月")
    assert done["summary"].startswith("退开几步看着缺月") and "（" not in done["summary"]
    assert abs(gap(house, a, store.state(db, "cat")["there"]) - cat.BACK_BY) < 0.6
    assert cat.with_stay(life, members.get(db, a["id"]), "看着窗外发呆") is None  # not about the cat
    assert cat.with_stay(life, members.get(db, a["id"]), "站着看缺月") == ""  # by it, watching: as before
    assert gap(house, a, store.state(db, "cat")["there"]) < 1.2


def test_past_her_visits_she_goes_to_the_cat_that_comes_for_her_not_the_one_in_her_room(kept, monkeypatch):
    """lively.md, 130: only the hungry one was on her menu; she was sent to the one in her room seven times, and told
    each time she had been twice today."""
    db, house, life, a, b, clock, eyes = kept
    house.wander(a["id"], "stand", "kitchen")
    states = {"cat": {"there": {"room": "kitchen"}}, "cat-hungry00": {"there": {"room": "living"}}}
    monkeypatch.setattr(store, "cats", lambda db: list(states))
    monkeypatch.setattr(store, "state", lambda db, cid: states[cid])
    monkeypatch.setattr(cat, "wants", lambda st, mid, now: False)
    monkeypatch.setattr(cat, "comes_for", lambda st, mid, now: st is states["cat-hungry00"])
    she = members.get(db, a["id"])
    assert cat._which(db, house, she, {}) == "cat"  # under the day's two: the one in her room, as before
    twice_today(db, a, clock)
    assert cat._which(db, house, she, {}) == "cat-hungry00"
    assert cat._which(db, house, she, {"cat": "cat"}) == "cat"  # the one she named, still

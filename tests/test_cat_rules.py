"""The cat event's rules (lively.md, 79): everyone at home knows a cat has come; it has a 饥饿度, rising with the
hours and shown over its head, and a 好感度 for the home, rising as they come closer to it; it is here till dark
(19:00, the home's time; one let come late stays till the next day's), and then it moves in by itself if its
好感度 is up to the mark, else it goes, and comes back some days later with its 好感度 kept."""

import random

import pytest
from test_avatars import glb

from nookling import budget, connections, homeclock, ledger, members, owner, plugins, things
from nookling.db import Database
from nookling.house import House
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catbond, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR = 3600.0
DAY = 24 * HOUR


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    for m in (a, b):
        house.wander(m["id"], "stand", "living")
    made = catmodels.add(db, tmp_path, glb(clips=("sit_idle", "walk")), "cat.glb", "橘色的虎斑猫")
    happenings.add(db, house, "cat", clock(), model=made["id"])
    return db, house, clock, a, b


def said(db):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == "cat"]


def at(hour, minute=0, day=0):
    """When it is ``hour``:``minute`` on January 15 (+``day``), the home's time."""
    return NOW + day * DAY + (hour - 16) * HOUR + minute * 60


def test_dark_is_at_19_and_one_let_come_late_stays_the_night(home):
    db = home[0]
    assert cat.DUSK == 19 and cat.MARK == 60 and cat.AT_LEAST == 3 * HOUR
    assert cat._dusk(db, at(16)) == at(19)  # three hours: today's dark
    assert cat._dusk(db, at(9)) == at(19)
    assert cat._dusk(db, at(16, 30)) == at(19, day=1)  # under three hours to dark: it stays till the next day's
    assert cat._dusk(db, at(20)) == at(19, day=1)
    assert cat._dusk(db, at(2, day=1)) == at(19, day=1)


def test_its_hunger_rises_with_the_hours_and_feeding_takes_it_back_to_nothing():
    st = {"ate_at": NOW}
    assert cat.hunger(st, NOW) == 0
    assert cat.hunger(st, NOW + cat.HUNGRY_AFTER) == cat.HUNGRY_AT
    assert cat.hunger(st, NOW + cat.HUNGRY_AFTER / 2) == cat.HUNGRY_AT // 2
    assert cat.hunger(st, NOW + 10 * cat.HUNGRY_AFTER) == 100  # at most
    assert cat.hunger({}, NOW) == 0  # nothing known of when it ate
    assert cat.hunger({"there": {"since": NOW - cat.HUNGRY_AFTER}}, NOW) == cat.HUNGRY_AT  # since it came


def test_its_liking_is_kept_and_rises_as_they_come_closer():
    st = {}
    assert cat.liking(st) == 0
    cat.like(st, 4)
    assert st["liking"] == 4 * cat.LIKES
    cat.like(st, 100)
    assert cat.liking(st) == 100  # at most
    cat.like(st, -200)
    assert cat.liking(st) == 0  # at least
    # A cat from before its liking was kept: from what was done for it, who fed it and who went up to it.
    old = {"fed": {"m1": 2}, "met": ["m1", "m2"]}
    assert cat.liking(old) == 2 * catbond.FED_BEFORE + 2 * catbond.MET_BEFORE


def test_it_comes_hungry_stays_till_dark_and_everyone_at_home_is_told(home):
    db, house, clock, a, b = home
    st = store.state(db, "cat")
    there = st["there"]
    assert there["until"] == at(19)
    assert 0 < cat.hunger(st, clock()) < 100  # a stray comes hungry
    news = happenings.told(db, house, a["id"], clock())
    assert news == happenings.told(db, house, b["id"], clock())
    assert news[0].startswith("[花园] 花园里来了一只猫（还没人看清它长什么样），这会儿在")
    assert news[0].endswith("天黑前它会走。")
    shown = happenings.drawn(db, clock())
    assert shown["hunger"] == cat.hunger(st, clock())
    assert shown["hunger_per_hour"] == round(cat.HUNGRY_AT / (cat.HUNGRY_AFTER / HOUR), 2)
    (card,) = [c for c in happenings.view(db, house, clock())["happenings"] if c["kind"] == "cat"]
    assert card["hunger"] == cat.hunger(st, clock()) and card["liking"] == 0 and card["mark"] == cat.MARK


def test_at_dark_it_moves_in_by_itself_when_it_likes_the_home_enough(home):
    db, house, clock, a, b = home
    st = store.state(db, "cat")
    st["liking"] = cat.MARK
    store.keep(db, "cat", st)
    revision = house.revision
    clock.t = at(19) - 60
    happenings.step(db, house, clock())
    assert not cat.lives(store.state(db, "cat"))  # not dark yet
    clock.t = at(19) + 1
    assert happenings.step(db, house, clock())
    st = store.state(db, "cat")
    assert cat.lives(st) and st["lives"]["by"] is None
    assert said(db)[-1].startswith(f"{cat.called(st)}住下了：{cat.STAYED}，从现在起它住在家里")
    assert sum(p["type"] in (cat.BOWL, cat.BED) for p in house.pieces) == 2 and house.revision != revision
    (card,) = [c for c in happenings.view(db, house, clock())["happenings"] if c["kind"] == "cat"]
    assert card["lives"] and card["hunger"] == 0  # fed as it moved in


def test_at_dark_it_goes_when_it_does_not_and_comes_back_with_its_liking_kept(home):
    db, house, clock, a, b = home
    st = store.state(db, "cat")
    st["liking"] = cat.MARK - 1
    store.keep(db, "cat", st)
    clock.t = at(19) + 1
    happenings.step(db, house, clock())
    st = store.state(db, "cat")
    assert st["there"] is None and not cat.lives(st)
    assert said(db)[-1].startswith("天黑了，那只猫走了。")
    assert st["next"] > clock() and st["liking"] == cat.MARK - 1
    clock.t = st["next"] + 1
    while store.state(db, "cat")["there"] is None and clock.t < at(19, day=10):
        happenings.step(db, house, clock())
        clock.t += HOUR
    back = store.state(db, "cat")
    assert back["there"] and back["liking"] == cat.MARK - 1
    assert homeclock.world_at(db, back["there"]["until"]).hour == cat.DUSK


def test_it_is_back_in_the_morning_and_its_card_says_when(home):
    """Back sooner, and in the morning, to be here all day (lively.md, 80): fed, the next morning; seen, one or two
    mornings on; nobody out to it, two or three. The card says when, by the home's clock."""
    db, house, clock, a, b = home
    rng = random.Random(5)
    for fed, seen, days in (([a["id"]], [a["id"]], {1}), ([], [a["id"]], {1, 2}), ([], [], {2, 3})):
        for _ in range(6):
            st = store.state(db, "cat")
            st["there"] = {**(st.get("there") or {}), "fed": fed, "seen": seen}
            st["missed"] = 0
            cat._leave(db, st, at(19), rng)
            then = homeclock.world_at(db, st["next"])
            assert cat.MORNING[0] <= then.hour < cat.MORNING[1]
            assert (then.date() - homeclock.world_at(db, at(19)).date()).days in days
            st["there"] = {"fed": [], "seen": []}
    assert cat.when(db, at(9, 20, day=1), at(19)) == "明天 9:20 左右"
    assert cat.when(db, at(10, 5, day=2), at(19)) == "后天 10:05 左右"
    assert cat.when(db, at(8, 0, day=4), at(19)) == "4 天后 8:00 左右"
    st = store.state(db, "cat")
    st["liking"] = 0
    store.keep(db, "cat", st)
    clock.t = at(19) + 1
    happenings.step(db, house, clock())
    st = store.state(db, "cat")
    (card,) = [c for c in happenings.view(db, house, clock())["happenings"] if c["kind"] == "cat"]
    assert f"下回大概：{cat.when(db, st['next'], clock())}来，待到天黑" in card["facts"]

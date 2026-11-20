"""Things to do that belong to a place: a fire lit, a record on, something made and left for the others
(lively.md, 39)."""

import asyncio
import random
from pathlib import Path

import pytest

import nookling
from nookling import connections, homeclock, house_now, members, memory, owner, plugins, things
from nookling.db import Database
from nookling.house import House
from nookling.plugins import hearth

NOW = 1_800_000_000.0


class Life:
    """What an activity of a plugin is given: the home, and the few things the life layer does for it."""

    def __init__(self, db, house):
        self.db, self.house, self.told, self.doing = db, house, [], []

    def tell(self, event):
        self.told.append(event)

    def _doing(self, mid, text):
        self.doing.append((mid, text))

    def _remember(self, mid, text, source, felt=""):
        memory.add(
            self.db, mid, "experience", text, scope="private", source=source, felt=felt or "", now=things.clock()
        )


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = {"now": NOW}
    monkeypatch.setattr(things, "clock", lambda: clock["now"])
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "二号", "connection_id": conn["id"]})
    plugins.switch(db, "hearth", True)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    house.put("base/fireplace", "living")
    house.put("base/record-player", "living")
    house.put("base/kitchen-stove", "kitchen")
    things.sync(db, house, NOW)
    yield db, house, a, b, clock
    db.close()


def thing(db, kind):
    return next(t for t in things.all_(db) if t["kind"] == kind)


def run(coro):
    return asyncio.run(coro)


def acts():
    return hearth.PLUGIN.activities


def record(db, mid, action, at):
    db.execute(
        "INSERT INTO activities (at, member, action, status, trigger, present) VALUES (?, ?, ?, 'done', '', 0)",
        (at, mid, action),
    )


def test_each_stands_on_its_own_furniture_and_is_quiet_until_something_is_done(home):
    db, house, a, b, clock = home
    kinds = {t["kind"] for t in things.all_(db)}
    assert {"fire", "music", "meal"} <= kinds
    assert things.view(db, house, NOW) == {} or all(
        v["kind"] not in ("炉火", "唱片", "灶上的") for v in things.view(db).values()
    )
    assert hearth.told(db, house, a["id"], NOW) == []
    for word, said in (("fire", "壁炉"), ("record", "唱片机"), ("cook", "灶台")):
        line = acts()[word].line(db, a)
        assert (
            line
            and said in line
            and f"[{thing(db, {'fire': 'fire', 'record': 'music', 'cook': 'meal'}[word])['id']}]" in line
        )
    assert acts()["eat"].line(db, a) is None  # nothing on the stove


def test_a_fire_is_lit_burns_two_hours_and_everyone_at_home_knows(home):
    db, house, a, b, clock = home
    life = Life(db, house)
    fire = thing(db, "fire")
    summary, ref = run(acts()["fire"].run(life, a, {"thing": fire["id"], "felt": "暖和"}))
    assert summary == "把客厅的壁炉点上了" and ref == f"thing:{fire['id']}"
    assert house.where[a["id"]]["room"] == "living" and life.doing == [(a["id"], "🔥 在生火")]
    assert {"type": "things"} in life.told
    seen = things.view(db, house)[fire["piece"]]
    assert seen["icon"] == "🔥" and "大阪点的" in seen["say"]
    assert hearth.told(db, house, a["id"])[1] == "- 客厅的壁炉生着火（你刚刚点的）"
    clock["now"] += 30 * 60
    assert hearth.told(db, house, b["id"])[1] == "- 客厅的壁炉生着火（大阪30 分钟前点的）"
    assert acts()["fire"].line(db, b) is None  # it is burning: nothing to light
    with pytest.raises(ValueError, match="已经生着火"):
        run(acts()["fire"].run(life, b, {"thing": fire["id"]}))
    assert hearth.in_room(db, "living") and "生着火" in hearth.in_room(db, "living")[0]
    mine = memory.listing(db, member=a["id"])
    assert any(m["text"] == "在客厅把壁炉点上了" and m["felt"] == "暖和" for m in mine)
    clock["now"] += 2 * 3600  # burnt out
    assert fire["piece"] not in things.view(db, house) and hearth.told(db, house, b["id"]) == []
    assert acts()["fire"].line(db, b)


def test_a_record_plays_what_she_says_it_is(home):
    db, house, a, b, clock = home
    life = Life(db, house)
    player = thing(db, "music")
    summary, _ = run(acts()["record"].run(life, a, {"thing": player["id"], "what": "《 夜里的 爵士 》"}))
    assert summary == "在客厅放了《夜里的 爵士》"
    assert hearth.told(db, house, b["id"]) == [
        "[家里现在]（知道就行，不是要你做什么）",
        "- 客厅在放《夜里的 爵士》（大阪放的）",
    ]
    with pytest.raises(ValueError, match="正放着"):
        run(acts()["record"].run(life, b, {"thing": player["id"], "what": "别的"}))
    clock["now"] += 41 * 60
    assert hearth.told(db, house, b["id"]) == []
    summary, _ = run(acts()["record"].run(life, b, {"thing": player["id"]}))  # not said what: a record
    assert summary == "在客厅放了一张唱片"


def test_what_she_made_waits_on_the_stove_and_she_learns_who_ate(home):
    db, house, a, b, clock = home
    life = Life(db, house)
    stove = thing(db, "meal")
    with pytest.raises(ValueError, match="没说做的是什么"):
        run(acts()["cook"].run(life, a, {"thing": stove["id"]}))
    summary, _ = run(acts()["cook"].run(life, a, {"thing": stove["id"], "what": "番茄鸡蛋面"}))
    assert summary == "在厨房做了番茄鸡蛋面，在灶上温着" and house.where[a["id"]]["room"] == "kitchen"
    assert things.view(db, house)[stove["piece"]]["icon"] == "🍲"
    assert acts()["cook"].line(db, b) is None  # the stove is taken
    assert "大阪做的番茄鸡蛋面" in acts()["eat"].line(db, b) and "你自己做的番茄鸡蛋面" in acts()["eat"].line(db, a)
    assert "你还没吃" in hearth.told(db, house, b["id"])[1] and "还没人来吃" in hearth.told(db, house, a["id"])[1]

    clock["now"] += 20 * 60
    summary, _ = run(acts()["eat"].run(life, b, {"thing": stove["id"], "felt": "比想的好吃"}))
    assert summary == "吃了大阪做的番茄鸡蛋面"
    where = house.where[b["id"]]  # at the table, when there is a seat
    assert where["room"] == "kitchen" and where["pose"] == "sit"
    assert house.all_kinds()[house.piece(where["piece"])["type"]]["category"] == "table"
    assert any(m["text"] == "二号吃了你做的番茄鸡蛋面，觉得比想的好吃" for m in memory.listing(db, member=a["id"]))
    hers = memory.listing(db, member=b["id"])
    assert any(m["text"] == "吃了大阪做的番茄鸡蛋面" and m["felt"] == "比想的好吃" for m in hers)
    assert hearth.told(db, house, a["id"])[1] == "- 你做的番茄鸡蛋面，二号吃了"
    assert "你吃过了" in hearth.told(db, house, b["id"])[1] and acts()["eat"].line(db, b) is None
    with pytest.raises(ValueError, match="已经吃过了"):
        run(acts()["eat"].run(life, b, {"thing": stove["id"]}))
    assert run(acts()["eat"].run(life, a, {"thing": stove["id"]}))[0] == "吃了自己做的番茄鸡蛋面"

    clock["now"] += 2 * 3600  # cold and cleared; who ate is still told her for a while
    assert stove["piece"] not in things.view(db, house)
    assert (
        hearth.told(db, house, a["id"])[1] == "- 你做的番茄鸡蛋面，二号吃了" and hearth.told(db, house, b["id"]) == []
    )
    assert acts()["cook"].line(db, b)
    clock["now"] += 5 * 3600
    assert hearth.told(db, house, a["id"]) == []


def test_nothing_is_needed_and_a_count_a_day_stops_a_loop(home):
    db, house, a, b, clock = home
    life = Life(db, house)
    fire = thing(db, "fire")
    for _ in range(hearth.EACH_A_DAY):
        record(db, a["id"], "fire", NOW)
    assert acts()["fire"].line(db, a) is None and acts()["fire"].line(db, b)
    with pytest.raises(ValueError, match="今天已经做过"):
        run(acts()["fire"].run(life, a, {"thing": fire["id"]}))
    # In someone else's bedroom it is not hers to light.
    theirs = house.put("base/fireplace", f"bed-{a['id']}")
    things.sync(db, house)
    other = next(t for t in things.all_(db) if t["piece"] == theirs["id"])
    assert f"[{other['id']}]" not in acts()["fire"].line(db, b)
    with pytest.raises(ValueError, match="别人的卧室"):
        run(acts()["fire"].run(life, b, {"thing": other["id"]}))
    # With two fireplaces in the house she has to say which.
    with pytest.raises(ValueError, match="没说是哪个壁炉"):
        run(acts()["fire"].run(life, b, {}))
    with pytest.raises(ValueError, match="没说是哪个壁炉"):
        run(acts()["fire"].run(life, b, {"thing": thing(db, "music")["id"]}))
    # Switched off: nothing is offered, nothing is told, what was done is kept for when it is on again.
    run(acts()["fire"].run(life, b, {"thing": fire["id"]}))
    plugins.switch(db, "hearth", False)
    assert (
        acts()["fire"].line(db, b) is None
        and hearth.told(db, house, b["id"]) == []
        and hearth.in_room(db, "living") == []
    )


def test_she_is_told_among_what_is_at_home_and_it_comes_switched_on_where_plugins_were_chosen(home):
    db, house, a, b, clock = home
    run(acts()["fire"].run(Life(db, house), a, {"thing": thing(db, "fire")["id"]}))
    said = house_now.see(db, house, b, members.all_(db), set(), now=things.clock())
    assert "客厅的壁炉生着火（大阪刚刚点的）" in said
    web = Path(nookling.__file__).parent
    assert "$.hearth" in (web / "migrations" / "0045_hearth_on.sql").read_text(encoding="utf-8")
    assert (web / "web" / "art" / "hearth.svg").is_file()
    view = (web / "web" / "house3d.js").read_text(encoding="utf-8")
    assert 'kind.category === "fire"' in view and "userData.flame" in view


def test_with_one_in_the_house_she_need_not_say_which(home):
    db, house, a, b, clock = home
    life = Life(db, house)
    # As it went the first evening: one made noodles, another came to eat and did not name the stove.
    run(acts()["cook"].run(life, a, {"what": "番茄鸡蛋面"}))
    assert run(acts()["eat"].run(life, b, {}))[0] == "吃了大阪做的番茄鸡蛋面"
    assert run(acts()["fire"].run(life, b, {"thing": "客厅的壁炉"}))[0] == "把客厅的壁炉点上了"  # words, not a number
    assert run(acts()["record"].run(life, a, {"thing": 99999, "what": "慢歌"}))[0] == "在客厅放了《慢歌》"

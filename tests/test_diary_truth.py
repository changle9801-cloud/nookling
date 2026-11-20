"""What goes into her diary is what happened to her (lively.md, 100): the cat played with as one can where it is,
a talk's topic said as the words of the one who began it, a tidy-up that does not move a day's things to another
day, and going to look at a cat or a plant going there."""

import asyncio
import json

from test_cat_kept import go, home  # noqa: F401 - home is a fixture
from test_memory import db, family  # noqa: F401 - db is the fixture
from test_tidy import Model
from test_weekly import fill, weekly

from nookling import diary, members, memory, tidy
from nookling.plugins.happenings import cat, store

T0 = 1_800_000_000.0
DAY = 86400.0


def test_indoors_she_plays_with_it_with_her_fingers_not_a_grass_blade(home):  # noqa: F811
    kept_db, house, life, a, b, clock, eyes = home
    there = store.state(kept_db, "cat")["there"]
    assert not cat.play_with(house.room(there["room"])).startswith("拿根草叶")
    house.wander(a["id"], "stand", there["room"])
    go(life, eyes, a, "play")
    (asked,) = [p for p in eyes.prompts if p.startswith("你走到")]
    assert "- play：蹲下，用手指在它跟前晃着逗它玩" in asked and "草叶" not in asked
    garden = next(r for r in house.rooms if r.get("purpose") == "garden" or r.get("kind") == "garden")
    assert cat.play_with(garden) == "拿根草叶"


def test_a_talk_she_did_not_begin_is_said_as_the_other_ones(db):  # noqa: F811
    _, a, b = family(db)
    now = T0
    db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (now - 600, json.dumps([b["id"], a["id"]]), "我喂过它好几回，它吃完就不理人", "[]"),
    )
    db.execute(
        "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
        (now - 300, json.dumps([a["id"], b["id"]]), "玩猜词", json.dumps([{"member": "", "text": "这局打平了"}])),
    )
    everyone = members.all_(db)
    mine = diary.record(db, members.get(db, a["id"]), everyone, now)
    hers = diary.record(db, members.get(db, b["id"]), everyone, now)
    assert f"{b['name']}找你私下聊了，她起的话头：我喂过它好几回，它吃完就不理人" in mine
    assert f"和{a['name']}私下聊了：我喂过它好几回，它吃完就不理人" in hers  # her own words, to her
    assert f"和{b['name']}一起玩猜词" in mine and f"和{a['name']}一起玩猜词" in hers  # a game, not a talk


def test_the_weekly_tidy_merges_one_days_things_only_and_keeps_that_day(db):  # noqa: F811
    _, a, _ = family(db)
    fill(db, a["id"], tidy.WEEKLY_MIN - 2)
    fed = memory.add(db, a["id"], "experience", "喂了缺月，退开几步它才过来吃", now=T0 - 2 * DAY)
    played = memory.add(db, a["id"], "experience", "逗缺月玩，它追着手扑", now=T0 - DAY + 60)
    petted = memory.add(db, a["id"], "experience", "摸了缺月，它呼噜", now=T0 - DAY + 120)
    model = Model({
        "merge": [
            {"ids": [fed["id"], played["id"]], "text": "11月15日，我喂它、逗它，退开几步它才肯吃"},  # two days
            {"ids": [played["id"], petted["id"]], "text": "陪缺月玩，摸它时它呼噜"},  # one day
        ],
        "stale": [],
    })  # fmt: skip
    weekly(db, model)
    assert "同一天记下的才能合并" in model.prompts[0]
    assert memory.get(db, fed["id"])["status"] == "active"  # not put with another day's
    new = memory.get(db, memory.get(db, played["id"])["replaced_by"])
    assert new["text"] == "陪缺月玩，摸它时它呼噜" and new["created"] == petted["created"]  # as of that day


def test_going_to_look_at_the_cat_goes_to_it(home):  # noqa: F811
    kept_db, house, life, a, b, clock, eyes = home
    eyes.does = {"do": "watch", "text": "它在窝里", "name": "", "share": "", "felt": ""}
    eyes.decides = {"action": "look", "reason": "想看看它", "who": "cat"}

    async def ask(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps(eyes.decides, ensure_ascii=False)
        return await type(eyes).ask(eyes, member, system, prompt)

    life.ask = ask
    life.ask_image = lambda m, s, p, pic: ask(m, s, p)
    done = asyncio.run(life.run(members.get(kept_db, a["id"])))
    assert done["status"] == "done" and done["action"] == "look", done
    assert done["summary"].startswith("去") and "看了" in done["summary"] and "cat" not in done["summary"]
    assert any(p.startswith("你走到") for p in eyes.prompts)  # she went to it, as when she goes out to it

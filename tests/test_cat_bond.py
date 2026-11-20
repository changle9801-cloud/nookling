"""How close the cat is with each of them, and how it answers what she does (lively.md, 74): five things to do out
by it, each answered by the cat's own rules; her figure and the cat both seen doing it; and what came of it kept."""

import asyncio
import json
import random

import pytest
from PIL import Image
from test_avatars import glb

from nookling import avatars, budget, connections, homeclock, ledger, members, owner, plugins, things
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catbond, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
DAY = 86400.0


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Eyes:
    """The camera and the model: what she answers out by the cat is what the test says."""

    def __init__(self, folder):
        self.folder, self.prompts, self.shots = folder, [], 0
        self.does = {"do": "watch", "text": "看了它一会儿", "name": "", "share": "", "felt": ""}

    async def capture(self, folder, member, room, who=""):
        self.shots += 1
        path = self.folder / f"shot-{self.shots}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.does if prompt.startswith("你走到花园。") else {}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    monkeypatch.setattr(cat, "EACH_A_DAY", 9)  # the day's limit is not what these are about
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
    made = catmodels.add(db, tmp_path, glb(clips=("sit_idle", "play1", "walk")), "cat.glb", "橘色的虎斑猫")
    happenings.add(db, house, "cat", clock(), model=made["id"])
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    yield db, house, life, a, b, clock, eyes, tmp_path
    db.close()


def go(life, member, does):
    life.ask_image.__self__.does = {"do": does, "text": "它就在那儿", "name": "", "share": "", "felt": ""}
    return asyncio.run(life.do(members.get(life.db, member["id"]), "cat", trigger="去花园看看"))


def close_to(db, member, value, now):
    st = store.state(db, "cat")
    st.setdefault("bond", {})[member["id"]] = {"v": value, "at": now}
    store.keep(db, "cat", st)


def asleep_at(st):
    there = st["there"]
    return next(t for t in range(int(there["since"]), int(there["until"]), 60) if cat.doing(st, t)["what"] == "sleep")


def test_how_close_begins_from_what_already_happened_and_fades_slowly_when_she_stays_away():
    st = {"fed": {"a": 2, "b": 1}, "met": ["a"]}
    assert catbond.close(st, "a", NOW) == 26 and catbond.close(st, "b", NOW) == 12 and catbond.close(st, "c", NOW) == 0
    assert [catbond.level(v) for v in (0, 19.9, 20, 49, 50, 79, 80, 100)] == [0, 0, 1, 1, 2, 2, 3, 3]
    assert catbond.LEVELS == ("生", "认得", "熟", "亲")
    catbond.closer(st, "a", 5, NOW)
    assert st["bond"]["a"] == {"v": 31.0, "at": NOW} and catbond.close(st, "a", NOW + 2 * DAY) == 31  # two days: kept
    assert catbond.close(st, "a", NOW + 5 * DAY) == 28 and catbond.close(st, "a", NOW + 300 * DAY) == 0
    catbond.closer(st, "a", 500, NOW)
    catbond.closer(st, "b", -50, NOW)
    assert st["bond"]["a"]["v"] == 100 and st["bond"]["b"]["v"] == 0  # never past either end


def test_how_it_answers_goes_by_how_close_they_are_and_what_it_is_at():
    then = lambda lv, what, does: catbond.answer(lv, what, does)["then"]  # noqa: E731
    assert [then(lv, "sit", "pet") for lv in range(4)] == ["back", "back", "purr", "roll"]
    assert [then(lv, "sleep", "pet") for lv in range(4)] == ["startle", "back", None, None]
    assert [then(lv, "eat", "pet") for lv in range(4)] == ["back", "back", None, None]
    assert [then(lv, "sit", "play") for lv in range(4)] == ["crouch", "play", "play", "play"]
    assert [then(lv, "sit", "call") for lv in range(4)] == [None, None, "come", "come"]
    assert [then(lv, "sleep", "call") for lv in range(4)] == [None, None, "come", "come"]
    assert {then(lv, "sleep", "play") for lv in range(4)} == {None} and then(2, "eat", "play") is None
    assert catbond.answer(0, "sleep", "pet")["by"] < 0 < catbond.answer(0, "sit", "pet")["by"]  # a fright sets it back
    fed = catbond.answer(0, "sit", "feed")
    assert fed["ate"] and fed["by"] == 12 and "退开几步，它才过来吃" in fed["words"]
    assert catbond.answer(1, "sit", "feed", fed_this_visit=True)["by"] == 4
    assert "凑到你脚边吃" in catbond.answer(1, "sit", "feed")["words"]
    assert catbond.answer(2, "lie", "watch") == {"words": "", "then": None, "by": 1.0}
    for lv in range(4):  # every case there is has words to tell her (or none, for watching) and something drawable
        for what in (*cat.DOES, *cat.ANSWERS):
            for does in catbond.DOES:
                came = catbond.answer(lv, what, does)
                assert isinstance(came["words"], str) and (came["then"] is None or came["then"] in cat.ANSWERS)
                assert came["then"] is None or came["then"] in catbond.ANSWERS_FOR
                assert bool(came["words"]) == (does != "watch")
            assert catbond.cue(lv, what)
    assert set(catbond.HERS) == set(catbond.DOES) and set(catbond.HERS.values()) <= set(avatars.USES)


def test_a_stranger_reaches_out_and_it_backs_off_and_both_are_seen_doing_it(home):
    db, house, life, a, _, clock, eyes, _ = home
    done = go(life, a, "pet")
    assert done["status"] == "done" and done["summary"] == "去花园看了一只没见过的猫，伸手摸了摸它"
    asked = eyes.prompts[-1]
    assert "它坐着。它眼睛一直跟着你，尾巴压低：伸手它多半会躲。" in asked  # how it holds itself, before she chooses
    for line in ("- watch：只是看看它", "- feed：回厨房拿点吃的喂它（要你把吃的放下", "- pet：蹲下，伸手摸摸它",
                 "- play：蹲下，拿根草叶逗它玩", "- call：招手叫它过来"):  # fmt: skip
        assert line in asked
    assert '{"do": "watch", "text": "", "name": "", "looks": "", "share": "", "felt": ""}' in asked
    assert "还没人写下过它在图里的样子" in asked  # it has a model nobody has written down yet (lively.md, 103)
    st = store.state(db, "cat")
    assert st["there"]["react"] == {"what": "back", "who": a["id"], "since": clock(), "until": clock() + 40}
    assert cat.doing(st, clock() + 10) == {"what": "back", "until": clock() + 40, "who": a["id"]}
    assert happenings.drawn(db, clock() + 10)["doing"]["who"] == a["id"]  # the page draws it going off from her
    assert "退开了几步，蹲着盯着人看" in happenings.view(db, house, clock() + 10)["happenings"][0]["now"]
    assert cat.doing(st, clock() + 41) == cat.doing({**st, "there": {**st["there"], "react": None}}, clock() + 41)
    assert st["bond"][a["id"]] == {"v": 3.0, "at": clock()}  # she has been up to it (2), and it let her try (1)
    assert house.where[a["id"]]["does"] == "pet"  # her figure: down on her heels, a hand out
    kept = db.one("SELECT text FROM memories WHERE text LIKE '去花园看了一只没见过的猫，伸手摸了摸它%'")["text"]
    assert kept.endswith("：它就在那儿（你伸手，它往后退了两步，够不着。）")  # what came of it is kept for her
    said = [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == "cat"]
    assert said[-1] == "大阪去花园看了一只没见过的猫，伸手摸了摸它。你伸手，它往后退了两步，够不着。"
    facts = happenings.view(db, house, clock())["happenings"][0]["facts"]
    assert "和它的交情：大阪 生（3）" in facts


def test_one_it_is_close_to_it_lets_stroke_it_plays_with_and_comes_to_when_called(home):
    db, house, life, a, b, clock, _, _ = home
    close_to(db, a, 60.0, clock())
    assert go(life, a, "pet")["summary"].endswith("伸手摸了摸它")
    st = store.state(db, "cat")
    assert st["there"]["react"]["what"] == "purr" and st["bond"][a["id"]]["v"] == 65
    assert go(life, a, "play")["status"] == "done"
    assert store.state(db, "cat")["there"]["react"]["what"] == "play" and house.where[a["id"]]["does"] == "tease"
    assert go(life, a, "call")["status"] == "done"
    st = store.state(db, "cat")
    assert st["there"]["react"]["what"] == "come" and st["bond"][a["id"]]["v"] == 74
    assert house.where[a["id"]]["does"] == "beckon"
    kept = db.one("SELECT text FROM memories WHERE text LIKE '%招手叫它过来%'")["text"]
    assert kept.endswith("（它叫了一声，走到你脚边。）")
    # The other one is still a stranger to it: called, it only looks up, and goes on as it was.
    assert go(life, b, "call")["status"] == "done"
    st = store.state(db, "cat")
    assert st["there"]["react"]["who"] == a["id"] and st["bond"][b["id"]]["v"] == 3  # hers is not drawn over
    facts = happenings.view(db, house, clock())["happenings"][0]["facts"]
    assert "和它的交情：大阪 熟（74）、阿紫 生（3）" in facts


def test_woken_with_a_start_it_stays_up_a_while_and_fed_by_one_it_knows_it_eats_at_her_feet(home):
    db, _, life, a, b, clock, _, _ = home
    clock.t = asleep_at(store.state(db, "cat"))
    assert go(life, a, "pet")["status"] == "done"  # a stranger's hand on it asleep
    st = store.state(db, "cat")
    assert st["there"]["react"]["what"] == "startle" and st["bond"][a["id"]]["v"] == 0  # it is set back, not below none
    assert st["there"]["up_until"] == clock() + 300
    assert cat.doing(st, clock() + 61)["what"] == "sit"  # the fright over, it does not go straight back to sleep
    assert cat.doing(st, clock() + 301)["what"] == "sleep"
    kept = db.one("SELECT text FROM memories WHERE text LIKE '%伸手摸了摸它%'")["text"]
    assert "它惊醒了，一下子跳开" in kept
    # Fed by a stranger it eats where the food was left; fed by one it knows, at her feet.
    clock.t += 400
    assert go(life, a, "feed")["summary"].endswith("从厨房拿了点吃的喂它")
    st = store.state(db, "cat")
    assert cat.doing(st, clock() + 5) == {"what": "eat", "until": clock() + cat.EATS_FOR}
    assert st["bond"][a["id"]]["v"] == 12 and st["fed"] == {a["id"]: 1} and "react" not in st["there"]
    close_to(db, b, 30.0, clock())
    clock.t += 200
    assert go(life, b, "feed")["status"] == "done"
    st = store.state(db, "cat")
    assert cat.doing(st, clock() + 5) == {"what": "eat", "until": clock() + cat.EATS_FOR, "who": b["id"]}
    assert st["bond"][b["id"]]["v"] == 42
    clock.t += 200
    go(life, b, "feed")  # again in the same visit: it counts for less
    assert store.state(db, "cat")["bond"][b["id"]]["v"] == 46


def test_her_figure_has_the_actions_for_it_by_their_names_and_a_model_put_in_before_learns_the_new_ones(home):
    db, _, _, _, _, _, _, data_dir = home
    names = {"idle", "walk", "sit", "crouch_idle", "crouch_pet", "crouch_feed", "crouch_play", "crouch_down",
             "crouch_up", "beckon"}  # fmt: skip
    found = avatars.auto_uses(names)
    assert (found["crouch"], found["pet"], found["feed"], found["tease"]) == (
        ["crouch_idle"], ["crouch_pet"], ["crouch_feed"], ["crouch_play"]
    )  # fmt: skip
    assert (found["beckon"], found["crouch_down"], found["crouch_up"]) == (["beckon"], ["crouch_down"], ["crouch_up"])
    assert avatars.auto_uses({"idle", "walk", "sit"})["crouch"] == []  # a home without them: she stands, as before
    (model,) = catmodels.all_(db)
    assert model["clips"] == {"sit": "sit_idle", "walk": "walk", "play": "play1"}
    kept = store.read(db, catmodels.KEY, [])
    kept[0]["clips"] = {"sit": "sit_idle"}  # as it was written down before the page played more of them
    store.write(db, catmodels.KEY, kept)
    catmodels.refresh(db, data_dir)
    assert catmodels.all_(db)[0]["clips"] == {"sit": "sit_idle", "walk": "walk", "play": "play1"}

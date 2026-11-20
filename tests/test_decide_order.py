"""The question she is asked: the home's own things first, staying last; and the rooms elsewhere that are not as
she last saw them (lively.md, 41)."""

import asyncio
import random
import re

import pytest

from nookling import connections, environment, homeclock, members, owner, plugins
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.life import OF_THE_HOUSE, Life

NOW = 1_800_000_000.0
CHOICE = re.compile(r"^- ([a-z_]+)：", re.M)
SAID_OF_EACH = (
    "where", "body", "start", "care_step", "minutes", "doing", "then", "env_room", "env_resolve", "put", "care",
)  # fmt: skip


async def nobody(*args, **kwargs):
    raise AssertionError("deciding what to ask her calls no model")


@pytest.fixture
def home(tmp_path):
    clock = {"now": NOW}
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "二号", "connection_id": conn["id"]})
    for name in ("plants", "hearth", "books", "frames"):
        plugins.switch(db, name, True)
    house = House(db, now=lambda: clock["now"], rng=random.Random(1))
    house.ensure(members.all_(db))
    house.put("base/fireplace", "living")
    house.put("base/kitchen-stove", "kitchen")
    life = Life(db, house, Conversation(db, ask=nobody), ask=nobody, tell=lambda e: None, now=lambda: clock["now"])
    yield db, house, life, a, b, clock
    db.close()


def asked(life, member):
    prompt = asyncio.run(life._context(member, members.all_(life.db), []))
    question = prompt[prompt.index("现在想做什么、去哪儿") :]
    return prompt, question, [w for w in CHOICE.findall(question) if w not in SAID_OF_EACH]


def test_the_homes_own_things_come_first_and_staying_last(home):
    db, house, life, a, b, clock = home
    prompt, question, order = asked(life, a)
    assert order[0] == "look" and order[-1] == "stay"
    at = {word: i for i, word in enumerate(order)}
    for of_the_house in ("plant", "fire", "cook", "home"):  # what the house has, before what she does by herself
        assert at[of_the_house] < at["note"] < at["chat"] < at["share"] < at["stay"], order
    assert at["report"] > at["share"] and at["self"] > at["share"]
    # The word she answers with is offered in the same order: staying is what is left.
    words = re.search(r'"action": "([^"]+)"', question).group(1).split("|")
    assert words[0] == "look" and words[-1] == "stay" and set(order) == set(words)


def test_staying_is_no_longer_everything(home):
    db, house, life, a, b, clock = home
    prompt, question, order = asked(life, a)
    stay = next(line for line in question.splitlines() if line.startswith("- stay："))
    assert "上面的都不想做，就待着" in stay and "吃东西" not in stay and "发呆" in stay and "想事情" in stay
    # What the house has a thing for is named, so that doing it means choosing it.
    said = re.search(r"家里有东西可做的事（(.+?)）要选它那一项才算真做了，写在这里不算。", stay).group(1).split("、")
    assert {"种花", "生火", "做吃的"} <= set(said) and "吃一点" not in said  # nothing on the stove: nothing to eat
    of_the_house = {plugins.activities(db)[w].label for w in life.plugin_menu(a) if w in OF_THE_HOUSE}
    assert set(said) - {"去储物间搬东西"} == of_the_house
    assert "请帮手" not in said and "画画" not in said  # hers to do by herself: not a thing of the house


def test_she_is_told_once_of_the_rooms_elsewhere_she_has_not_seen_as_they_are(home):
    db, house, life, a, b, clock = home
    told = environment.elsewhere(db, house, a, clock["now"])
    assert told.startswith("[家里别处] ") and "知道就行，不是要你去" in told
    names = told[len("[家里别处] ") :].split("和你上次看时")[0]
    assert "客厅" in names and "厨房" in names
    assert "卧室" not in names  # not her own, where she is; nor anybody else's
    assert environment.elsewhere(db, house, a, clock["now"] + 600) == ""  # said: not said again
    assert environment.elsewhere(db, house, b, clock["now"] + 600) != ""  # the other has not been told
    clock["now"] += 21 * 3600
    assert environment.elsewhere(db, house, a, clock["now"]) != ""  # most of a day on, still unseen: once more
    # It is part of what she is shown when she decides.
    clock["now"] += 21 * 3600
    assert "[家里别处] " in asked(life, a)[0]


def test_looking_round_a_room_takes_it_off_and_a_change_puts_it_back(home):
    db, house, life, a, b, clock = home
    rooms = [r["id"] for r in house.rooms if r.get("kind") != "hall" and not r.get("owner")]
    for rid in rooms:  # she has been round all of them
        environment.remember_observation(db, house, a, rid, noticed="", want="", why="", now=clock["now"], viewed=True)
    assert environment.elsewhere(db, house, a, clock["now"]) == ""
    house.put("base/bathtub", "kitchen")  # the owner puts something in a room she is not in
    assert environment.elsewhere(db, house, a, clock["now"] + 60).startswith("[家里别处] 厨房和你上次看时不一样了")
    house.put("base/aquarium", "living")  # and another, an hour later: not again so soon
    assert environment.elsewhere(db, house, a, clock["now"] + 3600) == ""
    again = environment.elsewhere(db, house, a, clock["now"] + 4 * 3600)
    assert "客厅" in again and "厨房" in again
    # Where she is now is told her by what is in front of her, not as somewhere else.
    house.gather([a["id"]], "kitchen")
    environment.remember_observation(db, house, a, "living", noticed="", want="", why="", now=clock["now"], viewed=True)
    assert environment.elsewhere(db, house, a, clock["now"] + 30 * 3600) == ""

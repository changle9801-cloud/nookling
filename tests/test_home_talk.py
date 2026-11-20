"""How the home itself is talked about: what really happened, not a scene acted out (lively.md, 19)."""

import asyncio
import json
import random

import pytest
from PIL import Image

from nookling import chat_prompts, connections, homeclock, members, owner
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.house_now import DEEDS_WITHIN, see
from nookling.life import Life

NOON = 1_800_000_000.0


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1), now=lambda: NOON)
    house.ensure(members.all_(db))
    yield db, house, a, b, tmp_path
    db.close()


def did(db, member, action, summary, at, status="done"):
    db.execute(
        "INSERT INTO activities (at, ended, member, action, status, summary) VALUES (?, ?, ?, ?, ?, ?)",
        (at, at + 5, member["id"], action, status, summary),
    )


def test_the_rules_for_talking_about_the_home_are_the_same_in_the_chat_and_in_her_own_time(home):
    db, house, a, _, _ = home
    rules = chat_prompts.chat_rules("大阪", "小林", ["阿紫"])
    assert "说家里的事：" in rules and "以列给你的「你在家里动过的」为准" in rules
    assert "不用演身体上的经过" in rules and "头发、尾巴、窝在哪儿可以随口带一句" in rules  # still theirs to play with
    assert "{" not in chat_prompts.HOME_MATTERS  # plain words: nothing left to fill in

    async def ask(member, system, prompt):
        return "{}"

    system = Life(db, house, Conversation(db, ask=ask), ask=ask)._system(members.get(db, a["id"]), members.all_(db))
    assert chat_prompts.HOME_MATTERS in system  # her private talks and what she shares are held to it too


def test_she_is_told_what_she_herself_moved_and_that_this_is_all(home):
    db, house, a, b, _ = home
    family = members.all_(db)

    def hers(member, now=NOON):
        said = see(db, house, members.get(db, member["id"]), family, set(), now=now).splitlines()
        start = next(i for i, line in enumerate(said) if line.startswith("[你在家里动过的]"))
        end = next((i for i in range(start + 1, len(said)) if not said[i].startswith("- ")), len(said))
        return said[start:end]

    assert hers(a) == ["[你在家里动过的] 这两天你没有搬过、挪过、放下过家里的东西。别的东西都不是你动的。"]
    did(db, a, "fetch", "从储物间搬来落地灯，放在自己的卧室「靠左墙，左边，朝右」", NOON - 7200)
    did(db, a, "home", "动了自己的卧室：把大阪的卧室的小地毯挪了挪", NOON - 3600)
    did(db, a, "stay", "窝在沙发上翻书，把「看到一半的书」留在了客厅的茶几上", NOON - 1800)
    # Not hers to claim: looking and leaving it be, what did not come off, what she only sat through, what is old,
    # and anything someone else did.
    did(db, a, "home", "看了看客厅，决定保持原样", NOON - 900)
    did(db, a, "home", "", NOON - 800, status="failed")
    did(db, a, "stay", "靠在沙发上发呆", NOON - 700)
    did(db, a, "home", "动了自己的卧室：把书桌转到朝左", NOON - DEEDS_WITHIN - 60)
    did(db, b, "fetch", "从储物间搬来床头柜，放在自己的卧室「靠后墙，左边，朝前」", NOON - 600)
    mine = hers(a)
    assert mine[0] == "[你在家里动过的]（这两天你搬过、挪过、放下的就是这些；别的都不是你动的）"
    assert [line.split(" ", 3)[3][:8] for line in mine[1:4]] == [
        "从储物间搬来落地",
        "动了自己的卧室：",
        "窝在沙发上翻书，",
    ]
    assert all("床头柜" not in line and "保持原样" not in line and "书桌转到" not in line for line in mine)
    assert "从储物间搬来床头柜" in "\n".join(hers(b)) and "落地灯" not in "\n".join(hers(b)[:2])


class Eyes:
    """A picture of the room every time, and what she was told with it."""

    def __init__(self, folder):
        self.folder, self.seen = folder, []

    async def capture(self, folder, member, room):
        path = self.folder / "capture.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        return json.dumps({"action": "stay", "doing": "看看"}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        self.seen.append(prompt)
        return await self.ask(member, system, prompt)


def test_she_is_told_who_the_figures_in_the_picture_are_herself_among_them(home):
    db, house, a, b, folder = home
    eyes = Eyes(folder)
    chat = Conversation(db, ask=eyes.ask)
    life = Life(db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, now=lambda: NOON)
    me = members.get(db, a["id"])
    house.wander(a["id"], "stand", "storage")
    assert life._in_picture(me, "storage") == (
        "图里的人形是此刻在这间屋里的家里人：你自己（站着）。那是你们在小窝里的样子，不是摆件，也不是谁放在那儿的东西。"
    )
    sofa = next(p for p in house.pieces if p["type"] == "base/sofa" and p["room"] == "living")
    house.wander(a["id"], "stand", "living")
    house.wander(b["id"], "seat", sofa, 0)
    assert "：你自己（站着）、阿紫（坐在沙发上）。" in life._in_picture(me, "living")
    assert life._in_picture(me, "kitchen") == "这间屋里现在没有人，图里不该有人形。"
    # It goes with the picture, between what the picture is and the list of what is in the room.
    asyncio.run(life.run(me))
    [told] = eyes.seen
    note = told[told.index("[房间实景]") :]
    assert "图里的人形是此刻在这间屋里的家里人：你自己（站着）、阿紫（坐在沙发上）。" in note
    assert note.index("图里的人形") < note.index("「客厅」（编号 living）")

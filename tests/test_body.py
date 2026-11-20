"""Her body moves as she says when she stays (lively.md, 98)."""

import asyncio
import json
import math
import random

import pytest

from nookling import budget, connections, homeclock, ledger, members, owner
from nookling.body import BACK
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import Life

NOW = 1_800_000_000.0


class Model:
    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.decides = {"action": "rest", "reason": "累了"}
        self.prompts = []

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        return json.dumps(self.decides if "现在想做什么" in prompt else {}, ensure_ascii=False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = lambda: NOW  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    made = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in ("大阪", "阿紫", "小满")]
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock)
    yield db, house, life, *made, model
    db.close()


def stay(life, member, doing="待着", **body):
    life.ask.decides = {"action": "stay", "reason": "想", "doing": doing, "minutes": 20, "body": body}

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def apart(house, a, b):
    return math.dist(house.where[a["id"]]["at"], house.where[b["id"]]["at"])


def test_she_is_told_how_to_move_and_that_doing_alone_does_not(home):
    db, house, life, a, b, c, model = home
    stay(life, a)
    (asked,) = [p for p in model.prompts if "现在想做什么" in p]
    assert "- body：stay 时想让身子怎么动就写在这里；只写在 doing 里，身子是不会动的。" in asked
    assert '"body": {"to": "", "away": false, "pose": "", "face": ""}' in asked


def test_she_sits_down_beside_one_on_the_sofa(home):
    db, house, life, a, b, c, model = home
    sofa = next(s for s in house.free_seats("living", b["id"]) if "sofa" in s[0]["type"])
    house.wander(b["id"], "seat", *sofa)
    house.wander(a["id"], "stand", "kitchen")
    done = stay(life, a, "挨着阿紫坐", to="阿紫", pose="坐")
    assert done["summary"].startswith("挨着阿紫坐（坐到了阿紫旁边）")
    hers = house.where[a["id"]]
    assert hers["room"] == "living" and hers["pose"] == "sit" and apart(house, a, b) <= 2.5


def test_she_steps_back_from_one_and_watches_her(home):
    db, house, life, a, b, c, model = home
    house.wander(a["id"], "stand", "living")
    house.wander(b["id"], "stand", "living")
    done = stay(life, a, "退开几步看阿紫画画", to="阿紫", away=True)
    assert "（退开几步，看着阿紫）" in done["summary"]
    assert abs(apart(house, a, b) - BACK) < 0.6
    hers, theirs = house.where[a["id"]], house.where[b["id"]]
    want = round(math.degrees(math.atan2(hers["at"][0] - theirs["at"][0], theirs["at"][1] - hers["at"][1]))) % 360
    assert abs((hers["face"] - want + 180) % 360 - 180) <= 10  # facing her


def test_up_down_and_round(home):
    db, house, life, a, b, c, model = home
    seat = house.free_seats("living", a["id"])[0]
    house.wander(a["id"], "seat", *seat)
    house.wander(b["id"], "stand", "living")
    assert "（站了起来）" in stay(life, a, "站起来伸个懒腰", pose="站")["summary"]
    assert house.where[a["id"]]["pose"] == "stand" and house.where[a["id"]]["room"] == "living"
    assert "（蹲了下来）" in stay(life, a, "蹲着系鞋带", pose="蹲")["summary"]
    assert house.where[a["id"]].get("does") == "crouch"
    done = stay(life, a, "转过去看阿紫", pose="站", face="阿紫")
    assert done["summary"].endswith("（站了起来，转过来朝着阿紫）")
    hers, theirs = house.where[a["id"]], house.where[b["id"]]
    want = round(math.degrees(math.atan2(hers["at"][0] - theirs["at"][0], theirs["at"][1] - hers["at"][1]))) % 360
    assert hers["face"] == want


def test_what_cannot_be_done_is_said(home):
    db, house, life, a, b, c, model = home
    house.wander(a["id"], "stand", "living")
    house.wander(b["id"], "stand", bedroom(b["id"]))
    house.wander(c["id"], "stand", "kitchen")
    assert "（阿紫在别人的屋里，没过去）" in stay(life, a, "去找阿紫", to="阿紫")["summary"]
    assert house.where[a["id"]]["room"] == "living"
    assert "（想走到小樱那儿，可小樱不在家里）" in stay(life, a, "找小樱", to="小樱")["summary"]
    assert "（想转过来朝着小满，可小满不在这屋）" in stay(life, a, "看小满", face="小满")["summary"]
    before = dict(house.where[a["id"]])
    assert stay(life, a, "发呆")["summary"] == "发呆"  # nothing said of her body: she stays as she is
    assert house.where[a["id"]]["at"] == before["at"]


def test_what_goes_over_her_head_is_how_her_body_is(home):
    """Written before she was placed, and she could not always be placed so (lively.md, 116)."""
    db, house, life, a, b, c, model = home
    house.wander(a["id"], "stand", "kitchen")
    done = stay(life, a, "窝在沙发上发呆")
    assert done["summary"] == "窝在沙发上发呆（其实是站着）"
    assert house.where[a["id"]]["doing"] == "站着"
    sofa = next(s for s in house.free_seats("living", a["id"]) if "sofa" in s[0]["type"])
    house.wander(a["id"], "seat", *sofa)
    assert stay(life, a, "窝在沙发上发呆")["summary"] == "窝在沙发上发呆"
    assert house.where[a["id"]]["doing"] == "窝在沙发上发呆"
    assert stay(life, a, "站在窗边看雨")["summary"] == "站在窗边看雨（其实是在沙发那儿坐着）"
    assert stay(life, a, "坐着发呆，然后站起来")["summary"] == "坐着发呆，然后站起来"  # nothing clear to hold her to
    assert stay(life, a, "坐在床上歇着")["summary"] == "坐在床上歇着（其实是在沙发那儿坐着）"
    house.wander(a["id"], "stand", "kitchen")
    assert stay(life, a, "看橘团趴着睡")["summary"] == "看橘团趴着睡"  # the cat lies, not she


def test_naming_the_room_she_is_in_leaves_her_on_her_seat(home):
    db, house, life, a, b, c, model = home
    sofa = next(s for s in house.free_seats("living", a["id"]) if "sofa" in s[0]["type"])
    house.wander(a["id"], "seat", *sofa)
    life.ask.decides = {"action": "stay", "reason": "想", "doing": "发呆", "minutes": 20, "where": "living"}
    asyncio.run(life.run(members.get(db, a["id"])))
    assert house.where[a["id"]]["pose"] == "sit" and house.where[a["id"]]["piece"] == sofa[0]["id"]


def test_her_words_for_something_else_she_does_go_over_her_head_only_if_they_fit(home):
    db, house, life, a, b, c, model = home
    house.wander(a["id"], "stand", "living")
    life.ask.decides = {"action": "share", "reason": "想", "message": "今天的云好低", "doing": "躺在床上发消息",
                        "minutes": 20}  # fmt: skip

    async def go():
        done = await life.run(members.get(db, a["id"]))
        await life.chat.wait_idle()
        return done

    done = asyncio.run(go())
    assert done["status"] == "done" and house.where[a["id"]]["doing"] == done["summary"][:40]

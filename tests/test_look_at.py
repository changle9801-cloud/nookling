"""Going over to look at someone, and looking at herself (lively.md, 46)."""

import asyncio
import json
import math
import random
from pathlib import Path

import pytest

from nookling import budget, chat_prompts, connections, furniture, homeclock, ledger, members, owner, photos
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import CELL, House, bedroom
from nookling.life import LOOKS_PER_DAY, Life

NOW = 1_800_000_000.0


class Model:
    """Decides what the test says; given a picture, says what the test says she saw."""

    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.decides = {"action": "rest", "reason": "累了"}
        self.sees = {"noticed": "坐在书桌前，头发是深棕的", "share": "", "felt": "意外"}
        self.prompts, self.pictures, self.shots = [], [], []

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        if "凑近看了看" in prompt or "看了看自己现在的样子" in prompt or "转了转" in prompt:
            return json.dumps(self.sees, ensure_ascii=False)
        return "嗯"

    async def image(self, member, system, prompt, picture):
        assert Path(picture).is_file()
        if "现在想做什么" in prompt:  # deciding, she is shown the room she is in
            return json.dumps(self.decides, ensure_ascii=False)
        self.pictures.append(prompt)
        return json.dumps(self.sees, ensure_ascii=False)

    async def capture(self, data_dir, member_id, room_id, who=""):
        if who:  # the close ones: the rest are of the room she is in while she decides
            self.shots.append((member_id, room_id, who))
        self.rooms = [*getattr(self, "rooms", []), room_id]
        picture = Path(data_dir) / f"shot-{len(self.shots)}.png"
        picture.write_bytes(b"png")
        return picture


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
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock, capture=model.capture,
                ask_image=model.image)  # fmt: skip
    yield db, life, a, b, model
    db.close()


def decide(life, member, **decision):
    life.ask.decides = decision

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def memories(db, member):
    return [r["text"] for r in db.all("SELECT text FROM memories WHERE member = ? ORDER BY id", (member["id"],))]


def test_she_goes_over_to_someone_in_her_bedroom_and_the_picture_is_close_on_her(home):
    db, life, a, b, model = home
    house = life.house
    assert house.where[b["id"]]["room"] == bedroom(b["id"]) and house.where[a["id"]]["room"] != bedroom(b["id"])
    done = decide(life, a, action="look", reason="她说头发变了", who="阿紫")
    assert (done["status"], done["action"]) == ("done", "look")
    assert done["summary"] == "去阿紫的卧室看了看阿紫：坐在书桌前，头发是深棕的"
    assert house.where[a["id"]]["room"] == bedroom(b["id"])  # she walked in: whose room it is, is in it
    assert model.shots == [(a["id"], bedroom(b["id"]), b["id"])]
    (seen,) = model.pictures
    assert seen.startswith("你走到阿紫的卧室，凑近看了看阿紫。") and "[近景]" in seen and "镜头对着阿紫" in seen
    assert "图里的人形是此刻在这间屋里的家里人：你自己" in seen and "阿紫" in seen.split("图里的人形")[1]
    assert "家里人的样子是小林给换的打扮" in seen and "对不上" not in seen and "房间实景" not in seen
    assert "去阿紫的卧室看了看阿紫，看到：坐在书桌前，头发是深棕的" in memories(db, a)
    assert "大阪过来看了看你" in memories(db, b)  # it happened to her too
    assert life.looks_today(a["id"]) == 1  # one of the day's looks


def test_already_in_the_room_she_only_looks(home):
    db, life, a, b, model = home
    life.house.gather([a["id"], b["id"]])
    room = life.house.where[b["id"]]["room"]
    before = dict(life.house.where[a["id"]])
    done = decide(life, a, action="look", reason="看看她", who="阿紫")
    assert done["summary"].startswith("在") and "看了看阿紫" in done["summary"]
    assert {k: life.house.where[a["id"]][k] for k in ("room", "at")} == {k: before[k] for k in ("room", "at")}
    assert model.shots == [(a["id"], room, b["id"])] and "大阪凑近看了看你" in memories(db, b)


def test_she_looks_at_herself(home):
    db, life, a, b, model = home
    model.sees = {"noticed": "站在床边，头发比我以为的短", "share": "我头发原来这么短", "felt": ""}
    done = decide(life, a, action="look", reason="想看看自己", who="自己")
    assert done["summary"].startswith("看了看自己现在的样子：站在床边，头发比我以为的短")
    assert model.shots == [(a["id"], bedroom(a["id"]), a["id"])]
    (seen,) = model.pictures
    assert seen.startswith("你在自己的卧室，停下来看了看自己现在的样子。") and "镜头对着你自己，从正面看过去" in seen
    assert memories(db, b) == []  # nobody else was looked at


def test_someone_who_is_not_there_cannot_be_looked_at(home):
    db, life, a, b, model = home
    done = decide(life, a, action="look", reason="?", who="小樱")
    assert done["reason"] == "想去看看小樱，可家里没有叫这个的人、猫或东西"
    life.house.where[b["id"]]["pose"] = "out"
    assert decide(life, a, action="look", reason="?", who="阿紫")["reason"] == "想去看看阿紫，但她不在家"
    assert model.shots == []


def test_anothers_bedroom_without_her_in_it_is_not_photographed_and_nobody_waits(home):
    db, life, a, b, model = home
    life.house.where[a["id"]] = life.house.standing_spot(bedroom(b["id"]), a["id"])  # she is in there
    life.house.gather([b["id"]])  # and whose room it is has gone to the living room
    assert not life._may_see(a["id"], bedroom(b["id"])) and life._may_see(b["id"], bedroom(b["id"]))
    done = decide(life, a, action="look", reason="转转")
    assert done["status"] == "done" and getattr(model, "rooms", []) == [] and model.pictures == []
    assert any("转了转" in p and "[画面暂不可用]" in p for p in model.prompts)
    life.house.where[b["id"]] = life.house.standing_spot(bedroom(b["id"]), b["id"])  # she comes back: it is seen
    assert life._may_see(a["id"], bedroom(b["id"]))


def test_the_question_offers_it_and_the_chat_is_told_how(home):
    db, life, a, b, model = home
    decide(life, a, action="rest", reason="累了")
    asked = asyncio.run(life._context(members.get(db, a["id"]), members.all_(db), []))
    assert "who 写她的名字：你会走到她那儿凑近看" in asked and '"who": ""' in asked
    assert "[去看:名字]" in chat_prompts.CHAT_RULES and "不用只说「看不到」" in chat_prompts.CHAT_RULES


def test_said_in_the_chat_it_is_taken_out_of_her_words_and_she_goes(home):
    db, life, a, b, model = home
    assert chat_prompts.take_looks("我过去看看 [去看:阿紫]") == ("我过去看看", ["阿紫"])
    assert chat_prompts.take_looks("嗯 [去看：自己]") == ("嗯", ["自己"])
    assert chat_prompts.take_moves("好 [去看:阿紫]") == ("好 [去看:阿紫]", [])  # not a room to walk to
    assert chat_prompts.take_looks("去书房 [去:书房]") == ("去书房 [去:书房]", [])
    went = []
    life.chat.looks = lambda member, name: went.append((member["name"], name))

    async def says():
        return await life.chat._publish(members.get(db, a["id"]), "我过去看看\n[去看:阿紫]", members.all_(db))

    posted = asyncio.run(says())
    assert posted.text == "我过去看看" and went == [("大阪", "阿紫")]

    her = members.get(db, a["id"])
    done = asyncio.run(life.do(her, "look", trigger="在群里说要去看看阿紫", details={"who": "阿紫"}))
    assert (done["status"], done["action"], done["reason"]) == ("done", "look", "在群里说要去看看阿紫")
    assert done["summary"].startswith("去阿紫的卧室看了看阿紫") and len(model.shots) == 1
    assert model.prompts == [] and len(model.pictures) == 1  # no deciding: she had said so


def test_the_camera_is_asked_for_her_by_id_only(home):
    db, life, a, b, model = home
    with pytest.raises(photos.BadPhoto):
        asyncio.run(photos.capture(db.path.parent, a["id"], bedroom(a["id"]), who="x&room=other"))
    assert LOOKS_PER_DAY == 10


def towards(face):
    """The way an angle of the house looks, as a step in (x, z): degrees clockwise, as furniture is turned."""
    return -math.sin(math.radians(face)), math.cos(math.radians(face))


def test_standing_by_someone_she_faces_her_and_not_her_mirror_image(home):
    db, life, a, b, model = home
    room = bedroom(a["id"])
    here = life.house.standing_spot(room, a["id"])["at"]
    for dx, dz in ((3, 0), (-3, 0), (0, 3), (2, -2)):
        spot = life.house.standing_spot(room, a["id"], near=tuple(here), look=(here[0] + dx, here[1] + dz))
        fx, fz = towards(spot["face"])
        far = math.hypot(dx, dz)
        assert fx * dx / far + fz * dz / far > 0.99, (dx, dz, spot["face"])


def test_a_seat_faces_the_tv_whichever_way_the_room_is_turned(home):
    db, life, a, b, model = home
    house = life.house
    tv = next(p for p in house.pieces if p["type"] == "base/tv")
    kind, origin = house.all_kinds()[tv["type"]], house.room(tv["room"])["at"]
    tw, td = furniture.turned_size(kind["size"], tv["turn"])
    seen = set()
    for piece, use in house.free_seats(tv["room"], a["id"]):
        s = house.spots(piece)[use]
        fx, fz = towards(s["face"])
        for ahead, faces in ((2.0, True), (-2.0, False)):  # the TV two metres in front of the seat, then behind it
            cx, cz = s["x"] + fx * ahead, s["z"] + fz * ahead
            moved = {**tv, "at": [cx / CELL - origin[0] - tw / 2, cz / CELL - origin[1] - td / 2]}
            assert ((piece["id"], use) in {(p["id"], u) for p, u in house.facing_seats(moved, a["id"])}) is faces
        seen.add(s["face"] % 180)
    assert len(seen) > 1  # seats along both axes were tried: the mistake was only wrong across the room

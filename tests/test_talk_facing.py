"""Two about to talk do not stand back to back (lively.md, 86): the one who came over goes up to the other and turns
to her; the other turns to her too, unless she is busy with something (down by the cat: she keeps facing it) or
sitting."""

import math
import random

import pytest

from nookling import connections, members, owner
from nookling.db import Database
from nookling.house import House


def facing(w, at):
    return round(math.degrees(math.atan2(w["at"][0] - at[0], at[1] - w["at"][1]))) % 360


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "Grok", "connection_id": conn["id"]})
    b = members.add(db, {"name": "Codex", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    yield house, a["id"], b["id"]
    db.close()


def corners(house, rid):
    room = house.room(rid)
    x0, z0 = room["at"][0] * 0.5, room["at"][1] * 0.5
    wide, deep = room["size"][0] * 0.5, room["size"][1] * 0.5
    return (x0 + 0.4, z0 + 0.4), (x0 + wide - 0.4, z0 + deep - 0.4)


def test_far_apart_she_goes_over_and_both_turn_to_each_other(home):
    house, a, b = home
    near, far = corners(house, "living")
    house.wander(a, "stand", "living", near)
    house.wander(b, "stand", "living", far)
    assert math.dist(house.where[a]["at"], house.where[b]["at"]) > house.TALK_NEAR
    assert house.face_each_other(a, b)
    wa, wb = house.where[a], house.where[b]
    assert math.dist(wa["at"], wb["at"]) <= house.TALK_NEAR
    assert wa["face"] == facing(wa, wb["at"]) and wb["face"] == facing(wb, wa["at"])
    assert not house.face_each_other(a, b)  # already so


def test_one_busy_with_something_keeps_facing_it_and_the_other_turns_to_her(home):
    house, a, b = home
    near, far = corners(house, "living")
    house.wander(b, "stand", "living", far, "crouch", look=near)  # down by something, facing it
    before = dict(house.where[b])
    house.wander(a, "stand", "living", (far[0] - 1.0, far[1]))
    house.face_each_other(a, b)
    assert house.where[b]["face"] == before["face"] and house.where[b]["at"] == before["at"]
    assert house.where[a]["face"] == facing(house.where[a], house.where[b]["at"])


def test_sitting_she_keeps_her_seat_and_in_another_room_nothing_happens(home):
    house, a, b = home
    seat, use = house.free_seats("living")[0]
    house.wander(b, "seat", seat, use)
    sat = dict(house.where[b])
    house.wander(a, "stand", "living")
    house.face_each_other(a, b)
    assert house.where[b] == sat
    assert house.where[a]["face"] == facing(house.where[a], sat["at"])
    house.wander(a, "stand", "kitchen")
    assert not house.face_each_other(a, b)

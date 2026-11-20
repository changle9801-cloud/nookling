"""How long she has been where she is, and every move written down (lively.md, 49)."""

import random

import pytest

from nookling import house_now, members, owner
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import DECIDE


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def home(tmp_path):
    clock = Clock()
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    a = members.add(db, {"name": "大阪"})
    b = members.add(db, {"name": "阿紫"})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    return db, house, a, b, clock


def moves(db):
    return [(r["member"], r["from_room"], r["to_room"], r["why"]) for r in db.all("SELECT * FROM moves ORDER BY id")]


def desk(house, mid):
    return house.writing_places(mid)[0]


def test_a_move_from_room_to_room_is_written_down(home):
    db, house, a, b, clock = home
    mid = a["id"]
    assert moves(db) == []  # being put in her room when she joined is not a move
    clock.t += 600
    assert house.wander(mid, "stand", "living")
    assert moves(db) == [(mid, bedroom(mid), "living", "")]
    assert house.where[mid]["arrived"] == clock.t
    clock.t += 600
    assert house.wander(mid, "stand", "living")  # about the same room: not a move, and she came when she came
    assert house.where[mid]["arrived"] == clock.t - 600 and len(moves(db)) == 1
    clock.t += 600
    assert house.gather([b["id"]], "living", why="talk")
    assert moves(db)[-1] == (b["id"], bedroom(b["id"]), "living", "talk")  # what took her there, when it is known
    row = db.one("SELECT * FROM moves ORDER BY id DESC")
    assert row["at"] == clock.t and row["piece"] == house.where[b["id"]]["piece"]


def test_sitting_down_again_where_she_sat_is_the_same_sitting(home):
    db, house, a, b, clock = home
    mid = a["id"]
    piece = desk(house, mid)
    assert house.wander(mid, "seat", piece, 0)
    sat = clock.t
    clock.t += 3600
    assert house.wander(mid, "seat", piece, 0, "write")  # the diary has her sit down at the desk she is already at
    assert house.where[mid]["since"] == sat and house.been(mid) == (3600.0, 3600.0)
    clock.t += 600
    assert house.wander(mid, "stand", bedroom(mid))  # up from it: the room goes on, the seat does not
    room, seat = house.been(mid)
    assert room == 4200.0 and seat == 0.0
    assert moves(db) == []


def test_how_long_is_kept_through_a_restart(home):
    db, house, a, b, clock = home
    mid = a["id"]
    assert house.wander(mid, "seat", desk(house, mid), 0)
    clock.t += 7200
    again = House(db, now=clock, rng=random.Random(1))
    assert again.been(mid) == (7200.0, 7200.0)
    assert again.wander(mid, "stand", bedroom(mid))
    assert again.been(mid)[0] == 7200.0


def test_a_place_from_before_this_was_kept_counts_from_when_she_took_it(home):
    db, house, a, b, clock = home
    mid = a["id"]
    house.where[mid].pop("arrived")
    clock.t += 1800
    assert house.been(mid)[0] == 1800.0


def test_a_night_in_bed_is_not_hours_of_sitting_about(home):
    db, house, a, b, clock = home
    mid = a["id"]
    clock.t += 3600
    assert house.lie_down(mid)
    assert house.been(mid) == (0.0, 0.0)  # asleep
    clock.t += 8 * 3600
    house.send_home([mid])
    assert house.where[mid].get("why") is None and house.where[mid]["arrived"] == clock.t
    assert moves(db) == []  # she slept in her own room
    assert house.wander(mid, "stand", "living") and house.lie_down(mid)
    assert moves(db)[-1] == (mid, "living", bedroom(mid), "sleep")


def test_she_is_told_how_long_she_has_been_here(home):
    db, house, a, b, clock = home
    mid = a["id"]
    family = members.all_(db)
    assert house.wander(mid, "seat", desk(house, mid), 0)

    def told():
        seen = house_now.see(db, house, a, family, set(), now=clock.t)
        return next((line for line in seen.splitlines() if line.startswith("- 你在这间屋已经待了")), "")

    clock.t += house_now.HERE_LONG - 60
    assert told() == ""  # not worth saying yet
    clock.t += 3 * 3600
    assert told() == "- 你在这间屋已经待了 4 小时，一直在现在这个位置上。"
    assert house.wander(mid, "stand", bedroom(mid))
    assert told() == "- 你在这间屋已经待了 4 小时。"
    assert house.wander(mid, "seat", desk(house, mid), 0)
    clock.t += 3600
    assert told() == "- 你在这间屋已经待了 5 小时，在现在这个位置上 1 小时没挪过。"
    # Of the others she is told where they are, as before, not for how long.
    hers = house_now.see(db, house, b, family, set(), now=clock.t).splitlines()
    assert "已经待了" not in "".join(line for line in hers if "大阪" in line)
    assert house.wander(mid, "stand", "living")
    assert told() == ""


def test_how_long_in_words():
    said = {40: " 40 分钟", 75: " 1 小时", 130: " 2 小时", 11 * 60: " 11 小时", 15 * 60: "大半天", 50 * 60: " 2 天"}
    assert {m: house_now.lasted(m * 60) for m in said} == said


def test_staying_can_be_somewhere_else():
    stay = next(line for line in DECIDE.splitlines() if "- stay：" in line)
    assert "不一定在原地" in stay and "where 写那儿的编号" in stay

"""What the owner did with their things is said as it happened (lively.md, 18)."""

import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, environment, homeclock, members, memory, owner, owner_moves, storage
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import bedroom
from nookling.house_now import see
from nookling.scheduler import Scheduler

NOON = 1_800_000_000.0  # noon in the home: nobody is asleep


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def home(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    app = create_app(db, "123456", chat=Conversation(db))
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    return app.state.house, a, b, c, app


def one(house, kind, room):
    return next(p for p in house.pieces if p["type"] == f"base/{kind}" and p["room"] == room)


def told(db, house, member, now=None):
    return see(db, house, members.get(db, member["id"]), members.all_(db), set(), now=now)


def to_storage(c, house, piece):
    """As the page does it when the owner drags a piece across the house: through another room on the way."""
    for room in ("fun", "storage"):
        at = list(house.free_spot(piece["type"], [room])[1])
        assert c.put(f"/api/house/pieces/{piece['id']}", json={"room": room, "at": at}).status_code == 200


def test_her_bed_carried_to_the_storage_room_is_said_in_so_many_words(db):
    house, a, b, c, app = home(db)
    rid = bedroom(a["id"])
    bed = one(house, "bed", rid)
    assert "没有床" not in told(db, house, a) and owner_moves.standing(db, house) == []
    to_storage(c, house, bed)
    # One thing happened, from her room to the storage room: not each room it was dragged through.
    [moved] = owner_moves.standing(db, house)
    assert (moved["piece"], moved["whose"], moved["from"], moved["to"]) == (bed["id"], a["id"], rid, "storage")
    assert bed["taken_from"] == rid and bed["kept_for"] == "" and bed["owner"] == a["id"]
    # It is her turn at once, and that is what she is told: before the storage room's own news, before anything
    # she has been carrying about in her head.
    doing = app.state.doing
    clock = [NOON]
    sched = Scheduler(db, doing, present=lambda: True, now=lambda: clock[0], rng=random.Random(1))
    sched.next_at.update({a["id"]: NOON + 9000, b["id"]: NOON + 9000})
    memory.add(db, a["id"], "thread", "答应过要查洞里的鱼有没有眼睛", due=NOON - 10, now=NOON - 100)
    why = {m["name"]: w for m, w in sched.due()}
    assert why["大阪"] == "小林把你卧室的单人床搬到了储物间"
    assert why["阿紫"] == "小林往储物间放了单人床（从大阪的卧室搬来的），没说给谁，谁想要都可以去搬"
    # Whenever she thinks or talks it is the first thing said, with what her room now lacks and whose the bed is.
    hers = told(db, house, a)
    assert hers.startswith(
        "[小林动过的东西]（是真的，就发生在这个家里）\n- 1 分钟前，小林把你卧室的单人床搬到了储物间。"
    )
    assert "它还在那儿，想要回来可以自己去搬（fetch）。" in hers and "- 你的卧室现在没有床。" in hers
    assert "- 大阪的卧室：" in hers and "（没有床）" in hers
    assert f"- {bed['id']}：单人床，是你的，原来在你的卧室，小林搬过来的" in "\n".join(
        storage.told(house, a["id"], "小林")
    )
    theirs = told(db, house, b)
    assert "小林把大阪的卧室的单人床搬到了储物间。" in theirs and "你的卧室现在没有床" not in theirs
    assert "（没有床）" in next(line for line in theirs.splitlines() if line.startswith("- 大阪的卧室："))
    assert "（没有床）" not in next(line for line in theirs.splitlines() if line.startswith("- 阿紫的卧室："))
    assert f"- {bed['id']}：单人床，原来在大阪的卧室，小林搬过来的，没说给谁" in "\n".join(
        storage.told(house, b["id"], "小林")
    )
    # The list of changes says who made each: hers start with her name, the rest are the owner's.
    changes = hers[hers.index("[家里最近的变化]") :]
    assert "小林把单人床从大阪的卧室" in changes and "挪到储物间" in changes
    # A day later it is no longer news, though the room still has no bed; carried back, there is nothing to say.
    later = told(db, house, a, now=moved["at"] + owner_moves.NEWS + 60)
    assert "动过的东西" not in later and "- 你的卧室现在没有床。" in later
    storage.carry(house, bed["id"], a["id"], rid, {"against": "back"})
    assert owner_moves.standing(db, house) == [] and "taken_from" not in bed
    assert "没有床" not in told(db, house, a) and "动过的东西" not in told(db, house, a)


def test_put_back_or_taken_out_of_the_home_altogether(db):
    house, a, b, c, _ = home(db)
    rid = bedroom(a["id"])
    desk = one(house, "desk", rid)
    was = list(desk["at"])
    spot = list(house.free_spot("base/desk", ["study"])[1])
    assert c.put(f"/api/house/pieces/{desk['id']}", json={"room": "study", "at": spot}).status_code == 200
    assert "小林把你卧室的书桌搬到了书房。它现在还在那儿。" in told(db, house, a)
    assert c.put(f"/api/house/pieces/{desk['id']}", json={"room": rid, "at": was}).status_code == 200
    assert owner_moves.standing(db, house) == []  # back where it was: nothing happened that needs telling
    # Moved about inside her room, or a shared room's own furniture: not this (the second is in the changes).
    rug = one(house, "rug", rid)
    assert c.put(f"/api/house/pieces/{rug['id']}", json={"at": [1, 6]}).status_code == 200
    assert owner_moves.standing(db, house) == []
    sofa = one(house, "sofa", "living")
    spot = list(house.free_spot("base/sofa", ["fun"])[1])
    assert c.put(f"/api/house/pieces/{sofa['id']}", json={"room": "fun", "at": spot}).status_code == 200
    assert [e["whose"] for e in owner_moves.standing(db, house)] == [""] and "动过的东西" not in told(db, house, a)
    # Out of the home: she is told that too, and so is everyone.
    assert c.delete(f"/api/house/pieces/{rug['id']}").status_code == 200
    assert "小林把你卧室的小地毯搬走了，家里没有它了。" in told(db, house, a)
    assert "小林把大阪的卧室的小地毯搬走了，家里没有它了。" in told(db, house, b)
    last = db.one("SELECT max(at) AS at FROM activities WHERE member = ?", (a["id"],))["at"] or 0
    assert owner_moves.turn(db, house, a["id"], last, "小林") == "小林把你卧室的小地毯搬走了，家里没有它了"
    assert owner_moves.turn(db, house, b["id"], last, "小林") == ""  # not hers


def test_a_bed_moved_before_any_of_this_was_kept_is_still_told(db):
    house, a, b, _, _ = home(db)
    rid = bedroom(a["id"])
    bed = one(house, "bed", rid)
    # As the home it happened in was left: in the storage room, hers, with no record of how it got there.
    storage.by_owner(house, house.edit_piece, bed["id"], {"room": "storage", "at": [6, 3]})
    bed.pop("taken_from")
    house.save()
    db.execute("DELETE FROM home WHERE key = ?", (owner_moves.KEY,))
    [moved] = owner_moves.standing(db, house)
    assert (moved["whose"], moved["from"], moved["to"], moved["at"]) == (a["id"], rid, "storage", bed["stocked"])
    assert "小林把你卧室的单人床搬到了储物间。" in told(db, house, a)
    assert f"- {bed['id']}：单人床，是你的，小林搬过来的" in "\n".join(storage.told(house, a["id"], "小林"))
    assert f"- {bed['id']}：单人床，原来是大阪的，小林搬过来的，没说给谁" in "\n".join(
        storage.told(house, b["id"], "小林")
    )


def test_what_she_noted_about_a_room_is_from_before_once_the_thing_is_gone(db):
    house, a, _, _, _ = home(db)
    rid = bedroom(a["id"])
    me = members.get(db, a["id"])
    house.wander(a["id"], "stand", rid)
    environment.remember_observation(
        db,
        house,
        me,
        rid,
        noticed="地毯离床有点远，床头柜上的灯够亮",
        want="把地毯往床尾那头再铺开一点",
        why="下床就能踩到",
    )
    said = environment.context(db, house, me)
    assert "地毯离床有点远" in said and "已经没有" not in said
    assert environment.gone_since(house, rid, "把落地灯挪到床头，沙发就不要了") == ["沙发"]  # never had one
    bed = one(house, "bed", rid)
    house.remove(bed["id"])
    assert environment.gone_since(house, rid, "地毯离床有点远") == ["床"]
    assert environment.gone_since(house, rid, "床头柜上的灯够亮") == []  # a nightstand is not a bed
    said = environment.context(db, house, me)
    # The room is not as she last saw it, and what it lost is named; her notes are marked as from before.
    assert "布置或里面的东西和上次留意时有了变化：少了单人床。" in said
    assert "（是当时的印象，变化后要重新看。现在这屋里已经没有床了，这是床还在时的印象。）" in said
    assert "没做成不能说成做过。现在这屋里已经没有床了，这是床还在时的想法。" in said
    # ... each time she thinks, until she drops the idea or the bed is back; not only when she walks in.
    assert "这是床还在时的想法。" in environment.context(db, house, me)
    state = json.loads(db.one("SELECT value FROM home WHERE key = ?", (environment.KEY + a["id"],))["value"])
    assert bed["id"] in state["rooms"][rid]["had"]  # what stood there when she looked, to tell what has gone since

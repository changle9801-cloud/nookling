"""Small things she leaves about the home (lively.md, 16)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import belongings, connections, environment, homeclock, members, owner, redecorate, traces
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.house_now import see
from nookling.life import Life


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def home(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"], "color": "#ff8a3d"})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"], "color": "#5b8def"})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    return house, a, b


def one(house, kind, room):
    return next(p for p in house.pieces if p["type"] == f"base/{kind}" and p["room"] == room)


def living(db, house, said, told=None):
    """A life where she answers each time she stops to think with the next of ``said``."""
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return json.dumps(said.pop(0) if "现在想做什么" in prompt else {}, ensure_ascii=False)

    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=(told if told is not None else []).append)
    return doing, prompts


def test_only_some_furniture_has_a_top_to_put_things_on(db):
    house, a, b = home(db)
    desk, bed = one(house, "desk", bedroom(a["id"])), one(house, "bed", bedroom(a["id"]))
    assert len(belongings.tops(house, desk)["slots"]) == 4 and len(belongings.tops(house, bed)["slots"]) == 2
    assert belongings.tops(house, one(house, "sofa", "living")) is None  # for sitting on
    assert belongings.tops(house, one(house, "computer", "living")) is None  # full of its own things already
    assert belongings.tops(house, one(house, "frame", "living")) is None  # on the wall
    tv = one(house, "tv", "fun")
    assert belongings.tops(house, tv) and belongings.tops(house, {**tv, "wall": "back"}) is None
    # She is told where, by the marks she writes: her own room and the shared ones, never someone else's bedroom.
    said = belongings.places(db, house, a["id"])
    table = one(house, "coffee-table", "living")
    assert said.startswith("[能放小东西的地方] ") and f"客厅：茶几 [{table['id']}]" in said
    assert f"自己的卧室：单人床 [{bed['id']}]、书桌 [{desk['id']}]" in said
    assert one(house, "desk", bedroom(b["id"]))["id"] not in said and "书房" not in said


def test_what_it_is_drawn_as_and_in_whose_colour(db):
    _, a, _ = home(db)
    assert belongings.form_of("书", "随便什么") == "book" and belongings.form_of("cup", "x") == "cup"
    assert belongings.form_of("", "喝了一半的水") == "cup" and belongings.form_of("", "给阿紫的字条") == "paper"
    assert belongings.form_of("", "翻旧的笔记本") == "book" and belongings.form_of("没有这种", "一团毛线") == "box"
    assert belongings.color_of(db, a["id"]) == "#ff8a3d"  # hers, unless she says
    assert (
        belongings.color_of(db, a["id"], "蓝色的") == "#64b5f6"
        and belongings.color_of(db, a["id"], "#ABCDEF") == "#abcdef"
    )
    assert belongings.color_of(db, "m-nobody") == belongings.PLAIN


def test_she_leaves_a_book_where_she_was_reading_and_the_others_see_it(db):
    house, a, b = home(db)
    sofa, table = one(house, "sofa", "living"), one(house, "coffee-table", "living")
    before = environment.fingerprint(db, house, "living", now=10.0)
    told = []
    put = {"what": "看到一半的《城与城》", "form": "书", "on": table["id"]}
    doing, prompts = living(
        db, house, [{"action": "stay", "where": sofa["id"], "doing": "窝在沙发上翻书", "minutes": 20, "put": put}], told
    )
    done = asyncio.run(doing.run(members.get(db, a["id"])))
    assert done["status"] == "done"
    assert done["summary"] == "窝在沙发上翻书，把「看到一半的《城与城》」留在了客厅的茶几上"
    # She was offered it, in her own words to answer with, and told where things can go.
    assert "- put：这回做的事要是真留下了一样小东西" in prompts[0] and "找小林要" in prompts[0]
    assert "[能放小东西的地方]" in prompts[0] and '"put": {"what": "", "form": "", "on": ""}, "take": 0' in prompts[0]
    assert "- take：" not in prompts[0]  # nothing of hers to take away yet
    [book] = belongings.there(db, house)
    assert (book["member"], book["piece"], book["slot"], book["form"], book["color"]) == (
        a["id"], table["id"], 0, "book", "#ff8a3d",
    )  # fmt: skip
    assert book["source"] == f"activity:{done['id']}"
    assert {"type": "left"} in told
    # The page draws it on that piece; the room is not the room it was, so whoever stops there next gets a new picture.
    assert belongings.view(db, house) == {
        table["id"]: [
            {"id": book["id"], "what": "看到一半的《城与城》", "form": "book", "color": "#ff8a3d", "slot": 0,
             "member": a["id"], "name": "大阪", "at": book["at"]}
        ]
    }  # fmt: skip
    assert environment.fingerprint(db, house, "living", now=10.0) != before
    assert environment.fingerprint(db, house, "kitchen", now=10.0) == environment.fingerprint(
        db, House(db), "kitchen", now=10.0
    )
    # Everyone is told what lies about, whose it is and since when; only she has the number to take it away by.
    family = members.all_(db)
    hers = see(db, house, members.get(db, a["id"]), family, set(), now=book["at"] + 7200)
    theirs = see(db, house, members.get(db, b["id"]), family, set(), now=book["at"] + 7200)
    assert f"- 客厅的茶几上：你的「看到一半的《城与城》」（书，2 小时前留的） [{book['id']}]" in hers
    assert (
        "- 客厅的茶几上：大阪的「看到一半的《城与城》」（书，2 小时前留的）" in theirs
        and f"[{book['id']}]" not in theirs
    )
    # Whoever walks into the room comes across it once; in a list of the room's furniture it is on the table.
    names = {m["id"]: m["name"] for m in family}
    assert "把「看到一半的《城与城》」留在了客厅的茶几上" in "\n".join(traces.come_into(db, b["id"], "living", names))
    assert traces.come_into(db, b["id"], "living", names) == []
    assert f"- {table['id']}：茶几" in "\n".join(redecorate.describe(house, "living"))
    assert "，上面放着大阪的「看到一半的《城与城》」" in "\n".join(redecorate.describe(house, "living"))


def test_put_down_on_the_nearest_top_of_the_room_she_is_in(db):
    house, a, b = home(db)
    mid = a["id"]
    desk, bed = one(house, "desk", bedroom(mid)), one(house, "bed", bedroom(mid))
    # No piece named, or one in another room: the nearest top that has room, here.
    house.wander(mid, "seat", bed, 0)
    assert belongings.leave(db, house, mid, "抱枕")["on"]["id"] == bed["id"]
    house.wander(mid, "seat", desk, 0)
    there = belongings.leave(db, house, mid, "  写了一半\n的信  ", on=one(house, "coffee-table", "living")["id"])
    assert (there["on"]["id"], there["what"], there["form"], there["slot"]) == (desk["id"], "写了一半 的信", "paper", 0)
    assert belongings.leave(db, house, mid, "水杯", on=desk["id"])["slot"] == 1
    # Nothing to say, a room without a top, not at home: not left, and she is told why.
    with pytest.raises(belongings.Refused, match="没说留下的是什么"):
        belongings.leave(db, house, mid, "  ")
    house.wander(mid, "stand", "study")
    with pytest.raises(belongings.Refused, match="书房里没有能放小东西的地方了"):
        belongings.leave(db, house, mid, "便签")
    house.where[b["id"]] = {"room": None, "pose": "out", "since": 0}
    with pytest.raises(belongings.Refused, match="不在能放东西的屋里"):
        belongings.leave(db, house, b["id"], "便签")
    assert len(belongings.there(db, house)) == 3


def test_a_top_fills_up_and_so_do_her_five(db):
    house, a, b = home(db)
    mid = a["id"]
    house.wander(mid, "stand", "living")
    table = one(house, "coffee-table", "living")
    assert [belongings.leave(db, house, mid, f"书{i}")["slot"] for i in range(2)] == [0, 1]
    assert table["id"] not in belongings.places(db, house, mid)  # full: no longer somewhere to put things
    with pytest.raises(belongings.Refused, match="客厅里没有能放小东西的地方了"):
        belongings.leave(db, house, mid, "第三本")
    house.wander(mid, "stand", "kitchen")
    for i in range(3):
        belongings.leave(db, house, mid, f"杯子{i}")
    with pytest.raises(belongings.Refused, match="已经有 5 样了"):
        belongings.leave(db, house, mid, "第六样")
    menu = belongings.menu(db, house, mid, "小林")
    assert "- put：你留在家里的小东西已经有 5 样了，想再留得先收走一样。" in menu and "- take：" in menu
    # Her five are hers alone: someone else still can.
    house.wander(b["id"], "stand", "kitchen")
    assert belongings.leave(db, house, b["id"], "便当盒")["form"] == "box"


def test_she_takes_her_own_away_and_nobody_elses(db):
    house, a, b = home(db)
    house.wander(a["id"], "stand", "living")
    house.wander(b["id"], "stand", "living")
    mine = belongings.leave(db, house, a["id"], "看到一半的书", now=100.0)
    hers = belongings.leave(db, house, b["id"], "喝完的杯子", now=100.0)
    told = []
    doing, prompts = living(
        db,
        house,
        [{"action": "stay", "doing": "收拾茶几", "take": hers["id"]}, {"action": "stay", "take": mine["id"]}],
        told,
    )
    left = asyncio.run(doing.run(members.get(db, a["id"])))
    assert left["summary"] == "收拾茶几" and len(belongings.there(db, house)) == 2 and told.count({"type": "left"}) == 0
    assert "- take：想收走自己之前留下的哪样小东西" in prompts[0]
    done = asyncio.run(doing.run(members.get(db, a["id"])))
    assert done["summary"] == "待着，收走了客厅的茶几上的「看到一半的书」"
    assert [t["id"] for t in belongings.there(db, house)] == [hers["id"]] and told.count({"type": "left"}) == 1
    gone = db.one("SELECT gone, gone_by FROM belongings WHERE id = ?", (mine["id"],))
    assert gone["gone"] and gone["gone_by"] == a["id"]  # the home still knows it was there
    assert belongings.take(db, house, a["id"], "不是编号") is None and belongings.take(db, house, a["id"], None) is None
    # The spot it lay on is free again.
    assert belongings.leave(db, house, a["id"], "新的一本")["slot"] == 0


def test_a_thing_goes_with_the_furniture_it_is_on(db):
    house, a, _ = home(db)
    house.wander(a["id"], "stand", "living")
    table = one(house, "coffee-table", "living")
    book = belongings.leave(db, house, a["id"], "看到一半的书")
    house.edit("搬走了茶几", house.remove, table["id"])
    assert belongings.there(db, house) == [] and belongings.view(db, house) == {}
    assert belongings.told(db, house, a["id"], {}) == []
    house.undo()  # and back with it
    assert [t["id"] for t in belongings.there(db, house)] == [book["id"]]
    house.move(table["id"], room="kitchen", at=list(house.free_spot("base/coffee-table", ["kitchen"])[1]))
    assert "厨房的茶几上：你的「看到一半的书」" in "\n".join(belongings.told(db, house, a["id"], {}))


def test_the_page_gets_them_with_the_house_and_the_owner_can_clear_one_away(db):
    house, a, _ = home(db)
    app = create_app(db, "123456", chat=Conversation(db))
    house = app.state.house
    house.wander(a["id"], "stand", "living")
    book = belongings.leave(db, house, a["id"], "看到一半的书")
    table = one(house, "coffee-table", "living")
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.get("/api/house").status_code == 401  # like the rest of the house, only for whoever is signed in
    c.post("/api/login", json={"password": "a long password"})
    seen = c.get("/api/house").json()
    assert [t["what"] for t in seen["left"][table["id"]]] == ["看到一半的书"]
    tops = seen["kinds"]["base/coffee-table"]["tops"]
    assert tops["y"] == 0.36 and len(tops["slots"]) == 2 and seen["kinds"]["base/sofa"]["tops"] is None
    assert c.delete(f"/api/house/left/{book['id']}").json() == {"left": {}}
    assert c.delete(f"/api/house/left/{book['id']}").status_code == 404
    assert db.one("SELECT gone_by FROM belongings WHERE id = ?", (book["id"],))["gone_by"] == "owner"

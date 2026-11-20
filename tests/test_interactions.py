"""What furniture lets someone do (models.md, 3 and 4): categories, interactions, worked-out positions, and the
life layer finding furniture by them."""


import pytest
from fastapi.testclient import TestClient
from test_ambient import db, setup  # noqa: F401 - db is the fixture

from nookling import catalog, house_now, interactions
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House


def test_every_kind_has_a_category_and_only_what_it_supports():
    for kid, kind in catalog.KINDS.items():
        assert kind["category"] in interactions.CATEGORIES, kid
        assert set(kind["interactions"]) <= set(interactions.supported(kind["category"])), kid
    k = catalog.KINDS
    assert (k["base/sofa"]["interactions"], k["base/bed"]["interactions"]) == (["sit", "call"], ["sit", "lie"])
    assert k["base/computer"]["interactions"] == ["sit", "play"] and k["base/tv"]["interactions"] == ["watch"]
    assert k["base/fridge"]["interactions"] == ["use"] and k["base/coffee-table"]["interactions"] == []
    assert "lie" not in interactions.supported("seat") and "sit" in interactions.supported("sofa")


def test_positions_are_worked_out_for_a_kind_without_them():
    sofa = {"size": [6, 2], "category": "sofa"}  # 3 m wide
    seats = interactions.auto_uses(sofa, "sit")
    assert len(seats) == 5 and all(s["face"] == 0 for s in seats)
    assert [s["at"][0] for s in seats] == [0.6, 1.8, 3.0, 4.2, 5.4]
    assert interactions.auto_uses({"size": [1, 1], "category": "seat"}, "sit") == [
        {"pose": "sit", "at": [0.5, 0.45], "face": 0}
    ]
    assert len(interactions.auto_uses({"size": [4, 4], "category": "bed"}, "lie")) == 2  # 2 m wide: two side by side
    assert interactions.auto_uses(sofa, "lie")[0]["face"] == 90  # along the sofa
    assert interactions.auto_uses({"size": [3, 2], "category": "sofa"}, "lie") == []  # 1.5 m: too short


def test_turning_off_sitting_on_the_sofa_gets_her_up(db):  # noqa: F811
    house, family, (a, _) = setup(db)
    sofa = next(p for p in house.pieces if p["type"] == "base/sofa")
    assert house.wander(a["id"], "seat", sofa, 0)
    house.set_interactions("base/sofa", ["call"])  # calling still needs its seats
    assert house.where[a["id"]]["piece"] == sofa["id"]
    house.set_interactions("base/sofa", [])
    assert house.where[a["id"]].get("piece") != sofa["id"]
    assert all(p["type"] != "base/sofa" for p, _ in house.free_seats("living"))
    again = House(db)  # kept with the house
    assert again.all_kinds()["base/sofa"]["interactions"] == [] and catalog.KINDS["base/sofa"]["interactions"] == [
        "sit",
        "call",
    ]
    with pytest.raises(interactions.BadInteraction, match="座椅不能躺"):
        house.set_interactions("base/chair", ["lie"])
    with pytest.raises(PlacementError):
        house.set_interactions("base/nothing", ["sit"])


def test_a_new_kind_ticked_for_sitting_gets_sat_on(db):  # noqa: F811
    house, family, (a, _) = setup(db)
    bench = {
        **catalog.KINDS["base/coffee-table"],
        "id": "own/bench",
        "name": "长凳",
        "category": "seat",
        "uses": [],
        "interactions": [],
    }
    house.kinds["own/bench"] = bench
    house.pieces = [p for p in house.pieces if p["room"] != "fun"]  # an empty room, but for the bench
    house.place({"type": "own/bench", "room": "fun", "at": [8, 5]})
    bench_on = lambda: any(m and m["type"] == "own/bench" for m in house_now.places(house, a["id"])[1].values())  # noqa: E731
    assert not bench_on()  # nothing to do on it yet
    house.set_interactions("own/bench", ["sit"])
    assert [u["pose"] for u in house.all_kinds()["own/bench"]["uses"]] == ["sit"] * 3  # 2 m: three people
    assert bench_on()


def test_the_fridge_is_for_standing_at_and_is_somewhere_she_can_go(db):  # noqa: F811
    house, family, (a, _) = setup(db)
    words, marks = house_now.places(house, a["id"])
    fridge = next(m for m in marks.values() if m and m["type"] == "base/fridge")
    assert f"[{fridge['id']}]" in words and "[living]" in words and f"bed-{a['id']}" in marks
    assert not any(k.startswith("bed-") and k != f"bed-{a['id']}" for k in marks)  # not someone else's room



def test_the_page_lists_them_and_changes_them(tmp_path):
    from nookling import owner

    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    c = TestClient(create_app(d, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    view = c.get("/api/interactions").json()
    assert view["interactions"]["lie"]["name"] == "躺" and view["categories"]["sofa"] == "沙发"
    sofa = next(k for k in view["kinds"] if k["id"] == "base/sofa")
    assert sofa["can"] == ["sit", "lie", "call", "write"] and sofa["interactions"] == ["sit", "call"]
    after = c.put("/api/kinds/interactions", json={"kind": "base/sofa", "interactions": ["sit", "lie"]}).json()
    sofa = next(k for k in after["kinds"] if k["id"] == "base/sofa")
    assert sofa["interactions"] == ["sit", "lie"] and [u["pose"] for u in sofa["uses"]] == ["sit", "sit", "lie"]
    assert c.put("/api/kinds/interactions", json={"kind": "base/chair", "interactions": ["lie"]}).status_code == 400
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "改了「沙发」能做什么"
    d.close()


def test_the_tv_is_watched_from_a_seat_facing_it(tmp_path):
    from nookling import members, owner
    from nookling.db import Database
    from nookling.house import House

    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    a = members.add(d, {"name": "大阪"})
    b = members.add(d, {"name": "阿紫"})
    house = House(d)
    house.ensure(members.all_(d))
    tv = next(p for p in house.pieces if p["type"] == "base/tv")
    facing = house.facing_seats(tv)
    assert facing and all(p["room"] == tv["room"] for p, _ in facing)
    assert facing[0][0]["type"] == "base/sofa"  # across from it, not the armchair at its side
    assert house.watch(a["id"], tv)
    w = house.where[a["id"]]
    assert (w["piece"], w["pose"], w["does"]) == (facing[0][0]["id"], "sit", "watch")
    assert house.describe(a["id"]).endswith("在看电视")
    for p, use in house.facing_seats(tv, b["id"]):  # every seat facing it taken: she stands in front
        house.where[f"m-x{p['id']}{use}"] = house._seat(p, use)
    assert house.watch(b["id"], tv) and house.where[b["id"]]["pose"] == "stand"
    d.close()

"""Small furniture on a table: a football on the coffee table, a pot on the counter (lively.md, 60)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import owner
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import small

WEB = Path(nookling.__file__).parent / "web"


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    c.house = app.state.house
    yield c
    db.close()


def table(c, kind="base/coffee-table"):
    """A table of this kind standing in the living room (the first free place), and the cells of its top."""
    piece = c.house.put(kind, "living")
    w, d = c.house.all_kinds()[kind]["size"]
    x, z = piece["at"]
    return piece, [(x + i, z + j) for i in range(w) for j in range(d)]


def test_what_is_small_enough():
    from nookling.catalog import KINDS

    assert small(KINDS["base/soccer-ball"]) and small(KINDS["base/book-pile"])
    assert not small(KINDS["base/stool"])  # to sit on
    assert not small(KINDS["base/sofa"])


def test_a_football_goes_on_the_coffee_table_and_nowhere_odd(home):
    host, top = table(home)
    put = {"type": "base/soccer-ball", "room": "living", "at": list(top[0]), "turn": 0, "on": host["id"]}
    ball = home.post("/api/house/pieces", json=put)
    assert ball.status_code == 200, ball.text
    assert ball.json()["on"] == host["id"]
    # Not twice on one spot, not hanging off the edge, nothing big, nothing on the sofa.
    assert home.post("/api/house/pieces", json=put).status_code == 400
    x, z = top[0]
    off = home.post("/api/house/pieces", json={**put, "at": [x - 1, z]})
    assert off.status_code == 400 and "别伸出去" in off.json()["detail"]
    big = home.post("/api/house/pieces", json={**put, "type": "base/stool", "at": list(top[1])})
    assert big.status_code == 400 and "太大了" in big.json()["detail"]
    sofa = home.house.put("base/sofa", "living")
    on_sofa = home.post("/api/house/pieces", json={**put, "at": sofa["at"], "on": sofa["id"]})
    assert on_sofa.status_code == 400 and "放不了东西" in on_sofa.json()["detail"]
    # It takes no floor: something can still be put where it would have been, were it on the floor.
    assert home.house.house_cells(ball.json()) == set()


def test_what_is_on_a_table_goes_with_it(home):
    host, top = table(home)
    ball = home.post("/api/house/pieces", json={"type": "base/soccer-ball", "room": "living", "at": list(top[0]),
                                                 "turn": 0, "on": host["id"]}).json()  # fmt: skip
    # Moved: it goes along. Turned: it stays on it. Hung on a wall: not while something is on it.
    spots = ([x, z] for z in range(12) for x in range(18))
    moved = next(
        r for r in (home.put(f"/api/house/pieces/{host['id']}", json={"at": s}) for s in spots) if r.status_code == 200
    )
    after = moved.json()["at"]
    now = home.house.piece(ball["id"])
    assert now["at"] == [after[0] + top[0][0] - host["at"][0], after[1] + top[0][1] - host["at"][1]]
    # Taken off: back on the floor, beside it.
    floor = next(
        r
        for r in (
            home.put(f"/api/house/pieces/{ball['id']}", json={"at": [x, z], "on": None})
            for z in range(12)
            for x in range(18)
        )
        if r.status_code == 200
    )
    assert "on" not in floor.json()
    # On again, then the table goes: so does what is on it.
    t_cells = [(after[0] + i, after[1] + j) for i in range(4) for j in range(3)]
    home.put(f"/api/house/pieces/{ball['id']}", json={"at": list(t_cells[0]), "on": host["id"]})
    assert home.house.piece(ball["id"])["on"] == host["id"]
    home.delete(f"/api/house/pieces/{host['id']}")
    assert all(p["id"] != ball["id"] for p in home.get("/api/house").json()["pieces"])


def test_the_page_puts_small_things_on_tables_and_draws_them_there():
    panel = (WEB / "arrange.js").read_text(encoding="utf-8")
    assert "function hostUnder(kind, room, at, turn, data, self = null)" in panel
    assert "...(host ? { on: host.id } : {})" in panel and "on: host ? host.id : null" in panel
    assert "if (p.on) {" in panel and "o.wall || o.on || !ok?.blocks" in panel
    view = (WEB / "house3d.js").read_text(encoding="utf-8")
    assert "surfaceOf(pieceId, x, z)" in view and "restOnTops()" in view and "holder.userData.on = p.on" in view
    for lang in ("zh", "en"):
        assert json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["arrange.a_off_b"]


def test_it_is_told_as_on_the_table_and_comes_off_when_put_elsewhere(home):
    host, top = table(home)
    put = {"type": "base/book-pile", "room": "living", "at": list(top[0]), "turn": 0, "on": host["id"]}
    books = home.post("/api/house/pieces", json=put).json()
    assert home.get("/api/house/history").json()["changes"][0]["what"] == "在客厅添了一摞书「放在茶几上」"
    # One of the family puts it down somewhere else (no word about what it stands on): it is off the table.
    spots = ([x, z] for z in range(12) for x in range(18))
    for spot in spots:
        try:
            moved = home.house.move(books["id"], at=spot, turn=0)
        except Exception:  # noqa: BLE001 - taken, or in a doorway: the next one
            continue
        if "on" not in moved:
            break
    assert "on" not in home.house.piece(books["id"])

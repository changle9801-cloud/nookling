"""布置's rooms page: areas picked as cards and drawn; what is picked shown alone (lively.md, 56)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import owner
from nookling.app import create_app
from nookling.db import Database

WEB = Path(nookling.__file__).parent / "web"


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    yield c
    db.close()


def test_a_hallway_is_drawn_where_the_owner_drags_it(client):
    """What the 走廊 card sends: a hallway of the size and place dragged, beside the house."""
    rooms = client.get("/api/house").json()["rooms"]
    right = max(r["at"][0] + r["size"][0] for r in rooms if r.get("at") and r.get("level", 0) == 0)
    hall = next(r for r in rooms if r.get("at") and r["kind"] == "room" and r["at"][0] + r["size"][0] == right)
    body = {"kind": "hall", "size": [3, 6], "at": [right, hall["at"][1]], "level": 0}
    made = client.post("/api/house/rooms", json=body)
    assert made.status_code == 200, made.text
    got = made.json()
    assert (got["kind"], got["name"], got["size"], got["at"]) == ("hall", "走廊", [3, 6], [right, hall["at"][1]])
    assert client.get("/api/house/history").json()["changes"][0]["what"] == "加了一段走廊"


def test_the_rooms_page_is_cards_and_what_is_picked_is_shown_alone():
    page = (WEB / "arrange.js").read_text(encoding="utf-8")
    # Cards with a picture, each starting a drawing of its kind; no name box, no preset sizes.
    assert "AREA_PICS" in page and 'class: "arr-area-card"' in page
    assert 'const DRAWS = { room: "", hall: "hall", garden: "garden" }' in page
    assert '{ kind: "hall", size: [w, deep], at: [x, z], level: view.level }' in page
    assert "new_room_s_name" not in page and "SIZES" not in page and "add_a_hallway" not in page
    # Picked: the panel is about it alone, with a way out; the pages come back when it is let go.
    assert "...(focus ? [focus] : [tabs" in page and 'class: "arr-unpick"' in page
    # A right click that does not move lets go (a right drag still moves the camera); Esc too; Delete removes.
    assert "e.button === 2) { rightAt" in page and "<= 6" in page and "unpick();" in page
    assert 'picked.kind === "room" && e.key === "Delete"' in page and "removeRoom(" in page and "removeDoor(" in page
    for lang in ("zh", "en"):
        words = json.loads((WEB / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        for key in ("arrange.area_room", "arrange.area_hall", "arrange.area_garden", "arrange.keys_picked",
                    "arrange.drawing_a_hall", "arrange.press_and_drag_hall", "arrange.unpick"):  # fmt: skip
            assert words[key], (lang, key)
        assert "arrange.add_a_hallway" not in words and "arrange.small_5_5_m" not in words

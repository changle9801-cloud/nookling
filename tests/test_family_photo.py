"""A picture of the family together: called over, in a row, taken from in front, hung in a frame (lively.md, 52)."""

import asyncio
import json
import random
from pathlib import Path

import pytest
from PIL import Image

from nookling import connections, furniture, homeclock, members, memory, owner, photos, plugins, things
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import CELL, House, bedroom
from nookling.life import Life
from nookling.plugins import frames

NAMES = ("大阪", "阿紫", "小圆", "阿青")


class Home:
    def __init__(self, db, names=NAMES):
        self.db = db
        conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
        self.all = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in names]
        plugins.switch(db, "frames", True)
        self.house = House(db, rng=random.Random(1))
        self.house.ensure(members.all_(db))
        things.sync(db, self.house)
        self.next, self.shots, self.told, self.fails = {}, [], [], False
        self.life = Life(
            db,
            self.house,
            Conversation(db, ask=self.ask),
            ask=self.ask,
            capture=self.capture,
            ask_image=self.ask_image,
            tell=self.told.append,
        )

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)

    async def ask(self, member, system, prompt):
        if "今天刚开始" in prompt:
            return json.dumps({"plan": []})
        if "现在想做什么" in prompt:
            self.menu = prompt
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        return "{}"

    async def capture(self, data_dir, member_id, room, who=""):
        if who:
            self.shots.append((member_id, room, who, json.loads(json.dumps(self.house.where))))
            if self.fails:
                raise photos.BadPhoto("拍照浏览器提前退出了")
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-shot-{random.random()}.png"
        Image.new("RGB", (32, 24), (200, 120, 60)).save(shot, "PNG")
        return shot

    def run(self, member, **decision):
        self.next[member["name"]] = decision
        return asyncio.run(self.life.run(members.get(self.db, member["id"])))

    def frame(self, room):
        return next(t for t in things.all_(self.db) if t["kind"] == "picture" and t["room"] == room)

    def remembers(self, member):
        return [m["text"] for m in memory.visible(self.db, member["id"])]


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setattr(frames, "POSE_SECONDS", 0)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    yield Home(db)
    db.close()


def blocked(house, rid):
    room, kinds = house.room(rid), house.all_kinds()
    cells = furniture.door_cells(room)
    for p in house.pieces:
        if p["room"] == rid and kinds.get(p["type"], {}).get("blocks"):
            cells |= furniture.footprint(p, kinds[p["type"]])
    return cells


def cells_of(house, rid, ids):
    room = house.room(rid)
    return [
        (int(house.where[m]["at"][0] / CELL) - room["at"][0], int(house.where[m]["at"][1] / CELL) - room["at"][1])
        for m in ids
    ]


def test_they_stand_in_a_row_all_facing_the_same_way(h):
    ids = [m["id"] for m in h.all]
    got = h.house.line_up(ids, "living")
    places = [h.house.where[m] for m in ids]
    assert got == {"face": places[0]["face"]} and got["face"] in (0, 90, 180, 270)
    assert all((w["room"], w["pose"], w["piece"], w["why"]) == ("living", "stand", None, "activity") for w in places)
    assert len({w["face"] for w in places}) == 1
    cells = cells_of(h.house, "living", ids)
    assert not set(cells) & blocked(h.house, "living")  # on the floor, not in the furniture or a doorway
    # One row, a metre from one to the next, across the way they face.
    across = 0 if got["face"] in (0, 180) else 1
    assert len({c[1 - across] for c in cells}) == 1
    first = min(c[across] for c in cells)
    assert sorted(c[across] for c in cells) == list(range(first, first + 8, 2))
    # The way they face is clear floor: the direction of face f is (-sin f, cos f), clockwise as furniture is turned.
    step = {0: (0, 1), 180: (0, -1), 270: (1, 0), 90: (-1, 0)}[got["face"]]
    assert not {(i + step[0], j + step[1]) for i, j in cells} & blocked(h.house, "living")


def test_too_many_for_one_row_stand_in_two_and_too_many_for_the_room_are_not_moved(tmp_path, monkeypatch):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    home = Home(db, names=tuple(f"家人{i}" for i in range(12)))
    ids = [m["id"] for m in home.all]
    room = bedroom(ids[0])  # ten cells across: five to a row at the most
    before = json.dumps(home.house.where, sort_keys=True)
    assert home.house.line_up(ids, room) is None and json.dumps(home.house.where, sort_keys=True) == before
    got = home.house.line_up(ids[:7], room)
    cells = cells_of(home.house, room, ids[:7])
    assert got and len(set(cells)) == 7 and not set(cells) & blocked(home.house, room)
    across = 0 if got["face"] in (0, 180) else 1
    rows = sorted({c[1 - across] for c in cells})
    assert len(rows) == 2 and rows[1] - rows[0] == 2  # the back row a metre behind
    front_row = rows[1] if got["face"] in (0, 270) else rows[0]
    front = sorted(c[across] for c in cells if c[1 - across] == front_row)
    back = sorted(c[across] for c in cells if c[1 - across] != front_row)
    assert len(front) == 4 and len(back) == 3 and all(b - 1 in front for b in back)  # in the gaps
    db.close()


def test_the_picture_taken_they_sit_down_where_there_are_seats(h):
    ids = [m["id"] for m in h.all]
    h.house.line_up(ids, "living")
    h.house.break_up(ids, "living")
    places = [h.house.where[m] for m in ids]
    assert all(w["room"] == "living" and not w.get("why") for w in places)
    assert any(w["pose"] == "sit" for w in places)
    assert len({(w["piece"], w["use"]) for w in places if w["piece"]}) == len([w for w in places if w["piece"]])


def test_she_calls_the_family_over_for_a_picture_and_hangs_it(h):
    a, b, c, d = h.all
    h.house.wander(b["id"], "stand", "kitchen")
    h.house.lie_down(c["id"])  # asleep: not woken for it
    h.life.active.add(d["id"])  # in the middle of something: not called away from it
    was = {m["id"]: dict(h.house.where[m["id"]]) for m in (c, d)}
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="family", reason="小林说想要一张")
    assert (done["status"], done["action"]) == ("done", "hang")
    assert done["summary"] == "在客厅的画框里挂了《合照》，是在客厅拍的合照，里面有大阪、阿紫"
    # She was in her own bedroom and named no room: where the family gathers. The two of them, in a row.
    who, room, named, where = h.shots[-1][0], h.shots[-1][1], h.shots[-1][2], h.shots[-1][3]
    assert (who, room, named) == (a["id"], "living", f"{a['id']},{b['id']}")
    row = [where[m["id"]] for m in (a, b)]
    assert all(w["room"] == "living" and w["pose"] == "stand" for w in row) and row[0]["face"] == row[1]["face"]
    assert all(where[m["id"]]["room"] == was[m["id"]]["room"] for m in (c, d))
    state = things.get(h.db, spot["id"])["state"]
    assert state["who"] == ["大阪", "阿紫"] and state["from"] == "family:living" and state["title"] == "合照"
    assert (h.db.path.parent / "images" / state["file"]).is_file()
    said = things.view(h.db, h.house)[spot["piece"]]["say"]
    assert said == "挂着《合照》，大阪挂的，照片里是大阪、阿紫（小林说想要一张）"
    # Afterwards: nobody is held, the one called over is free again, and she knows she was in it.
    assert all(not h.house.where[m["id"]].get("why") for m in (a, b)) and b["id"] not in h.life.active
    assert d["id"] in h.life.active  # what she was at is still hers
    assert "大阪叫大家到客厅拍了张合照，你也在里面，一起拍的有大阪" in h.remembers(b)
    assert not any("合照" in text for text in h.remembers(c))
    moved = [(r["member"], r["to_room"]) for r in h.db.all("SELECT * FROM moves ORDER BY id")]
    assert (a["id"], "living") in moved and (b["id"], "living") in moved
    assert {"type": "doing", "member": b["id"], "text": "📷 在拍合照"} in h.told


def test_with_everyone_in_it_it_is_the_family_photo(h):
    a = h.all[0]
    h.house.wander(a["id"], "stand", "study")
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="family", shoot="living", title="我们四个")
    assert done["status"] == "done" and len(h.shots[-1][2].split(",")) == 4
    assert things.get(h.db, spot["id"])["state"]["who"] == list(NAMES)
    done = h.run(a, action="hang", thing=spot["id"], picture="family", shoot="living")
    assert "《全家福》" in done["summary"]


def test_alone_or_in_a_bedroom_there_is_no_family_photo(h):
    a, b, c, d = h.all
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="family", shoot=bedroom(a["id"]))
    assert done["status"] == "failed" and "共用的房间" in done["reason"]
    for m in (b, c, d):
        h.house.lie_down(m["id"])
    here = dict(h.house.where[a["id"]])
    done = h.run(a, action="hang", thing=spot["id"], picture="family")
    assert done["status"] == "failed" and "只有你一个人" in done["reason"]
    assert h.house.where[a["id"]]["room"] == here["room"] and not h.shots
    assert not things.get(h.db, spot["id"])["state"].get("file")


def test_a_picture_that_was_not_taken_leaves_nobody_held(h):
    a, b, c, d = h.all
    h.fails = True
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="family")
    assert done["status"] == "failed" and "合照没拍成" in done["reason"]
    assert not things.get(h.db, spot["id"])["state"].get("file")
    assert not h.life.active and all(not h.house.where[m["id"]].get("why") for m in h.all)


def test_she_is_told_she_can(h):
    a = h.all[0]
    h.run(a, action="rest")
    line = next(part for part in h.menu.splitlines() if "- hang：" in part)
    assert 'picture 写 "family" 是叫上在家有空的人拍一张合照' in line and "睡着的和正忙的不叫" in line


def test_several_ids_go_to_the_camera_and_nothing_else_does():
    assert photos.WHO.match("m-12f07e") and photos.WHO.match("m-12f07e,m-b379ac,m-916186,m-591c17")
    for bad in ("", "m-1,", ",m-1", "m-1,,m-2", "m-1 m-2", "m-1&room=x", "m-1,../x", ",".join(["m-1"] * 13)):
        assert not photos.WHO.match(bad), bad
    with pytest.raises(photos.BadPhoto):
        asyncio.run(photos.capture(Path("."), "m-1", "living", who="m-1;m-2"))

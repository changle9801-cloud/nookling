import pytest
from fastapi.testclient import TestClient

from nookling import catalog, floorplan, furniture
from nookling.app import create_app
from nookling.catalog import KINDS, palette_for
from nookling.db import Database
from nookling.furniture import PlacementError, check_wall, spot
from nookling.house import House, bedroom

FAMILY = [
    {"id": "m-aaaaaa", "name": "小林", "color": "#d97757"},
    {"id": "m-bbbbbb", "name": "大阪", "color": "#2f6b4f"},
    {"id": "m-cccccc", "name": "阿紫", "color": "#4a3566"},
    {"id": "m-dddddd", "name": "小蓝", "color": "#2b6cb0"},
]
STUDY_STAIRS = {"type": "base/stairs", "room": "study", "at": [6, 4]}  # house cells x 6..8, z 17..22


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


@pytest.fixture
def home(db):
    h = House(db)
    h.ensure(FAMILY)
    return h


def at(home, rid):
    return tuple(home.room(rid)["at"])


def fits(home, piece):
    (check_wall if "wall" in piece else furniture.check)(
        piece, home.checked_room(piece["room"]), home.all_kinds(), home.pieces
    )


# ---- the catalog ----


def test_every_kind_covers_its_models_and_seats_people_on_it():
    for kind in KINDS.values():
        w, d = kind["size"]
        if kind["model"]:
            x0, _, z0, x1, _, z1 = kind["model"]["box"]
            assert w * furniture.CELL >= (x1 - x0) * catalog.UNIT - catalog.FIT * furniture.CELL, kind["id"]
            if kind["mount"] != "wall":
                assert d * furniture.CELL >= (z1 - z0) * catalog.UNIT - catalog.FIT * furniture.CELL, kind["id"]
        for use in kind["uses"]:
            assert 0 <= use["at"][0] <= w and 0 <= use["at"][1] <= d, kind["id"]
    sofa, dining = KINDS["base/sofa"], KINDS["base/dining-table"]
    assert sofa["size"] == [5, 3] and len(sofa["uses"]) == 2  # two cushions, two seats
    assert [u["face"] for u in dining["uses"]] == [0, 0, 180, 180]  # two each side, facing the table
    assert [p["file"] for p in dining["model"]["parts"]] == ["table_medium_long"] + ["chair_A"] * 4
    assert KINDS["base/tv"]["template"] == "tv" and KINDS["base/tv"]["model"] is None  # the pack has no TV


def test_a_bedroom_takes_the_colour_set_nearest_her_own_colour():
    assert [palette_for(m["color"]) for m in FAMILY] == ["C", "A", "B", "base"]
    assert palette_for("#777777") == "C" and palette_for("nonsense") == "base"


def test_a_turned_piece_turns_its_seats_with_it():
    sofa = KINDS["base/sofa"]
    facing = {"id": "p", "type": sofa["id"], "room": "fun", "at": [6, 6], "turn": 0}
    assert [round(v, 2) for v in spot(facing, sofa, sofa["uses"][0])] == [3.71, 4.0, 0]
    away = {**facing, "turn": 180}
    assert [round(v, 2) for v in spot(away, sofa, sofa["uses"][0])] == [4.79, 3.5, 180]  # mirrored
    side = {**facing, "turn": 90}
    assert [round(v, 2) for v in spot(side, sofa, sofa["uses"][0])] == [3.5, 3.71, 90]
    assert furniture.turned_size(KINDS["base/bookshelf"]["size"], 90) == (1, 5)


# ---- the first house ----


def test_a_new_house_has_every_room_furnished_and_everything_fits(home):
    assert [at(home, bedroom(m["id"])) for m in FAMILY] == [(0, 0), (10, 0), (20, 0), (30, 0)]
    assert (at(home, "study"), at(home, "fun")) == ((0, 13), (21, 13))
    assert (at(home, "kitchen"), at(home, "living"), at(home, "storage")) == ((0, 28), (12, 28), (30, 28))
    halls = sorted((tuple(r["at"]), tuple(r["size"])) for r in home.rooms if r.get("kind") == "hall")
    assert halls == [((0, 10), (40, 3)), ((0, 25), (40, 3)), ((18, 13), (3, 12))]
    assert all(floorplan.door_ok(d, home.rooms) for d in home.doors)
    (front,) = [d for d in home.doors if d.get("outside")]
    assert floorplan.door_sides(front, home.rooms) == ["living"]
    assert home.shut_rooms() == set() and all("doors" not in r for r in home.rooms)
    rooms = {r["id"] for r in home.rooms if r.get("kind") != "hall"}
    assert {p["room"] for p in home.pieces} == rooms  # nothing left empty (hallways stay bare)
    for piece in home.pieces:  # no overlap, no blocked door, inside (on its wall, for what hangs)
        fits(home, piece)
    beds = [p for p in home.pieces if p["type"] == "base/bed"]
    assert {p["owner"] for p in beds} == {m["id"] for m in FAMILY}
    assert [home.room(bedroom(m["id"]))["palette"] for m in FAMILY] == ["C", "A", "B", "base"]
    assert home.room(bedroom("m-aaaaaa"))["name"] == "小林的卧室"


def test_the_house_is_kept_and_every_change_counts(db, home):
    first = home.revision
    again = House(db)
    assert again.rooms == home.rooms and again.pieces == home.pieces and again.revision == first
    assert not again.ensure(FAMILY)  # nothing to do: not saved again
    again.add_floor()
    assert again.revision == first + 1 and House(db).floors[1] == {"level": 1, "name": "二楼"}


def test_a_house_made_before_anyone_moved_in_gets_their_bedrooms_later(db):
    home = House(db)
    home.ensure([])
    assert not any(r.get("owner") for r in home.rooms) and home.shut_rooms() == set()
    home.ensure(FAMILY[:1])
    room = home.room(bedroom("m-aaaaaa"))
    assert room["at"] == [0, 0] and home.shut_rooms() == set()
    assert any(p["type"] == "base/bed" and p["owner"] == "m-aaaaaa" for p in home.pieces)


def test_a_new_member_gets_a_bedroom_at_the_end_of_the_row_with_a_door(home):
    home.ensure([*FAMILY, {"id": "m-eeeeee", "name": "大阪二号", "color": "#4fa3e0"}])
    room = home.room(bedroom("m-eeeeee"))
    assert room["at"] == [40, 0] and room["palette"] == "base"
    hall = next(r for r in home.rooms if r.get("kind") == "hall" and r["at"] == [0, 10])
    assert hall["size"] == [50, 3]  # the hallway now reaches her door
    assert home.shut_rooms() == set()
    for piece in [p for p in home.pieces if p["room"] == room["id"]]:
        fits(home, piece)
        assert piece["owner"] == "m-eeeeee"


def test_a_bedroom_follows_her_name_until_the_owner_names_it(home):
    renamed = [{**FAMILY[0], "name": "林林"}, *FAMILY[1:]]
    home.ensure(renamed)
    assert home.room(bedroom("m-aaaaaa"))["name"] == "林林的卧室"
    home.rename_room(bedroom("m-aaaaaa"), "猫窝")
    home.ensure(FAMILY)
    assert home.room(bedroom("m-aaaaaa"))["name"] == "猫窝"


def test_when_a_member_leaves_her_room_stays_as_a_plain_room(home):
    home.ensure(FAMILY[1:])
    room = home.room(bedroom("m-aaaaaa"))
    assert "owner" not in room and room["shared"]
    mine = [p for p in home.pieces if p["room"] == room["id"]]
    assert mine and all(p["owner"] == "" for p in mine)
    with pytest.raises(PlacementError, match="还有家具"):
        home.delete_room(room["id"])
    for piece in mine:
        home.remove(piece["id"])
    home.delete_room(room["id"])
    assert home.shut_rooms() == set()


# ---- furniture ----


def test_pieces_must_fit_the_room_and_leave_doors_and_others_alone(db, home):
    room = bedroom("m-bbbbbb")
    assert home.checked_room(room)["doors"] == [{"wall": "front", "at": 5.5}]  # squares 4–7
    with pytest.raises(PlacementError, match="放不下"):
        home.place({"type": "base/sofa", "room": room, "at": [7, 4]})  # 5 wide in a 10-wide room
    with pytest.raises(PlacementError, match="叠在一起"):
        home.place({"type": "base/beanbag", "room": room, "at": [2, 1]})  # on the bed
    with pytest.raises(PlacementError, match="挡住门"):
        home.place({"type": "base/beanbag", "room": room, "at": [4, 8]})  # in front of the door
    with pytest.raises(PlacementError, match="朝向"):
        home.place({"type": "base/beanbag", "room": room, "at": [5, 5], "turn": 45})
    with pytest.raises(PlacementError, match="没有这种家具"):
        home.place({"type": "base/rocket", "room": room, "at": [5, 5]})
    rug = home.place({"type": "base/rug", "room": room, "at": [0, 0]})  # rugs go under things
    seat = home.place({"type": "base/beanbag", "room": room, "at": [5, 5]})
    assert seat["owner"] == "m-bbbbbb"  # in her room: hers
    assert home.move(seat["id"], turn=90, at=[6, 4])["turn"] == 90
    with pytest.raises(PlacementError):
        home.move(seat["id"], at=[2, 1])  # onto the bed again
    home.remove(rug["id"])
    saved = House(db)
    assert any(p["id"] == seat["id"] and p["at"] == [6, 4] for p in saved.pieces)
    assert not any(p["id"] == rug["id"] for p in saved.pieces)


def test_pieces_go_where_they_fit_and_are_changed_and_removed(home):
    seat = home.put("base/beanbag", "kitchen")
    assert seat["room"] == "kitchen"
    changes = {"color": "#123ABC", "name": "我的豆袋", "turn": 90}
    edited = home.edit_piece(seat["id"], changes)
    assert [edited[k] for k in changes] == ["#123abc", "我的豆袋", 90]
    with pytest.raises(PlacementError, match="接不了"):
        home.edit_piece(seat["id"], {"tool": "video", "on": True})
    home.set_kind_tools("base/beanbag", ["video"])
    assert home.edit_piece(seat["id"], {"tool": "video", "on": True})["tools"] == {"video": {"users": None}}
    assert home.edit_piece(seat["id"], {"tool": "video", "users": ["m-aaaaaa"]})["tools"]["video"] == {
        "users": ["m-aaaaaa"]
    }
    with pytest.raises(PlacementError, match="谁能用"):
        home.edit_piece(seat["id"], {"tool": "video", "users": "m-aaaaaa"})
    home.remove(seat["id"])
    assert all(p["id"] != seat["id"] for p in home.pieces)


# ---- on the walls ----


def test_what_hangs_keeps_clear_of_doors_and_of_each_other(home):
    room, kinds = home.checked_room("living"), home.all_kinds()
    frame = {"id": "", "type": "base/frame", "room": "living", "wall": "back", "along": 2, "y": 1.2}
    with pytest.raises(PlacementError, match="挡住门"):
        check_wall(frame, room, kinds, home.pieces)  # the doorway to the hallway is cells 2-4
    check_wall({**frame, "type": "base/clock", "y": 2.1}, room, kinds, home.pieces)  # above the doorway is fine
    with pytest.raises(PlacementError, match="叠在一起"):
        check_wall({**frame, "along": 6}, room, kinds, home.pieces)
    check_wall({**frame, "type": "base/clock", "along": 6, "y": 2.1}, room, kinds, home.pieces)  # just above it
    with pytest.raises(PlacementError, match="2.6 米高"):
        check_wall({**frame, "along": 15, "y": 2.3}, room, kinds, home.pieces)
    with pytest.raises(PlacementError, match="超出"):
        check_wall({**frame, "along": 17}, room, kinds, home.pieces)
    with pytest.raises(PlacementError, match="不能挂在墙上"):
        check_wall({**frame, "type": "base/sofa", "along": 15}, room, kinds, home.pieces)
    hall = next(r for r in home.rooms if r.get("kind") == "hall")
    with pytest.raises(PlacementError, match="走廊没有墙"):
        check_wall({**frame, "room": hall["id"]}, home.checked_room(hall["id"]), kinds, home.pieces)


def test_wall_things_go_on_a_wall_and_only_there(home):
    clock = home.put("base/clock", "study")
    assert (clock["wall"], clock["along"], clock["y"]) == ("back", 0, 1.8) and "at" not in clock
    with pytest.raises(PlacementError, match="要挂在墙上"):
        home.place({"type": "base/frame", "room": "study", "at": [0, 5]})
    with pytest.raises(PlacementError, match="不用转"):
        home.edit_piece(clock["id"], {"turn": 90})
    with pytest.raises(PlacementError, match="只能挂在墙上"):
        home.edit_piece(clock["id"], {"at": [4, 5]})
    moved = home.edit_piece(clock["id"], {"wall": "left", "along": 1, "y": 1.55})
    assert (moved["wall"], moved["along"], moved["y"]) == ("left", 1, 1.6)


def test_a_tv_can_hang_or_stand(home):
    tv = next(p for p in home.pieces if p["type"] == "base/tv")
    up = home.edit_piece(tv["id"], {"wall": "back", "along": 6, "y": 0.6})
    assert up["wall"] == "back" and "at" not in up and "turn" not in up
    home.place({"type": "base/beanbag", "room": "fun", "at": [6, 0]})  # the floor where it stood is free
    down = home.edit_piece(tv["id"], {"at": [12, 0], "turn": 0})
    assert down["at"] == [12, 0] and "wall" not in down


def test_a_room_changing_shape_keeps_what_hangs_where_it_was(home):
    room = home.add_room("画室", [10, 8], at=[40, 25])
    clock = home.place({"type": "base/clock", "room": room["id"], "wall": "back", "along": 4, "y": 1.5})
    home.reshape_room(room["id"], at=[42, 25], size=[8, 8])  # the left edge moved in: it stays put in the house
    assert home.piece(clock["id"])["along"] == 2
    home.reshape_room(room["id"], at=[44, 25])  # the whole room moved: it goes along
    assert home.piece(clock["id"])["along"] == 2
    with pytest.raises(PlacementError, match="挂钟会放不下"):
        home.reshape_room(room["id"], size=[3, 8])  # the wall would be too short for it


# ---- floors and stairs ----


def upstairs(home):
    home.add_floor()
    return home.add_room("", [18, 12], at=[0, 13], kind="hall", level=1)  # right above the study


def test_floors_are_added_on_top_and_taken_away_from_the_top(db, home):
    assert home.add_floor() == {"level": 1, "name": "二楼"}
    assert home.add_floor("阁楼")["name"] == "阁楼"
    home.rename_floor(1, "卧室层")
    with pytest.raises(PlacementError, match="最上面"):
        home.delete_floor(1)
    home.delete_floor(2)
    for _ in range(3):
        home.add_floor()
    with pytest.raises(PlacementError, match="最多 5 层"):
        home.add_floor()
    assert [f["name"] for f in House(db).floors][:2] == ["一楼", "卧室层"]


def test_stairs_need_a_floor_and_a_room_above(home):
    with pytest.raises(PlacementError, match="先加一层"):
        home.place(dict(STUDY_STAIRS))
    home.add_floor()
    with pytest.raises(PlacementError, match="要有房间或走廊"):
        home.place(dict(STUDY_STAIRS))
    hall = home.add_room("", [18, 12], at=[0, 13], kind="hall", level=1)
    assert hall["id"] in home.shut_rooms()  # upstairs with no stairs yet: nobody can get there
    stairs = home.place(dict(STUDY_STAIRS))
    assert home.stairwells(1) == {(x, z) for x in range(6, 9) for z in range(17, 23)}
    assert home.shut_rooms() == set() and home.stair_links() == [("study", hall["id"])]
    assert stairs["type"] == "base/stairs"


def test_nothing_stands_over_a_stairwell_and_the_room_above_cannot_go(home):
    hall = upstairs(home)
    home.place(dict(STUDY_STAIRS))
    with pytest.raises(PlacementError, match="楼梯口"):
        home.place({"type": "base/beanbag", "room": hall["id"], "at": [6, 5]})
    home.place({"type": "base/beanbag", "room": hall["id"], "at": [12, 5]})  # beside it is fine
    with pytest.raises(PlacementError, match="楼梯上面"):
        home.reshape_room(hall["id"], at=[20, 13])
    with pytest.raises(PlacementError):
        home.delete_room(hall["id"])  # furniture in it, and the stairs need it


def test_stairs_cannot_come_up_under_furniture(home):
    hall = upstairs(home)
    home.place({"type": "base/beanbag", "room": hall["id"], "at": [6, 5]})
    with pytest.raises(PlacementError, match="摆着东西"):
        home.place(dict(STUDY_STAIRS))


def test_a_new_piece_never_lands_on_a_stairwell(home):
    home.add_floor()
    landing = home.add_room("楼梯间", [3, 6], at=[6, 17], level=1)  # exactly over the stairs, all stairwell
    home.place(dict(STUDY_STAIRS))
    with pytest.raises(PlacementError, match="放不下了"):
        home.put("base/beanbag", landing["id"])


# ---- the floor plan ----


def pieces_of(home, rid):
    return {p["id"]: list(p["at"]) for p in home.pieces if p["room"] == rid and "at" in p}


def test_a_new_room_goes_next_to_a_hallway_and_never_walls_up_the_front_door(home):
    for name in ("阳光房", "书房二", "画室"):
        room = home.add_room(name, "small")
        assert not any(floorplan.overlaps(room, r) for r in home.rooms if r["id"] != room["id"])
    (front,) = [d for d in home.doors if d.get("outside")]
    assert floorplan.door_sides(front, home.rooms) == ["living"]  # still opens to the outside
    assert home.shut_rooms() == set()


def test_rooms_can_be_added_renamed_and_deleted_when_empty(db, home):
    room = home.add_room("阳光房", "small")
    assert room["size"] == [10, 10] and room["shared"] and "at" in room
    doors = len(home.doors)
    assert home.rename_room(room["id"], "一个特别长的房间名字")["name"] == "一个特别长的房间"
    with pytest.raises(PlacementError, match="大小"):
        home.add_room("x", "huge")
    with pytest.raises(PlacementError, match="卧室"):
        home.delete_room(bedroom("m-aaaaaa"))
    with pytest.raises(PlacementError, match="大门"):
        home.delete_room("living")
    with pytest.raises(PlacementError, match="还有家具"):
        home.delete_room("storage")
    plant = home.put("base/plant-small", room["id"])
    with pytest.raises(PlacementError, match="还有家具"):
        home.delete_room(room["id"])
    home.remove(plant["id"])
    home.delete_room(room["id"])
    assert len(home.doors) == doors - 1 and all(floorplan.door_ok(d, home.rooms) for d in home.doors)
    assert all(r["id"] != room["id"] for r in House(db).rooms)


def test_a_moved_room_takes_its_furniture_and_gets_a_door_where_it_lands(db, home):
    before = pieces_of(home, "storage")
    home.reshape_room("storage", at=[40, 28])  # off on its own: no neighbour, no door
    assert pieces_of(home, "storage") == before  # its furniture moved with the room
    assert "storage" in home.shut_rooms()
    home.reshape_room("storage", at=[30, 28])  # back against the hallway
    assert home.shut_rooms() == set()
    (door,) = [d for d in home.doors if "storage" in floorplan.door_sides(d, home.rooms)]
    assert set(floorplan.door_sides(door, home.rooms)) == {"storage", "hall-2"}  # a hallway first
    assert House(db).room("storage")["at"] == [30, 28]


def test_rooms_cannot_overlap_and_shrinking_cannot_cut_furniture(home):
    with pytest.raises(PlacementError, match="叠在一起"):
        home.reshape_room("living", size=[22, 12])  # into the storage room
    with pytest.raises(PlacementError, match="放不下"):
        home.reshape_room("kitchen", size=[6, 12])  # the dining table reaches column 9
    assert home.reshape_room("study", at=[0, 13], size=[18, 12])["size"] == [18, 12]


def test_dragging_an_edge_keeps_the_furniture_where_it_stands(home):
    with pytest.raises(PlacementError, match="放不下"):
        home.reshape_room("storage", at=[30, 31], size=[10, 9])  # top edge down onto the boxes
    before = pieces_of(home, "kitchen")
    home.reshape_room("kitchen", at=[-2, 28], size=[14, 12])  # left edge out by 2 cells
    assert pieces_of(home, "kitchen") == {pid: [x + 2, z] for pid, (x, z) in before.items()}  # same place


def test_the_front_door_goes_along_with_its_room_and_must_stay_outside(home):
    home.reshape_room("storage", at=[40, 28])  # make room on the right
    start = next(d for d in home.doors if d.get("outside"))["at"][0]
    home.reshape_room("living", at=[13, 28])  # one cell right: the front door goes along
    (front,) = [d for d in home.doors if d.get("outside")]
    assert floorplan.door_sides(front, home.rooms) == ["living"] and front["at"][0] == start + 1
    with pytest.raises(PlacementError, match="大门"):
        home.add_room("门厅", [6, 4], at=[16, 40])  # right in front of the front door


def test_doors_go_on_shared_walls_clear_of_furniture(home):
    door = home.add_door("x", [12, 37])  # kitchen | living
    assert set(floorplan.door_sides(door, home.rooms)) == {"kitchen", "living"}
    with pytest.raises(PlacementError, match="已经有一扇门"):
        home.add_door("x", [12, 36])
    with pytest.raises(PlacementError, match="共用的墙"):
        home.add_door("z", [3, 5])  # the middle of a bedroom
    with pytest.raises(PlacementError, match="挡着"):
        home.add_door("x", [12, 31])  # right where the house computer stands
    home.remove_door(door["id"])
    with pytest.raises(PlacementError, match="大门不能删"):
        home.remove_door("front")
    # A door in the storage room's outside wall is its own; the front door stays, and moves only when asked.
    back = home.add_door("z", [33, 40], outside=True)
    assert floorplan.door_sides(back, home.rooms) == ["storage"] and back["id"] != "front"
    assert len([d for d in home.doors if d.get("outside")]) == 2
    moved = home.make_front(back["id"])
    assert moved["id"] == "front" and floorplan.door_sides(moved, home.rooms) == ["storage"]
    assert [d["id"] for d in home.doors].count("front") == 1 and len([d for d in home.doors if d.get("outside")]) == 2


def test_new_rooms_and_hallways_can_be_drawn(home):
    hall = home.add_room("", [3, 10], at=[40, 0], kind="hall")  # beside the bedrooms
    assert hall["name"] == "走廊" and hall["kind"] == "hall"
    room = home.add_room("阳光房", [10, 10], at=[43, 0])
    door = next(d for d in home.doors if room["id"] in floorplan.door_sides(d, home.rooms))
    assert set(floorplan.door_sides(door, home.rooms)) == {room["id"], hall["id"]}
    with pytest.raises(PlacementError, match="叠在一起"):
        home.add_room("又一间", [10, 10], at=[45, 5])
    with pytest.raises(PlacementError, match="每边"):
        home.add_room("太小", [2, 2], at=[60, 0])


def test_a_room_gets_its_own_colours(home):
    room = home.dress_room("study", {"palette": "B", "floor": {"color": "#AABBCC"}})
    assert room["palette"] == "B" and room["floor"] == {"color": "#aabbcc"}
    assert "floor" not in home.dress_room("study", {"floor": None})
    with pytest.raises(PlacementError, match="配色"):
        home.dress_room("study", {"palette": "Z"})
    with pytest.raises(PlacementError, match="#rrggbb"):
        home.dress_room("study", {"walls": {"color": "red"}})


# ---- through the page ----


@pytest.fixture
def client(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "主人", "password": "a long password"})
    return c


def test_the_page_reads_the_whole_house(db, client):
    assert TestClient(create_app(db)).get("/api/house").status_code == 401  # not signed in
    view = client.get("/api/house").json()
    names = {r["name"] for r in view["rooms"]}
    assert {"客厅", "厨房", "书房", "娱乐室", "储物间"} <= names
    assert view["scale"]["kaykit_unit"] == 0.72 and view["palettes"]["A"]["texture"].endswith("_alt_A.png")
    sofa = next(p for p in view["pieces"] if p["type"] == "base/sofa" and p["room"] == "living")
    assert view["kinds"]["base/sofa"]["model"]["parts"][0]["file"] == "couch_pillows"
    # The living room is at (6 m, 14 m); its sofa against the back wall, facing into the room.
    assert [(s["pose"], s["x"], s["z"], s["face"], s["level"]) for s in sofa["spots"]] == [
        ("sit", 9.71, 15.0, 0, 0),
        ("sit", 10.79, 15.0, 0, 0),
    ]


def test_members_come_and_go_with_their_bedrooms(client):
    mid = client.post("/api/members", json={"name": "大阪", "color": "#2f6b4f"}).json()["id"]
    room = next(r for r in client.get("/api/house").json()["rooms"] if r.get("owner") == mid)
    assert room["name"] == "大阪的卧室" and room["palette"] == "A"
    client.put(f"/api/members/{mid}", json={"name": "小阪"})
    rooms = client.get("/api/house").json()["rooms"]
    assert next(r for r in rooms if r["id"] == room["id"])["name"] == "小阪的卧室"
    client.delete(f"/api/members/{mid}")
    left = next(r for r in client.get("/api/house").json()["rooms"] if r["id"] == room["id"])
    assert "owner" not in left and left["name"] == "小阪的卧室"


def test_the_page_has_every_model_and_colour_set_it_draws(client):
    from pathlib import Path

    web = Path(__file__).parents[1] / "src" / "nookling" / "web"
    files = {part["file"] for kind in KINDS.values() if kind["model"] for part in kind["model"]["parts"]}
    for file in files:
        # KayKit's furniture is named without its folder; another pack's models are named with theirs.
        path = file if "/" in file else f"kaykit/{file}"
        assert (web / "models" / f"{path}.gltf").is_file(), file
        assert (web / "models" / f"{path}.bin").is_file(), file
    for palette in catalog.PALETTES.values():
        assert (web / "models" / "kaykit" / palette["texture"]).is_file()
    assert client.get("/static/models/kaykit/couch_pillows.gltf").status_code == 200
    assert "three.module.min.js" in client.get("/").text  # the home page draws the house


def test_everyone_has_a_place_and_gets_up_when_her_seat_goes(home):
    for m in FAMILY:
        w = home.where[m["id"]]
        assert w["room"] == bedroom(m["id"]) and w["pose"] in ("sit", "stand") and len(w["at"]) == 2
    home.gather([m["id"] for m in FAMILY])
    sofa = next(p for p in home.pieces if p["type"] == "base/sofa" and p["room"] == "living")
    on_sofa = [mid for mid, w in home.where.items() if w["piece"] == sofa["id"]]
    assert len(on_sofa) == 2
    home.move(sofa["id"], at=[6, 1])
    assert all(home.where[mid]["pose"] == "stand" and home.where[mid]["room"] == "living" for mid in on_sofa)
    room = home.add_room("阳光房", "small")
    home.where["m-aaaaaa"] = home.standing_spot(room["id"], "m-aaaaaa")
    with pytest.raises(PlacementError, match="有人"):
        home.delete_room(room["id"])


def test_she_stands_a_cell_out_from_the_walls_where_there_is_room(home):
    """Gone up to a picture on the wall, she stood in the cell against it: her middle 13 cm from its face, her hair
    and half of her in the wall and the frame (lively.md, 122)."""
    room = home.add_room("阳光房", "small")
    x0, z0 = room["at"][0] * 0.5, room["at"][1] * 0.5
    x1 = x0 + room["size"][0] * 0.5
    mid = (x0 + x1) / 2
    for near, want in (((mid + 0.25, z0), (mid + 0.25, z0 + 0.75)), ((x1, z0 + 2.25), (x1 - 0.75, z0 + 2.25))):
        spot = home.standing_spot(room["id"], "", near=near, look=near)
        assert spot["at"] == list(want)
    # Facing what she came to look at: the back wall is up the screen (-z), so she faces 180.
    assert home.standing_spot(room["id"], "", near=(mid + 0.25, z0), look=(mid + 0.25, z0))["face"] == 180
    # A room one cell across has nothing but cells along walls: she stands in one of them.
    narrow = home.add_room("小过道", "small")
    narrow["size"] = [1, 6]
    assert (
        home.standing_spot(narrow["id"], "", near=(narrow["at"][0] * 0.5, narrow["at"][1] * 0.5))["at"][0]
        == (narrow["at"][0] + 0.5) * 0.5
    )


def test_a_member_away_is_out_of_the_house_until_she_is_back(home):
    away = [{**FAMILY[0], "at_home": False}, *FAMILY[1:]]
    home.ensure(away)
    assert home.where["m-aaaaaa"]["pose"] == "out"
    home.gather([m["id"] for m in FAMILY])
    assert home.where["m-aaaaaa"]["pose"] == "out"
    home.ensure(FAMILY)
    assert home.where["m-aaaaaa"]["room"] == bedroom("m-aaaaaa")


def test_she_knows_what_is_in_each_room_and_which_room_is_meant(home):
    said = home.rooms_in_words()
    assert "- 书房：" in said and "- 小林的卧室：" in said and "空着" not in said.split("- 书房：")[1].split("\n")[0]
    assert home.find_room("书房", "m-aaaaaa")["id"] == "study"
    assert home.find_room("书房里", "m-aaaaaa")["id"] == "study"
    assert home.find_room("自己的房间", "m-bbbbbb")["id"] == bedroom("m-bbbbbb")
    assert home.find_room("小林的房间", "m-bbbbbb")["id"] == bedroom("m-aaaaaa")
    assert home.find_room("阁楼", "m-aaaaaa") is None

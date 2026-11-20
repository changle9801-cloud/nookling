"""Furniture: where a piece may go, and where a person sits on it.

A kind of furniture (see catalog.py) says how big it is, what it is drawn with, and what people
can do on it (``uses``: sit or lie, each at a spot facing a way). A piece is one placed item:
its room and either a place on the floor (the grid cell of its footprint's top-left corner and
its turn) or a place on a wall (which wall, how many cells along it, how high).

Units: a grid cell is half a metre; sizes and spots are in cells, heights in metres. Turns are
clockwise seen from above; 0 = the front faces the bottom of the room (+z). Moved here from the
first Nookling, where it was worked out.
"""

from __future__ import annotations

import math
import re
import uuid

CELL = 0.5  # metres per grid cell
DOOR_WIDTH = 3  # cells
DOOR_CLEAR = 2  # cells in front of a door that must stay free
TURNS = (0, 90, 180, 270)
WALLS = ("back", "front", "left", "right")
WALL_TALL = 2.6  # the full height of a wall, metres
LINTEL = 2.1  # the top of a doorway
WALL_TURN = {"back": 0, "right": 90, "front": 180, "left": 270}  # the way a piece on that wall faces
MOUNTS = ("floor", "wall", "either")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


class PlacementError(ValueError):
    pass


def new_id() -> str:
    return "p-" + uuid.uuid4().hex[:8]


def turned_size(size, turn: int) -> tuple[int, int]:
    w, d = size
    return (d, w) if turn in (90, 270) else (w, d)


def footprint(piece: dict, kind: dict) -> set[tuple[int, int]]:
    if "wall" in piece or piece.get("on"):  # hung on a wall, or standing on another piece: it takes no floor
        return set()
    w, d = turned_size(kind["size"], piece["turn"])
    x, z = piece["at"]
    return {(x + i, z + j) for i in range(w) for j in range(d)}


def _door_cols(along: int, door: dict) -> list[int]:
    centre = door.get("at", along / 2)
    return [i for i in range(along) if i < centre + DOOR_WIDTH / 2 and i + 1 > centre - DOOR_WIDTH / 2]


def door_cells(room: dict) -> set[tuple[int, int]]:
    """The cells in front of each door that furniture in the way must keep free."""
    w, d = room["size"]
    cells = set()
    for door in room.get("doors", ()):
        along = w if door["wall"] in ("front", "back") else d
        for i in _door_cols(along, door):
            for k in range(DOOR_CLEAR):
                cells.add(
                    {"front": (i, d - 1 - k), "back": (i, k), "left": (k, i), "right": (w - 1 - k, i)}[door["wall"]]
                )
    return cells


# What a small thing can be put on (lively.md, 60), and what is small enough to go on one: a cell across, not
# taller than a table is high, nothing to sit or lie on.
HOLDERS = ("table", "desk", "cabinet", "kitchen", "tv", "shelf")
SMALL_TALL = 0.9


def small(kind: dict) -> bool:
    return (
        kind["size"][0] <= 1
        and kind["size"][1] <= 1
        and kind.get("height", 1) <= SMALL_TALL
        and kind.get("mount") != "wall"
        and not {"sit", "lie"} & set(kind.get("interactions") or [])
    )


def holds(kind: dict) -> bool:
    return kind.get("category") in HOLDERS and kind.get("mount") != "wall"


def cells(piece: dict, kind: dict) -> set[tuple[int, int]]:
    """The cells a piece is over, standing on the floor or on another piece."""
    w, d = turned_size(kind["size"], piece["turn"])
    x, z = piece["at"]
    return {(x + i, z + j) for i in range(w) for j in range(d)}


def check_on(piece: dict, kinds: dict, others: list[dict]) -> dict:
    """Raise PlacementError unless a small piece can stand where it is put on another (``on``); the one it
    stands on is returned."""
    kind = kinds.get(piece.get("type"))
    if kind is None:
        raise PlacementError(f"没有这种家具：{piece.get('type')}")
    host = next((o for o in others if o["id"] == piece["on"] and o["id"] != piece.get("id")), None)
    if host is None:
        raise PlacementError("下面那件家具不在了")
    hkind = kinds.get(host["type"], {})
    if "wall" in host or host.get("on"):
        raise PlacementError(f"{kind_name(host, kinds)}上面放不了东西")
    if not holds(hkind):
        raise PlacementError(f"{kind_name(host, kinds)}上面放不了东西：桌子、柜子、台面上才行")
    if not small(kind):
        raise PlacementError(f"{kind['name']}太大了，放不到{kind_name(host, kinds)}上：只有小东西能放上去")
    if piece.get("turn") not in TURNS:
        raise PlacementError("朝向只能是 0、90、180、270")
    at = piece.get("at")
    whole = isinstance(at, (list, tuple)) and len(at) == 2
    if not (whole and all(isinstance(v, int) and not isinstance(v, bool) for v in at)):
        raise PlacementError("位置要写成 [列, 行]，都是整数")
    mine = cells(piece, kind)
    if not mine <= cells(host, hkind):
        raise PlacementError(f"要放在{kind_name(host, kinds)}上面，别伸出去")
    for other in others:
        if other.get("on") == host["id"] and other["id"] != piece.get("id"):
            okind = kinds.get(other["type"])
            if okind and mine & cells(other, okind):
                raise PlacementError(f"{kind_name(host, kinds)}上那里已经放着{kind_name(other, kinds)}了")
    return host


def kind_name(piece: dict, kinds: dict) -> str:
    return piece.get("name") or kinds.get(piece.get("type"), {}).get("name", "家具")


def check(piece: dict, room: dict, kinds: dict, others: list[dict]) -> None:
    """Raise PlacementError unless the piece fits: inside the room, not on another, not blocking a door."""
    kind = kinds.get(piece.get("type"))
    if kind is None:
        raise PlacementError(f"没有这种家具：{piece.get('type')}")
    if piece.get("turn") not in TURNS:
        raise PlacementError("朝向只能是 0、90、180、270")
    at = piece.get("at")
    if not (
        isinstance(at, (list, tuple))
        and len(at) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in at)
    ):
        raise PlacementError("位置要写成 [列, 行]，都是整数")
    w, d = turned_size(kind["size"], piece["turn"])
    rw, rd = room["size"]
    if at[0] < 0 or at[1] < 0 or at[0] + w > rw or at[1] + d > rd:
        raise PlacementError(f"{kind['name']}放不下：超出了{room.get('name', room['id'])}")
    if not kind["blocks"]:
        return
    mine = footprint(piece, kind)
    if mine & door_cells(room):
        raise PlacementError(f"{kind['name']}挡住门了")
    for other in others:
        if other["id"] == piece.get("id") or other["room"] != piece["room"]:
            continue
        okind = kinds.get(other["type"])
        if okind and okind["blocks"] and mine & footprint(other, okind):
            raise PlacementError(f"{kind['name']}和{kind_name(other, kinds)}叠在一起了")


# ---- pieces hung on a wall ----
# Instead of a place on the floor (at, turn), a piece on a wall has: the wall (back, front, left, right),
# how many cells along it from its start (left end, or back end for a side wall), and how high (y, metres,
# the bottom of the piece).


def wall_length(room: dict, wall: str) -> int:
    return room["size"][0] if wall in ("back", "front") else room["size"][1]


def door_span(room: dict, wall: str) -> list[tuple[int, int]]:
    """The cells along a wall that its doors take, [start, end)."""
    along = wall_length(room, wall)
    out = []
    for door in room.get("doors", ()):
        if door["wall"] != wall:
            continue
        cols = _door_cols(along, door)
        if cols:
            out.append((cols[0], cols[-1] + 1))
    return out


def check_wall(piece: dict, room: dict, kinds: dict, others: list[dict]) -> None:
    """Raise PlacementError unless a piece fits on its wall: on the wall, under its top, clear of doorways,
    not on another piece on the same wall."""
    kind = kinds.get(piece.get("type"))
    if kind is None:
        raise PlacementError(f"没有这种家具：{piece.get('type')}")
    name = kind["name"]
    if kind["mount"] == "floor":
        raise PlacementError(f"{name}不能挂在墙上")
    if room.get("kind") == "hall" and not room.get("walls"):
        raise PlacementError("走廊没有墙，挂不了东西")
    wall, along, y = piece.get("wall"), piece.get("along"), piece.get("y")
    if wall not in WALLS:
        raise PlacementError("要说挂在哪面墙上：back、front、left、right")
    if not isinstance(along, int) or isinstance(along, bool) or not isinstance(y, (int, float)) or isinstance(y, bool):
        raise PlacementError("挂的位置要写成第几格（整数）和多高（米）")
    w, h = kind["size"][0], kind["height"]
    if along < 0 or along + w > wall_length(room, wall):
        raise PlacementError(f"{name}挂不下：超出了这面墙")
    if y < 0 or y + h > WALL_TALL + 1e-6:
        raise PlacementError(f"{name}挂不下：墙只有 {WALL_TALL} 米高")
    if y < LINTEL and any(a < along + w and along < b for a, b in door_span(room, wall)):
        raise PlacementError(f"{name}挡住门了")
    for other in others:
        if other["id"] == piece.get("id") or other["room"] != piece["room"] or other.get("wall") != wall:
            continue
        okind = kinds.get(other["type"])
        if okind is None:
            continue
        if (
            other["along"] < along + w
            and along < other["along"] + okind["size"][0]
            and other["y"] < y + h
            and y < other["y"] + okind["height"]
        ):
            raise PlacementError(f"{name}和{kind_name(other, kinds)}叠在一起了")


def spot(piece: dict, kind: dict, use: dict) -> tuple[float, float, float]:
    """Where a use puts a person, in metres from the room's top-left corner (x, z), and the angle she
    faces (degrees clockwise)."""
    w, d = kind["size"]
    cx, cz = (use["at"][0] - w / 2) * CELL, (use["at"][1] - d / 2) * CELL  # from the footprint's centre
    a = math.radians(piece["turn"])
    rx, rz = cx * math.cos(a) - cz * math.sin(a), cx * math.sin(a) + cz * math.cos(a)
    tw, td = turned_size(kind["size"], piece["turn"])
    ox, oz = (piece["at"][0] + tw / 2) * CELL, (piece["at"][1] + td / 2) * CELL
    return ox + rx, oz + rz, (piece["turn"] + use.get("face", 0)) % 360

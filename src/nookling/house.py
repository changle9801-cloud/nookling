"""The house: its floors, rooms, doors and furniture, kept in SQLite as one document.

    {"rooms": [...], "doors": [...], "floors": [...], "pieces": [...], "kinds": {...}}

Rooms have a place and size in grid cells on their floor (hallways are rooms too) and doors join
them (floorplan.py); pieces are the furniture placed in them (furniture.py), of the built-in
kinds (catalog.py) or, later, the owner's own (``kinds``). Every member has a bedroom; a new house
gets the default rooms, each furnished. Nothing here calls a model.

Moved from the first Nookling's home.py; where members are and what they do comes back with them
in N1c, and the owner's own kinds of furniture with arranging (N1e).
"""

from __future__ import annotations

import functools
import json
import logging
import math
import random
import threading
import time
from collections import Counter
from collections.abc import Callable

from . import catalog, floorplan, furniture, interactions
from .catalog import BEDROOM_DOORS, BEDROOM_SIZE, DEFAULT_LAYOUT, KINDS, PALETTES, SHARED_ROOMS, palette_for
from .db import Database
from .furniture import CELL, HEX, WALL_TALL, PlacementError

log = logging.getLogger(__name__)

ROOM_SIZES = {"small": (10, 10), "medium": (14, 12), "large": (18, 12)}
ROOM_NAME_MAX = 8
BY_WALL = 1.0  # m², what a cell along a wall costs over one a cell further out: that one, wherever there is one
# What a room is for (lively.md, 31): the owner's choice, shown as the room's sign and said to the family with
# the room. A room the house came with is what it came as until the owner says otherwise; a member's own room is
# her bedroom. A garden is the one that is outdoors (lively.md, 35): grass, a fence where the walls would be, a
# gate where a door would be; nothing hangs on a fence.
PURPOSES = {
    "living": ("客厅", "🛋️"), "kitchen": ("厨房", "🍳"), "dining": ("餐厅", "🍽️"), "study": ("书房", "📚"),
    "fun": ("娱乐室", "🎮"), "tea": ("茶室", "🍵"), "music": ("音乐室", "🎵"), "workshop": ("手工间", "🛠️"),
    "gym": ("健身房", "🏃"), "guest": ("客房", "🧳"), "storage": ("储物间", "📦"), "garden": ("花园", "🌷"),
    "bathroom": ("浴室", "🛁"), "bedroom": ("卧室", "🛏️"),
}  # fmt: skip
ABOUT_MAX = 30  # characters of the owner's own words on what a room is for


def purpose_of(room: dict) -> str:
    """What a room is for: what the owner chose, else what it came as. '' for a hallway, or a room not said."""
    if room.get("kind") == "hall":
        return ""
    if room.get("owner"):
        return "bedroom"
    if room.get("purpose") in PURPOSES:
        return room["purpose"]
    return room["id"] if room["id"] in PURPOSES else ""


def outdoors(room: dict) -> bool:
    """A room under the open sky: a garden."""
    return purpose_of(room) == "garden"


ROOM_CELLS = (3, 60)  # a room or hallway is at least 3 cells across (a hallway's width), at most 60
MAX_FLOORS = 5
FLOOR_NAMES = ("一楼", "二楼", "三楼", "四楼", "五楼")
STAIRS = "base/stairs"
HISTORY_KEPT = 50  # changes that can be undone
SHAPE = ("rooms", "doors", "floors", "pieces", "kinds", "kind_changes")  # what a change is; where people are isn't


def bedroom(member_id: str) -> str:
    return f"bed-{member_id}"


def _metres(value) -> float:
    """A height given for a piece on a wall, in metres, to the nearest 10 cm."""
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        raise PlacementError("高度要写数字（米）") from None


def _cells(value, low: int = ROOM_CELLS[0]) -> list[int]:
    try:
        a, b = (int(v) for v in value)
    except (TypeError, ValueError):
        raise PlacementError("位置和大小要写成两个整数格") from None
    if low == ROOM_CELLS[0] and not all(ROOM_CELLS[0] <= v <= ROOM_CELLS[1] for v in (a, b)):
        raise PlacementError(f"房间每边 {ROOM_CELLS[0]} 到 {ROOM_CELLS[1]} 格")
    if low != ROOM_CELLS[0] and not all(-200 <= v <= 400 for v in (a, b)):
        raise PlacementError("位置太远了")
    return [a, b]


def room_doors(room: dict, doors: list[dict], rooms: list[dict]) -> list[dict]:
    """The doors on a room's walls, as the furniture checks want them: wall and centre cell."""
    out = []
    x0, z0, _, _ = floorplan.box(room)
    for door in doors:
        if room["id"] not in floorplan.door_sides(door, rooms):
            continue
        half = door.get("width", floorplan.DOOR) / 2
        if door["line"] == "z":
            out.append({"wall": "back" if door["at"][1] == z0 else "front", "at": door["at"][0] - x0 + half})
        else:
            out.append({"wall": "left" if door["at"][0] == x0 else "right", "at": door["at"][1] - z0 + half})
    return out


def furnish(room: dict, layout: str, owner: str = "") -> list[dict]:
    """A room's default furniture."""
    pieces = []
    for entry in DEFAULT_LAYOUT.get(layout, ()):
        tid = f"base/{entry[0]}"
        piece = {
            "id": furniture.new_id(),
            "type": tid,
            "room": room["id"],
            "name": None,
            "color": None,
            "owner": owner,
        }
        if len(entry) == 4:
            piece.update(wall=entry[1], along=entry[2], y=entry[3])
        else:
            piece.update(at=list(entry[1]), turn=entry[2])
        pieces.append(piece)
    return pieces


def first_layout(members: list[dict]) -> dict:
    """The rooms, doors and furniture a new house starts with, for these members: the shared rooms, a bedroom
    each, the hallways between them (lively.md, 108: 恢复默认 builds the same)."""
    rooms = [
        {"id": rid, "name": name, "icon": icon, "shared": True, "size": list(size), "palette": palette,
         "doors": [dict(d) for d in doors]}
        for rid, name, icon, size, doors, palette in SHARED_ROOMS
    ]  # fmt: skip
    for member in members:
        rooms.append(
            {
                "id": bedroom(member["id"]),
                "name": f"{member['name']}的卧室",
                "icon": "🛏️",
                "shared": False,
                "owner": member["id"],
                "auto_name": True,
                "size": list(BEDROOM_SIZE),
                "palette": palette_for(member.get("color", "")),
                "doors": [dict(d) for d in BEDROOM_DOORS],
            }
        )
    halls, doors = floorplan.default_layout(rooms)
    rooms.extend(halls)
    pieces = []
    for room in rooms:
        if room.get("kind") != "hall":
            pieces.extend(furnish(room, "bedroom" if room.get("owner") else room["id"], room.get("owner", "")))
    return {"rooms": rooms, "doors": doors, "floors": [{"level": 0, "name": FLOOR_NAMES[0]}], "pieces": pieces}


LAYOUT_ROOMS = 200  # rooms in a layout, at most
LAYOUT_PIECES = 3000  # furniture in a layout, at most
SPARE_BEDROOM = "卧室"  # a bedroom nobody has, in a layout taken in


def _locked(method):
    @functools.wraps(method)
    def inner(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)

    return inner


MOUNTS = ("floor", "wall", "either")  # on the floor, on a wall, or either (moved between them in 布置)
PICTURE_FITS = ("cover", "contain")  # fills the area, cut to its shape; or all of it shows, inside the area
PICTURE_MIN = 0.05  # of the front, across and up, at least


def picture_area(area) -> dict:
    """Where on a frame's front its picture goes: x0..x1 left to right and y0..y1 bottom to top, as parts of the
    model's front; ``depth`` how far in from the front (0 the front, 1 the back); ``fit`` cover or contain."""
    try:
        x0, y0, x1, y1 = (round(float(area[k]), 3) for k in ("x0", "y0", "x1", "y1"))
        depth = round(float(area.get("depth", 0)), 3)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise PlacementError("放图片的地方要写成左右上下四个比例") from None
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise PlacementError("放图片的地方要在模型正面以内")
    if x1 - x0 < PICTURE_MIN or y1 - y0 < PICTURE_MIN:
        raise PlacementError("放图片的地方太小了")
    if not 0 <= depth <= 1:
        raise PlacementError("往里多少要在 0 到 1 之间")
    fit = area.get("fit", "cover")
    if fit not in PICTURE_FITS:
        raise PlacementError("图片要么铺满，要么完整放下")
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1, "depth": depth, "fit": fit}


TAG_MAX = 8  # characters in a tag (library.TAG_MAX)
TAGS_EACH = 12  # tags on one kind of furniture, at most


def kind_tags(values) -> list[str]:
    """The tags a kind of furniture is shelved under in 布置 (lively.md, 55), as the owner wrote them: each word
    with its spaces tidied, no word twice, none empty."""
    if not isinstance(values, list):
        raise PlacementError("标签要写成一串词")
    out = [w for w in dict.fromkeys(" ".join(str(v or "").split())[:TAG_MAX] for v in values) if w]
    if len(out) > TAGS_EACH:
        raise PlacementError(f"一种家具最多 {TAGS_EACH} 个标签")
    return out


WINDOWS_MAX = 24  # windows in one room, at most


def room_windows(room: dict, windows) -> None:
    """The owner's windows for a room: each on one of its walls, ``at`` metres from that wall's start (its
    middle). Where one cannot be (the wall there is to another room, or a door is there) it is not drawn."""
    if windows is None:
        room.pop("windows", None)
        return
    if not isinstance(windows, list) or len(windows) > WINDOWS_MAX:
        raise PlacementError(f"窗户要写成一串，最多 {WINDOWS_MAX} 扇")
    if room.get("kind") == "hall" or purpose_of(room) == "garden":
        raise PlacementError("走廊和花园不开窗")
    clean = []
    for w in windows:
        try:
            wall, at = w["wall"], round(float(w["at"]), 2)
        except (KeyError, TypeError, ValueError):
            raise PlacementError("每扇窗要说在哪面墙、离墙头多少米") from None
        if wall not in furniture.WALLS:
            raise PlacementError("要说开在哪面墙上：back、front、left、right")
        if not 0 <= at <= furniture.wall_length(room, wall) * CELL:
            raise PlacementError("窗户超出了这面墙")
        clean.append({"wall": wall, "at": at})
    room["windows"] = sorted(clean, key=lambda w: (furniture.WALLS.index(w["wall"]), w["at"]))


class House:
    def __init__(self, db: Database, now: Callable[[], float] = time.time, rng: random.Random | None = None):
        self.db = db
        self.now = now
        self.rng = rng or random.Random()
        self.lock = threading.RLock()
        self.rooms: list[dict] = []
        self.doors: list[dict] = []  # between rooms, or the front door to the outside
        self.floors: list[dict] = [{"level": 0, "name": FLOOR_NAMES[0]}]
        self.pieces: list[dict] = []
        self.kinds: dict[str, dict] = {}  # the owner's own kinds of furniture (N1e)
        self.kind_changes: dict[str, dict] = {}  # kind id -> what the owner changed: interactions, uses
        self.where: dict[str, dict] = {}  # member id -> where she is (see "where everyone is")
        self.revision = 0
        row = db.one("SELECT doc, revision FROM house WHERE id = 1")
        if row:
            doc = json.loads(row["doc"])
            self.rooms, self.doors = list(doc.get("rooms", [])), list(doc.get("doors", []))
            self.floors = list(doc.get("floors") or self.floors)
            self.pieces, self.kinds = list(doc.get("pieces", [])), dict(doc.get("kinds") or {})
            self.kind_changes = dict(doc.get("kind_changes") or {})
            self.where = dict(doc.get("where") or {})
            for w in self.where.values():  # whatever she was busy with stopped when the home did
                if w.get("why") == "activity":
                    del w["why"]
            self.revision = row["revision"]
        # The place each of them had when the house was last saved: against it a move is told from staying.
        self._was: dict[str, dict] = dict(self.where)

    ASLEEP = ("sleep", "offline", "tired")  # in bed: asleep, her plan out, worn out

    def _stamp(self) -> list[tuple]:
        """Before the house is saved: since when she has been in this room (``arrived``) and at this very seat
        (``since``), both kept through sitting down again where she already was; and the moves from one room to
        another made since the last save, to be written down (lively.md, 49). Getting up in the morning starts
        the count again: a night in bed is not eight hours of sitting about in her room."""
        now, moves = self.now(), []
        for mid, w in self.where.items():
            was = self._was.get(mid)
            if was is w:
                continue
            same = was is not None and was.get("room") == w.get("room")
            woke = was is not None and was.get("why") in self.ASLEEP and w.get("why") not in self.ASLEEP
            if same and not woke:
                w["arrived"] = was.get("arrived") or was.get("since") or now
                if w.get("piece") and (w["piece"], w.get("use")) == (was.get("piece"), was.get("use")):
                    w["since"] = was.get("since") or now
            else:
                w["arrived"] = now
                if was is not None and not same and was.get("room") and w.get("room"):
                    moves.append((now, mid, was["room"], w["room"], w.get("piece") or "", w.get("why") or ""))
            self._was[mid] = w
        for mid in [m for m in self._was if m not in self.where]:
            del self._was[mid]
        return moves

    def been(self, mid: str, now: float | None = None) -> tuple[float, float]:
        """Seconds she has been in this room, and at this very seat (0, 0: out, or asleep)."""
        w = self.where.get(mid)
        if not w or w.get("pose") == "out" or w.get("why") in self.ASLEEP:
            return 0.0, 0.0
        now = self.now() if now is None else now
        seat = now - w["since"] if w.get("piece") and w.get("since") else 0.0
        return max(0.0, now - (w.get("arrived") or w.get("since") or now)), max(0.0, seat)

    def save(self) -> None:
        moves = self._stamp()
        doc = json.dumps(
            {
                "rooms": self.rooms,
                "doors": self.doors,
                "floors": self.floors,
                "pieces": self.pieces,
                "kinds": self.kinds,
                "kind_changes": self.kind_changes,
                "where": self.where,
            },
            ensure_ascii=False,
        )
        self.db.execute(
            "INSERT INTO house (id, doc, revision, updated_at) VALUES (1, ?, 1, ?) ON CONFLICT (id) "
            "DO UPDATE SET doc = excluded.doc, revision = revision + 1, updated_at = excluded.updated_at",
            (doc, self.now()),
        )
        for move in moves:
            self.db.execute(
                "INSERT INTO moves (at, member, from_room, to_room, piece, why) VALUES (?, ?, ?, ?, ?, ?)", move
            )
        self.revision = self.db.one("SELECT revision FROM house WHERE id = 1")["revision"]

    # ---- who lives here ----

    @_locked
    def ensure(self, members: list[dict]) -> bool:
        """Every member has a bedroom and a place; a new house gets the default rooms. ``members``: id, name,
        colour, and whether she is at home.

        A bedroom keeps the name it was given ("小林的卧室") until the owner renames it, following her
        name until then. When a member leaves, her room stays, as a plain room the owner may clear out.
        A member who is away is out of the house; when she is back, she is in her bedroom.
        """
        changed = False
        ids = {m["id"] for m in members}
        fresh = not self.rooms
        if fresh:
            first = first_layout(members)
            self.rooms, self.doors, self.pieces = first["rooms"], first["doors"], first["pieces"]
        new_rooms = []
        for member in members:
            room = next((r for r in self.rooms if r.get("owner") == member["id"]), None)
            name = f"{member['name']}的卧室"
            if room is None:
                room = {
                    "id": bedroom(member["id"]),
                    "name": name,
                    "icon": "🛏️",
                    "shared": False,
                    "owner": member["id"],
                    "auto_name": True,
                    "size": list(BEDROOM_SIZE),
                    "palette": palette_for(member.get("color", "")),
                }
                self.rooms.append(room)
                new_rooms.append(room)
            elif room.get("auto_name") and room["name"] != name:
                room["name"] = name
                changed = True
        for room in self.rooms:
            if room.get("owner") and room["owner"] not in ids:  # she left: the room stays, nobody's now
                room.pop("owner")
                room.update(shared=True, auto_name=False)
                for piece in self.pieces:
                    if piece["room"] == room["id"]:
                        piece["owner"] = ""
                changed = True
        if not fresh:
            for room in new_rooms:
                self._add_bedroom(room)
                self.pieces.extend(furnish(room, "bedroom", room["owner"]))
        for mid in [m for m in self.where if m not in ids]:
            del self.where[mid]
            changed = True
        for member in members:
            here = self.where.get(member["id"])
            if not member.get("at_home", True):
                if here is None or here["pose"] != "out":
                    self.where[member["id"]] = {"room": None, "pose": "out", "since": self.now()}
                    changed = True
            elif here is None or here["pose"] == "out" or not any(r["id"] == here["room"] for r in self.rooms):
                self._go_home(member["id"])
                changed = True
        if not fresh and self._mend_doors():
            changed = True
        if fresh or new_rooms or changed:
            self.save()
            return True
        return False

    # ---- changes the owner makes, and undoing them ----

    def _shape(self) -> str:
        return json.dumps({k: getattr(self, k) for k in SHAPE}, ensure_ascii=False, sort_keys=True)

    def _restore(self, shape: str) -> None:
        old = {p["id"]: p for p in self.pieces}
        for k, v in json.loads(shape).items():
            setattr(self, k, v)
        self._settle_where({p["id"] for p in self.pieces if old.get(p["id"]) != p})

    @_locked
    def edit(self, what: str | Callable, change: Callable, *args, **kwargs):
        """Make one change (``change(*args)``, a method of this house) and keep it in 家里的变化, with the house
        as it was, so it can be undone. A change that fails leaves the house exactly as it was. ``what`` can be
        worked out from what the change returned, when it takes the change to know."""
        before = self._shape()
        try:
            result = change(*args, **kwargs)
        except Exception:
            self._restore(before)
            self.save()
            raise
        if self._shape() != before:
            said = what(result) if callable(what) else what
            self.db.execute("INSERT INTO house_history (at, what, doc) VALUES (?, ?, ?)", (self.now(), said, before))
            self.db.execute(
                "DELETE FROM house_history WHERE id NOT IN (SELECT id FROM house_history ORDER BY id DESC LIMIT ?)",
                (HISTORY_KEPT,),
            )
        return result

    # ---- whole layouts (lively.md, 108): kept, swapped, brought in from a file, back to the first one ----

    def layout(self) -> dict:
        """The house's shape as it stands, to keep or send: rooms, doors, floors, furniture, and the owner's own
        kinds of furniture standing in it. Not where anyone is."""
        used = {p["type"] for p in self.pieces}
        doc = json.loads(json.dumps({k: getattr(self, k) for k in ("rooms", "doors", "floors", "pieces")}))
        doc["kinds"] = {kid: json.loads(json.dumps(k)) for kid, k in self.kinds.items() if kid in used}
        return doc

    @staticmethod
    def _checked_layout(layout) -> dict:
        """A layout's parts, each the shape the house needs; PlacementError when it is not a layout at all."""
        bad = PlacementError("这个布局看不懂：房间、门或家具的格式不对")
        if not isinstance(layout, dict):
            raise bad
        rooms, doors = layout.get("rooms"), layout.get("doors") or []
        floors, pieces = layout.get("floors") or [{"level": 0, "name": FLOOR_NAMES[0]}], layout.get("pieces") or []
        kinds = layout.get("kinds") or {}
        if not all(isinstance(x, list) for x in (rooms, doors, floors, pieces)) or not isinstance(kinds, dict):
            raise bad
        if not rooms or len(rooms) > LAYOUT_ROOMS or len(pieces) > LAYOUT_PIECES:
            raise PlacementError(f"布局里要有房间，最多 {LAYOUT_ROOMS} 间、{LAYOUT_PIECES} 件家具")
        levels = set()
        for f in floors:
            if not isinstance(f, dict) or not isinstance(f.get("level"), int) or not 0 <= f["level"] < MAX_FLOORS:
                raise bad
            levels.add(f["level"])
        if 0 not in levels:
            raise bad
        seen = set()
        for r in rooms:
            ok = (
                isinstance(r, dict)
                and isinstance(r.get("id"), str)
                and r["id"]
                and r["id"] not in seen
                and isinstance(r.get("name"), str)
                and all(
                    isinstance(r.get(k), list) and len(r[k]) == 2 and all(isinstance(v, int) for v in r[k])
                    for k in ("at", "size")
                )  # fmt: skip
                and all(ROOM_CELLS[0] <= v <= ROOM_CELLS[1] for v in r["size"])
                and r.get("level", 0) in levels
            )
            if not ok:
                raise bad
            seen.add(r["id"])
        for d in doors:
            if not (isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("line"), str)):
                raise bad
        for piece in pieces:
            if not (isinstance(piece, dict) and all(isinstance(piece.get(k), str) for k in ("id", "type", "room"))):
                raise bad
        for kid, kind in kinds.items():
            own = kid.startswith(("own/", "lib/"))
            if not (own and isinstance(kind, dict) and isinstance(kind.get("model"), dict)):
                raise bad
        return json.loads(json.dumps({"rooms": rooms, "doors": doors, "floors": floors, "pieces": pieces,
                                      "kinds": kinds}))  # fmt: skip

    @_locked
    def take_layout(self, layout: dict, members: list[dict], fresh_ids: bool = False) -> dict:
        """Put the house in the shape of ``layout`` (one change, undone like any other: run it through edit()).
        Its bedrooms go to these members: each her own where it was hers, the rest in order to whoever has none;
        one left over is a plain room, and whoever is still without one gets a new one, as on joining.
        Furniture of a kind this home does not know, or that does not fit where it stood, is left out.
        ``fresh_ids``: a layout from another home, its furniture given ids of this one's, so nothing here (a
        picture on a wall, a plant in a pot) is taken to stand on a piece of it. Returns what came of it."""
        doc = self._checked_layout(layout)
        rooms, pieces = doc["rooms"], doc["pieces"]
        for kid, kind in doc["kinds"].items():
            if kid not in self.kinds:
                self.kinds[kid] = kind
        if fresh_ids:
            new = {p["id"]: furniture.new_id() for p in pieces}
            for piece in pieces:
                piece["id"] = new[piece["id"]]
                if piece.get("on"):
                    piece["on"] = new.get(piece["on"], "")
        # Bedrooms: hers stays hers; the others in order to whoever has none; one over is anybody's.
        ids = [m["id"] for m in members]
        named = {m["id"]: m["name"] for m in members}
        kept, spare = set(), []
        for room in rooms:
            if room.get("owner") in named and room["owner"] not in kept:
                kept.add(room["owner"])
            elif room.get("owner") or "bedroom" in room:
                spare.append(room)
        spare.sort(key=lambda r: r.get("bedroom", LAYOUT_ROOMS))
        lacking = [mid for mid in ids if mid not in kept]
        moved = {}
        for room, mid in zip(spare, lacking, strict=False):
            if any(r["id"] == bedroom(mid) for r in rooms if r is not room):
                continue  # her room's name is taken in this layout: she is given one as on joining
            moved[room["id"]] = bedroom(mid)
            room.update(id=bedroom(mid), owner=mid, shared=False)
            if room.get("auto_name", True):
                room.update(name=f"{named[mid]}的卧室", auto_name=True)
        for room in spare:
            if room.get("owner") not in named or room["id"] != bedroom(room["owner"]):
                room.pop("owner", None)
                room.update(shared=True, auto_name=False)
                if room["name"].endswith("的卧室"):
                    room["name"] = SPARE_BEDROOM
        owners = {r["id"]: r.get("owner", "") for r in rooms}
        for room in rooms:
            room.pop("bedroom", None)
        skipped = []
        self.rooms, self.doors, self.floors, self.pieces = rooms, doc["doors"], doc["floors"], []
        kinds = self.all_kinds()
        for piece in sorted(pieces, key=lambda x: bool(x.get("on"))):
            piece["room"] = moved.get(piece["room"], piece["room"])
            piece["owner"] = owners.get(piece["room"], "")
            for private in ("tools", "changed_by", "change_reason"):
                if private in piece and fresh_ids:
                    piece.pop(private)
            kind = kinds.get(piece["type"])
            try:
                if kind is None or piece["room"] not in owners:
                    raise PlacementError("")
                self._fits(piece)
                if not piece.get("on"):
                    self._check_floors(piece, self.pieces)
            except (PlacementError, KeyError, TypeError, ValueError, IndexError):
                skipped.append((kind or {}).get("name") or piece.get("name") or piece["type"])
                continue
            self.pieces.append(piece)
        self._settle_where({p["id"] for p in self.pieces})
        self.ensure(members)
        self.save()
        return {"rooms": len(self.rooms), "pieces": len(self.pieces), "skipped": skipped}

    def history(self) -> list[dict]:
        """家里的变化, latest first."""
        return self.db.all("SELECT id, at, what FROM house_history ORDER BY id DESC")

    @_locked
    def undo(self) -> str | None:
        """Put the house back as it was before the latest change. Returns what was undone, or None."""
        last = self.db.one("SELECT id, what, doc FROM house_history ORDER BY id DESC LIMIT 1")
        if last is None:
            return None
        self._restore(last["doc"])
        self.db.execute("DELETE FROM house_history WHERE id = ?", (last["id"],))
        self.save()
        return last["what"]

    def _settle_where(self, moved=()) -> None:
        """After the house changed under them: whoever sits on something still there stays on it; whoever's
        seat moved (``moved``: piece ids) or went gets up and stands about where she was; whoever's room went
        goes back to her own."""
        pieces = {p["id"]: p for p in self.pieces}
        rooms = {r["id"] for r in self.rooms}
        kinds = self.all_kinds()
        for mid, w in list(self.where.items()):
            if w["pose"] == "out":
                continue
            piece = pieces.get(w.get("piece") or "")
            kind = kinds.get(piece["type"], {}) if piece else {}
            uses = kind.get("uses", [])
            still = (
                piece
                and piece["id"] not in moved
                and w["use"] < len(uses)
                and uses[w["use"]]["pose"] == w["pose"]
                and interactions.needs(kind.get("interactions", []), w["pose"])
            )
            if still:
                self.where[mid] = {
                    **self._seat(piece, w["use"], w.get("does", "")),
                    "since": w["since"],
                    **({"why": w["why"]} if w.get("why") else {}),
                }
            elif w["room"] in rooms:
                if w.get("piece") or not self._clear(w["room"], w["at"]):
                    self.where[mid] = self.standing_spot(w["room"], mid, tuple(w["at"]))
            else:
                self._go_home(mid)

    def _clear(self, rid: str, at) -> bool:
        """Whether a spot (metres) is still free floor inside a room."""
        room = self.checked_room(rid)
        i, j = int(at[0] / CELL) - room["at"][0], int(at[1] / CELL) - room["at"][1]
        if not (0 <= i < room["size"][0] and 0 <= j < room["size"][1]):
            return False
        kinds = self.all_kinds()
        return not any(
            p["room"] == rid
            and kinds.get(p["type"], {}).get("blocks")
            and (i, j) in furniture.footprint(p, kinds[p["type"]])
            for p in self.pieces
        )

    # ---- where everyone is ----
    # A place: the room, and either a seat (a piece and which of its uses, "sit" or "lie") or a spot to stand
    # on; "at" is where, in metres across the house, and "face" the way she looks (degrees, 0 = +z).

    def _taken(self, but: str = "") -> tuple[set[tuple[str, int]], list[tuple[float, float]]]:
        """Seats someone is on, and where people stand (leaving out one member)."""
        seats, standing = set(), []
        for mid, w in self.where.items():
            if mid == but or w["pose"] == "out":
                continue
            if w.get("piece"):
                seats.add((w["piece"], w["use"]))
            elif w.get("at"):
                standing.append(tuple(w["at"]))
        return seats, standing

    def _seat(self, piece: dict, use: int, does: str = "") -> dict:
        """Her place on a seat (or in a bed) of a piece; ``does``: what she is doing there, if more than
        sitting or lying (playing at a computer…), for the page to show."""
        s = self.spots(piece)[use]
        place = {
            "room": piece["room"],
            "piece": piece["id"],
            "use": use,
            "pose": s["pose"],
            "at": [s["x"], s["z"]],
            "face": s["face"],
            "since": self.now(),
        }
        return {**place, "does": does} if does else place

    def free_seats(self, rid: str, but: str = "", poses=("sit",)) -> list[tuple[dict, int]]:
        """Seats in a room nobody is on: sofas and armchairs first, then the rest, in the order they stand."""
        taken, _ = self._taken(but)
        kinds = self.all_kinds()
        out = []
        for p in self.pieces:
            kind = kinds.get(p["type"])
            if p["room"] != rid or "wall" in p or not kind:
                continue
            for i, use in enumerate(kind["uses"]):
                if (
                    use["pose"] in poses
                    and interactions.needs(kind.get("interactions", []), use["pose"])
                    and (p["id"], i) not in taken
                ):
                    out.append((p, i))
        return sorted(out, key=lambda pi: kinds[pi[0]["type"]].get("category") not in ("sofa", "seat"))

    def standing_spot(
        self, rid: str, but: str = "", near: tuple[float, float] | None = None, look: tuple[float, float] | None = None
    ) -> dict:
        """A free cell in a room to stand on, clear of furniture, doorways and other people, near ``near``
        (the middle of the room unless said). She faces ``look``, or the middle. Not in the cells along the walls
        when there is any other (lively.md, 122): their middle is 13 cm from a wall's face, and she stood in the
        wall and in the picture she had gone up to look at."""
        room = self.checked_room(rid)
        kinds = self.all_kinds()
        blocked = furniture.door_cells(room)
        for p in self.pieces:
            if p["room"] == rid and kinds.get(p["type"], {}).get("blocks"):
                blocked |= furniture.footprint(p, kinds[p["type"]])
        _, standing = self._taken(but)
        x0, z0 = room["at"][0] * CELL, room["at"][1] * CELL
        middle = (x0 + room["size"][0] * CELL / 2, z0 + room["size"][1] * CELL / 2)
        target = near or middle
        best = None
        for i in range(room["size"][0]):
            for j in range(room["size"][1]):
                if (i, j) in blocked:
                    continue
                x, z = x0 + (i + 0.5) * CELL, z0 + (j + 0.5) * CELL
                if any(abs(x - a) < 0.6 and abs(z - b) < 0.6 for a, b in standing):
                    continue
                d = (x - target[0]) ** 2 + (z - target[1]) ** 2
                if i in (0, room["size"][0] - 1) or j in (0, room["size"][1] - 1):
                    d += BY_WALL
                if best is None or d < best[0]:
                    best = (d, x, z)
        x, z = (best[1], best[2]) if best else target
        toward = look or middle
        # Degrees clockwise, as furniture is turned (furniture.spot): 90 looks towards -x. It was worked out the
        # other way round, and she stood by a thing looking at its mirror image.
        face = round(math.degrees(math.atan2(x - toward[0], toward[1] - z))) % 360 if (x, z) != toward else 0
        return {
            "room": rid,
            "piece": None,
            "use": None,
            "pose": "stand",
            "at": [x, z],
            "face": face,
            "since": self.now(),
        }

    # ---- rooms by what they are for (lively.md, 33): the rules go by a room's purpose, not by which room it was ----

    def room_of(self, purpose: str) -> str | None:
        """The room that is for this, by id: the one the house came with while it still is, else the first the
        owner said so of. Never one nobody can get into. None: the house has no such room."""
        shut = self.shut_rooms()
        found = [r for r in self.rooms if purpose_of(r) == purpose and r["id"] not in shut]
        found.sort(key=lambda r: r["id"] != purpose)
        return found[0]["id"] if found else None

    def gathering_room(self) -> str:
        """Where the family comes together, and where two go to talk when they are apart: the living room; in a
        house without one, the biggest room they share."""
        living = self.room_of("living")
        if living:
            return living
        shut = self.shut_rooms()
        rooms = [r for r in self.rooms if r.get("kind") != "hall" and not r.get("owner")]
        rooms = [r for r in rooms if r["id"] not in shut] or rooms or self.rooms
        return max(rooms, key=lambda r: r["size"][0] * r["size"][1])["id"]

    def _go_home(self, mid: str) -> None:
        """Back in her bedroom: at her desk, on the edge of her bed, or just standing about."""
        room = next((r for r in self.rooms if r.get("owner") == mid), None)
        if room is None:
            self.where[mid] = self.standing_spot(self.gathering_room(), mid)
            return
        seats = self.free_seats(room["id"], mid)
        roll = self.rng.random()
        if seats and roll < 0.7:
            kinds = self.all_kinds()
            desk = [s for s in seats if kinds[s[0]["type"]].get("category") in ("desk", "computer")]
            pick = desk[0] if desk and roll < 0.4 else self.rng.choice(seats)
            self.where[mid] = self._seat(*pick)
        else:
            self.where[mid] = self.standing_spot(room["id"], mid)

    @_locked
    def gather(self, members: list[str], rid: str = "", why: str = "") -> bool:
        """These members come to a room (not said: where the family gathers) and sit down; when the seats run
        out, the rest stand about. ``why`` is kept with her place ("talk": she came to talk, and goes back when
        it has gone quiet)."""
        rid = rid or self.gathering_room()
        self.room(rid)
        moved = False
        for mid in members:
            here = self.where.get(mid)
            if here is None or here["pose"] == "out" or here["room"] == rid:
                continue
            seats = self.free_seats(rid, mid)
            self.where[mid] = self._seat(*seats[0]) if seats else self.standing_spot(rid, mid)
            if why:
                self.where[mid]["why"] = why
            moved = True
        if moved:
            self.save()
        return moved

    TALK_NEAR = 2.5  # metres: further than this from the one she has come to talk to, she goes over

    @_locked
    def face_each_other(self, member_id: str, other_id: str) -> bool:
        """Two in one room about to talk (lively.md, 86): she, standing with nothing in hand, goes over to the other
        if they are far apart, and turns to her; the other, standing with nothing in hand, turns to her too. One
        busy with something (down by the cat, at the fridge) keeps facing what she is at, and one sitting keeps her
        seat. Grok stood talking to Codex with her back to her. Whether anyone moved or turned."""
        mine, theirs = self.where.get(member_id), self.where.get(other_id)
        if not (mine and theirs and mine.get("at") and theirs.get("at")) or mine.get("room") != theirs.get("room"):
            return False
        free = lambda w: w.get("pose") == "stand" and not w.get("does")  # noqa: E731 - standing, nothing in hand
        changed = False
        if free(mine) and math.dist(mine["at"], theirs["at"]) > self.TALK_NEAR:
            spot = self.standing_spot(mine["room"], member_id, near=tuple(theirs["at"]), look=tuple(theirs["at"]))
            self.where[member_id] = {**spot, **{k: mine[k] for k in ("why", "doing", "until", "then") if k in mine}}
            changed = True
        for me, other in ((member_id, other_id), (other_id, member_id)):
            w, o = self.where[me], self.where[other]
            if not free(w) or w["at"] == o["at"]:
                continue
            face = round(math.degrees(math.atan2(w["at"][0] - o["at"][0], o["at"][1] - w["at"][1]))) % 360
            if face != w.get("face"):
                w["face"] = face
                changed = True
        if changed:
            self.save()
        return changed

    def _centre(self, piece: dict) -> tuple[float, float]:
        room = self.room(piece["room"])
        kind = self.all_kinds()[piece["type"]]
        tw, td = furniture.turned_size(kind["size"], piece["turn"])
        return ((room["at"][0] + piece["at"][0] + tw / 2) * CELL, (room["at"][1] + piece["at"][1] + td / 2) * CELL)

    @_locked
    def writing_places(self, member_id: str) -> list[dict]:
        """What she can sit down at and write: in her own room first, then the shared rooms. Not someone else's
        bedroom, not a shut room."""
        kinds, shut = self.all_kinds(), self.shut_rooms()
        mine, shared = [], []
        for piece in self.pieces:
            if "write" not in kinds.get(piece["type"], {}).get("interactions", []) or piece["room"] in shut:
                continue
            owner = self.room(piece["room"]).get("owner")
            if owner == member_id:
                mine.append(piece)
            elif not owner:
                shared.append(piece)
        return mine + shared

    def wander(self, mid: str, how: str, a, b=None, does: str = "", look=None) -> bool:
        """The life layer moves her: onto a seat (``"seat", piece, use``), or to stand in a room, by a piece if
        given (``"stand", room id, piece``; or by a spot ``(x, z)``, where someone is). ``does``: what she does
        there (an interaction). ``look``: the spot ``(x, z)`` she faces standing there, when it is not the one
        she stands by. Nothing is recorded but where she now is."""
        here = self.where.get(mid)
        if here is None or here["pose"] == "out":
            return False
        if how == "seat":
            if (a["id"], b) in self._taken(mid)[0]:
                return False
            self.where[mid] = self._seat(a, b, does)
        else:
            near = (self._centre(b) if isinstance(b, dict) else (float(b[0]), float(b[1]))) if b else None
            self.where[mid] = self.standing_spot(a, mid, near, look=look or near)
            if does:
                self.where[mid]["does"] = does
        self.save()
        return True

    SHOULDER = 2  # cells from one to the next in a row (a metre)
    IN_FRONT = 6  # cells of clear floor in front of a row that count for it: where they are seen from

    @_locked
    def line_up(self, members: list[str], rid: str) -> dict | None:
        """These members stand in a row in a room, a metre apart and all facing the same way, for a picture taken
        from in front of them (lively.md, 52). Where the floor in front of them is clearest, backs to whatever
        is behind; no run of floor long enough, in two rows, the back one in the gaps of the front one. Each is
        marked busy ("activity") where she stands. Returns the way they face, or None: no room for them, and
        nobody was moved."""
        room = self.checked_room(rid)
        kinds = self.all_kinds()
        blocked = furniture.door_cells(room)
        for p in self.pieces:
            if p["room"] == rid and kinds.get(p["type"], {}).get("blocks"):
                blocked |= furniture.footprint(p, kinds[p["type"]])
        x0, z0 = room["at"][0] * CELL, room["at"][1] * CELL
        for mid, w in self.where.items():  # whoever else stands or sits about here is not walked into
            if mid not in members and w.get("room") == rid and w.get("at"):
                blocked.add((int((w["at"][0] - x0) / CELL), int((w["at"][1] - z0) / CELL)))
        width, depth = room["size"]
        n = len([m for m in members if self.where.get(m) and self.where[m]["pose"] != "out"])
        if not n:
            return None

        def free(i: int, j: int) -> bool:
            return 0 <= i < width and 0 <= j < depth and (i, j) not in blocked

        def clear(cells: list[tuple[int, int]], step: tuple[int, int]) -> int:
            """Cells of free floor straight ahead of each of them, as far as it goes."""
            total = 0
            for i, j in cells:
                for k in range(1, self.IN_FRONT + 1):
                    if not free(i + step[0] * k, j + step[1] * k):
                        break
                    total += 1
            return total

        best = None
        for rows in ((n,), (n - n // 2, n // 2)) if n > 1 else ((1,),):
            for step, face in (((0, 1), 0), ((0, -1), 180), ((1, 0), 270), ((-1, 0), 90)):
                along = (1, 0) if step[0] == 0 else (0, 1)  # the row runs across the way they face
                for i in range(width):
                    for j in range(depth):
                        cells = [(i + along[0] * self.SHOULDER * k, j + along[1] * self.SHOULDER * k)
                                 for k in range(rows[0])]  # fmt: skip
                        front = list(cells)
                        if len(rows) > 1:  # the back row: a metre behind, in the gaps
                            cells += [
                                (
                                    i + along[0] * (self.SHOULDER * k + 1) - step[0] * self.SHOULDER,
                                    j + along[1] * (self.SHOULDER * k + 1) - step[1] * self.SHOULDER,
                                )
                                for k in range(rows[1])
                            ]
                        if not all(free(*c) for c in cells):
                            continue
                        middle = sum(c[0] * along[0] + c[1] * along[1] for c in front) / len(front)
                        off = abs(middle - ((width if along[0] else depth) - 1) / 2)
                        score = (clear(front, step) * 10 - off, -i, -j)
                        if best is None or score > best[0]:
                            best = (score, cells, face, along)
            if best:
                break
        if best is None:
            return None
        _, cells, face, along = best
        here = [m for m in members if self.where.get(m) and self.where[m]["pose"] != "out"]
        # In the order they already stand in across the room, so that they cross as little as may be on the way.
        here.sort(key=lambda m: (self.where[m].get("at") or [0, 0])[0 if along[0] else 1])
        for mid, (i, j) in zip(here, cells, strict=True):
            self.where[mid] = {
                "room": rid,
                "piece": None,
                "use": None,
                "pose": "stand",
                "at": [x0 + (i + 0.5) * CELL, z0 + (j + 0.5) * CELL],
                "face": face,
                "since": self.now(),
                "why": "activity",
            }
        self.save()
        return {"face": face}

    @_locked
    def break_up(self, members: list[str], rid: str) -> None:
        """The picture is taken: each of them standing in the room sits down where there is a seat, and the rest
        stay standing about. Nobody is sent back to where she came from: they are together now."""
        for mid in members:
            w = self.where.get(mid)
            if not w or w.get("room") != rid or w.get("piece") or w["pose"] == "out":
                continue
            seats = self.free_seats(rid, mid)
            if seats:
                self.where[mid] = self._seat(*seats[0])
            else:
                w.pop("why", None)
        self.save()

    FACING = 50  # degrees: a seat faces the TV when it is turned towards it within this
    WATCH_FROM = 7.0  # metres: no farther than this

    def facing_seats(self, piece: dict, mid: str = "") -> list[tuple[dict, int]]:
        """Free seats in the piece's room turned towards it (a sofa across from the TV), nearest first."""
        cx, cz = self._centre(piece)
        out = []
        for p, use in self.free_seats(piece["room"], mid):
            if p["id"] == piece["id"]:
                continue
            s = self.spots(p)[use]
            dx, dz = cx - s["x"], cz - s["z"]
            far = math.hypot(dx, dz)
            if not 0.3 < far <= self.WATCH_FROM:
                continue
            toward = math.degrees(math.atan2(-dx, dz))  # clockwise, as the seat's own angle is
            off = abs((toward - s["face"] + 180) % 360 - 180)
            if off <= self.FACING:
                out.append((far, p, use))
        return [(p, use) for _, p, use in sorted(out, key=lambda o: o[0])]

    @_locked
    def watch(self, mid: str, piece: dict) -> bool:
        """She watches the TV: on a seat facing it, or, none free, standing in front of it."""
        seats = self.facing_seats(piece, mid)
        if seats:
            return self.wander(mid, "seat", seats[0][0], seats[0][1], "watch")
        return self.wander(mid, "stand", piece["room"], piece, "watch")

    @_locked
    def hold(self, mid: str, why: str) -> None:
        """Mark what she is busy with where she is (the life layer leaves her alone meanwhile)."""
        w = self.where.get(mid)
        if w and w["pose"] != "out" and w.get("why") != why:
            w["why"] = why
            self.save()

    @_locked
    def release(self, mid: str, why: str) -> None:
        w = self.where.get(mid)
        if w and w.get("why") == why:
            del w["why"]
            self.save()

    @_locked
    def settle(self, mid: str, doing: str, until: float, then: str = "") -> None:
        """What she is doing here, in her own words, until when, and what she means to do after (lively.md, 3)."""
        w = self.where.get(mid)
        if w and w["pose"] != "out":
            w.update(doing=doing, until=until, then=then)
            self.save()

    @_locked
    def lie_down(self, mid: str, why: str = "sleep") -> bool:
        """Bedtime: she lies in a bed in her own room (or stands there, if it has none free). ``why``: "sleep", or
        "offline" when her plan has run out, "tired" when her day's energy is spent (lively.md, 93)."""
        room = next((r for r in self.rooms if r.get("owner") == mid), None)
        if room is None:
            return False
        beds = self.free_seats(room["id"], mid, poses=("lie",))
        self.where[mid] = {**(self._seat(*beds[0]) if beds else self.standing_spot(room["id"], mid)), "why": why}
        self.save()
        return True

    @_locked
    def send_home(self, members: list[str]) -> None:
        """These members go back to their bedrooms."""
        for mid in members:
            here = self.where.get(mid)
            if (
                here is not None
                and here["pose"] != "out"
                and (here["room"] != bedroom(mid) or here["pose"] == "lie" or here.get("why") in self.ASLEEP)
            ):
                self._go_home(mid)
        self.save()

    def _add_bedroom(self, room: dict) -> None:
        """A new bedroom goes at the end of the bedroom row, the hallway in front stretching to reach it;
        if something stands there already, next to a hallway like any new room. It gets a door."""
        room.update(kind="room", level=0)
        beds = [r for r in self.rooms if r["id"].startswith("bed-") and "at" in r and r.get("level", 0) == 0]
        room["at"] = [max((floorplan.box(r)[2] for r in beds), default=0), 0]
        if any(floorplan.overlaps(room, r) for r in self.rooms if r is not room and "at" in r):
            del room["at"]
            floorplan.place_room(room, [r for r in self.rooms if "at" in r and r is not room], self.doors)
        else:
            floorplan.stretch_hall_to(room, self.rooms)
        door = floorplan.auto_door(room, [r for r in self.rooms if "at" in r])
        if door:
            self.doors.append(door)

    # ---- looking things up ----

    def all_kinds(self) -> dict[str, dict]:
        """Every kind of furniture: the house's own and its own made ones, with what the owner changed."""
        out = {**KINDS, **self.kinds}
        for kid, change in self.kind_changes.items():
            if kid in out:
                out[kid] = {**out[kid], **change}
        return out

    # ---- the owner's own kinds of furniture (models.md, 2) ----

    def _own(self, kid: str) -> dict:
        if kid not in self.kinds:
            raise PlacementError("只能改自己加的家具" if kid in KINDS else "没有这种家具")
        return self.kinds[kid]

    @staticmethod
    def measure(model: dict) -> tuple[list[int], float]:
        """Cells across and deep, and metres high, of a model at its scale."""
        try:
            x0, y0, z0, x1, y1, z1 = (float(v) for v in model["box"])
            scale = float(model.get("scale", 1))
        except (KeyError, TypeError, ValueError):
            raise PlacementError("量不出模型有多大") from None
        w, d, h = (x1 - x0) * scale, (z1 - z0) * scale, (y1 - y0) * scale
        # As thin as a picture frame or a rug (a centimetre) on one side, but not a speck: 5 cm at least across.
        if not all(0.01 <= v <= 20 for v in (w, d, h)) or max(w, d, h) < 0.05:
            raise PlacementError(f"按现在的比例它有 {w:.2f} × {d:.2f} × {h:.2f} 米：比例要改一改")
        return [catalog.cells(w), catalog.cells(d)], round(h, 3)

    @_locked
    def add_kind(self, kind: dict) -> dict:
        """A kind of the owner's own (a model they uploaded); it can be placed like any other."""
        kind["size"], kind["height"] = self.measure(kind["model"])
        if kind.get("category", "decor") not in interactions.CATEGORIES:
            raise PlacementError("没有这个类别")
        self.kinds[kind["id"]] = kind
        self.save()
        return kind

    @_locked
    def change_kind(self, kid: str, changes: dict) -> dict:
        """Its name, category (what it can do follows), or scale (it must still fit where it stands)."""
        kind = self._own(kid)
        if "name" in changes:
            name = " ".join(str(changes["name"] or "").split())[:20]
            if not name:
                raise PlacementError("给它起个名字")
            kind["name"] = name
        if "category" in changes:
            if changes["category"] not in interactions.CATEGORIES:
                raise PlacementError("没有这个类别")
            kind["category"] = changes["category"]
            can = interactions.supported(kind["category"])
            kind["interactions"] = [i for i in kind.get("interactions", []) if i in can]
            kind["uses"] = [u for u in kind["uses"] if interactions.needs(kind["interactions"], u["pose"])]
        if "scale" in changes:
            try:
                kind["model"]["scale"] = float(changes["scale"])
            except (TypeError, ValueError):
                raise PlacementError("比例要写数字") from None
            kind["size"], kind["height"] = self.measure(kind["model"])
            w, d = kind["size"]
            kind["uses"] = [u for u in kind["uses"] if u["at"][0] <= w and u["at"][1] <= d]
            for piece in [p for p in self.pieces if p["type"] == kid]:
                self._fits(piece, pieces=[p for p in self.pieces if p["id"] != piece["id"]])
        if "mount" in changes:
            mount = changes["mount"]
            if mount not in MOUNTS:
                raise PlacementError("摆法只有放地上、挂墙上、都行三种")
            placed = [p for p in self.pieces if p["type"] == kid]
            if mount == "wall" and any("wall" not in p for p in placed):
                raise PlacementError("家里有一件摆在地上：先把它收起来，或者选「都行」")
            if mount == "floor" and any("wall" in p for p in placed):
                raise PlacementError("家里有一件挂在墙上：先把它收起来，或者选「都行」")
            kind["mount"] = mount
        if "wall_y" in changes:
            try:
                y = round(float(changes["wall_y"]), 2)
            except (TypeError, ValueError):
                raise PlacementError("挂多高要写数字（米）") from None
            if not 0 <= y <= WALL_TALL:
                raise PlacementError(f"挂多高要在 0 到 {WALL_TALL} 米之间")
            kind["wall_y"] = y
        self.kind_changes.pop(kid, None)
        self._settle_where()
        self.save()
        return kind

    @_locked
    def set_tags(self, kid: str, tags: list) -> dict:
        """The owner's tags for a kind (lively.md, 55): the house's own keep theirs as a change (back to how they
        came, the change goes); the owner's own have them on themselves."""
        kind = self.all_kinds().get(kid)
        if kind is None:
            raise PlacementError("没有这种家具")
        clean = kind_tags(tags)
        if kid in self.kinds:
            self.kinds[kid]["tags"] = clean
        else:
            rest = {k: v for k, v in self.kind_changes.get(kid, {}).items() if k != "tags"}
            if clean != KINDS[kid].get("tags", []):
                rest["tags"] = clean
            if rest:
                self.kind_changes[kid] = rest
            else:
                self.kind_changes.pop(kid, None)
        self.save()
        return self.all_kinds()[kid]

    @_locked
    def set_picture(self, kid: str, area: dict | None) -> dict:
        """Where on a frame's front a picture hung in it is drawn (lively.md, 54): any frame, the house's own or
        the owner's; ``None`` back to the middle of it."""
        kind = self.all_kinds().get(kid)
        if kind is None:
            raise PlacementError("没有这种家具")
        if kind.get("category") != "frame":
            raise PlacementError("只有相框能放图片：先把类别改成相框")
        clean = None if area is None else picture_area(area)
        if kid in self.kinds:
            if clean is None:
                self.kinds[kid].pop("picture", None)
            else:
                self.kinds[kid]["picture"] = clean
        else:
            rest = {k: v for k, v in self.kind_changes.get(kid, {}).items() if k != "picture"}
            if clean is not None:
                rest["picture"] = clean
            if rest:
                self.kind_changes[kid] = rest
            else:
                self.kind_changes.pop(kid, None)
        self.save()
        return self.all_kinds()[kid]

    @_locked
    def remove_kind(self, kid: str) -> None:
        self._own(kid)
        if any(p["type"] == kid for p in self.pieces):
            raise PlacementError("家里还摆着这种家具：先把它们收起来")
        del self.kinds[kid]
        self.save()

    @_locked
    def set_kind_tools(self, kid: str, ids: list[str]) -> dict:
        """The tools a kind can carry (server ids; tool-cards.md, 2). None of its pieces has one until it is
        turned on for that piece; a tool it can no longer carry goes off its pieces."""
        if kid not in self.all_kinds():
            raise PlacementError("没有这种家具")
        clean = list(dict.fromkeys(str(i) for i in ids or []))
        if kid in self.kinds:
            self.kinds[kid]["tools"] = clean
        else:
            self.kind_changes[kid] = {**self.kind_changes.get(kid, {}), "tools": clean}
        for p in self.pieces:
            if p["type"] == kid and p.get("tools"):
                p["tools"] = {sid: t for sid, t in p["tools"].items() if sid in clean}
        self.save()
        return self.all_kinds()[kid]

    # ---- the tools turned on for each piece, and who may use them (tool-cards.md, 3) ----

    def users_of(self, piece: dict, sid: str) -> list[str] | None:
        """Who may use this tool on this piece: as the owner chose, else a bedroom's piece is its owner's alone
        and the rest everyone's (None)."""
        users = ((piece.get("tools") or {}).get(sid) or {}).get("users")
        if users is not None:
            return users
        owner = self.room(piece["room"]).get("owner")
        return [owner] if owner else None

    def tool_pieces(self, sid: str, member_id: str) -> list[dict]:
        """The pieces this tool is turned on for that she may use: in her bedroom first, then where she is, then
        the rest."""
        kinds = self.all_kinds()
        found = [
            p
            for p in self.pieces
            if sid in (kinds.get(p["type"], {}).get("tools") or [])
            and sid in (p.get("tools") or {})
            and (self.users_of(p, sid) is None or member_id in self.users_of(p, sid))
        ]
        here = (self.where.get(member_id) or {}).get("room")
        found.sort(key=lambda p: (self.room(p["room"]).get("owner") != member_id, p["room"] != here))
        return found

    @_locked
    def set_uses(self, kid: str, uses: list[dict]) -> dict:
        """Where people sit or lie on a kind, as the owner placed them on the model page."""
        kind = self.all_kinds().get(kid)
        if kind is None:
            raise PlacementError("没有这种家具")
        w, d = kind["size"]
        clean = []
        for u in uses or []:
            try:
                pose, x, z, face = u["pose"], float(u["at"][0]), float(u["at"][1]), float(u.get("face", 0)) % 360
            except (KeyError, IndexError, TypeError, ValueError):
                raise PlacementError("位置写得不对") from None
            if pose not in ("sit", "lie"):
                raise PlacementError("位置只有坐的和躺的")
            if not (0 <= x <= w and 0 <= z <= d):
                raise PlacementError("位置要在家具占的地方里面")
            clean.append({"pose": pose, "at": [round(x, 2), round(z, 2)], "face": round(face)})
        for pose, word in (("sit", "坐"), ("lie", "躺")):
            if interactions.needs(kind.get("interactions", []), pose) and not any(u["pose"] == pose for u in clean):
                raise PlacementError(f"它能{word}，至少要留一个{word}的位置")
        if kid in self.kinds:
            self.kinds[kid]["uses"] = clean
        else:
            self.kind_changes[kid] = {**self.kind_changes.get(kid, {}), "uses": clean}
        self._settle_where()
        self.save()
        return self.all_kinds()[kid]

    @_locked
    def set_interactions(self, kid: str, wanted: list[str]) -> dict:
        """What a kind of furniture lets someone do (models.md, 4). Sitting or lying on a kind that has no such
        spots yet gets them worked out; spots no interaction needs any more are dropped. Whoever was on one
        of those goes elsewhere."""
        kind = self.all_kinds().get(kid)
        if kind is None:
            raise PlacementError("没有这种家具")
        ids = interactions.checked(kind.get("category", "decor"), wanted)
        uses = [u for u in kind["uses"] if interactions.needs(ids, u["pose"])]
        for pose in ("sit", "lie"):
            if interactions.needs(ids, pose) and not any(u["pose"] == pose for u in uses):
                made = interactions.auto_uses(kind, pose)
                if not made:
                    raise PlacementError(f"{kind['name']}太短了，躺不下")
                uses += made
        if kid in self.kinds:
            self.kinds[kid].update(interactions=ids, uses=uses)
        else:
            self.kind_changes[kid] = {**self.kind_changes.get(kid, {}), "interactions": ids, "uses": uses}
        self._settle_where()
        self.save()
        return self.all_kinds()[kid]

    def room(self, rid: str) -> dict:
        found = next((r for r in self.rooms if r["id"] == rid), None)
        if found is None:
            raise PlacementError(f"没有这个房间：{rid}")
        return found

    def checked_room(self, rid: str, rooms=None, doors=None) -> dict:
        """A room with its doors attached, for checking furniture against them."""
        rooms = self.rooms if rooms is None else rooms
        room = next((r for r in rooms if r["id"] == rid), None) or self.room(rid)
        return {**room, "doors": room_doors(room, self.doors if doors is None else doors, rooms)}

    def piece(self, pid: str) -> dict:
        found = next((p for p in self.pieces if p["id"] == pid), None)
        if found is None:
            raise PlacementError("没有这件家具")
        return found

    def level_of(self, rid: str) -> int:
        return self.room(rid).get("level", 0)

    def house_cells(self, piece: dict, rooms=None) -> set[tuple[int, int]]:
        room = next(r for r in (self.rooms if rooms is None else rooms) if r["id"] == piece["room"])
        kind = self.all_kinds()[piece["type"]]
        return {(room["at"][0] + x, room["at"][1] + z) for x, z in furniture.footprint(piece, kind)}

    # ---- floors and stairs ----

    def stairwells(self, level: int, pieces=None) -> set[tuple[int, int]]:
        """The cells on a floor where stairs from the floor below come up (nothing may stand there)."""
        by = {r["id"]: r for r in self.rooms}
        out = set()
        for p in self.pieces if pieces is None else pieces:
            if p["type"] == STAIRS and p["room"] in by and by[p["room"]].get("level", 0) == level - 1:
                out |= self.house_cells(p)
        return out

    @staticmethod
    def _covered(cells, rooms: list[dict]) -> bool:
        return all(
            any(
                r["at"][0] <= x < r["at"][0] + r["size"][0] and r["at"][1] <= z < r["at"][1] + r["size"][1]
                for r in rooms
            )
            for x, z in cells
        )

    def _check_floors(self, piece: dict, others: list[dict]) -> None:
        """Stairs need a room or hallway above them, clear of furniture; nothing stands over a stairwell."""
        level = self.level_of(piece["room"])
        cells = self.house_cells(piece)
        kinds = self.all_kinds()
        if (
            kinds[piece["type"]]["blocks"]
            and level > 0
            and cells & self.stairwells(level, [p for p in others if p["id"] != piece.get("id")])
        ):
            raise PlacementError("这里是楼梯口，不能摆东西")
        if piece["type"] != STAIRS:
            return
        if not any(f["level"] == level + 1 for f in self.floors):
            raise PlacementError("楼上还没有这一层，先加一层")
        above = [r for r in self.rooms if r.get("level", 0) == level + 1]
        if not self._covered(cells, above):
            raise PlacementError("楼梯上面要有房间或走廊接着")
        above_ids = {r["id"] for r in above}
        for other in others:
            if (
                other["id"] != piece.get("id")
                and other["room"] in above_ids
                and kinds[other["type"]]["blocks"]
                and self.house_cells(other) & cells
            ):
                raise PlacementError("楼上楼梯口的位置摆着东西，先挪开")

    def _stairs_ok(self, rooms: list[dict]) -> None:
        """Every stairway still comes up inside a room (after a room upstairs moved or went)."""
        ids = {r["id"]: r for r in rooms}
        for p in self.pieces:
            if p["type"] != STAIRS or p["room"] not in ids:
                continue
            level = ids[p["room"]].get("level", 0)
            if not self._covered(self.house_cells(p, rooms), [r for r in rooms if r.get("level", 0) == level + 1]):
                raise PlacementError("这样楼梯上面就没有地方了；先挪楼梯")

    def stair_links(self) -> list[tuple[str, str]]:
        """(room the stairs stand in, room they come up into) for every stairway."""
        out = []
        for p in self.pieces:
            if p["type"] != STAIRS:
                continue
            level = self.level_of(p["room"])
            cells = self.house_cells(p)
            for r in self.rooms:
                if r.get("level", 0) == level + 1 and any(
                    r["at"][0] <= x < r["at"][0] + r["size"][0] and r["at"][1] <= z < r["at"][1] + r["size"][1]
                    for x, z in cells
                ):
                    out.append((p["room"], r["id"]))
        return out

    def shut_rooms(self) -> set[str]:
        """Rooms nobody can walk into from the front door (no door, or doors only to each other)."""
        return set(floorplan.unreachable(self.doors, self.rooms, self.stair_links())) if self.doors else set()

    @_locked
    def add_floor(self, name: str = "") -> dict:
        if len(self.floors) >= MAX_FLOORS:
            raise PlacementError(f"最多 {MAX_FLOORS} 层")
        level = max(f["level"] for f in self.floors) + 1
        floor = {"level": level, "name": str(name or FLOOR_NAMES[level]).strip()[:ROOM_NAME_MAX]}
        self.floors.append(floor)
        self.save()
        return floor

    @_locked
    def rename_floor(self, level: int, name: str) -> dict:
        floor = next((f for f in self.floors if f["level"] == level), None)
        name = str(name or "").strip()[:ROOM_NAME_MAX]
        if floor is None or not name:
            raise PlacementError("没有这一层，或者名字是空的")
        floor["name"] = name
        self.save()
        return floor

    @_locked
    def delete_floor(self, level: int) -> None:
        if level == 0 or level != max(f["level"] for f in self.floors):
            raise PlacementError("只能删最上面那一层，一楼不能删")
        if any(r.get("level", 0) == level for r in self.rooms):
            raise PlacementError("这一层还有房间，先删掉")
        self.floors = [f for f in self.floors if f["level"] != level]
        self.save()

    # ---- furniture ----

    def _fits(self, piece: dict, rooms=None, doors=None, pieces=None) -> None:
        pieces = self.pieces if pieces is None else pieces
        room = self.checked_room(piece["room"], rooms, doors)
        if piece.get("on"):  # a small thing on a table (lively.md, 60): in the room of what it stands on
            host = furniture.check_on(piece, self.all_kinds(), pieces)
            if host["room"] != piece["room"]:
                raise PlacementError("要和下面那件家具在同一间屋里")
            return
        if "wall" in piece:
            if outdoors(room):
                raise PlacementError(f"{room['name']}是露天的，没有墙可以挂东西")
            furniture.check_wall(piece, room, self.all_kinds(), pieces)
        else:
            furniture.check(piece, room, self.all_kinds(), pieces)

    @_locked
    def place(self, piece: dict) -> dict:
        """Put a new piece in a room (on the floor, or on a wall when ``wall`` is given), if it fits."""
        kind = self.all_kinds().get(piece.get("type"))
        if kind is None:
            raise PlacementError(f"没有这种家具：{piece.get('type')}")
        self.room(piece.get("room", ""))
        base = {
            "id": furniture.new_id(),
            "name": None,
            "color": None,
            "owner": self.room(piece["room"]).get("owner", ""),
        }
        if "wall" in piece:
            piece = {**base, **piece}
            piece["y"] = _metres(piece.get("y", kind.get("wall_y") or 1.2))
            self._fits(piece)
        else:
            if kind["mount"] == "wall":
                raise PlacementError(f"{kind['name']}要挂在墙上")
            piece = {**base, "turn": 0, **piece}
            if not piece.get("on"):
                piece.pop("on", None)
            self._fits(piece)
            if not piece.get("on"):
                self._check_floors(piece, self.pieces)
        self.pieces.append(piece)
        self._settle_where()  # nobody is left standing inside it
        self.save()
        return piece

    @_locked
    def hang(self, pid: str, *, room: str | None = None, wall: str | None = None, along=None, y=None) -> dict:
        """Hang a piece on a wall, or move it along, up or down, or to another wall or room."""
        piece = self.piece(pid)
        on_wall = "wall" in piece
        kind = self.all_kinds().get(piece["type"], {})
        if self.on_top(pid):
            raise PlacementError("上面还放着东西：先拿下来再挂")
        moved = {k: v for k, v in piece.items() if k not in ("at", "turn", "on")}
        moved.update(
            room=room or piece["room"],
            wall=wall or piece.get("wall"),
            along=along if along is not None else piece.get("along") if on_wall else None,
            y=_metres(y) if y is not None else piece.get("y", kind.get("wall_y") or 1.2),
        )
        self._fits(moved)
        piece.clear()
        piece.update(moved)
        self._settle_where({pid})
        self.save()
        return piece

    def on_top(self, pid: str) -> list[dict]:
        """The small things standing on a piece (lively.md, 60)."""
        return [p for p in self.pieces if p.get("on") == pid]

    def _carry_along(self, before: dict, after: dict, on_it: list[dict]) -> None:
        """What stands on a piece goes where it goes: as far, into the same room; turned, each kept on it."""
        if not on_it:
            return
        kinds = self.all_kinds()
        dx, dz = after["at"][0] - before["at"][0], after["at"][1] - before["at"][1]
        w, d = furniture.turned_size(kinds[after["type"]]["size"], after["turn"])
        for p in on_it:
            x, z = p["at"][0] + dx, p["at"][1] + dz
            if after["turn"] != before.get("turn"):  # its top is the other way round now: each stays on it
                x = min(max(x, after["at"][0]), after["at"][0] + w - 1)
                z = min(max(z, after["at"][1]), after["at"][1] + d - 1)
            p["at"], p["room"] = [x, z], after["room"]

    @_locked
    def move(self, pid: str, *, room: str | None = None, at=None, turn: int | None = None, on=...) -> dict:
        """Move a piece on the floor; ``on``: put it on another piece (an id), or take it off (``None``)."""
        piece = self.piece(pid)
        if "wall" in piece and turn is not None and at is None:
            raise PlacementError("挂在墙上的东西不用转：它总是朝着房间里面")
        if "wall" in piece and self.all_kinds().get(piece["type"], {}).get("mount") == "wall":
            raise PlacementError("这件只能挂在墙上")
        if "wall" in piece and at is None:
            raise PlacementError("放到地上要说放在哪一格")
        moved = {k: v for k, v in piece.items() if k not in ("wall", "along", "y")}  # off the wall, if it was on one
        moved.update(
            room=room or piece["room"],
            at=list(at) if at is not None else piece["at"],
            turn=piece.get("turn", 0) if turn is None else turn,
        )
        if on is ... and room and moved.get("on") and self.piece(moved["on"])["room"] != room:
            on = None  # taken to another room (fetched, put away): off what it stood on
        if on is ... and at is not None and moved.get("on"):  # put somewhere off its top (by one of them): off it
            kinds = self.all_kinds()
            host = self.piece(moved["on"])
            if not furniture.cells(moved, kinds[moved["type"]]) <= furniture.cells(host, kinds[host["type"]]):
                on = None
        if on is not ...:
            if on:
                moved["on"] = str(on)
            else:
                moved.pop("on", None)
        on_it = self.on_top(pid)
        if moved.get("on"):
            if on_it:
                raise PlacementError("上面还放着东西，不能再放到别的家具上")
            moved["room"] = self.piece(moved["on"])["room"]
        self._fits(moved)
        if not moved.get("on"):
            self._check_floors(moved, self.pieces)
        before = dict(piece)
        piece.clear()
        piece.update(moved)
        self._carry_along(before, piece, on_it)
        self._settle_where({pid})
        self.save()
        return piece

    @_locked
    def remove(self, pid: str) -> None:
        """Take a piece out of the house, and what stands on it."""
        gone = {pid, *(p["id"] for p in self.on_top(pid))}
        self.piece(pid)
        self.pieces[:] = [p for p in self.pieces if p["id"] not in gone]
        self._settle_where()
        self.save()

    @_locked
    def edit_piece(self, pid: str, changes: dict) -> dict:
        """The owner changes one piece: where it is, which way it faces, its colour, name, or one of its tools
        (``tool``: a server id its kind can carry; with ``on`` to turn it on or off, ``users`` for who may use it:
        member ids, or ``None`` for the default)."""
        piece = self.piece(pid)
        if any(k in changes for k in ("wall", "along", "y")):
            self.hang(
                pid, room=changes.get("room"), wall=changes.get("wall"), along=changes.get("along"), y=changes.get("y")
            )
        # ``on`` with ``tool`` is that tool on or off; on its own, the piece it stands on (lively.md, 60).
        elif any(k in changes for k in ("room", "at", "turn")) or ("on" in changes and "tool" not in changes):
            self.move(
                pid,
                room=changes.get("room"),
                at=changes.get("at"),
                turn=None if changes.get("turn") is None else int(changes["turn"]),
                on=changes.get("on", ...) if "tool" not in changes else ...,
            )
        if "color" in changes:
            color = changes["color"]
            if color is not None and not HEX.match(str(color)):
                raise PlacementError("颜色要写成 #rrggbb")
            piece["color"] = color.lower() if color else None
        if "name" in changes:
            piece["name"] = str(changes["name"] or "").strip()[:16] or None
        if "tool" in changes:
            sid = str(changes["tool"])
            on = piece.setdefault("tools", {})
            if sid not in (self.all_kinds()[piece["type"]].get("tools") or []):
                raise PlacementError("这种家具接不了这个工具：先在模型管理里给它勾上")
            if changes.get("on") is False:
                on.pop(sid, None)
            elif changes.get("on") is True and sid not in on:
                on[sid] = {"users": None}
            if "users" in changes:
                users = changes["users"]
                if users is not None and not (isinstance(users, list) and all(isinstance(u, str) for u in users)):
                    raise PlacementError("谁能用要是家人的名单")
                if sid not in on:
                    raise PlacementError("先打开这个工具")
                on[sid]["users"] = None if users is None else list(dict.fromkeys(users))
        self.save()
        return piece

    @_locked
    def put(self, type_id: str, room: str) -> dict:
        """Add a piece of this kind where it first fits in a room (then the owner drags it): on the floor,
        or for a kind that only hangs, on the first wall with room for it."""
        kind = self.all_kinds().get(type_id)
        if kind is not None and kind["mount"] == "wall":
            spot = self.free_wall_spot(type_id, room)
            if spot is None:
                raise PlacementError(f"{self.room(room)['name']}的墙上挂不下了")
            return self.place({"type": type_id, "room": room, **spot})
        spot = self.free_spot(type_id, [room])
        if spot is None:
            raise PlacementError(f"{self.room(room)['name']}里放不下了")
        return self.place({"type": type_id, "room": room, "at": list(spot[1])})

    def free_spot(self, type_id: str, rooms: list[str]) -> tuple[str, tuple[int, int]] | None:
        """The first cell, room by room, where a piece of this kind fits without turning it."""
        for rid in dict.fromkeys(rooms):
            room = next((r for r in self.rooms if r["id"] == rid), None)
            if room is None:
                continue
            w, d = room["size"]
            for z in range(d):
                for x in range(w):
                    piece = {"id": "", "type": type_id, "room": rid, "at": [x, z], "turn": 0}
                    try:
                        self._fits(piece)
                        self._check_floors(piece, self.pieces)
                    except PlacementError:
                        continue
                    return rid, (x, z)
        return None

    def free_wall_spot(self, type_id: str, rid: str) -> dict | None:
        """The first place on a room's walls (back first) where a piece of this kind hangs at its usual height."""
        kind = self.all_kinds()[type_id]
        room = self.checked_room(rid)
        y = kind.get("wall_y") or 1.2
        for wall in ("back", "left", "right", "front"):
            for along in range(furniture.wall_length(room, wall)):
                spot = {"wall": wall, "along": along, "y": y}
                try:
                    furniture.check_wall(
                        {"id": "", "type": type_id, "room": rid, **spot}, room, self.all_kinds(), self.pieces
                    )
                except PlacementError:
                    continue
                return spot
        return None

    # ---- rooms ----

    @_locked
    def add_room(self, name: str, size, at=None, kind: str = "room", level: int = 0) -> dict:
        """A new room or hallway: a preset size placed next to a hallway, or drawn by the owner
        (``size`` in cells and ``at``). It gets a door on a wall it shares with a neighbour."""
        if kind not in ("room", "hall"):
            raise PlacementError("只能加房间或走廊")
        name = str(name or ("走廊" if kind == "hall" else "")).strip()[:ROOM_NAME_MAX]
        # Drawn on the ground before it was thought what to call it: 新房间, until the owner names it or says
        # what it is for (then it is called that).
        unnamed = not name and at is not None and kind == "room"
        if unnamed:
            name = self._free_name("新房间")
        if not name:
            raise PlacementError("房间要有名字")
        if isinstance(size, str):
            if size not in ROOM_SIZES:
                raise PlacementError("房间大小只能是小、中、大")
            size = ROOM_SIZES[size]
        room = {
            "id": ("hall-" if kind == "hall" else "room-") + furniture.new_id()[2:],
            "name": name,
            "icon": "🚶" if kind == "hall" else "🚪",
            "shared": True,
            "kind": kind,
            "size": _cells(size),
            "level": int(level),
            "palette": "base",
        }
        if unnamed:
            room["unnamed"] = True
        if not any(f["level"] == room["level"] for f in self.floors):
            raise PlacementError("没有这一层")
        if at is None:
            floorplan.place_room(room, self.rooms, self.doors, room["level"])
        else:
            room["at"] = _cells(at, low=-200)
            self._check_space(room)
            for d in self.doors:
                if d.get("outside") and not floorplan.door_ok(d, self.rooms + [room]):
                    if d["id"] == floorplan.FRONT:
                        raise PlacementError("会把大门堵住")
                    sides = floorplan.door_sides(d, self.rooms)
                    garden = sides and outdoors(self.room(sides[0]))
                    raise PlacementError("会把花园的栅栏门堵住" if garden else "会把一扇通往屋外的门堵住")
        self.rooms.append(room)
        door = floorplan.auto_door(room, self.rooms)
        if door:
            self.doors.append(door)
        self.save()
        return room

    def _free_name(self, word: str, but: str = "") -> str:
        """A name no other room has: the word, or the word with a number (``but``: the room being named)."""
        taken = {r["name"] for r in self.rooms if r["id"] != but}
        name, n = word[:ROOM_NAME_MAX], 2
        while name in taken:
            name, n = f"{word[: ROOM_NAME_MAX - len(str(n))]}{n}", n + 1
        return name

    def _check_space(self, room: dict) -> None:
        for other in self.rooms:
            if other["id"] != room["id"] and floorplan.overlaps(room, other):
                raise PlacementError(f"和{other['name']}叠在一起了")

    @_locked
    def reshape_room(self, rid: str, at=None, size=None) -> dict:
        """Move a room (its furniture goes with it) or change its size by dragging an edge
        (furniture stays where it stands; it must still fit). Doors that no longer join two
        rooms go; a room left without a door gets one where it now touches a neighbour."""
        room = self.room(rid)
        new = {
            **room,
            "at": _cells(at, low=-200) if at is not None else list(room["at"]),
            "size": _cells(size) if size is not None else list(room["size"]),
        }
        self._check_space(new)
        moved = new["size"] == room["size"]
        dx, dz = new["at"][0] - room["at"][0], new["at"][1] - room["at"][1]
        pieces = {p["id"]: dict(p) for p in self.pieces if p["room"] == rid}
        if not moved:  # an edge was dragged: furniture keeps its place in the house
            for piece in pieces.values():
                if "wall" in piece:  # it stays on its wall, at the same place along the house
                    piece["along"] -= dx if piece["wall"] in ("back", "front") else dz
                else:
                    piece["at"] = [piece["at"][0] - dx, piece["at"][1] - dz]
        rooms = [new if r["id"] == rid else r for r in self.rooms]
        self._stairs_ok(rooms)
        doors = []
        for door in self.doors:
            sides = floorplan.door_sides(door, self.rooms)
            if rid in sides and moved and door.get("outside"):
                door = {**door, "at": [door["at"][0] + dx, door["at"][1] + dz]}  # the front door goes along
            if floorplan.door_ok(door, rooms):
                doors.append(door)
            elif door["id"] == floorplan.FRONT:
                raise PlacementError("这样大门就不在外墙上了；先把大门挪到别的外墙")
        if not any(rid in floorplan.door_sides(d, rooms) for d in doors if not d.get("outside")):
            extra = floorplan.auto_door(new, rooms)
            if extra:
                doors.append(extra)
        doors = self._gates(rooms, doors)  # a garden whose gate went with the change, or that now stands apart
        trial = [pieces.get(p["id"], p) for p in self.pieces]  # the furniture against the new walls and doors
        for piece in pieces.values():
            try:
                self._fits(piece, rooms, doors, trial)
            except PlacementError as e:
                raise PlacementError(
                    f"{furniture.kind_name(piece, self.all_kinds())}会放不下（{e}）；先把它挪开"
                ) from None
        room.update(at=new["at"], size=new["size"])
        for p in self.pieces:
            if p["id"] in pieces:
                p.update(pieces[p["id"]])
        self.doors = doors
        self._settle_where()
        self.save()
        return room

    @_locked
    def dress_room(self, rid: str, changes: dict) -> dict:
        """The owner sets a room's colour set, floor and walls (``None`` puts the floor or walls back)."""
        room = self.room(rid)
        if "palette" in changes:
            if changes["palette"] not in PALETTES:
                raise PlacementError("没有这套配色")
            room["palette"] = changes["palette"]
        for part in ("floor", "walls"):
            if part in changes:
                look = changes[part]
                if look is None:
                    room.pop(part, None)
                elif isinstance(look, dict) and HEX.match(str(look.get("color") or "")):
                    room[part] = {"color": look["color"].lower()}
                else:
                    raise PlacementError("颜色要写成 #rrggbb")
        if "purpose" in changes:  # what it is for: its sign follows
            want = str(changes["purpose"] or "")
            if room.get("kind") == "hall":
                raise PlacementError("走廊就是走廊")
            if room.get("owner"):
                raise PlacementError("这是她的卧室")
            if want and (want not in PURPOSES or want == "bedroom"):
                raise PlacementError("没有这种用途")
            if want == "garden" and any(p["room"] == rid and "wall" in p for p in self.pieces):
                raise PlacementError("花园是露天的，没有墙：先把墙上挂的东西取下来")
            if want:
                room["purpose"] = want
                if room.get("unnamed"):  # not named yet: it is called what it is for
                    room["name"] = self._free_name(PURPOSES[want][0], room["id"])
            else:
                room.pop("purpose", None)
            room["icon"] = PURPOSES[purpose_of(room)][1] if purpose_of(room) else "🚪"
            self.doors = self._gates(self.rooms, self.doors)  # a garden standing apart: a gate of its own
        if "windows" in changes:  # where the windows are (lively.md, 59); None: spread by the house again
            room_windows(room, changes["windows"])
        if "about" in changes:  # in the owner's own words, for the family to read
            if room.get("kind") == "hall":
                raise PlacementError("走廊就是走廊")
            said = " ".join(str(changes["about"] or "").split())[:ABOUT_MAX]
            if said:
                room["about"] = said
            else:
                room.pop("about", None)
        self.save()
        return room

    @_locked
    def rename_room(self, rid: str, name: str) -> dict:
        room = self.room(rid)
        name = str(name or "").strip()[:ROOM_NAME_MAX]
        if not name:
            raise PlacementError("房间要有名字")
        room.update(name=name, auto_name=False)
        room.pop("unnamed", None)  # the owner has named it: it keeps that name whatever it is for
        self.save()
        return room

    @_locked
    def delete_room(self, rid: str) -> None:
        room = self.room(rid)
        if room.get("owner"):
            raise PlacementError("卧室不能删")
        # Not which room it is, but what it would leave the house without: a way in, or anywhere to be together.
        if any(d["id"] == floorplan.FRONT and rid in floorplan.door_sides(d, self.rooms) for d in self.doors):
            raise PlacementError(f"{room['name']}有大门，先把大门开到别的房间")
        shared = [r for r in self.rooms if r.get("kind") != "hall" and not r.get("owner") and r["id"] != rid]
        if room.get("kind") != "hall" and not shared:
            raise PlacementError("这是家里最后一间共用的房间，不能删")
        if any(p["room"] == rid for p in self.pieces):
            raise PlacementError("房间里还有家具，先搬走或删掉")
        if any(w.get("room") == rid for w in self.where.values()):
            raise PlacementError("有人在这个房间里")
        self._stairs_ok([r for r in self.rooms if r["id"] != rid])
        self.doors = [d for d in self.doors if rid not in floorplan.door_sides(d, self.rooms)]
        self.rooms.remove(room)
        self.save()

    # ---- doors ----

    @_locked
    def add_door(self, line: str, at, *, outside: bool = False, level: int = 0, front: bool = False) -> dict:
        """A door on a grid line: between the two rooms there, or (``outside``) one to the outside. A door to the
        outside is a door of its own (a back door, the door of a shed standing apart; in a garden's edge, its
        gate) and the front door stays where it is (lively.md, 51): there is one front door, and it moves only
        when asked (``front``, or ``make_front`` afterwards). A house with no front door yet gets this one."""
        if line not in ("x", "z"):
            raise PlacementError("门要开在横墙或竖墙上")
        door = {
            "id": floorplan.new_door_id(),
            "level": level,
            "line": line,
            "at": _cells(at, low=-200),
            "width": floorplan.DOOR,
        }
        if outside:
            door["outside"] = True
        sides = floorplan.door_sides(door, self.rooms)
        if outside and (len(sides) != 1 or level != 0):
            raise PlacementError("通往屋外的门要开在一楼某个房间的外墙上，或者花园的边上")
        if not outside and len(sides) != 2:
            raise PlacementError("门要开在两个房间共用的墙上，而且整扇门都要在这面墙上")
        indoors = outside and not outdoors(self.room(sides[0]))
        front = indoors and (front or not any(d["id"] == floorplan.FRONT for d in self.doors))
        if front:
            door["id"] = floorplan.FRONT
        if outside and not floorplan.door_ok(door, self.rooms):
            raise PlacementError("门外面被别的房间挡着")
        for other in self.doors:
            if front and other["id"] == floorplan.FRONT:
                continue
            if other["line"] == line and other.get("level", 0) == level:
                along = 0 if line == "z" else 1
                same = other["at"][1 - along] == door["at"][1 - along]
                o0, d0 = other["at"][along], door["at"][along]
                if same and o0 < d0 + door["width"] and d0 < o0 + other.get("width", floorplan.DOOR):
                    raise PlacementError("这里已经有一扇门了")
        doors = [d for d in self.doors if not (front and d["id"] == floorplan.FRONT)] + [door]
        for rid in sides:
            for piece in [p for p in self.pieces if p["room"] == rid]:
                try:
                    self._fits(piece, doors=doors)
                except PlacementError:
                    raise PlacementError(
                        f"门口被{furniture.kind_name(piece, self.all_kinds())}挡着，先把它挪开"
                    ) from None
        self.doors = doors
        self.save()
        return door

    @_locked
    def make_front(self, did: str) -> dict:
        """A door to the outside in a room's wall becomes the front door; the one that was keeps its place as a
        door of its own."""
        door = next((d for d in self.doors if d["id"] == did), None)
        if door is None:
            raise PlacementError("没有这扇门")
        if door["id"] == floorplan.FRONT:
            return door
        sides = floorplan.door_sides(door, self.rooms)
        if not door.get("outside") or len(sides) != 1 or outdoors(self.room(sides[0])):
            raise PlacementError("大门要是一楼房间外墙上通往屋外的门")
        for other in self.doors:
            if other["id"] == floorplan.FRONT:
                other["id"] = floorplan.new_door_id()
        door["id"] = floorplan.FRONT
        self.save()
        return door

    @_locked
    def remove_door(self, did: str) -> None:
        door = next((d for d in self.doors if d["id"] == did), None)
        if door is None:
            raise PlacementError("没有这扇门")
        if door["id"] == floorplan.FRONT:
            raise PlacementError("大门不能删，只能挪到别的外墙")
        if door.get("outside"):  # a garden's gate, a shed's door: not its last way in
            sides = floorplan.door_sides(door, self.rooms)
            others = [d for d in self.doors if d is not door and set(sides) & set(floorplan.door_sides(d, self.rooms))]
            if sides and not others:
                name = self.room(sides[0])["name"]
                raise PlacementError(f"{name}只有这一扇门，删了就进不去了；可以在别的边上再开一扇")
        self.doors.remove(door)
        self.save()

    # ---- doors to the outside: the front door, and a gate for a garden that stands apart ----

    def _way_out(self, room: dict, rooms: list[dict], doors: list[dict], toward=None) -> dict | None:
        """A door to the outside for a room, where nothing of the room's stands in the way; None when there is
        nowhere for one."""
        mine = [p for p in self.pieces if p["room"] == room["id"]]
        for door in floorplan.ways_out(room, rooms, toward):
            trial = doors + [door]
            try:
                for piece in mine:
                    self._fits(piece, rooms=rooms, doors=trial)
            except PlacementError:
                continue
            return door
        return None

    def _gates(self, rooms: list[dict], doors: list[dict]) -> list[dict]:
        """The doors, with a gate for every garden that has no way in: on its side nearest the front door."""
        doors = list(doors)
        front = next((d for d in doors if d["id"] == floorplan.FRONT), None)
        toward = None
        if front:  # the middle of the front door
            half, along = front.get("width", floorplan.DOOR) / 2, 0 if front["line"] == "z" else 1
            toward = list(front["at"])
            toward[along] += half
        for room in rooms:
            if not outdoors(room) or room.get("level", 0) != 0 or "at" not in room:
                continue
            if any(room["id"] in floorplan.door_sides(d, rooms) for d in doors):
                continue
            gate = self._way_out(room, rooms, doors, toward)
            if gate:
                doors.append({"id": floorplan.new_door_id(), **gate})
        return doors

    def _mend_doors(self) -> bool:
        """The doors to the outside as they should be, in a house from before a garden had a gate of its own:
        the front door found on a garden's edge is that garden's gate, and the house gets its front door back
        (in the room where the family gathers, or the first shared room with a wall to the outside); a garden
        with no way in gets a gate. True when anything changed."""
        if not self.rooms or not self.doors:
            return False
        before = json.dumps(self.doors, sort_keys=True)
        by = {r["id"]: r for r in self.rooms}
        for door in self.doors:
            sides = floorplan.door_sides(door, self.rooms)
            if door["id"] == floorplan.FRONT and len(sides) == 1 and outdoors(by[sides[0]]):
                door["id"] = floorplan.new_door_id()
        if not any(d["id"] == floorplan.FRONT for d in self.doors):
            first = by.get(self.gathering_room())
            shared = [r for r in self.rooms if r.get("kind") != "hall" and not r.get("owner")]
            for room in [first, *shared, *self.rooms]:
                if room is None or outdoors(room) or room.get("level", 0) != 0 or "at" not in room:
                    continue
                door = self._way_out(room, self.rooms, self.doors)
                if door:
                    self.doors.append({"id": floorplan.FRONT, **door})
                    break
        self.doors = self._gates(self.rooms, self.doors)
        return json.dumps(self.doors, sort_keys=True) != before

    # ---- what the page draws ----

    def spots(self, piece: dict) -> list[dict]:
        """Where people sit or lie on a piece, in metres across the house, and the way they face."""
        kind = self.all_kinds().get(piece["type"])
        if not kind or "wall" in piece or not kind["uses"]:
            return []
        room = self.room(piece["room"])
        out = []
        for use in kind["uses"]:
            x, z, face = furniture.spot(piece, kind, use)
            out.append(
                {
                    "pose": use["pose"],
                    "x": round(room["at"][0] * CELL + x, 3),
                    "z": round(room["at"][1] * CELL + z, 3),
                    "face": face,
                    "level": room.get("level", 0),
                }
            )
        return out

    # Where a member is, in words, for what she is told when she talks (so she doesn't make it up).
    BY = ("desk", "computer", "table", "tv", "kitchen", "cabinet", "shelf")  # she is at these, not on them
    DOES = {"play": "在玩", "call": "在打电话", "use": "在摆弄东西", "watch": "在看电视", "draw": "在画画"}

    def describe(self, mid: str, me: bool = False) -> str:
        """``"在客厅，坐在沙发上"``, ``"在自己的卧室，躺在床上睡觉"``, ``"不在家"``. ``me``: said to herself."""
        w = self.where.get(mid)
        if not w or w.get("pose") == "out":
            return "不在家"
        try:
            room = self.room(w["room"])
        except PlacementError:
            return "在家"
        name = "自己的卧室" if me and room.get("owner") == mid else room.get("name") or "家里"
        piece = next((p for p in self.pieces if p["id"] == w.get("piece")), None) if w.get("piece") else None
        if piece is None:
            doing = "站着"
        else:
            kinds = self.all_kinds()
            what = furniture.kind_name(piece, kinds)
            at = "前" if kinds.get(piece["type"], {}).get("category") in self.BY else "上"
            doing = f"{'躺' if w['pose'] == 'lie' else '坐'}在{what}{at}"
        if w.get("why") == "sleep":
            doing += "睡觉"
        elif w.get("why") == "tired":  # (lively.md, 93)
            doing += "歇着，累坏了"
        elif w.get("does") in self.DOES:
            doing += "，" + self.DOES[w["does"]]
        return f"在{name}，{doing}"

    THINGS_SAID = 10  # kinds of furniture named for a room, at most

    def rooms_in_words(self) -> str:
        """Every room and what is in it, a line each, so she knows the house she lives in (and doesn't make it up)."""
        kinds = self.all_kinds()
        lines = []
        for r in self.rooms:
            if r.get("kind") == "hall":
                continue
            names = Counter(furniture.kind_name(p, kinds) for p in self.pieces if p["room"] == r["id"])
            said = [n if c == 1 else f"{n}×{c}" for n, c in names.most_common(self.THINGS_SAID)]
            # What a bedroom lacks is not seen in a list of what it has: said.
            lacks = "（没有床）" if r.get("owner") and not self.has_bed(r["id"]) else ""
            lines.append(f"- {r['name']}{self.room_for(r)}：{'、'.join(said) or '空着'}{lacks}")
        return "\n".join(lines)

    @staticmethod
    def room_for(room: dict) -> str:
        """What a room is for, in brackets after its name, where the name does not already say so: its purpose,
        and the owner's own words about it. '' when there is nothing to add."""
        word = PURPOSES.get(purpose_of(room), ("",))[0]
        name = room.get("name") or ""
        says = bool(word) and (word in name or word.rstrip("室间房") in name)
        # That it is under the open sky is said whatever it is called: it is what makes it different to be in.
        said = [w for w in ("" if says else word, "露天" if outdoors(room) else "", room.get("about") or "") if w]
        return f"（{'，'.join(said)}）" if said else ""

    def has_bed(self, rid: str) -> bool:
        kinds = self.all_kinds()
        return any(p["room"] == rid and kinds.get(p["type"], {}).get("category") == "bed" for p in self.pieces)

    MINE = ("卧室", "自己的卧室", "我的卧室", "我卧室")

    def find_room(self, name: str, mid: str) -> dict | None:
        """The room a member means in the chat: "书房", "自己的房间", "Codex的卧室" (None: no such room)."""
        said = name.strip().replace("房间", "卧室")
        rooms = [r for r in self.rooms if r.get("kind") != "hall"]
        if said in self.MINE:
            return next((r for r in rooms if r.get("owner") == mid), None)
        for same in (
            lambda r: r["name"] == name.strip(),
            lambda r: r["name"] == said,
            lambda r: said in r["name"] or r["name"] in said,
        ):
            found = next((r for r in rooms if same(r)), None)
            if found:
                return found
        return None

    @_locked
    def view(self) -> dict:
        doors = [{**d, "rooms": floorplan.door_sides(d, self.rooms)} for d in self.doors]
        return {
            "revision": self.revision,
            "where": self.where,
            "rooms": self.rooms,
            "doors": doors,
            "floors": self.floors,
            "unreachable": sorted(self.shut_rooms()),
            "pieces": [{**p, "spots": self.spots(p)} for p in self.pieces],
            "kinds": self.all_kinds(),
            "palettes": PALETTES,
            "room_sizes": {k: list(v) for k, v in ROOM_SIZES.items()},
            # What a room can be for, and what each is for now (chosen, or what it came as).
            "purposes": {
                "kinds": {k: {"name": name, "icon": icon} for k, (name, icon) in PURPOSES.items()},
                "of": {r["id"]: purpose_of(r) for r in self.rooms},
            },
            "scale": {
                "cell": CELL,
                "kaykit_unit": catalog.UNIT,
                "wall": furniture.WALL_TALL,
                "lintel": furniture.LINTEL,
                "storey": catalog.STOREY,
                "door": floorplan.DOOR,
            },
        }

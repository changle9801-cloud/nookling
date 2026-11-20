"""What a piece of furniture lets someone do (models.md, 3 and 4): its category, and the interactions made for
those categories. New interactions are added here, in code.

    坐 sit       on a seat: chairs, stools, sofas, the edge of a bed, at a desk or a computer, at a table
    躺 lie       beds, sofas long enough
    站着用 use   standing in front of it, facing it: cabinets, shelves, the kitchen's things, plants
    看 watch     a TV: from a seat across the room that faces it (the sofa), else standing in front of it
    玩 play      sitting at a computer or in front of a TV, playing
    打电话 call  sitting, on the phone
    写日记 write sitting at it, writing; on desks unless the owner ticks it on something else

Sitting, playing and calling happen on a piece's seats (its ``uses`` with pose "sit"); lying on its "lie" spots.
Standing to use needs no spot of its own: she stands in front of it. Watching takes a free seat in the room that
faces the TV (house.watch), and only when there is none does she stand in front of it.
"""

from __future__ import annotations

import math

CELL = 0.5  # metres per cell (furniture.CELL)

CATEGORIES = {
    "seat": "座椅",
    "sofa": "沙发",
    "bed": "床",
    "table": "桌子",
    "desk": "书桌",
    "computer": "电脑",
    "cabinet": "柜子",
    "shelf": "架子",
    "kitchen": "厨房用具",
    "stove": "灶台",  # something can be made on it (plugins/hearth)
    "fire": "壁炉",  # it can be lit
    "music": "唱片机",  # a record can be put on
    "tv": "电视",
    "lamp": "灯",
    "plant": "植物",
    "rug": "地毯",
    "wall": "挂件",
    "frame": "相框",  # on the wall too, and it can hold a picture (plugins/frames)
    "decor": "装饰",
    "stairs": "楼梯",
}

INTERACTIONS = {
    "sit": {
        "name": "坐",
        "pose": "sit",
        "clip": "sit",
        "categories": ("seat", "sofa", "bed", "desk", "computer", "table"),
    },
    "lie": {"name": "躺", "pose": "lie", "clip": "", "categories": ("bed", "sofa")},
    "use": {
        "name": "站着用",
        "pose": "stand",
        "clip": "standing_relax",
        "categories": ("cabinet", "shelf", "kitchen", "plant", "stove", "fire", "music"),
    },
    "watch": {"name": "看", "pose": "sit", "clip": "sit", "categories": ("tv",)},
    "play": {"name": "玩", "pose": "sit", "clip": "play_video_game", "categories": ("computer", "tv")},
    "call": {"name": "打电话", "pose": "sit", "clip": "make_a_call", "categories": ("seat", "sofa")},
    "write": {
        "name": "写日记",
        "pose": "sit",
        "clip": "sit",
        "categories": ("desk", "computer", "table", "seat", "sofa", "bed"),
        "starts_on": ("desk",),
    },
}
ON_A_SEAT = ("sit", "play", "call", "write")  # done sitting on one of its seats
STANDING = ("use", "watch")  # done standing in front of it
SEAT_WIDTH = 0.6  # metres a person takes on a sofa
LIE_WIDTH = 0.9  # metres a person takes lying in a bed
LONG_ENOUGH = 1.6  # metres a sofa must be to lie on

# The category of each kind that comes with the house.
BUILT_IN = {
    "base/bed": "bed", "base/bed-double": "bed", "base/nightstand": "cabinet",
    "base/desk": "desk", "base/computer-desk": "computer", "base/computer": "computer",
    "base/sofa": "sofa", "base/armchair": "seat", "base/chair": "seat", "base/stool": "seat", "base/beanbag": "sofa",
    "base/coffee-table": "table", "base/dining-table": "table", "base/cabinet": "cabinet",
    "base/floor-lamp": "lamp", "base/rug": "rug", "base/rug-oval": "rug", "base/rug-large": "rug",
    "base/plant": "plant", "base/plant-small": "plant", "base/big-plant": "plant", "base/flower-bed": "plant",
    "base/clay-pot": "plant",
    "base/bench": "seat", "base/street-lamp": "lamp",
    "base/frame": "frame", "base/frame-wide": "frame", "base/frame-medium": "frame", "base/frame-small": "frame",
    "base/wall-shelf": "wall", "base/wall-shelf-small": "wall", "base/clock": "wall",
    "base/fridge": "kitchen", "base/counter": "kitchen", "base/tv": "tv", "base/bookshelf": "shelf",
    "base/wardrobe": "cabinet", "base/boxes": "decor", "base/stairs": "stairs",
}  # fmt: skip


class BadInteraction(ValueError):
    pass


def supported(category: str) -> list[str]:
    """The interactions a piece of this category can have."""
    return [i for i, d in INTERACTIONS.items() if category in d["categories"]]


def checked(category: str, wanted) -> list[str]:
    if category not in CATEGORIES:
        raise BadInteraction("没有这个类别")
    ids = list(dict.fromkeys(wanted or []))
    wrong = [i for i in ids if i not in supported(category)]
    if wrong:
        names = "、".join(INTERACTIONS.get(i, {}).get("name", i) for i in wrong)
        raise BadInteraction(f"{CATEGORIES[category]}不能{names}")
    return ids


def defaults(kind: dict) -> list[str]:
    """What a kind lets someone do, from its category and the spots it already has."""
    category, poses = kind.get("category", "decor"), {u["pose"] for u in kind.get("uses", [])}
    out = []
    for i in supported(category):
        if category not in INTERACTIONS[i].get("starts_on", (category,)):
            continue
        if (i in ON_A_SEAT and "sit" not in poses) or (i == "lie" and "lie" not in poses):
            continue
        out.append(i)
    return out


def fill(kinds: dict) -> None:
    """Give the kinds that come with the house their category and interactions."""
    for kid, kind in kinds.items():
        kind["category"] = BUILT_IN.get(kid, kind.get("category") or "decor")
        kind["interactions"] = defaults(kind)


def needs(interactions, pose: str) -> bool:
    """Whether one of these interactions is done in this pose on the piece's spots."""
    if pose == "sit":
        return any(i in ON_A_SEAT for i in interactions)
    if pose == "lie":
        return "lie" in interactions
    return False


def auto_uses(kind: dict, pose: str) -> list[dict]:
    """Where people sit or lie on a kind that has no such spots yet, in its own cells (models.md, 4): seats
    along its width a person apart, facing its front; lying along its longest side."""
    w, d = kind["size"]
    if pose == "sit":
        if kind.get("category") == "bed":  # the edge of the bed, looking out to the side
            return [{"pose": "sit", "at": [round(w - 0.6, 2), round(d * 0.6, 2)], "face": 90}]
        n = max(1, math.floor(w * CELL / SEAT_WIDTH))
        return [{"pose": "sit", "at": [round(w * (i + 0.5) / n, 2), round(d * 0.45, 2)], "face": 0} for i in range(n)]
    if pose == "lie":
        if d * CELL >= w * CELL:  # a bed: side by side, heads to the back
            n = max(1, math.floor(w * CELL / LIE_WIDTH))
            return [
                {"pose": "lie", "at": [round(w * (i + 0.5) / n, 2), round(d * 0.5, 2)], "face": 0} for i in range(n)
            ]
        if w * CELL < LONG_ENOUGH:
            return []
        return [{"pose": "lie", "at": [round(w / 2, 2), round(d * 0.45, 2)], "face": 90}]  # along a sofa
    return []


def view() -> dict:
    """For the model page."""
    return {
        "categories": CATEGORIES,
        "interactions": {
            i: {"name": d["name"], "pose": d["pose"], "categories": list(d["categories"])}
            for i, d in INTERACTIONS.items()
        },
    }

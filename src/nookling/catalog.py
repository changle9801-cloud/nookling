"""The built-in furniture: KayKit Furniture Bits models where the pack has them, simple shapes where it
doesn't; the four colour sets; and the rooms and furniture of a new house.

A KayKit kind is drawn with one or more of the pack's models (``parts``), each placed in the kind's own
space in KayKit units (x across, y up, z towards the front; one unit is 0.72 m). Its footprint and
height come from the models' measured boxes (kaykit.json), and its seats are written down where they
are on the models, so nothing here is measured by hand twice. Kinds the pack lacks (fridge, TV,
wardrobe...) keep a ``template``: a shape the page draws itself, in the same colours and rounded style.
"""

from __future__ import annotations

import colorsys
import json
import math
from importlib import resources

from . import interactions
from .furniture import CELL

UNIT = 0.72  # metres per KayKit unit: its desk is 1 unit high, a real one 72 cm
STOREY = 3.0  # metres from one floor to the next
FIT = 0.15  # cells a model may stick out of its footprint before it takes another cell
BOXES: dict[str, list[float]] = json.loads(resources.files(__package__).joinpath("kaykit.json").read_text())
# Tiny Treats (Isa Lousberg, CC0): made to KayKit's scale and drawn the same way, for what is outdoors. Each of
# its sets keeps its own colours (its own texture, in its own folder): a room's colour set does not touch them.
BOXES.update(json.loads(resources.files(__package__).joinpath("tinytreats.json").read_text()))

# The pack's four textures, each a colour set for all of its furniture. A room picks one.
PALETTES = {
    "base": {"name": "原色", "texture": "furniturebits_texture.png", "colors": ["#4fa3e0", "#f5c242"]},
    "A": {"name": "鲜亮", "texture": "furniturebits_texture_alt_A.png", "colors": ["#d6246e", "#c6d93a", "#1f7a80"]},
    "B": {"name": "粉彩", "texture": "furniturebits_texture_alt_B.png", "colors": ["#f4a6c0", "#c4a8e8", "#f7e3a0"]},
    "C": {"name": "灰橙", "texture": "furniturebits_texture_alt_C.png", "colors": ["#8a8a8a", "#e8742c", "#e5a92e"]},
}


def palette_for(color: str) -> str:
    """The colour set closest in hue to a member's own colour, for her bedroom. Greys get the grey set."""
    try:
        r, g, b = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    except (TypeError, ValueError):
        return "base"
    hue, _, sat = colorsys.rgb_to_hls(r, g, b)
    if sat < 0.15:
        return "C"

    def gap(key: str) -> float:
        hues = [
            colorsys.rgb_to_hls(*(int(c[i : i + 2], 16) / 255 for i in (1, 3, 5)))[0] for c in PALETTES[key]["colors"]
        ]
        return min(min(abs(hue - h), 1 - abs(hue - h)) for h in hues)

    return min(PALETTES, key=gap)


# ---- building a kind from the pack's models ----


def _part(file: str, x: float = 0, y: float = 0, z: float = 0, turn: int = 0, scale=1) -> dict:
    if file not in BOXES:
        raise KeyError(f"KayKit has no {file}")
    s = [float(scale)] * 3 if isinstance(scale, (int, float)) else [float(v) for v in scale]
    return {"file": file, "at": [x, y, z], "turn": turn, "scale": s}


def _turn(x: float, z: float, turn: int) -> tuple[float, float]:
    a = math.radians(turn)
    return x * math.cos(a) - z * math.sin(a), x * math.sin(a) + z * math.cos(a)


def _box(parts: list[dict]) -> list[float]:
    """The box round all the parts, in the kind's own space (KayKit units): x0, y0, z0, x1, y1, z1."""
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for p in parts:
        x0, y0, z0, x1, y1, z1 = BOXES[p["file"]]
        sx, sy, sz = p["scale"]
        px, py, pz = p["at"]
        for cx in (x0 * sx, x1 * sx):
            for cz in (z0 * sz, z1 * sz):
                rx, rz = _turn(cx, cz, p["turn"])
                lo[0], hi[0] = min(lo[0], px + rx), max(hi[0], px + rx)
                lo[2], hi[2] = min(lo[2], pz + rz), max(hi[2], pz + rz)
        lo[1], hi[1] = min(lo[1], py + y0 * sy), max(hi[1], py + y1 * sy)
    return [round(v, 4) for v in (*lo, *hi)]


def cells(metres: float) -> int:
    return max(1, math.ceil(metres / CELL - FIT))


def _sit(x: float, z: float, face: int = 0) -> tuple:
    return ("sit", x, z, face)


def _lie(x: float, z: float, face: int = 0) -> tuple:
    return ("lie", x, z, face)


def _base(
    tid,
    name,
    *,
    size,
    height,
    blocks=True,
    uses=(),
    mount="floor",
    wall_y=None,
    tags=(),
    screen=None,
    light=False,
) -> dict:
    return {
        "id": f"base/{tid}",
        "name": name,
        "size": list(size),
        "height": round(height, 3),
        "blocks": blocks,
        "uses": list(uses),
        "mount": mount,
        "wall_y": wall_y,
        "tags": list(tags),
        "screen": screen,
        "light": light,
        "tools": [],  # MCP servers on it (models.md, 5)
        "category": "decor",  # what kind of furniture it is (interactions.py); filled in below
        "interactions": [],  # what it lets someone do
        "model": None,
        "template": None,
        "color": None,
        "tops": None,  # where small things can be left on it (TOPS, below)
    }


def kaykit(
    tid: str,
    name: str,
    parts: list[dict],
    *,
    seats=(),
    blocks=True,
    mount="floor",
    wall_y=None,
    tags=(),
    light=False,
    grows=(),
) -> dict:
    """A kind drawn with KayKit models. ``seats``: (pose, x, z, face) in the kind's own space. ``grows``: which of
    its parts are what grows in it (a plant in its bed): those change size as it grows, the rest stays as it is."""
    box = _box(parts)
    w, d = cells((box[3] - box[0]) * UNIT), cells((box[5] - box[2]) * UNIT)
    if mount == "wall":
        d = 1
    cx, cz = (box[0] + box[3]) / 2, (box[2] + box[5]) / 2
    uses = [
        {
            "pose": pose,
            "at": [round(w / 2 + (x - cx) * UNIT / CELL, 2), round(d / 2 + (z - cz) * UNIT / CELL, 2)],
            "face": face,
        }
        for pose, x, z, face in seats
    ]
    kind = _base(
        tid,
        name,
        size=(w, d),
        height=(box[4] - box[1]) * UNIT,
        blocks=blocks,
        uses=uses,
        mount=mount,
        wall_y=wall_y,
        tags=tags,
        light=light,
    )
    kind["model"] = {"kit": "kaykit", "parts": parts, "box": box}
    if grows:
        kind["model"]["grows"] = list(grows)
    return kind


# Shapes the page draws itself, for what the pack lacks: name, size (cells), height (m), colour, blocks the way.
TEMPLATES = {
    "fridge": ("冰箱", (2, 2), 1.9, "#eceff1", True),
    "counter": ("橱柜", (8, 1), 0.9, "#b0bec5", True),
    "tv": ("电视", (6, 1), 1.85, "#212121", True),
    "bookshelf": ("书架", (5, 1), 2.0, "#8d6e63", True),
    "wardrobe": ("衣柜", (4, 2), 2.0, "#a1887f", True),
    "boxes": ("一堆纸箱", (3, 3), 1.2, "#bcaaa4", True),
    "beanbag": ("懒人沙发", (2, 2), 0.4, "#ff8a65", True),
    "plant": ("大盆栽", (2, 2), 1.4, "#43a047", True),
    "clock": ("挂钟", (2, 1), 0.5, "#8d6e63", False),
    "stairs": ("楼梯", (3, 6), STOREY, "#a1887f", True),
    # The cat's own (lively.md, 76): low things nobody walks round.
    "cat_bowl": ("猫碗", (1, 1), 0.08, "#e57373", False),
    "cat_bed": ("猫窝", (1, 1), 0.14, "#f1c27d", False),
}


def shape(tid: str, template: str, **extra) -> dict:
    name, size, height, color, blocks = TEMPLATES[template]
    kind = _base(tid, extra.pop("name", name), size=size, height=height, blocks=blocks, **extra)
    kind.update(template=template, color=color)
    return kind


DESK_CHAIR = 1.05  # how far in front of a desk's middle its chair stands, in KayKit units

# ---- Tiny Treats (Isa Lousberg, CC0): a fitted kitchen, a bathroom, a living room to sit in, things for a bedroom,
# house plants, and what a garden is for (lively.md, 38). Made at KayKit's scale, with their own colours. ----

HOME = "tinytreats/home/"
OUT = "tinytreats/outdoor/"


def _on(file: str, x: float = 0, z: float = 0, *, top: float, turn: int = 0, scale=1) -> dict:
    """Something standing on what is under it, whose top is ``top`` high (KayKit units)."""
    return _part(HOME + file, x, top, z, turn, scale)


def treat(tid: str, name: str, parts, category: str = "decor", **more) -> dict:
    """A kind drawn with Tiny Treats models: ``parts`` is one model's name, or the parts themselves."""
    parts = [_part(HOME + parts)] if isinstance(parts, str) else parts
    kind = kaykit(tid, name, parts, **more)
    kind["category"] = category
    return kind


COUNTER, TABLE, LOW_TABLE, SIDE_TABLE, CABINET, BEDSIDE = 1.0, 1.0, 0.5, 0.8, 1.2, 1.0  # how high their tops are

TREATS = (
    # The kitchen: counters that stand in a row along a wall, 1.44 m each.
    treat("kitchen-counter", "橱柜台面", "countertop_straight_A", "kitchen", tags=["厨房"]),
    treat(
        "kitchen-counter-kettle",
        "台面（水壶和面包机）",
        [
            _part(HOME + "countertop_straight_B"),
            _on("kettle", -0.45, 0.05, top=COUNTER),
            _on("toaster", 0.45, 0.0, top=COUNTER),
        ],
        "kitchen",
        tags=["厨房"],
    ),
    treat(
        "kitchen-counter-dishes",
        "台面（沥水架）",
        [
            _part(HOME + "countertop_straight_C"),
            _on("dishrack_plates", -0.5, 0.0, top=COUNTER),
            _on("utensils_cup", 0.55, -0.3, top=COUNTER),
        ],
        "kitchen",
        tags=["厨房"],
    ),
    treat(
        "kitchen-counter-board",
        "台面（案板和锅）",
        [
            _part(HOME + "countertop_straight_A"),
            _on("cuttingboard", -0.45, 0.1, top=COUNTER, scale=0.8),
            _on("pan", 0.55, -0.15, top=COUNTER),
        ],
        "kitchen",
        tags=["厨房"],
    ),
    treat(
        "kitchen-counter-small",
        "窄台面",
        [_part(HOME + "countertop_single"), _on("papertowel_holder", 0, -0.3, top=COUNTER)],
        "kitchen",
        tags=["厨房"],
    ),
    treat("kitchen-corner", "转角台面", "countertop_corner_inner", "kitchen", tags=["厨房"]),
    treat("kitchen-sink", "水槽", "countertop_sink", "kitchen", tags=["厨房"]),
    treat(
        "kitchen-stove",
        "灶台",
        [_part(HOME + "stove"), _on("pot", -0.45, 0.1, top=COUNTER)],
        "stove",
        tags=["厨房"],
    ),
    treat("fridge-double", "双门冰箱", "fridge", "kitchen", tags=["厨房"]),
    treat(
        "kitchen-wall-cabinet",
        "吊柜",
        "wall_cabinet_straight",
        "wall",
        blocks=False,
        mount="wall",
        wall_y=1.45,
        tags=["厨房"],
    ),
    treat(
        "kitchen-wall-shelf",
        "厨房搁架",
        "wall_shelf_kitchen_hooks_decorated",
        "wall",
        blocks=False,
        mount="wall",
        wall_y=1.3,
        tags=["厨房"],
    ),
    treat("knife-rack", "刀架", "wall_knife_rack", "wall", blocks=False, mount="wall", wall_y=1.3, tags=["厨房"]),
    treat(
        "breakfast-table",
        "小餐桌和两把椅子",
        [
            _part(HOME + "table_C"),
            _part(HOME + "chair", 0, 0, -1.25),
            _part(HOME + "chair", 0, 0, 1.25, 180),
            _on("mug_blue", 0.3, 0.25, top=TABLE),
            _on("plate", -0.3, -0.2, top=TABLE),
        ],
        "table",
        seats=[_sit(0, -1.2), _sit(0, 1.2, 180)],
        tags=["厨房"],
    ),
    treat("kitchen-chair", "厨房椅", "chair", "seat", seats=[_sit(0, 0.0)], tags=["厨房"]),
    # The bathroom.
    treat("bathtub", "浴缸", "bath", tags=["浴室"]),
    treat("shower", "淋浴", "shower", tags=["浴室"]),
    treat("toilet", "马桶", "toilet", tags=["浴室"]),
    treat("washstand", "洗手台", "cabinet_bathroom", "cabinet", tags=["浴室"]),
    treat("bath-mirror", "浴室镜", "mirror", "wall", blocks=False, mount="wall", wall_y=1.2, tags=["浴室"]),
    treat("bath-mat", "浴室地垫", "mat", "rug", blocks=False, tags=["浴室"]),
    treat(
        "towel-shelf",
        "毛巾搁板",
        [
            _part(HOME + "wall_shelf"),
            _on("towel_stacked", -0.5, 0.35, top=0),
            _on("toothbrush_cup_decorated", 0.6, 0.3, top=0),
        ],
        "wall",
        blocks=False,
        mount="wall",
        wall_y=1.2,
        tags=["浴室"],
    ),
    treat(
        "toilet-paper", "纸巾架", "toilet_roll_holder", "wall", blocks=False, mount="wall", wall_y=0.7, tags=["浴室"]
    ),
    treat("bath-bin", "小垃圾桶", "bin", tags=["浴室"]),
    treat("bath-plant", "小绿植", "plant", tags=["浴室"]),
    treat("slippers", "拖鞋", "slippers", blocks=False, tags=["浴室"]),
    treat("rubber-duck", "小黄鸭", "ducky", blocks=False, tags=["浴室"]),
    # The living room.
    treat("fireplace", "壁炉", "fireplace_A", "fire", tags=["客厅"], light=True),
    treat("firewood", "柴火堆", "firewood_stack", tags=["客厅"]),
    treat(
        "aquarium",
        "鱼缸",
        [_part(HOME + "tv_cabinet_B"), _on("aquarium", 0, 0.05, top=CABINET)],
        "cabinet",
        tags=["客厅"],
        light=True,
    ),
    treat("tv-stand", "电视柜", "tv_cabinet_A", "cabinet", tags=["客厅", "娱乐"]),
    treat(
        "record-player",
        "唱片机",
        [_part(HOME + "tv_cabinet_A"), _on("record_player_brown", 0, 0.1, top=CABINET)],
        "music",
        tags=["客厅", "娱乐"],
    ),
    treat("grandfather-clock", "座钟", [_part(HOME + "clock_standing", scale=0.8)], tags=["客厅"]),
    treat("round-clock", "圆挂钟", "clock_wall_A", "wall", blocks=False, mount="wall", wall_y=1.7, tags=["装饰"]),
    treat(
        "sideboard",
        "边柜",
        [_part(HOME + "closet_A"), _on("candles", -0.5, 0.05, top=1.7), _on("book_stack", 0.45, 0.05, top=1.7)],
        "cabinet",
        tags=["客厅"],
    ),
    treat("tall-bookcase", "高书柜", "closet_C", "shelf", tags=["客厅", "书房"]),
    treat("wing-chair", "高背扶手椅", "chair_A_orange", "seat", seats=[_sit(0, 0.25)], tags=["客厅"]),
    treat("rocking-chair", "摇椅", "rocking_chair_brown", "seat", seats=[_sit(0, 0.1)], tags=["客厅"]),
    treat("footstool", "脚凳", "stool_A_orange", "seat", seats=[_sit(0, 0.0)], tags=["客厅"]),
    treat(
        "long-coffee-table",
        "长茶几",
        [
            _part(HOME + "table_A"),
            _on("tray_decorated", -0.6, 0.0, top=LOW_TABLE),
            _on("book_stack", 0.7, 0.1, top=LOW_TABLE),
        ],
        "table",
        tags=["客厅"],
    ),
    treat(
        "side-table-vase",
        "小圆几和花瓶",
        [_part(HOME + "table_B_brown"), _on("flower_vase_orange_decorated", 0, 0.0, top=SIDE_TABLE)],
        "table",
        tags=["客厅"],
    ),
    treat(
        "side-table-lamp",
        "小圆几和台灯",
        [_part(HOME + "table_B_brown"), _on("lamp_table_orange", 0, 0.0, top=SIDE_TABLE)],
        "lamp",
        tags=["客厅"],
        light=True,
    ),
    treat("shade-lamp", "布罩落地灯", "lamp_standing_B_orange", "lamp", tags=["装饰"], light=True),
    treat("radiator", "暖气片", "radiator_A", tags=["装饰"]),
    treat("long-rug", "长地毯", "rug_A_large", "rug", blocks=False, tags=["装饰"]),
    treat("orange-rug", "橙色圆毯", "rug_B_large_orange", "rug", blocks=False, tags=["装饰"]),
    treat("tall-mirror", "穿衣镜", "mirror_A", "wall", blocks=False, mount="wall", wall_y=0.5, tags=["装饰"]),
    treat("wood-shelf", "木搁板", "wall_shelf_brown", "wall", blocks=False, mount="wall", wall_y=1.5, tags=["装饰"]),
    # For a bedroom: hers to choose. A new home keeps them in the storage room.
    *(
        treat(f"dresser-{en}", f"斗柜（{zh}）", f"closet_{en}", "cabinet", tags=["卧室"])
        for en, zh in (("blue", "蓝"), ("pink", "粉"), ("yellow", "黄"))
    ),
    treat(
        "bedside-blue",
        "床头柜和台灯（蓝）",
        [_part(HOME + "nightstand_blue"), _on("lamp_A", 0, 0.0, top=BEDSIDE)],
        "cabinet",
        tags=["卧室"],
        light=True,
    ),
    treat(
        "bedside-pink",
        "床头柜和台灯（粉）",
        [_part(HOME + "nightstand_pink"), _on("lamp_A", 0, 0.0, top=BEDSIDE)],
        "cabinet",
        tags=["卧室"],
        light=True,
    ),
    treat(
        "bedside-yellow",
        "床头柜和闹钟（黄）",
        [_part(HOME + "nightstand_yellow"), _on("alarm_clock", 0, 0.05, top=BEDSIDE)],
        "cabinet",
        tags=["卧室"],
    ),
    treat("teddy-bear", "玩具熊", "teddy_bear", blocks=False, tags=["卧室"]),
    treat("soccer-ball", "足球", "soccer_ball", blocks=False, tags=["卧室"]),
    treat("piggy-bank", "存钱罐", "piggybank", blocks=False, tags=["卧室"]),
    treat(
        "toy-blocks",
        "积木",
        [
            _part(HOME + "play_block_A"),
            _part(HOME + "play_block_C", 0.5, 0, 0.1, 20),
            _part(HOME + "play_block_E", 0.22, 0.4, 0.05, -15),
        ],
        blocks=False,
        tags=["卧室"],
    ),
    treat("book-pile", "一摞书", "book_stacked", blocks=False, tags=["卧室", "书房"]),
    treat("poster", "海报", "poster", "wall", blocks=False, mount="wall", wall_y=1.3, tags=["卧室"]),
    treat("round-mat", "圆地垫", "mat_bedroom", "rug", blocks=False, tags=["卧室"]),
    # House plants: to look at. What she plants and waters grows in a pot or a flower bed.
    treat("monstera", "龟背竹", "monstera_plant_medium_potted", tags=["绿植"]),
    treat("snake-plant", "虎尾兰", "sansevieria_plant_medium_potted", tags=["绿植"]),
    treat("snake-plant-small", "小虎尾兰", "sansevieria_plant_small_potted", tags=["绿植"]),
    treat("yucca", "丝兰", "yucca_plant_medium_potted", tags=["绿植"]),
    treat("zz-plant", "金钱树", "zzplant_plant_medium_potted", tags=["绿植"]),
    treat("zz-plant-small", "小金钱树", "zzplant_plant_small_potted", tags=["绿植"]),
    treat("cactus-bowl", "仙人掌盆", "cacti_plant_pot_large", tags=["绿植"]),
    treat("succulent-bowl", "多肉盆", "succulent_plant_pot_large", tags=["绿植"]),
    treat("watering-can", "洒水壶", "watering_can_B", blocks=False, tags=["绿植", "花园"]),
    # The garden: somewhere to sit, to play, to eat outside.
    # To look at for now: a seat is found from straight above, which on a swing is its top bar, not its board.
    treat("swing", "秋千", "swing_A_large", tags=["花园"]),
    treat("sandbox", "沙坑", "sandbox_square_decorated", tags=["花园"]),
    treat("picnic-table", "野餐桌", "picnic_table", "table", seats=[_sit(0, -0.75), _sit(0, 0.75, 180)], tags=["花园"]),
    treat("spring-horse", "摇摇马", "spring_horse_A", tags=["花园"]),
    treat("seesaw", "跷跷板", "seesaw_large", tags=["花园"]),
    treat(
        "picnic",
        "野餐垫",
        [
            _part(HOME + "picnic_blanket_red"),
            _part(HOME + "picnic_basket_round", -1.2, 0, -0.9),
            _part(HOME + "plate_A", 0.3, 0, 0.2),
            _part(HOME + "sandwich", 0.3, 0.1, 0.2),
            _part(HOME + "apple", 1.0, 0, -0.6),
            _part(HOME + "thermos", -0.5, 0, 0.9),
        ],
        blocks=False,
        tags=["花园"],
    ),
    treat("cooler", "冷藏箱", "cooler", tags=["花园"]),
    treat("trash-can", "垃圾桶", [_part(OUT + "trashcan")], tags=["花园"]),
    treat("mailbox", "信箱", [_part(OUT + "mailbox")], tags=["花园"]),
    treat("bird", "小鸟", [_part(OUT + "bird")], blocks=False, tags=["花园"]),
    treat("hedge-corner", "转角树篱", [_part(OUT + "hedge_corner")], tags=["花园"]),
    treat("big-tree", "大树", [_part(OUT + "tree_large")], tags=["花园"]),
)

KINDS = {
    k["id"]: k
    for k in (
        # Beds: lying in the middle, head to the back; sitting on the right edge, looking right.
        kaykit("bed", "单人床", [_part("bed_single_A")], seats=[_lie(0, 0.1), _sit(0.45, 0.7, 90)], tags=["卧室"]),
        kaykit(
            "bed-double",
            "双人床",
            [_part("bed_double_A")],
            seats=[_lie(-0.7, 0.1), _lie(0.7, 0.1), _sit(1.3, 0.7, 90)],
            tags=["卧室"],
        ),
        kaykit("nightstand", "床头柜", [_part("cabinet_small"), _part("lamp_table", y=1.0)], tags=["卧室"], light=True),
        # Desks face the room; whoever sits at one faces the desk (the wall behind it).
        kaykit(
            "desk",
            "书桌",
            [
                _part("desk"),
                _part("lamp_desk", 1.1, 1.0, -0.4),
                _part("book_set", -1.0, 1.25, -0.45),
                _part("chair_desk_A", 0, 0, DESK_CHAIR, 180),
            ],
            seats=[_sit(0, DESK_CHAIR - 0.05, 180)],
            tags=["卧室"],
            light=True,
        ),
        kaykit(
            "computer-desk",
            "电脑桌",
            [_part("desk_decorated"), _part("chair_desk_B", 0, 0, DESK_CHAIR, 180)],
            seats=[_sit(0, DESK_CHAIR - 0.05, 180)],
            tags=["书房"],
        ),
        kaykit(
            "computer",
            "家里的电脑",
            [_part("desk_large_decorated"), _part("chair_desk_A", 0, 0, DESK_CHAIR, 180)],
            seats=[_sit(0, DESK_CHAIR - 0.05, 180)],
            tags=["客厅"],
        ),
        # Seats.
        kaykit(
            "sofa", "沙发", [_part("couch_pillows")], seats=[_sit(-0.75, 0.4), _sit(0.75, 0.4)], tags=["客厅", "娱乐"]
        ),
        kaykit("armchair", "单人沙发", [_part("armchair_pillows")], seats=[_sit(0, 0.4)], tags=["客厅", "娱乐"]),
        kaykit("chair", "椅子", [_part("chair_A")], seats=[_sit(0, 0.0)], tags=["厨房"]),
        kaykit("stool", "凳子", [_part("chair_stool")], seats=[_sit(0, 0.0)], tags=["厨房"]),
        # Tables.
        kaykit("coffee-table", "茶几", [_part("table_low_decorated")], tags=["客厅"]),
        kaykit(
            "dining-table",
            "餐桌和四把椅子",
            [
                _part("table_medium_long"),
                _part("chair_A", -0.75, 0, -1.25),
                _part("chair_A", 0.75, 0, -1.25),
                _part("chair_A", -0.75, 0, 1.25, 180),
                _part("chair_A", 0.75, 0, 1.25, 180),
            ],
            seats=[_sit(-0.75, -1.25), _sit(0.75, -1.25), _sit(-0.75, 1.25, 180), _sit(0.75, 1.25, 180)],
            tags=["厨房"],
        ),
        kaykit("cabinet", "矮柜", [_part("cabinet_medium_decorated")], tags=["装饰"], light=True),
        # Lamps, rugs, plants.
        kaykit("floor-lamp", "落地灯", [_part("lamp_standing")], tags=["装饰"], light=True),
        kaykit("rug", "小地毯", [_part("rug_rectangle_A")], blocks=False, tags=["装饰"]),
        kaykit("rug-oval", "椭圆地毯", [_part("rug_oval_A")], blocks=False, tags=["装饰"]),
        kaykit(
            "rug-large", "大地毯", [_part("rug_rectangle_stripes_A", scale=(1.4, 1, 1.4))], blocks=False, tags=["装饰"]
        ),
        kaykit("plant", "盆栽", [_part("cactus_medium_A")], tags=["装饰"]),
        kaykit("plant-small", "小盆栽", [_part("cactus_small_A")], tags=["装饰"]),
        # On the walls: the model's back is at z = 0; ``wall_y`` is where its bottom usually hangs.
        kaykit("frame", "画框", [_part("pictureframe_large_A")], blocks=False, mount="wall", wall_y=1.2, tags=["装饰"]),
        kaykit(
            "frame-wide",
            "宽画框",
            [_part("pictureframe_large_B")],
            blocks=False,
            mount="wall",
            wall_y=1.2,
            tags=["装饰"],
        ),
        kaykit(
            "frame-medium",
            "中画框",
            [_part("pictureframe_medium")],
            blocks=False,
            mount="wall",
            wall_y=1.3,
            tags=["装饰"],
        ),
        kaykit(
            "frame-small",
            "小画框",
            [_part("pictureframe_small_A")],
            blocks=False,
            mount="wall",
            wall_y=1.4,
            tags=["装饰"],
        ),
        kaykit(
            "wall-shelf",
            "墙上的书架",
            [_part("shelf_B_large_decorated")],
            blocks=False,
            mount="wall",
            wall_y=1.5,
            tags=["装饰"],
        ),
        kaykit(
            "wall-shelf-small",
            "小搁板",
            [_part("shelf_B_small_decorated")],
            blocks=False,
            mount="wall",
            wall_y=1.5,
            tags=["装饰"],
        ),
        # What the pack lacks, until a pack in the same style fills in.
        shape("fridge", "fridge", tags=["厨房"]),
        shape("counter", "counter", tags=["厨房"]),
        shape("tv", "tv", screen={"face": 0}, mount="either", wall_y=0.9, tags=["娱乐"]),
        shape("bookshelf", "bookshelf", tags=["书房"]),
        shape("wardrobe", "wardrobe", tags=["卧室"]),
        shape("boxes", "boxes", tags=["储物间"]),
        shape("beanbag", "beanbag", uses=[{"pose": "sit", "at": [1, 1], "face": 0}], tags=["娱乐"]),
        shape("big-plant", "plant", tags=["装饰"]),
        # The garden (lively.md, 35): Tiny Treats models. A flower bed is a pot like any other to whoever plants in it.
        kaykit(
            "flower-bed",
            "花坛",
            [_part("tinytreats/plants/pot_C_large"), _part("tinytreats/plants/monstera_plant_small", 0, 0.82, 0)],
            tags=["花园"],
            grows=[1],
        ),
        # A pot for indoors whose plant stands apart from it, like the bed's: what the owner's own plants grow in.
        kaykit(
            "clay-pot",
            "陶花盆",
            [
                _part("tinytreats/plants/pot_B_large"),
                _part("tinytreats/plants/yucca_plant_medium", 0, 0.8, 0, scale=0.8),
            ],
            tags=["装饰", "花园"],
            grows=[1],
        ),
        kaykit(
            "bench",
            "长椅",
            [_part("tinytreats/outdoor/bench")],
            seats=[_sit(-0.45, 0.1), _sit(0.45, 0.1)],
            tags=["花园"],
        ),
        kaykit("bush", "灌木", [_part("tinytreats/outdoor/bush_large")], tags=["花园"]),
        kaykit("hedge", "树篱", [_part("tinytreats/outdoor/hedge_straight")], tags=["花园"]),
        kaykit("fountain", "喷泉", [_part("tinytreats/outdoor/fountain")], tags=["花园"]),
        kaykit("street-lamp", "路灯", [_part("tinytreats/outdoor/street_lantern")], tags=["花园"], light=True),
        kaykit("tree", "小树", [_part("tinytreats/outdoor/tree")], tags=["花园"]),
        kaykit("stepping-stones", "石子路", [_part("tinytreats/outdoor/cobble_stones")], blocks=False, tags=["花园"]),
        kaykit(
            "flowers",
            "小花",
            [
                _part("tinytreats/outdoor/flower_A", -0.3, 0, 0.1),
                _part("tinytreats/outdoor/flower_B", 0.25, 0, -0.2),
                _part("tinytreats/outdoor/flower_A", 0.1, 0, 0.35, scale=0.8),
                _part("tinytreats/outdoor/grass_A", -0.05, 0, -0.3),
            ],
            blocks=False,
            tags=["花园"],
        ),
        shape("clock", "clock", mount="wall", wall_y=1.8, tags=["装饰"]),
        # Stairs: you get on at the front (the bottom step) and off at the back, one floor up.
        shape("stairs", "stairs", tags=["楼梯"]),
        shape("cat-bowl", "cat_bowl", tags=["装饰"]),
        shape("cat-bed", "cat_bed", tags=["装饰"]),
        *TREATS,
    )
}

interactions.fill(KINDS)

# Where small things can be left on a kind (belongings.py): how high its top is, and the free spots on it, each (x, z)
# from the model's own origin, filled in this order. KayKit kinds in KayKit units, the page's own shapes in metres.
# Only where the model leaves room: a decorated desk or cabinet is already full, a sofa is for sitting on.
TOPS = {
    "desk": (1.0, [(-0.4, 0.3), (0.5, 0.35), (-1.05, 0.3), (0.2, -0.4)]),
    "coffee-table": (0.5, [(-0.85, 0.45), (-0.15, 0.5)]),  # the rest is the model's own console, book and plant
    "dining-table": (1.0, [(-0.9, 0.1), (0.9, -0.1), (-0.3, -0.3), (0.3, 0.3)]),
    "bed": (0.5, [(0.4, 1.1), (-0.4, 1.15)]),
    "bed-double": (0.5, [(1.1, 1.1), (-1.1, 1.15)]),
    "counter": (0.9, [(-1.5, 0.0), (-0.75, 0.02), (0.05, -0.02)]),
    "tv": (0.5, [(-0.9, 0.13), (-0.35, 0.14)]),
}


def _tops(kind: dict, height: float, spots: list) -> dict:
    """The same in metres from the middle of the kind's footprint, as the page draws it: x across, z to the front."""
    if not kind["model"]:
        return {"y": height, "slots": [[float(x), float(z)] for x, z in spots]}
    x0, y0, z0, x1, _, z1 = kind["model"]["box"]
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    return {
        "y": round((height - y0) * UNIT, 3),
        "slots": [[round((x - cx) * UNIT, 3), round((z - cz) * UNIT, 3)] for x, z in spots],
    }


for _tid, (_height, _spots) in TOPS.items():
    KINDS[f"base/{_tid}"]["tops"] = _tops(KINDS[f"base/{_tid}"], _height, _spots)

# ---- a new house ----

# Shared rooms: id, name, icon, size in cells, doors on its own walls (wall, optional centre cell), colours.
SHARED_ROOMS = (
    ("living", "客厅", "🛋️", (18, 12), ({"wall": "back", "at": 3}, {"wall": "front", "outside": True}), "base"),
    ("kitchen", "厨房", "🍳", (12, 12), ({"wall": "back"},), "C"),
    ("study", "书房", "📚", (18, 12), ({"wall": "front"},), "base"),
    ("fun", "娱乐室", "🎮", (18, 12), ({"wall": "front"},), "A"),
    ("storage", "储物间", "📦", (10, 12), ({"wall": "back"},), "base"),
)
BEDROOM_SIZE = (10, 10)
BEDROOM_DOORS = ({"wall": "front"},)

# What each room starts with: (kind, (column, row), turn) on the floor, or (kind, wall, along, y) on a wall.
DEFAULT_LAYOUT = {
    "bedroom": [
        ("nightstand", (0, 0), 0),
        ("bed", (2, 0), 0),
        ("desk", (5, 0), 0),
        ("rug", (2, 5), 0),
        ("floor-lamp", (8, 6), 0),
        ("frame-medium", "back", 3, 1.3),
        ("wall-shelf-small", "right", 5, 1.5),
    ],
    "living": [
        ("sofa", (6, 0), 0),
        ("floor-lamp", (11, 0), 0),
        ("rug-large", (5, 3), 0),
        ("coffee-table", (6, 4), 0),
        ("armchair", (12, 4), 270),
        ("computer", (0, 3), 270),
        ("big-plant", (16, 0), 0),
        ("plant-small", (17, 9), 0),
        ("frame", "back", 6, 1.2),
        ("frame-wide", "back", 8, 1.3),
        ("frame", "back", 11, 1.2),
    ],
    "kitchen": [
        ("fridge", (0, 0), 0),
        ("counter", (0, 3), 270),
        ("dining-table", (5, 5), 0),
        ("plant", (10, 0), 0),
        ("clock", "back", 9, 1.8),
    ],
    "study": [
        ("computer-desk", (0, 0), 0),
        ("computer-desk", (6, 0), 0),
        ("computer-desk", (12, 0), 0),
        ("bookshelf", (17, 5), 90),
        ("armchair", (13, 7), 270),
        ("plant", (0, 10), 0),
        ("wall-shelf", "left", 6, 1.5),
    ],
    "fun": [
        ("tv", (6, 0), 0),
        ("rug-large", (6, 2), 0),
        ("sofa", (7, 6), 180),
        ("armchair", (14, 2), 270),
        ("beanbag", (1, 9), 0),
        ("plant", (16, 10), 0),
        ("frame-wide", "left", 4, 1.2),
    ],
    "storage": [("boxes", (0, 0), 0), ("cabinet", (7, 0), 0), ("wardrobe", (6, 10), 0)],
}

"""小东西: what she leaves about the home (lively.md, 16).

They could see their rooms, in a real picture, and had no feeling for them. After ten days every bedroom was still
a bed, a desk and a rug; twelve picture frames hung empty; the notes they wrote, the drawings, the book one of them
was "reading on the sofa" every day were nowhere in the home. Of forty-three pieces only two plants and one lamp had
any story, and those were the ones somebody went back to. A home is what is left of the living in it.

So when she does something, she may leave a small thing where she is: the book open on the coffee table, the cup, a
sheet she wrote on. It is hers, it is drawn there, everyone sees it and how long it has been lying about, and it
stays until she takes it away. Furniture still comes from the owner (storage.py); these come from her own days:
everyday things the home has anyway (a book off the shelf, a cup from the kitchen, paper) or what she made herself.

Whether to leave anything, what and where is hers to say. Nothing here calls a model.
"""

from __future__ import annotations

import time

from . import furniture, members
from .db import Database
from .house import House

FORMS = {"book": "书", "cup": "杯子", "paper": "纸", "box": "盒子", "toy": "玩偶", "bottle": "瓶子", "frame": "相框"}
# What it is drawn as when she named no shape, by a word in what she called it; the first that fits.
GUESS = (
    ("frame", ("相框", "照片", "相片")),
    ("book", ("书", "册", "漫画", "杂志", "小说", "本子", "笔记本", "日记")),
    ("cup", ("杯", "茶", "咖啡", "水", "奶", "碗", "汤")),
    ("paper", ("纸", "信", "便签", "字条", "稿", "画", "图", "卡片", "清单", "笔记")),
    ("toy", ("玩偶", "娃娃", "毛绒", "公仔", "摆件", "模型", "手办", "玩具", "抱枕")),
    ("bottle", ("瓶", "罐", "壶")),
    ("box", ("盒", "箱", "包", "袋")),
)
COLORS = {
    "红": "#e57373", "橙": "#ff9d5c", "黄": "#f5c242", "绿": "#81c784", "蓝": "#64b5f6", "紫": "#ba68c8",
    "粉": "#f4a6c0", "白": "#f5f2ea", "灰": "#b0bec5", "棕": "#a1887f", "黑": "#4a4541",
}  # fmt: skip
PLAIN = "#c9b79c"  # someone with no colour of her own
EACH = 5  # things one member has lying about the home at a time
WHAT_LEN = 24

PUT = (
    "- put：这回做的事要是真留下了一样小东西，想让它就留在那儿，就写。"
    "只算家里本来就有的日常东西（书架上的书、厨房的杯子、纸笔）"
    "和你自己做出来的（写了字的纸、画的画）；家里没有的东西不算，那得找{owner}要。what 写是什么（十来个字，照实写），"
    "form 从 {forms} 里挑最像的，on 写放在哪件家具上（「能放小东西的地方」里的编号，要在你待的那间屋）。"
    "留下的东西大家都看得见，会一直在那儿。没有就留空，不用凑。\n"
)
FULL = "- put：你留在家里的小东西已经有 {n} 样了，想再留得先收走一样。\n"
TAKE = "- take：想收走自己之前留下的哪样小东西，写它的编号；没有就写 0。\n"
JSON = ',\n  "put": {"what": "", "form": "", "on": ""}, "take": 0'  # added to what she answers with


class Refused(ValueError):
    """Why it was not left there, in words for her."""


def tops(house: House, piece: dict) -> dict | None:
    """Where small things can sit on a piece: ``{"y", "slots"}``, or None for one that holds nothing."""
    if "wall" in piece:
        return None
    return (house.all_kinds().get(piece.get("type")) or {}).get("tops") or None


def there(db: Database, house: House) -> list[dict]:
    """Every small thing lying about, the earliest first, each with the piece it is on (``on``). One whose
    furniture was taken out of the house is not there; it comes back with it."""
    pieces = {p["id"]: p for p in house.pieces}
    out = []
    for row in db.all("SELECT * FROM belongings WHERE gone IS NULL ORDER BY id"):
        piece = pieces.get(row["piece"])
        top = tops(house, piece) if piece else None
        if top and row["slot"] < len(top["slots"]):
            out.append({**row, "on": piece})
    return out


def hers(db: Database, house: House, member_id: str) -> list[dict]:
    return [t for t in there(db, house) if t["member"] == member_id]


def _free(db: Database, house: House, piece: dict) -> int | None:
    top = tops(house, piece)
    if not top:
        return None
    taken = {r["slot"] for r in db.all("SELECT slot FROM belongings WHERE gone IS NULL AND piece = ?", (piece["id"],))}
    return next((i for i in range(len(top["slots"])) if i not in taken), None)


def _rooms(house: House, member_id: str) -> list[dict]:
    """The rooms she can be in: not a hall, not a shut room, not someone else's bedroom."""
    shut = house.shut_rooms()
    return [
        r
        for r in house.rooms
        if r.get("kind") != "hall" and r["id"] not in shut and r.get("owner") in (None, "", member_id)
    ]


def surfaces(db: Database, house: House, room_id: str) -> list[dict]:
    """The pieces in a room with somewhere left to put a small thing."""
    return [p for p in house.pieces if p["room"] == room_id and _free(db, house, p) is not None]


def _room_name(house: House, room: dict, member_id: str) -> str:
    return "自己的卧室" if room.get("owner") == member_id else room.get("name") or "家里"


def places(db: Database, house: House, member_id: str) -> str:
    """For her prompt: where a small thing could be put down now, room by room, with the marks to write."""
    kinds = house.all_kinds()
    said = []
    for room in _rooms(house, member_id):
        can = [f"{furniture.kind_name(p, kinds)} [{p['id']}]" for p in surfaces(db, house, room["id"])]
        if can:
            said.append(f"{_room_name(house, room, member_id)}：{'、'.join(can)}")
    return "[能放小东西的地方] " + "；".join(said) if said else ""


def menu(db: Database, house: House, member_id: str, owner_calls: str) -> str:
    """The lines of her choices that are about small things: leaving one (or why not), taking one away."""
    mine = hers(db, house, member_id)
    if len(mine) >= EACH:
        put = FULL.format(n=len(mine))
    elif places(db, house, member_id):
        put = PUT.format(owner=owner_calls, forms="、".join(FORMS.values()))
    else:
        put = ""
    return put + (TAKE if mine else "")


def form_of(form, what: str) -> str:
    """The shape it is drawn as: the one she named (in either language), else guessed from what she called it."""
    said = str(form or "").strip().lower()
    for key, name in FORMS.items():
        if said and (said == key or name in said or said in name):
            return key
    for key, words in GUESS:
        if any(w in what for w in words):
            return key
    return "box"


def color_of(db: Database, member_id: str, said="") -> str:
    """A colour she named, else her own: whose it is can be seen from across the room."""
    said = str(said or "")
    if furniture.HEX.match(said):
        return said.lower()
    named = next((c for word, c in COLORS.items() if word in said), "")
    member = members.get(db, member_id)
    return named or (member or {}).get("color") or PLAIN


def _nearest(db: Database, house: House, member_id: str, room_id: str) -> dict | None:
    """The free top closest to where she is."""
    at = house.where.get(member_id, {}).get("at")
    can = surfaces(db, house, room_id)
    if not can:
        return None
    if not at:
        return can[0]

    def far(piece: dict) -> float:
        x, z = house._centre(piece)
        return (x - at[0]) ** 2 + (z - at[1]) ** 2

    return min(can, key=far)


def leave(db: Database, house: House, member_id: str, what, form="", on="", color="", source="", now=None) -> dict:
    """She puts a small thing down in the room she is in: on the piece she named when it is here and has room,
    else on the nearest that has. Returns the thing, with ``on`` (the piece) and ``room``."""
    now = time.time() if now is None else now
    what = " ".join(str(what or "").split())[:WHAT_LEN]
    if not what:
        raise Refused("没说留下的是什么")
    if len(hers(db, house, member_id)) >= EACH:
        raise Refused(f"你留在家里的小东西已经有 {EACH} 样了，想再留得先收走一样")
    here = house.where.get(member_id) or {}
    room = next((r for r in _rooms(house, member_id) if r["id"] == here.get("room")), None)
    if room is None or here.get("pose") == "out":
        raise Refused("你现在不在能放东西的屋里")
    piece = next((p for p in surfaces(db, house, room["id"]) if p["id"] == str(on or "").strip()), None)
    piece = piece or _nearest(db, house, member_id, room["id"])
    if piece is None:
        raise Refused(f"{room.get('name') or '这屋'}里没有能放小东西的地方了")
    slot = _free(db, house, piece)
    made = {
        "at": now,
        "member": member_id,
        "piece": piece["id"],
        "slot": slot,
        "what": what,
        "form": form_of(form, what),
        "color": color_of(db, member_id, color),
        "source": str(source or ""),
    }
    made["id"] = db.execute(
        "INSERT INTO belongings (at, member, piece, slot, what, form, color, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(made.values()),
    ).lastrowid
    return {**made, "on": piece, "room": room}


def take(db: Database, house: House, member_id: str, thing_id, now=None) -> dict | None:
    """She takes away one of her own. None: not hers, or not there."""
    try:
        wanted = int(str(thing_id).strip() or 0)
    except ValueError:
        return None
    thing = next((t for t in hers(db, house, member_id) if t["id"] == wanted), None)
    if thing is None:
        return None
    db.execute(
        "UPDATE belongings SET gone = ?, gone_by = ? WHERE id = ?",
        (time.time() if now is None else now, member_id, thing["id"]),
    )
    return thing


def clear(db: Database, house: House, thing_id: int, now=None) -> dict | None:
    """The owner takes one away, whoever left it."""
    thing = next((t for t in there(db, house) if t["id"] == thing_id), None)
    if thing is None:
        return None
    db.execute(
        "UPDATE belongings SET gone = ?, gone_by = 'owner' WHERE id = ?",
        (time.time() if now is None else now, thing_id),
    )
    return thing


def where_words(house: House, thing: dict, member_id: str = "") -> str:
    """「客厅的茶几上」, or 「自己卧室的书桌上」 said to the one whose room it is."""
    piece = thing["on"]
    room = house.room(piece["room"])
    name = "自己卧室" if member_id and room.get("owner") == member_id else room.get("name") or "家里"
    return f"{name}的{furniture.kind_name(piece, house.all_kinds())}上"


def told(db: Database, house: House, member_id: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she thinks or talks: every small thing lying about the home, whose it is and since when. Her own
    carry the number to take them away by."""
    from .house_now import ago  # house_now tells her this too

    now = time.time() if now is None else now
    lying = there(db, house)
    if not lying:
        return []
    lines = ["[家里留着的小东西]（谁做事时留下的，会一直在那儿，直到她自己收走。看见了想说什么都行，不用每样都提）"]
    for t in lying:
        mine = t["member"] == member_id
        whose = "你" if mine else names.get(t["member"], "原来的家人")
        mark = f" [{t['id']}]" if mine else ""
        lines.append(
            f"- {where_words(house, t, member_id)}：{whose}的「{t['what']}」"
            f"（{FORMS.get(t['form'], '东西')}，{ago(now - t['at'])}留的）{mark}"
        )
    return lines


def on_piece(db: Database, house: House, piece_id: str, names: dict[str, str]) -> str:
    """What lies on one piece, for a list of the room's furniture: 「，上面放着大阪的「看到一半的书」」."""
    lying = [t for t in there(db, house) if t["piece"] == piece_id]
    if not lying:
        return ""
    return "，上面放着" + "、".join(f"{names.get(t['member'], '原来的家人')}的「{t['what']}」" for t in lying)


def view(db: Database, house: House) -> dict[str, list[dict]]:
    """For the page: by the piece they are on, what to draw and whose it is."""
    names = {m["id"]: m["name"] for m in members.all_(db)}
    out: dict[str, list[dict]] = {}
    for t in there(db, house):
        out.setdefault(t["piece"], []).append(
            {
                "id": t["id"],
                "what": t["what"],
                "form": t["form"],
                "color": t["color"],
                "slot": t["slot"],
                "member": t["member"],
                "name": names.get(t["member"], ""),
                "at": t["at"],
            }
        )
    return out

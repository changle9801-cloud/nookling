"""Members changing the house themselves (n2-alive.md, 6): her own bedroom now and then, shared rooms by wish.
What she moves about is what is already there: a new thing comes from the owner, by the storage room (storage.py).

She says in words what to change (add a lamp against the left wall, move the desk next to the window, turn the
armchair to face the bed, a different colour set, a new name for the room); this finds the place, makes the
change through the same checks as the owner's, and the whole of it goes into 家里的变化 as one change the owner
can undo. Nothing here calls a model.
"""

from __future__ import annotations

import math

from . import belongings, furniture, members, owner
from .catalog import PALETTES
from .furniture import PlacementError
from .house import ROOM_SIZES, House, bedroom

PER_TIME = 3  # changes at a time
BEDROOM_MAX = 16  # pieces in a bedroom
NOT_ADDED = {"base/stairs"}
WALL_WORDS = {"back": "后墙", "front": "前墙", "left": "左墙", "right": "右墙"}
FACE_TURN = {"front": 0, "left": 90, "back": 180, "right": 270}  # facing that way, by the room
HANG = {"high": 1.7, "middle": 1.2, "low": 0.6}
FACING = {0: "朝前", 90: "朝左", 180: "朝后", 270: "朝右"}


def label(piece: dict, kind: dict) -> str:
    return piece.get("name") or kind["name"]


def where_words(piece: dict, kind: dict, room: dict, on: str = "") -> str:
    """Where a piece is in its room, in words; ``on``: what it stands on, by name (lively.md, 60)."""
    if on:
        return f"放在{on}上"
    if "wall" in piece:
        return f"挂在{WALL_WORDS[piece['wall']]}上，离地 {piece['y']} 米"
    cols, rows = room["size"]
    w, d = furniture.turned_size(kind["size"], piece["turn"])
    x, z = piece["at"]
    touch = [
        n
        for n, ok in (("后墙", z <= 1), ("前墙", rows - z - d <= 1), ("左墙", x <= 1), ("右墙", cols - x - w <= 1))
        if ok
    ]
    cx, cz = x + w / 2, z + d / 2
    side = "左边" if cx < cols / 3 else "右边" if cx > cols * 2 / 3 else "中间"
    depth = "靠里" if cz < rows / 3 else "靠外" if cz > rows * 2 / 3 else "中间"
    return f"{'靠' + '、'.join(touch) if touch else '房间' + depth}，{side}，{FACING[piece['turn']]}"


def on_words(house: House, piece: dict) -> str:
    """The name of what a small piece stands on, if it stands on one."""
    host = next((p for p in house.pieces if p["id"] == piece.get("on")), None)
    return label(host, house.all_kinds()[host["type"]]) if host and host["type"] in house.all_kinds() else ""


def moved_words(house: House, before: dict, after: dict) -> str:
    """A piece that moved, from where to where: 「挪了大地毯」 tells nobody anything."""
    kind = house.all_kinds()[after["type"]]
    name = label(after, kind)
    old, new = house.room(before["room"]), house.room(after["room"])
    was, now = where_words(before, kind, old, on_words(house, before)), where_words(after, kind, new, on_words(house, after))
    if old["id"] != new["id"]:
        return f"把{name}从{old['name']}「{was}」挪到{new['name']}「{now}」"
    return f"把{old['name']}的{name}挪了挪" if was == now else f"把{old['name']}的{name}从「{was}」挪到「{now}」"


def added_words(house: House, piece: dict) -> str:
    kind = house.all_kinds()[piece["type"]]
    room = house.room(piece["room"])
    return f"在{room['name']}添了{label(piece, kind)}「{where_words(piece, kind, room, on_words(house, piece))}」"


def turned_words(house: House, piece: dict) -> str:
    return f"把{house.room(piece['room'])['name']}的{label(piece, house.all_kinds()[piece['type']])}转到{FACING[piece['turn']]}"


def _centre(piece: dict, kind: dict, room: dict) -> tuple[float, float]:
    if "wall" in piece:
        along = piece["along"] + kind["size"][0] / 2
        cols, rows = room["size"]
        return {"back": (along, 0), "front": (along, rows), "left": (0, along), "right": (cols, along)}[piece["wall"]]
    w, d = furniture.turned_size(kind["size"], piece["turn"])
    return piece["at"][0] + w / 2, piece["at"][1] + d / 2


def _turn_towards(frm: tuple[float, float], to: tuple[float, float]) -> int:
    vx, vz = to[0] - frm[0], to[1] - frm[1]
    return max(FACE_TURN.values(), key=lambda a: -math.sin(math.radians(a)) * vx + math.cos(math.radians(a)) * vz)


HEAD = {0: "back", 90: "right", 180: "front", 270: "left"}  # where a piece's back end is, by the way it is turned
FOOT = {0: "front", 90: "left", 180: "back", 270: "right"}
BESIDE = 1.5  # cells: how much nearer "just past that end" counts than "beside it at that end"


def _side(near: dict, said: str) -> str:
    """Which side of a piece she means, by the room: its head or foot (a bed's pillow end, a desk's back), or the
    side of it towards a wall. '' when she named none, or it hangs on a wall."""
    if "wall" in near:
        return ""
    turn = near.get("turn", 0)
    return {"head": HEAD.get(turn, ""), "foot": FOOT.get(turn, "")}.get(said, said if said in WALL_WORDS else "")


def _by_end(near: dict, kind: dict, side: str, w: int, d: int) -> list[tuple[float, float]]:
    """Where the middle of a piece ``w`` by ``d`` cells would be right at that end of ``near``: just past the end,
    or beside it on either hand (a lamp by the head of a bed stands next to the pillow, the wall being behind)."""
    x, z = near["at"]
    nw, nd = furniture.turned_size(kind["size"], near.get("turn", 0))
    if side == "back":
        return [(x + nw / 2, z - d / 2), (x - w / 2, z + d / 2), (x + nw + w / 2, z + d / 2)]
    if side == "front":
        return [(x + nw / 2, z + nd + d / 2), (x - w / 2, z + nd - d / 2), (x + nw + w / 2, z + nd - d / 2)]
    if side == "left":
        return [(x - w / 2, z + nd / 2), (x + w / 2, z - d / 2), (x + w / 2, z + nd + d / 2)]
    return [(x + nw + w / 2, z + nd / 2), (x + nw - w / 2, z - d / 2), (x + nw - w / 2, z + nd + d / 2)]


def place_by_words(house: House, piece: dict, change: dict, moving: str = "") -> dict:
    """A place for a piece from her words: against which wall or in the middle, next to which piece, how high,
    which way it faces. The nearest that fits; none: PlacementError."""
    room = house.checked_room(piece["room"])
    kinds = house.all_kinds()
    kind = kinds[piece["type"]]
    others = [p for p in house.pieces if p["id"] != moving]
    where = change.get("where") if isinstance(change.get("where"), dict) else {}
    against, hang, face = str(where.get("against") or ""), str(change.get("hang") or ""), str(change.get("face") or "")
    near = next((p for p in others if p["id"] == str(where.get("near") or "") and p["room"] == piece["room"]), None)
    target = next((p for p in others if p["id"] == face and p["room"] == piece["room"]), None)
    near_at = _centre(near, kinds[near["type"]], room) if near else None
    side = _side(near, str(where.get("side") or "")) if near else ""
    face_at = _centre(target, kinds[target["type"]], room) if target else None
    cols, rows = room["size"]
    best, score = None, math.inf
    if kind["mount"] == "wall" or (kind["mount"] == "either" and hang in HANG):
        y0 = HANG.get(hang, kind.get("wall_y") or 1.2)
        top = max(0.0, furniture.WALL_TALL - kind["height"])
        for wall in [against] if against in WALL_WORDS else list(WALL_WORDS):
            n = furniture.wall_length(room, wall)
            for along in range(n - kind["size"][0] + 1):
                for dy in (0, -0.3, 0.3, -0.6, 0.6):
                    y = round(min(top, max(0.0, y0 + dy)), 1)
                    spot = {"wall": wall, "along": along, "y": y}
                    centre = _centre(spot, kind, room)
                    s = abs(y - y0) * 10 + (
                        math.dist(centre, near_at) if near_at else abs(along + kind["size"][0] / 2 - n / 2) * 0.1
                    )
                    if s >= score:
                        continue
                    try:
                        furniture.check_wall({**piece, **spot}, room, kinds, others)
                    except PlacementError:
                        continue
                    best, score = spot, s
    else:
        turns = (
            [{"back": 0, "front": 180, "left": 270, "right": 90}[against]]
            if against in WALL_WORDS
            else [FACE_TURN[face]]
            if face in FACE_TURN
            else [0, 90, 180, 270]
        )
        for turn in turns:
            w, d = furniture.turned_size(kind["size"], turn)
            for z in range(rows - d + 1):
                for x in range(cols - w + 1):
                    centre = (x + w / 2, z + d / 2)
                    if face_at and _turn_towards(centre, face_at) != turn and not against:
                        continue
                    gap = {"back": z, "front": rows - z - d, "left": x, "right": cols - x - w}
                    if against in gap:
                        s = gap[against] * 3
                    elif against == "middle":
                        s = math.dist(centre, (cols / 2, rows / 2))
                    elif side:  # by that end of it, wherever the walls are
                        s = 0
                    else:
                        s = min(gap.values()) * 2
                    if side:  # just past that end if it fits there, else beside it at that end
                        past, *beside = _by_end(near, kinds[near["type"]], side, w, d)
                        s += min(math.dist(centre, past), *(math.dist(centre, c) + BESIDE for c in beside))
                    elif near_at:
                        s += math.dist(centre, near_at)
                    if s >= score:
                        continue
                    spot = {"at": [x, z], "turn": turn}
                    try:
                        furniture.check({**piece, **spot}, room, kinds, others)
                        house._check_floors({**piece, **spot}, others)
                    except PlacementError:
                        continue
                    best, score = spot, s
    if best is None:
        side = "靠" + WALL_WORDS[against] if against in WALL_WORDS else ""
        raise PlacementError(f"{room['name']}里{side}放不下{label(piece, kind)}了")
    return best


# ---- what she sees ----

# Only for a wish the owner said yes to: by herself she adds nothing (storage.py).
ADD = '{"do": "add", "kind": "种类编号", "where": {"against": "back", "near": "", "side": ""}, "hang": "", "face": ""}\n'
RULES = """\
放在哪用话说：where 里写 against（back 后墙 / front 前墙 / left 左墙 / right 右墙 / middle 房间中间）、near（挨着哪件东西，写它的编号，可空）和 side（挨着它的哪一头，可空：head 床头那头 / foot 床尾那头，或 back / front / left / right 表示它朝着那面墙的一边）；
挂墙的东西另写 hang（high / middle / low）。靠墙放的会朝着房间里面；也可以写 face：朝哪件东西（编号），或 front / back / left / right。
changes 里每一项是下面之一（最多 {per} 项）：
{add}{{"do": "move", "piece": "编号", "where": {{"against": "left", "near": "", "side": ""}}, "hang": "", "face": ""}}
{{"do": "turn", "piece": "编号", "face": "朝哪件东西的编号，或 front / back / left / right"}}
{{"do": "remove", "piece": "编号"}}
{{"do": "palette", "palette": "{palettes}"}}（换房间里家具的配色）
{{"do": "room_name", "name": "新名字（8 个字以内）"}}{extra}
只输出一个 JSON 对象：{{"changes": [...], "why": "为什么这样改"}}；改了主意就让 changes 为空。"""


def _shape(house: House, rid: str) -> str:
    room = house.room(rid)
    doors = "、".join(dict.fromkeys(WALL_WORDS[d["wall"]] for d in house.checked_room(rid)["doors"])) or "没有门"
    palette = PALETTES.get(room.get("palette") or "base", PALETTES["base"])["name"]
    return f"{room['size'][0] / 2:g} × {room['size'][1] / 2:g} 米，门在{doors}，家具配色是「{palette}」"


def seen(house: House, rid: str) -> str:
    """A room as she sees it from inside, on one line: no ids, she is only looking."""
    room = house.room(rid)
    kinds = house.all_kinds()
    names = {m["id"]: m["name"] for m in members.all_(house.db)}
    things = [f"{label(p, kinds[p['type']])}（{where_words(p, kinds[p['type']], room, on_words(house, p))}）"
              for p in house.pieces if p["room"] == rid and p["type"] in kinds]  # fmt: skip
    marks = [f"{label(p, kinds[p['type']])}是{names.get(p['changed_by'], '原来的家人')}布置的"
             + (f"（{p['change_reason']}）" if p.get("change_reason") else "")
             for p in house.pieces if p["room"] == rid and p["type"] in kinds and p.get("changed_by")]  # fmt: skip
    if room.get("changed_by"):
        marks.append(f"房间由{names.get(room['changed_by'], '原来的家人')}调整过：{room.get('change_reason', '')}")
    return f"- {room['name']}，{_shape(house, rid)}：{'；'.join(things) or '空着'}" + (
        "。留下的布置：" + "；".join(marks) if marks else ""
    )


def describe(house: House, rid: str) -> list[str]:
    room = house.room(rid)
    kinds = house.all_kinds()
    names = {m["id"]: m["name"] for m in members.all_(house.db)}
    lines = [f"「{room['name']}」（编号 {rid}）：{_shape(house, rid)}。里面有："]
    for p in house.pieces:
        k = kinds.get(p["type"])
        if p["room"] == rid and k:
            whose = f"，属于{names.get(p['owner'], '原来的家人')}" if p.get("owner") else "，共用"
            changed = (
                f"，{names.get(p['changed_by'], '原来的家人')}调整过：{p.get('change_reason', '')}"
                if p.get("changed_by")
                else ""
            )
            lying = belongings.on_piece(house.db, house, p["id"], names)  # the small shapes drawn on top of it
            where = where_words(p, k, room, on_words(house, p))
            lines.append(f"- {p['id']}：{label(p, k)}，{where}{whose}{changed}{lying}")
    return lines


def shelf(house: House) -> list[str]:
    mounts = {"floor": "放地上", "wall": "挂墙", "either": "放地上或挂墙"}
    return [
        f"- {tid}：{k['name']}，{k['size'][0] / 2:g}×{k['size'][1] / 2:g} 米，{mounts[k['mount']]}"
        for tid, k in house.all_kinds().items()
        if tid not in NOT_ADDED
    ]


def shelf_names(house: House) -> str:
    """What there is to add, by name: what she doesn't know exists she can't want."""
    return "、".join(dict.fromkeys(k["name"] for tid, k in house.all_kinds().items() if tid not in NOT_ADDED))


def new_things(house: House) -> str:
    """Why she cannot add a piece herself, and what to do instead."""
    name = owner.name(house.db) or "主人"
    return f"这里只动已经有的东西。新东西要找{name}要：许个心愿（wish），放进储物间后你自己去搬（fetch）。"


def bedroom_menu(house: House, member_id: str) -> str:
    lines = [f"这是你自己的卧室，随你改（这次最多 {PER_TIME} 件）。"]
    lines += describe(house, bedroom(member_id))
    lines.append(new_things(house))
    lines.append(RULES.format(per=PER_TIME, palettes=" / ".join(PALETTES), add="", extra=""))
    return "\n".join(lines)


def room_menu(house: House, member_id: str, rid: str, agreed: str = "") -> str:
    """``agreed``: what she put to the others about this shared room and nobody was against (proposals.py)."""
    if rid in house.shut_rooms():
        raise PlacementError("那间房暂时进不去")
    if rid == bedroom(member_id):
        return bedroom_menu(house, member_id)
    room = house.room(rid)
    if room.get("owner") or room.get("kind") == "hall" or rid in house.shut_rooms():
        raise PlacementError("那间房不能改")
    lines = ["这是共用的房间，可以按自己的需要做小调整。尊重别人正在使用或拥有的东西。"]
    if agreed:
        lines = [f"这是共用的房间。你和大家商量过，没人反对的是：{agreed}。就按说好的来，别的不动。"]
    lines += describe(house, rid)
    lines.append(new_things(house))
    lines.append(RULES.format(per=PER_TIME, palettes=" / ".join(PALETTES), add="", extra=""))
    return "\n".join(lines)


def wish_menu(house: House) -> str:
    lines = ["公共的房间："]
    for r in house.rooms:
        if r.get("kind") != "hall" and not r.get("owner"):
            lines += describe(house, r["id"])
    lines += ["能加的东西（种类编号：名字，大小，放法）：", *shelf(house)]
    extra = (
        '\n{"do": "new_room", "name": "房间名", "size": "small / medium / large"}（加一间新房间）'
        '\n公共房间里的改动，每一项都要加 "room": "房间编号"。'
    )
    lines.append(RULES.format(per=PER_TIME, palettes=" / ".join(PALETTES), add=ADD, extra=extra))
    return "\n".join(lines)


# ---- doing it ----


def apply(
    house: House, changes: list, rooms: set[str], default_room: str, *, owner: str = "", reason: str = ""
) -> list[str]:
    """Carry out her changes, each checked. ``rooms``: the rooms she may change. Returns what was done, in
    words; raises PlacementError with what went wrong if nothing could be done."""
    if not isinstance(changes, list):
        raise PlacementError("没说要改什么")
    done, problems = [], []
    kinds = house.all_kinds()
    for change in changes[:PER_TIME]:
        if not isinstance(change, dict):
            continue
        rid = str(change.get("room") or default_room)
        try:
            if change.get("do") == "new_room":
                if "new_room" not in rooms:
                    raise PlacementError("不能加房间")
                size = str(change.get("size") or "small")
                made = house.add_room(str(change.get("name") or "新房间"), size if size in ROOM_SIZES else "small")
                rooms.add(made["id"])
                done.append(f"加了一间「{made['name']}」")
                continue
            if rid not in rooms:
                raise PlacementError("那间房不能改")
            if owner and (house.room(rid).get("owner") not in (None, "", owner) or rid in house.shut_rooms()):
                raise PlacementError("那间房不能改")
            what = change.get("do")
            if what == "add":
                if owner:  # by herself: a new thing comes from the owner, by the storage room
                    raise PlacementError(new_things(house))
                kind = kinds.get(str(change.get("kind")))
                if kind is None or kind["id"] in NOT_ADDED:
                    raise PlacementError(f"没有这种家具：{change.get('kind')}")
                if house.room(rid).get("owner") and sum(p["room"] == rid for p in house.pieces) >= BEDROOM_MAX:
                    raise PlacementError(f"卧室里最多 {BEDROOM_MAX} 件")
                piece = {"id": "", "type": kind["id"], "room": rid, "turn": 0}
                spot = place_by_words(house, piece, change)
                house.place(
                    {
                        "type": kind["id"],
                        "room": rid,
                        **spot,
                        "owner": owner,
                        "changed_by": owner,
                        "change_reason": reason[:200],
                    }
                )
                done.append(f"添了{kind['name']}")
            elif what in ("move", "turn", "remove"):
                pid = str(change.get("piece") or "")
                piece = next((p for p in house.pieces if p["id"] == pid and p["room"] in rooms), None)
                if piece is None:
                    raise PlacementError(f"没有这件家具：{pid}")
                if owner and piece.get("owner") not in (None, "", owner):
                    raise PlacementError("这是别人的东西，先和她商量")
                if owner and piece.get("kept_for") not in (None, "", owner):
                    raise PlacementError("这是留给别人的东西，等她自己来搬")
                living = house.db.one("SELECT owner FROM things WHERE piece = ?", (pid,))
                if owner and living and living["owner"] not in (None, "", owner):
                    raise PlacementError("这是别人养的东西，先和她商量")
                if owner and any(mid != owner and w.get("piece") == pid for mid, w in house.where.items()):
                    raise PlacementError("有人正在用这件家具，等她用完")
                name = label(piece, kinds[piece["type"]])
                before_piece = dict(piece)
                if what == "remove":
                    if (
                        piece["type"] == "base/bed"
                        and sum(p["type"] == "base/bed" for p in house.pieces if p["room"] == rid) <= 1
                    ):
                        raise PlacementError("床不能扔")
                    house.remove(pid)
                    done.append(f"搬走了{name}")
                elif what == "turn":
                    if "wall" in piece:
                        raise PlacementError(f"{name}挂在墙上，不用转")
                    room = house.room(piece["room"])
                    face = str(change.get("face") or "")
                    target = next((p for p in house.pieces if p["id"] == face and p["room"] == piece["room"]), None)
                    turn = (
                        _turn_towards(
                            _centre(piece, kinds[piece["type"]], room), _centre(target, kinds[target["type"]], room)
                        )
                        if target
                        else FACE_TURN.get(face, (piece["turn"] + 90) % 360)
                    )
                    house.move(pid, turn=turn)
                    done.append(f"把{name}转到{FACING[turn]}")
                else:
                    spot = place_by_words(house, {**piece, "turn": piece.get("turn", 0)}, change, moving=pid)
                    before = dict(piece)
                    if "wall" in spot:
                        house.hang(pid, **spot)
                    else:
                        house.move(pid, at=spot["at"], turn=spot["turn"])
                    done.append(moved_words(house, before, piece))
                if owner and what != "remove" and piece != before_piece:
                    piece.update(changed_by=owner, change_reason=reason[:200])
                    house.save()
            elif what == "palette":
                previous = house.room(rid).get("palette")
                house.dress_room(rid, {"palette": str(change.get("palette"))})
                if owner and house.room(rid).get("palette") != previous:
                    house.room(rid).update(changed_by=owner, change_reason=reason[:200])
                    house.save()
                done.append(f"换了配色（{PALETTES[str(change.get('palette'))]['name']}）")
            elif what == "room_name":
                old = house.room(rid)["name"]
                house.rename_room(rid, str(change.get("name") or ""))
                if owner and house.room(rid)["name"] != old:
                    house.room(rid).update(changed_by=owner, change_reason=reason[:200])
                    house.save()
                done.append(f"把「{old}」改名叫「{house.room(rid)['name']}」")
            else:
                raise PlacementError(f"不会这样改：{what}")
        except PlacementError as e:
            problems.append(str(e))
    if not done:
        raise PlacementError("；".join(problems) or "什么也没改")
    return done

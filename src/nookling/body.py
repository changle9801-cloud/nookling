"""Her body, moved as she says (lively.md, 98).

Where she was in the house followed from what she chose (a seat, a room, the cat she went to), and what she said
she was doing went over her head and nowhere else. 「退开两步看它吃」 left her where she stood; 「坐到 Grok 旁边」
left her on the other sofa. Now when she stays somewhere she can say how her body goes: over to someone (or the
cat), a few steps back from them to watch, down on her heels, up on her feet, onto a seat beside someone, round
to face someone. The home does it, as far as the room lets it, and tells her what came of it in her record:
done, or why not.
"""

from __future__ import annotations

import math
import re

from . import interactions
from .house import House

BY = 0.8  # metres from someone she goes over to
BACK = 1.6  # ...and from one she steps back from to watch
BESIDE = 2.5  # metres from someone a seat may be, to be beside her
POSES = {
    "站": "stand", "站着": "stand", "站起来": "stand", "起来": "stand", "stand": "stand",
    "坐": "sit", "坐下": "sit", "坐着": "sit", "sit": "sit",
    "蹲": "crouch", "蹲下": "crouch", "蹲着": "crouch", "crouch": "crouch",
}  # fmt: skip
CROUCH = "crouch"  # the use her figure is drawn in, down on her heels (avatars.USES)
# What her own words over her head say of her body (lively.md, 116). She writes them before the home has placed her,
# and the home cannot always place her so: no seat free, the nearest seat rather than the sofa she named, the study's
# computer for reading. 「站在书房窗边」 went over her head sitting down; 「趴床上读」 at the study's computer.
SAYS = (
    ("lie", re.compile(r"躺(?!平)|趴(?!在?桌)|床上")),
    ("sit", re.compile(r"坐|窝[在进](?:沙发|椅|床|懒人|扶手|高背|书桌)|蜷在|瘫|陷进沙发|沙发[上里]|椅上")),
    ("crouch", re.compile(r"蹲")),
    ("stand", re.compile(r"站|踱步|走来走去")),
)
# Only her own opening words are about her body: what comes after is what she looks at, and 「看橘团趴着」 is the cat.
HERSELF = re.compile(r"[，,、；;。]|看|听|等|陪|逗|喂|摸|跟|和|给")
NAMED = ("sofa", "bed")  # a piece she names that she must be on, if she is on one at all
POSE_WORDS = {"stand": "站着", "sit": "坐着", "lie": "躺着"}


def _text(value, most: int = 20) -> str:
    return " ".join(str(value or "").split())[:most].strip("「」\"' ")


def _yes(value) -> bool:
    return value is True or str(value).strip().lower() in ("true", "yes", "1", "是")


def asked(decision: dict) -> dict:
    """What she said of her body: {to, away, pose, face}, each '' / False when not said."""
    said = decision.get("body")
    if not isinstance(said, dict):
        return {"to": "", "away": False, "pose": "", "face": ""}
    return {
        "to": _text(said.get("to")),
        "away": _yes(said.get("away")),
        "pose": POSES.get(_text(said.get("pose")), ""),
        "face": _text(said.get("face")),
    }


def _find(bodies: dict, name: str):
    """Someone she named, by her name or a part of it: (room, (x, z), what she is called)."""
    if not name:
        return None
    return bodies.get(name) or next((b for key, b in bodies.items() if name in key or key in name), None)


def _around(house: House, mid: str, room: str, at: tuple, far: float) -> tuple[float, float]:
    """A spot ``far`` from ``at``, on the side she comes from first, then round it."""
    hers = house.where.get(mid, {})
    cx, cz = at
    fx, fz = hers["at"] if hers.get("room") == room and hers.get("at") else (cx + 1.0, cz)
    first = math.atan2(fz - cz, fx - cx) if math.hypot(fx - cx, fz - cz) > 0.2 else 0.0
    best = None
    for turn in (0, 45, -45, 90, -90, 135, -135, 180):
        a = first + math.radians(turn)
        spot = house.standing_spot(room, mid, near=(cx + math.cos(a) * far, cz + math.sin(a) * far))["at"]
        off = abs(math.hypot(spot[0] - cx, spot[1] - cz) - far)
        if best is None or off < best[0] - 0.01:
            best = (off, spot)
        if off < 0.35:
            break
    return tuple(best[1])


def _seat_near(house: House, mid: str, room: str, at: tuple, most: float):
    """The free seat in a room nearest ``at``, no further than ``most``: (piece, use) or None."""
    best = None
    for piece, use in house.free_seats(room, mid):
        s = house.spots(piece)[use]
        d = math.hypot(s["x"] - at[0], s["z"] - at[1])
        if d <= most and (best is None or d < best[0]):
            best = (d, piece, use)
    return (best[1], best[2]) if best else None


def _facing(w: dict, at: tuple) -> int:
    """Degrees clockwise, as the house turns her (House.face_each_other)."""
    return round(math.degrees(math.atan2(w["at"][0] - at[0], at[1] - w["at"][1]))) % 360


def _ahead(w: dict) -> tuple[float, float]:
    """A spot a metre in front of her, the way she faces: she gets up and still looks the same way."""
    a = math.radians(w.get("face") or 0)
    return (w["at"][0] - math.sin(a), w["at"][1] + math.cos(a))


def fits(house: House, mid: str, doing: str) -> str:
    """'' when what she says she is doing fits how her body is now (or says nothing of it); else how she really is,
    in a few words: 站着, 在电脑那儿坐着. Only a clear claim counts: one pose, or a sofa or bed named while she is on
    something else."""
    w = house.where.get(mid) or {}
    pose = w.get("pose")
    if not doing or pose not in POSE_WORDS:
        return ""
    head = HERSELF.split(doing, 1)[0]
    said = {p for p, words in SAYS if words.search(head)}
    if said == {"lie", "sit"}:  # 坐在床上: sitting, and the bed is named below
        said = {"sit"}
    if len(said) != 1:  # 「站起来又坐下」: nothing to hold her to
        return ""
    piece = next((p for p in house.pieces if p["id"] == w.get("piece")), None) if w.get("piece") else None
    kind = house.all_kinds().get(piece["type"], {}).get("category") if piece else None
    ok = {
        "lie": pose == "lie" or kind in ("bed", "sofa"),  # lying along a sofa too short to lie on is sitting on it
        "sit": pose in ("sit", "lie"),
        "crouch": pose == "stand",
        "stand": pose == "stand",
    }[said.pop()]
    named = [c for c in NAMED if interactions.CATEGORIES[c] in doing]
    if ok and kind and named and kind not in named:  # 窝在沙发上, on the desk chair
        ok = False
    if ok:
        return ""
    word = "蹲着" if pose == "stand" and w.get("does") == CROUCH else POSE_WORDS[pose]
    on = interactions.CATEGORIES.get(kind or "")
    return f"在{on}那儿{word}" if on else word


def move(house: House, mid: str, said: dict, bodies: dict, rooms: set[str]) -> str:
    """Her body as she said (``asked``). ``bodies``: whom she may name, {name: (room, (x, z), name)}; ``rooms``:
    the rooms she may go into. Returns words for her record, in brackets, of what was done and what was not;
    '' when she said nothing of it."""
    w = house.where.get(mid)
    if not w or w.get("pose") in ("out", "lie") or not w.get("at") or not any(said.values()):
        return ""
    done: list[str] = []
    to, pose = said["to"], said["pose"]
    if to:
        found = _find(bodies, to)
        if found is None:
            done.append(f"想走到{to}那儿，可{to}不在家里")
        elif found[0] not in rooms:
            done.append(f"{found[2]}在别人的屋里，没过去")
        else:
            room, at, name = found
            seat = _seat_near(house, mid, room, at, BESIDE) if pose == "sit" and not said["away"] else None
            if seat:
                house.wander(mid, "seat", *seat)
                done.append(f"坐到了{name}旁边")
            else:
                far = BACK if said["away"] else BY
                house.wander(mid, "stand", room, _around(house, mid, room, at, far), CROUCH if pose == "crouch" else "",
                             look=at)  # fmt: skip
                if said["away"]:
                    done.append(f"退开几步，看着{name}")
                else:
                    done.append(f"走到{name}旁边" + ("，没有空位，就站着" if pose == "sit" else ""))
                if pose == "crouch":
                    done.append("蹲了下来")
    elif pose == "stand":
        if w.get("pose") != "stand" or w.get("does"):
            house.wander(mid, "stand", w["room"], tuple(w["at"]), look=_ahead(w))
            done.append("站了起来")
    elif pose == "sit":
        if w.get("pose") != "sit":
            seat = _seat_near(house, mid, w["room"], tuple(w["at"]), 99.0)
            if seat:
                house.wander(mid, "seat", *seat)
                done.append("找了个地方坐下")
            else:
                done.append("想坐下，这屋里没有空位")
    elif pose == "crouch" or said["away"]:
        if said["away"]:
            done.append("想退开，可没说从谁那儿退开")
        if pose == "crouch":
            house.wander(mid, "stand", w["room"], tuple(w["at"]), CROUCH, look=_ahead(w))
            done.append("蹲了下来")
    face = _find(bodies, said["face"]) if said["face"] else None
    if said["face"]:
        w = house.where[mid]
        if face is None or face[0] != w.get("room"):
            done.append(f"想转过来朝着{said['face']}，可{said['face']}不在这屋")
        elif w.get("pose") != "stand":
            done.append(f"坐着，没转过去朝着{face[2]}")
        else:
            w["face"] = _facing(w, face[1])
            house.save()
            done.append(f"转过来朝着{face[2]}")
    return f"（{'，'.join(done)}）" if done else ""

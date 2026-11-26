"""A stray cat comes to the garden (lively.md, 66): the first of the home's happenings.

It comes by day and stays a few hours. One of those indoors hears something out there (a reason for her turn, no
more: going out is hers to choose); whoever is in the garden sees it, and nobody else knows unless she tells them.
She may go and see it, bring it something to eat from the kitchen, give it a name. Left alone it goes, leaving paw
prints by the flower bed for the next one out there, and tries again some days later; three visits running that
nobody came out for, and it stops coming. Fed, it is back in a day or two, stays longer, and knows who fed it.

How it looks is drawn once and kept, so that they do not each see a different cat. The owner may give the home
a model of it and write the line of how it looks themself (lively.md, 70): then the page draws it where it sits,
and it is in the pictures taken of the garden. Without a model the home's camera does not catch it: everywhere
it is told, that is said in so many words, so that a picture without it is not something to check against.

Everything here is worked out by the clock and by what they did; the one model call is hers, when she goes out
to it. Nothing of how it moves in, has kittens or is taken in is here yet.
"""

from __future__ import annotations

import math
import random
import re
import time

from ... import floorplan, homeclock, hometools, members, things
from ...db import Database
from ...house import CELL, House, outdoors, purpose_of
from . import catbond, catmodels, simple, store
from .catmodels import LOOK_MAX

ID = "cat"
TITLE = "一只野猫来花园"
ICON = "🐈"
ABOUT = (
    "来到花园，家里的人都知道，谁想去都可以去：喂它、摸它、逗它、起名。头上有饥饿度，越久没吃越饿。"
    "她们每亲近它一点，它对这个家的好感就多一点。待到天黑（晚上 7 点；来得晚就待到第二天天黑）："
    "好感到了 60，它就自己跟进屋住下；没到就走，好感留着，上午再来："
    "喂过它是第二天，有人看过是一两天后，没人理是两三天后。连着三回没人理就不来了。"
)
H, D = 3600.0, 86400.0
FIRST = (1 * H, 4 * H)  # after it is first let come: this long before the first visit
# When it is back (lively.md, 80): so many mornings on, in the MORNING hours (the home's time), to be here all day.
BACK_FED = (1, 1)  # fed this time: the next morning
BACK_SEEN = (1, 2)  # someone came out to it, nobody fed it
BACK_MISSED = (2, 3)  # nobody came out
MORNING = (8, 11)  # o'clock
GIVES_UP = 3  # visits running that nobody came out for
DAYTIME = (7, 21)  # o'clock, the home's time: when it comes by itself; late in the day, it stays the night
# Till dark, and then (lively.md, 79): it moves in if it likes the home enough, else it goes, liking kept.
DUSK = 19  # o'clock, the home's time: dark
AT_LEAST = 3 * H  # a cat let come later than this before dark stays till the next day's
MARK = 60  # 好感度 at which it stays
LIKES = 1.5  # 好感度 for each point it comes closer to one of them
HUNGRY_AT = 70  # 饥饿度 when it is HUNGRY_AFTER since it ate; 0 just fed, 100 at most
STRAY_ATE = (4 * H, 9 * H)  # how long since a stray last ate, as it comes
STAYED = "天黑了也没走，跟这个家熟了，自己跟着进了屋"
EACH_A_DAY = 2  # times each of them may go out to it in a day
PRINTS_FOR = 2 * D  # how long the paw prints are there to be found
KNOWN_FOR = 7 * D  # how long after she last saw it she is still told of it
MET_FOR = 30 * 60.0  # coming across it (lively.md, 92): how long after, she is still told of it
NAME_MAX = 8
LOOKS = (
    "橘白相间的小花猫，左耳尖缺了一小块",
    "灰色的虎斑猫，尾巴尖是白的",
    "黑猫，四只爪子是白的，像穿了袜子",
    "个头不大的三花猫，右眼上方一块橘色",
    "黑白花的猫，鼻子边上一块黑斑",
)
# Where in the garden it sits, by what stands there.
SPOTS = (
    ("flower-bed", "花坛边"),
    ("bench", "长椅底下"),
    ("tree", "树底下"),
    ("swing", "秋千底下"),
    ("picnic-table", "野餐桌边上"),
    ("picnic", "野餐垫边上"),
)
NOT_IN_PICTURES = "家里的相机拍不到它，照片和图里没有它很正常，不用去核对"
BESIDE = 0.35  # metres from the piece it sits by to where it sits
# Once it lives here (lively.md, 75): what the rooms it goes about in are for, how long it is in one before it
# goes on to another, and the hours it is in for the night.
ROOMS = ("living", "kitchen", "study", "fun", "garden")
STAYS_IN = (40 * 60.0, 120 * 60.0)
NIGHT = (21, 7)
KEEPS_AT = 2  # how close (catbond.level) she must be with it to keep it
# Kept (lively.md, 76): its bowl and its bed (kinds of furniture), and how hunger goes.
BOWL, BED = "base/cat-bowl", "base/cat-bed"
HUNGRY_AFTER = 8 * 3600.0  # since it last ate
ASKS_FOR = 2 * 3600.0  # by one of them, before it tries the next
OUT_AFTER = 6 * 3600.0  # hungry this long and nobody fed it: it goes out to find something
OUT_FOR = (2 * 3600.0, 4 * 3600.0)  # ...and is back, fed
AT_BOWL = 20 * 60.0  # it is by its bowl this long once fed there
NEAR_BOWL = 0.3  # metres from the bowl's middle to where it stands at it
ASKED_BONUS, LET_DOWN = 3.0, -3.0  # closer with the one who fed it when it asked; less close with one who did not
ASKS = "蹭着人的腿叫，像是饿了"
ASKED = {"pet": "想让你摸摸它", "play": "想让你陪它玩", "food": "饿了，在跟你要吃的"}  # (lively.md, 91)
KEPT = "它跟着你进了屋，在屋里转了一圈，找了个地方趴下。"
BY_IT = 0.8  # metres from it to where someone who came out to it stands
EATS_FOR = 90.0  # seconds it is drawn eating after someone feeds it
# What it is doing while it is there (lively.md, 71): in words for whoever sees it, and how long at a stretch.
# The page draws exactly this, the picture taken of it shows this, and she is told this: one cat, not three.
DOES = {
    "sit": ("坐着", (180.0, 600.0)),
    "groom": ("坐着舔爪子", (60.0, 150.0)),
    "lie": ("趴着", (300.0, 900.0)),
    "sleep": ("蜷成一团睡着了", (900.0, 2400.0)),
    "eat": ("在吃东西", (EATS_FOR, EATS_FOR)),
    # More of what a cat does by itself (lively.md, 83): it sat in one spot all day, and that was all it did.
    "stand": ("站起来，四下看了看", (30.0, 90.0)),
    "stalk": ("压低身子，盯着什么小东西", (40.0, 120.0)),
    "pounce": ("扑着什么小东西玩", (30.0, 90.0)),
    "mew": ("冲着有人的地方叫了两声", (15.0, 30.0)),
    "inside": ("从门口溜进了屋", (60.0, 120.0)),  # a stray that likes the home (lively.md, 90)
    "outside": ("溜回了花园", (40.0, 90.0)),
    # ...and what it does when it has a mind to (lively.md, 89)
    "walk": ("在附近溜达", (40.0, 120.0)),
    "zoom": ("突然撒腿跑了一圈", (20.0, 40.0)),
    "sniff": ("低着头到处闻", (60.0, 150.0)),
    "sun": ("摊开身子晒太阳", (180.0, 480.0)),
    "rub": ("在人脚边蹭来蹭去", (40.0, 90.0)),
    "wants": ("在人脚边蹭着叫，像是想让人理它", (300.0, 480.0)),  # it asks one of them (lively.md, 91)
}
# What it does in answer to one of them (catbond.answer; lively.md, 74), in the same words: drawn and told for a
# short while, then it is back to what the visit had for it.
ANSWERS = {
    "back": "退开了几步，蹲着盯着人看",
    "startle": "受了惊，躲得远远的",
    "come": "走到了人跟前",
    "play": "在扑着玩",
    "purr": "眯着眼让人摸",
    "roll": "翻着肚子让人摸",
    "crouch": "压低身子盯着人手上的动静",
}
# What it goes on to from each: [what, how likely].
AFTER = {
    "sit": (("groom", 0.25), ("lie", 0.35), ("sit", 0.15), ("stand", 0.1), ("stalk", 0.08), ("mew", 0.07)),
    "groom": (("sit", 0.55), ("lie", 0.35), ("stand", 0.1)),
    "lie": (("sleep", 0.35), ("sit", 0.35), ("groom", 0.2), ("stand", 0.1)),
    "sleep": (("lie", 0.6), ("sit", 0.4)),
    "stand": (("sit", 0.4), ("stalk", 0.2), ("pounce", 0.15), ("mew", 0.1), ("groom", 0.15)),
    "stalk": (("pounce", 0.6), ("sit", 0.4)),
    "pounce": (("sit", 0.5), ("stand", 0.3), ("groom", 0.2)),
    "mew": (("sit", 0.6), ("stand", 0.4)),
}
# What it does by itself, by what it needs (lively.md, 89): how long each lasts once it is there (seconds), and
# the energy each takes out of it a minute (less than nothing: gives back). It sat in one spot for half an hour,
# 92% of a visit sitting or lying, and walked only when it changed spot.
LASTS = {
    "walk": (40, 120), "zoom": (20, 40), "pounce": (40, 100), "stalk": (30, 80), "sniff": (60, 150),
    "mew": (20, 40), "rub": (40, 90), "ask": (90, 180), "stand": (30, 60), "sit": (90, 240), "groom": (60, 150),
    "lie": (120, 360), "sun": (180, 480), "sleep": (1200, 3000), "inside": (60, 120), "outside": (40, 90),
    "wants": (300, 480),
}  # fmt: skip
COSTS = {
    "walk": 0.5, "zoom": 2.5, "pounce": 1.2, "stalk": 0.6, "sniff": 0.4, "mew": 0.3, "rub": 0.3, "ask": 0.3,
    "stand": 0.2, "sit": -0.3, "groom": -0.2, "lie": -0.6, "sun": -0.8, "sleep": -2.0, "inside": 0.5, "outside": 0.5,
    "wants": 0.3,
}  # fmt: skip
START_ENERGY = 70.0
INDOORS_LIKING = 30  # 好感度 at which a stray slips indoors now and then, through a door that opens (lively.md, 90)
INDOORS_FOR = (4 * 60.0, 15 * 60.0)  # ...and how long it is about the room before it goes back out
TIRED, RESTED = 25.0, 60.0  # below the one it goes to sleep; below the other it lies down more
WALK = 0.4  # metres a second, as the page walks it (cat.js)
STILL_AFTER = 10 * 60.0  # seconds it stays put after one of them came up to it or did something to it
# It goes to one of them it likes and asks (lively.md, 91): what for, in words; what of hers that is; how long it
# waits at her feet; how long before it may ask anyone again, and her again once she let it be.
WANTS = {
    "pet": "蹭着{her}的腿，抬头冲{her}叫，像是想让{her}摸摸它",
    "play": "绕着{her}脚边转，扑{her}的鞋带，像是想让{her}陪它玩",
    "food": "蹭着{her}的腿叫，像是饿了，在跟{her}要吃的",
}
WANTS_DOES = {"pet": "pet", "play": "play", "food": "feed"}
WANTS_WAIT = (5 * 60.0, 8 * 60.0)  # seconds, once it is at her feet
WANT_EVERY = (40 * 60.0, 90 * 60.0)  # seconds from one asking to the next it may start
WANT_AGAIN = 2 * H  # after she had the chance and let it be
WANT_FROM = 1  # how close (catbond.level) it must be with her to go to her
IGNORED = -1.0  # less close with one who had the chance and let it be
OPEN = "草地上"  # out on the grass, by nothing
SCENE = """\
你走到{room}。{scene}
这是真的在你眼前的事。{truth}{named}{see}
你可以对它做一件事，写在 do 里：
{options}
在 text 里用一两句你自己的话写：你做了什么、心里怎么想。它怎么回应由它定，家里会照实记下来。{naming}
想在家里的群聊顺口提一句，写在 share 里；不想说就留空。{told}
{felt}
只输出一个 JSON 对象：{{"do": "watch", "text": "", "name": "", {looks_json}"share": "", "felt": ""}}"""


# ---- the garden, and the cat as it stands ----


def _garden(house: House) -> dict | None:
    return next((r for r in house.rooms if outdoors(r)), None)


def _kitchen(house: House) -> bool:
    return any(purpose_of(r) == "kitchen" for r in house.rooms)


def can(db: Database, house: House) -> str:
    """Why it cannot happen in this home; '' when it can."""
    return "" if _garden(house) else "家里还没有花园：在布置里加一间用途是花园的房间，它才有地方来"


SEE = (
    "\n还没人写下过它在图里的样子：照你看到的，用一句话写在 looks 里（毛色、花纹、显眼的地方，{most} 字以内；"
    "只写图里看得到的，不照着上面那句补）。"
)
LOOK_MOST = 40
# Seeing it again, when someone has written it down (lively.md, 107): she may say it better.
AGAIN = (
    "\n现在写下的它的样子是「{look}」（{by}写的）。照图里看到的，觉得不对、或者漏了显眼的地方，就在 looks 里重写一句"
    "（{most} 字以内，只写图里看得到的）；觉得对就留空。"
)
# What is said of it while none of them has seen how it looks (lively.md, 107).
UNSEEN = "还没人看清它长什么样"


def _seen(st: dict) -> dict:
    """How one of them wrote it looks in the model it has now. Not what only repeats the owner's words: Grok, who
    could not see the picture, wrote 橘团 down in the owner's words exactly (lively.md, 107)."""
    seen = st.get("seen_look") or {}
    if seen.get("text") and seen.get("model") == st.get("model") and seen["text"] != st.get("look"):
        return seen
    return {}


def look_of(st: dict) -> str:
    """How it looks, as one of them saw it up close in a picture of the model it has now (lively.md, 103); ''
    while none of them has. Not as the owner wrote it (lively.md, 107): how it looks is for them to see and say.
    缺月 was written 「橘白相间的小花猫，左耳尖缺了一小块」 and is drawn an orange tabby: they all said its left
    ear was nicked, from the words, and none of them had seen it. A cat with no model has nothing to be seen in:
    it is the words the home gave it when it came (one of LOOKS), there being no other way it can look."""
    if not st.get("model"):
        return _seen(st).get("text") or st.get("look") or ""
    return _seen(st).get("text", "")


def seen_as(st: dict) -> str:
    """How it looks, for a line of what they are told: as one of them saw it, else that nobody has yet."""
    return look_of(st) or UNSEEN


def needs_look(st: dict) -> bool:
    """It has a model, and nobody has written down how it looks in it yet."""
    return bool(st.get("model")) and not _seen(st)


def saw_look(st: dict, member_id: str, text, now: float, again: bool = False) -> str:
    """She saw it up close and wrote down how it looks: kept with the model it was seen in. ``again``: she looked
    at its picture when it was written down already, and said it otherwise (lively.md, 107): hers is kept, the
    one before with it. Returns what was kept."""
    text = " ".join(str(text or "").split())[:LOOK_MOST]
    before = _seen(st)
    if not text or (before and (not again or text == before["text"])):
        return ""
    st["seen_look"] = {"text": text, "by": member_id, "model": st.get("model"), "at": now,
                       **({"before": {k: before[k] for k in ("text", "by")}} if before else {})}  # fmt: skip
    return text


def called(st: dict) -> str:
    return st.get("name") or "那只猫"


def _day(db: Database, now: float) -> bool:
    return DAYTIME[0] <= homeclock.world_at(db, now).hour < DAYTIME[1]


def _names(db: Database) -> dict[str, str]:
    return {m["id"]: m["name"] for m in members.all_(db)}


def _spots(house: House, garden: dict) -> list[tuple[str, str | None]]:
    found = []
    for p in house.pieces:
        words = next((w for key, w in SPOTS if key in p["type"]), None) if p["room"] == garden["id"] else None
        if words:  # the first that fits: a picnic table is not a picnic blanket
            found.append((words, p["id"]))
    return found


def _spot(house: House, garden: dict, rng, but: str | None = None) -> tuple[str, str | None]:
    """By one of the things in the garden, or out on the grass (lively.md, 83); ``but``: not by this one."""
    found = [s for s in _spots(house, garden) if s[1] != but or but is None]
    if not found:
        return ("栅栏边", None) if but is None else (OPEN, None)
    return rng.choice([*found, (OPEN, None)] if outdoors(garden) else found)


def _ground(house: House, garden: dict, rng, taken=()) -> list[float]:
    """A free cell somewhere out on the grass, clear of the other cats."""
    x0, z0 = garden["at"][0] * CELL, garden["at"][1] * CELL
    wide, deep = garden["size"][0] * CELL, garden["size"][1] * CELL
    for _ in range(8):
        near = (x0 + rng.uniform(0.15, 0.85) * wide, z0 + rng.uniform(0.15, 0.85) * deep)
        at = [round(v, 2) for v in house.standing_spot(garden["id"], "", near=near)["at"]]
        if all(math.hypot(at[0] - tx, at[1] - tz) > APART for tx, tz in taken):
            return at
    return _place(house, garden, None, taken)


def _where(house: House, garden: dict, rng, taken=(), but: str | None = None) -> tuple[str, str | None, list]:
    """A spot of the garden for it: in words, the piece it is by, and where in metres."""
    spot, piece = _spot(house, garden, rng, but)
    at = _ground(house, garden, rng, taken) if spot == OPEN else _place(house, garden, piece, taken)
    return spot, piece, at


def _taken(db: Database) -> list[tuple[float, float]]:
    """Where the cats there are sit (lively.md, 77): a cat's spot is kept clear of them."""
    spots = []
    for cid in store.cats(db):
        there = store.state(db, cid).get("there") or {}
        if there.get("at"):
            spots.append((there["at"][0], there["at"][1]))
    return spots


APART = 0.45  # metres between one cat's spot and another's
ROUND = ((0, 0), (0.5, 0), (-0.5, 0), (0, 0.5), (0, -0.5), (0.5, 0.5), (-0.5, 0.5), (0.5, -0.5), (-0.5, -0.5),
         (1, 0), (-1, 0), (0, 1), (0, -1))  # fmt: skip


def _place(house: House, garden: dict, piece_id: str | None, taken=()) -> list[float]:
    """Where it sits, in metres (lively.md, 72): a free cell beside the piece it is by, on the side towards the
    middle of the garden; with no piece, in a corner. The home says this, the page draws it there, and whoever
    goes out to it is sent to stand by that spot: left to the page, she stood at the far end of the table."""
    x0, z0 = garden["at"][0] * CELL, garden["at"][1] * CELL
    wide, deep = garden["size"][0] * CELL, garden["size"][1] * CELL
    piece = next((p for p in house.pieces if p["id"] == piece_id), None)
    # By nothing: in a corner of a garden (by the fence); in the middle of the floor of a room indoors.
    x, z = (x0 + 0.75, z0 + 0.75) if outdoors(garden) else (x0 + wide / 2, z0 + deep / 2)
    if piece is not None:
        px, pz = house._centre(piece)
        dx, dz = x0 + wide / 2 - px, z0 + deep / 2 - pz
        far = math.hypot(dx, dz)
        dx, dz = (dx / far, dz / far) if far > 0.2 else (1.0, 0.0)
        out = min(max(house.all_kinds()[piece["type"]]["size"]) * CELL, 1.6) / 2 + BESIDE
        x, z = px + dx * out, pz + dz * out
    first = None
    for dx, dz in ROUND:  # the free cell nearest to it that no other cat is on
        at = [round(v, 2) for v in house.standing_spot(garden["id"], "", near=(x + dx, z + dz))["at"]]
        first = first or at
        if all(math.hypot(at[0] - tx, at[1] - tz) > APART for tx, tz in taken):
            return at
    return first


def _stand_by(house: House, member_id: str, there: dict) -> bool:
    """She goes and stands by it, facing it: near enough to be with it, not on top of it. Tried from the side
    she is on first, then round it. Whether she was moved. It knows she came (lively.md, 84)."""
    there["touched"] = house.now()
    cx, cz = there["at"]
    hers = house.where.get(member_id, {})
    garden = house.room(there["room"])
    middle = ((garden["at"][0] + garden["size"][0] / 2) * CELL, (garden["at"][1] + garden["size"][1] / 2) * CELL)
    fx, fz = hers["at"] if hers.get("room") == there["room"] and hers.get("at") else middle
    first = math.atan2(fz - cz, fx - cx) if math.hypot(fx - cx, fz - cz) > 0.2 else 0.0
    best = None
    for turn in (0, 45, -45, 90, -90, 135, -135, 180):
        a = first + math.radians(turn)
        spot = house.standing_spot(there["room"], member_id, near=(cx + math.cos(a) * BY_IT, cz + math.sin(a) * BY_IT))
        off = abs(math.hypot(spot["at"][0] - cx, spot["at"][1] - cz) - BY_IT)
        if best is None or off < best[0] - 0.01:
            best = (off, spot["at"])
        if off < 0.3:
            break
    return house.wander(member_id, "stand", there["room"], tuple(best[1]), "use", look=(cx, cz))


def lives(st: dict) -> bool:
    """It lives in the home (lively.md, 75): it does not come and go, it goes from room to room."""
    return bool(st.get("lives"))


def _room_name(house: House, there: dict) -> str:
    return next((r["name"] for r in house.rooms if r["id"] == there["room"]), "") or "花园"


def _night(db: Database, now: float) -> bool:
    hour = homeclock.world_at(db, now).hour
    return hour >= NIGHT[0] or hour < NIGHT[1]


def _stay(house: House, st: dict, room: dict, now: float, until: float, rng, night: bool = False, taken=()) -> None:
    """It is in this room from now: by something that stands there, where there is anything."""
    kinds = house.all_kinds()
    if outdoors(room):
        spot, piece, at = _where(house, room, rng, taken)
    else:
        by = [p for p in house.pieces if p["room"] == room["id"] and kinds.get(p["type"], {}).get("blocks")]
        chosen = rng.choice(by) if by else None
        spot = f"{kinds[chosen['type']]['name']}旁边" if chosen else "屋子中间"
        piece = chosen["id"] if chosen else None
        at = _place(house, room, piece, taken)
    _put(st, room, now, until, spot, piece, at, **({"night": True} if night else {}))


def _put(st: dict, room: dict, now: float, until: float, spot: str, piece, at, **more) -> None:
    """It is here from now: this room, this spot of it in words and in metres, till then."""
    st["there"] = {
        "since": now,
        "until": until,
        "room": room["id"],
        "spot": spot,
        "piece": piece,
        "at": at,
        "heard": None,
        "seen": [],
        "fed": [],
        **more,
    }


def _piece_of(house: House, kind: str) -> dict | None:
    """Its bowl, or its bed: the first of that kind standing in a room that can be walked into."""
    shut = house.shut_rooms()
    return next((p for p in house.pieces if p["type"] == kind and p["room"] not in shut), None)


def _tucked(house: House, room: dict) -> list[int]:
    """A cell of a room's floor that is clear (no furniture on it, no doorway, nobody standing there), the one
    nearest to a corner: out of the way. What nobody walks round "fits" anywhere, under the fridge too."""
    x0, z0 = room["at"][0] * CELL, room["at"][1] * CELL
    wide, deep = room["size"][0] * CELL, room["size"][1] * CELL
    best = None
    for cx, cz in ((x0, z0), (x0 + wide, z0), (x0, z0 + deep), (x0 + wide, z0 + deep)):
        x, z = house.standing_spot(room["id"], "", near=(cx, cz))["at"]
        off = math.hypot(x - cx, z - cz)
        if best is None or off < best[0]:
            best = (off, x, z)
    return [int((best[1] - x0) / CELL), int((best[2] - z0) / CELL)]


def furnish(house: House) -> list[str]:
    """A bowl in the kitchen and a bed in the living room, where the house has neither: the home puts them in
    when it moves in, and the owner moves them where they like. Returns the names of what was put in."""
    put = []
    for kind, wanted in ((BOWL, ("kitchen", "living")), (BED, ("living",))):
        if any(p["type"] == kind for p in house.pieces):
            continue
        shut = house.shut_rooms()
        rooms = [r["id"] for want in wanted for r in house.rooms if purpose_of(r) == want and r["id"] not in shut]
        for rid in rooms:
            try:
                house.place({"type": kind, "room": rid, "at": _tucked(house, house.room(rid))})
                put.append(house.all_kinds()[kind]["name"])
                break
            except ValueError:
                continue  # no room for it there; nowhere at all, and it lives here without
    return put


def _at_bowl(house: House, bowl: dict) -> list[float]:
    """Where it eats and waits: right at its bowl, on the side towards the middle of the room."""
    room = house.room(bowl["room"])
    bx, bz = house._centre(bowl)
    mx = (room["at"][0] + room["size"][0] / 2) * CELL
    mz = (room["at"][1] + room["size"][1] / 2) * CELL
    far = math.hypot(mx - bx, mz - bz) or 1.0
    return [round(bx + (mx - bx) / far * NEAR_BOWL, 2), round(bz + (mz - bz) / far * NEAR_BOWL, 2)]


def _ate_at(st: dict) -> float:
    return st.get("ate_at") or (st.get("lives") or {}).get("since") or (st.get("there") or {}).get("since") or 0.0


def hunger(st: dict, now: float) -> int:
    """Its 饥饿度 (lively.md, 79): 0 just fed, rising with the hours since, 100 at most."""
    ate = _ate_at(st)
    return int(min(100.0, max(0.0, (now - ate) / HUNGRY_AFTER * HUNGRY_AT))) if ate else 0


def liking(st: dict) -> float:
    """Its 好感度 for the home (lively.md, 79), 0 to 100; for a cat from before this was kept, what was done for
    it: who fed it, who went up to it."""
    if "liking" in st:
        return st["liking"]
    whom = set(st.get("fed") or {}) | set(st.get("met") or [])
    return min(100.0, sum(catbond.before(st, mid) for mid in whom))


def like(st: dict, by: float) -> None:
    """One of them came closer to it by ``by`` (catbond): it likes the home that much more (or less)."""
    st["liking"] = round(min(100.0, max(0.0, liking(st) + by * LIKES)), 1)


def _dusk(db: Database, now: float) -> float:
    """When it is dark next (DUSK, the home's time), and at least AT_LEAST from now: else the next day's."""
    world = homeclock.world_at(db, now)
    until = now + ((DUSK - world.hour - world.minute / 60 - world.second / 3600) % 24) * H
    return until if until - now >= AT_LEAST else until + D


def hungry(st: dict, now: float) -> bool:
    """Kept, and long enough since it ate."""
    return lives(st) and now - _ate_at(st) >= HUNGRY_AFTER


def _whom(db: Database, house: House, st: dict, now: float, asked: list[str]) -> str | None:
    """The one it goes to when it is hungry: whoever it is closest with of those at home, up, and in a room it
    goes into, that it has not asked already."""
    shut = house.shut_rooms()
    rooms = {r["id"] for r in house.rooms if purpose_of(r) in ROOMS and r["id"] not in shut}
    could = []
    for m in members.all_(db):
        w = house.where.get(m["id"])
        if not m["at_home"] or m["connection_id"] is None or not w or m["id"] in asked:
            continue
        if w.get("pose") in ("out", "lie") or w.get("room") not in rooms or not w.get("at"):
            continue
        could.append((catbond.close(st, m["id"], now), m["id"]))
    return max(could)[1] if could else None


def _hunger(db: Database, house: House, st: dict, now: float, rng) -> list[str] | None:
    """Kept, it gets hungry (lively.md, 76). Back from having gone out for food; or hungry by day: it goes to
    the one it is closest with and asks, then to the next, waits by its bowl when there is nobody to ask, and
    after long enough goes out to find something itself. None: hunger has nothing to say just now."""
    out = st.get("out")
    if out:
        if now < out["until"]:
            return []
        st.pop("out")
        st["ate_at"] = now  # it found something
        _roam(db, house, st, now, rng)
        return [f"{called(st)}回来了"]
    if not hungry(st, now) or _night(db, now):
        return None
    hunger = st.setdefault("hunger", {"since": now, "asked": []})
    there = st.get("there")
    if there and (there.get("asks") or there.get("waits")) and now < there["until"]:
        return []  # it is asking her still, or waiting by its bowl
    if now - hunger["since"] >= OUT_AFTER:
        for mid in hunger["asked"]:  # it asked them, and they gave it nothing
            catbond.closer(st, mid, LET_DOWN, now)
        st.pop("hunger")
        st["there"], st["out"] = None, {"since": now, "until": now + rng.uniform(*OUT_FOR)}
        return [f"没人喂{called(st)}，它自己出去找吃的了"]
    mid = _whom(db, house, st, now, hunger["asked"])
    if mid is not None:
        hers = house.where[mid]
        room = house.room(hers["room"])
        at = house.standing_spot(room["id"], "", near=(hers["at"][0] + 0.5, hers["at"][1]))["at"]
        name = _names(db).get(mid, "有人")
        _put(st, room, now, now + ASKS_FOR, f"{name}脚边", None, [round(v, 2) for v in at], asks=mid)
        hunger["asked"].append(mid)
        return [f"{called(st)}饿了，去找{name}要吃的"]
    bowl = _piece_of(house, BOWL)
    if bowl is None:
        return None  # nobody to ask and nowhere to wait: it goes about as it does
    room = house.room(bowl["room"])
    _put(st, room, now, now + ASKS_FOR / 2, "猫碗边", bowl["id"], _at_bowl(house, bowl), waits=True)
    return [f"~{called(st)}饿了，蹲在碗边等"]


def _roam(db: Database, house: House, st: dict, now: float, rng) -> str:
    """Living here, it goes on to another room: by day wherever it likes, the likelier where someone it is close
    with is; the garden only by day and in the dry; at night into the living room till morning. '' when the house
    has no room for it to be in."""
    shut = house.shut_rooms()
    night, dry = _night(db, now), not simple.falling(db)
    rooms = [r for r in house.rooms if purpose_of(r) in ROOMS and r["id"] not in shut]
    rooms = [r for r in rooms if not outdoors(r) or (dry and not night)]
    if not rooms:
        return ""
    here = (st.get("there") or {}).get("room")
    if night:
        room = next((r for r in rooms if purpose_of(r) == "living"), None) or next(
            (r for r in rooms if r["id"] == here), rooms[0]
        )
        world = homeclock.world_at(db, now)
        till = now + max(((NIGHT[1] - world.hour - world.minute / 60) % 24) * H, 600.0)
        bed = _piece_of(house, BED)
        if bed is not None:  # in its bed, wherever the owner has put that
            at = [round(v, 2) for v in house._centre(bed)]
            _put(st, house.room(bed["room"]), now, till, "猫窝里", bed["id"], at, night=True)
        else:
            _stay(house, st, room, now, till, rng, night=True, taken=_taken(db))
    else:
        weights = []
        for r in rooms:
            with_her = [mid for mid, w in house.where.items() if w.get("room") == r["id"] and w.get("pose") != "out"]
            weight = 1.0 + sum(catbond.level(catbond.close(st, mid, now)) for mid in with_her)
            weights.append(weight * (0.3 if r["id"] == here else 1.0))
        room = rng.choices(rooms, weights)[0]
        _stay(house, st, room, now, now + rng.uniform(*STAYS_IN), rng, taken=_taken(db))
    return f"~{called(st)}去了{_room_name(house, st['there'])}"


def move_in(db: Database, house: House, st: dict, by: str | None, now: float, rng, words: str = "") -> str:
    """It lives here from now: kept by one of them it is close with (``by``), or let stay by the owner. It goes
    indoors, and from then on about the house. Returns what happened, for the record."""
    st["lives"] = {"since": now, "by": by}
    st["gone"], st["next"], st["prints"], st["missed"] = False, None, None, 0
    shut = house.shut_rooms()
    indoors = [r for r in house.rooms if purpose_of(r) in ROOMS and not outdoors(r) and r["id"] not in shut]
    room = next((r for r in indoors if purpose_of(r) == "living"), indoors[0] if indoors else _garden(house))
    if room is not None:
        _stay(house, st, room, now, now + rng.uniform(*STAYS_IN), rng, taken=_taken(db))
    st["ate_at"] = now
    st.pop("hunger", None)
    st.pop("out", None)
    put = furnish(house)
    kept = words or (f"{_names(db).get(by, '有人')}把它留下了" if by else "主人让它留下了")
    things = f"。家里给它添了{'和'.join(put)}" if put else ""
    return f"{called(st)}住下了：{kept}，从现在起它住在家里{things}"


def move_out(db: Database, house: House, st: dict, now: float, rng) -> str:
    """The owner has it be a stray again: it is out in the garden for now, and comes and goes as it did."""
    st.pop("lives", None)
    st.pop("hunger", None)
    st.pop("out", None)
    garden = _garden(house)
    if garden is None:
        st["there"], st["next"] = None, None
    else:
        _stay(house, st, garden, now, _dusk(db, now), rng, taken=_taken(db))  # a stray again: till dark
    return f"{called(st)}不住家里了，又是一只来来去去的野猫"


def _hearer(db: Database, house: House, st: dict, garden: dict, rng) -> str | None:
    """One of those indoors and up who hears it: someone who fed it before, if there is one."""
    could = []
    for m in members.all_(db):
        where = house.where.get(m["id"])
        if not m["at_home"] or m["connection_id"] is None or not where:
            continue
        if where.get("pose") in ("out", "lie") or where.get("room") == garden["id"]:
            continue
        could.append(m["id"])
    fed = [mid for mid in could if mid in (st.get("fed") or {})]
    return rng.choice(fed or could) if could else None


# ---- the model of it, and the line of how it looks: the owner's ----


def take_model(db: Database, model_id: str | None, cid: str = ID) -> None:
    """The owner gives it one of the models kept ahead of time (None: none, it is in words only). How it
    looks follows the model where the model has a line of its own. Raises ValueError."""
    if cid not in store.cats(db):
        raise ValueError("没有这只猫")
    st = store.state(db, cid)
    if model_id is None:
        st.pop("model", None)
    else:
        model = catmodels.get(db, model_id)
        if model is None:
            raise ValueError("没有这只猫的模型")
        st["model"] = model["id"]
        if model["look"]:
            st["look"] = model["look"]
    store.keep(db, cid, st)


def set_look(db: Database, text: str, cid: str = ID) -> None:
    """How it looks, in the owner's words: what the family is told from now on. Raises ValueError."""
    look = catmodels.clean_look(text)
    if not look:
        raise ValueError("写一句它的样子")
    if cid not in store.cats(db):
        raise ValueError("没有这只猫")
    st = store.state(db, cid)
    st["look"] = look
    store.keep(db, cid, st)


def doing(st: dict, now: float) -> dict | None:
    """What it is doing this minute, and until when: {what, until}. None when it is not there.

    Worked out from when it came, the same answer whoever asks and whenever: the course of a visit is laid
    out by dice seeded with its arrival, so nothing has to be stored or moved on by the clock, and the page,
    the picture and the words cannot come apart. Fed, it eats for a while, whatever it was at."""
    there = st.get("there")
    if not there:
        return None
    fed = st.get("fed_last") or 0
    if there["fed"] and fed <= now < fed + EATS_FOR:
        ate = there.get("ate") or {}
        # ``who``: the one it is by as it eats (it came to her feet), for the page to draw it there.
        return {"what": "eat", "until": fed + EATS_FOR, **({"who": ate["who"]} if ate.get("near") else {})}
    if there.get("asks"):  # hungry, and by the one it has come to for it
        return {"what": "ask", "until": there["until"], "who": there["asks"]}
    react = there.get("react")
    if react and react["since"] <= now < react["until"]:  # what it does in answer to one of them
        return {"what": react["what"], "until": react["until"], "who": react["who"]}
    if there.get("night"):  # in for the night: it sleeps till morning
        return {"what": "sleep", "until": there["until"]}
    act = there.get("act")
    if act:  # what it chose to do (lively.md, 89); over, it sits till it picks the next
        if now < act["until"]:
            more = {k: act[k] for k in ("who", "for") if act.get(k)}  # whom it is at, what it asks her for
            return {"what": act["what"], "until": act["until"], **more}
        return {"what": "sit", "until": now + 60}
    dice = random.Random(int(there["since"]))
    what, until = "sit", there["since"] + dice.uniform(*DOES["sit"][1])
    while until <= now and until < there["until"]:
        ways = AFTER[what]
        what = dice.choices([w for w, _ in ways], [chance for _, chance in ways])[0]
        until += dice.uniform(*DOES[what][1])
    if what == "sleep" and now < there.get("up_until", 0):  # woken: it does not go straight back to sleep
        return {"what": "sit", "until": min(there["up_until"], there["until"])}
    return {"what": what, "until": min(until, there["until"])}


def _does(st: dict, now: float, member_id: str | None = None, names: dict | None = None) -> str:
    """...in words: asking one of them for something, she is 你 to herself, else by name (or 人)."""
    now_it = doing(st, now)
    what = now_it["what"]
    if what == "wants":
        her = "你" if now_it.get("who") == member_id else (names or {}).get(now_it.get("who"), "人")
        return WANTS.get(now_it.get("for"), WANTS["pet"]).format(her=her)
    return ASKS if what == "ask" else DOES[what][0] if what in DOES else ANSWERS[what]


def wants(st: dict, member_id: str, now: float) -> str | None:
    """What it is at her feet asking her for just now (lively.md, 91): pet, play, food; None: nothing of her."""
    w = (st.get("there") or {}).get("wants")
    return w["what"] if w and w["who"] == member_id and now < w["until"] else None


def drawn(st: dict, now: float, model: dict | None) -> dict | None:
    """For the page that draws the house: the model (its entry in the library), where it is now, and what it
    is doing until when. None without a model: then it is in words only."""
    if not model:
        return None
    there = st.get("there")
    return {
        "v": model["id"],
        "clips": model["clips"],
        "actions": model.get("actions") or [],  # the cats' actions to look in for what the file lacks
        "there": {k: there.get(k) for k in ("room", "piece", "at", "since", "until")} if there else None,
        "doing": doing(st, now),
        "hunger": hunger(st, now),  # shown over its head (lively.md, 79); rises by this much an hour
        "hunger_per_hour": round(HUNGRY_AT / (HUNGRY_AFTER / H), 2),
        "lives": lives(st),  # it goes from room to room; it does not come in or go out
        "now": now,
    }


def card(db: Database, st: dict, now: float | None = None) -> dict:
    """For the owner's page: the model it has (and what of its actions the page will play), the line."""
    model = catmodels.get(db, st.get("model"))
    does = catmodels.does(model, catmodels.resolved(db, model)) if model else []
    return {
        "model": {"id": model["id"], "name": model["name"], "does": does} if model else None,
        "event": st.get("title") or "",  # the words the owner let it come with
        "look": st.get("look") or "",
        "look_max": LOOK_MAX,
        "lives": lives(st),
        # How hungry it is, and how much it likes the home (lively.md, 79); and what 好感度 it stays at.
        "hunger": hunger(st, time.time() if now is None else now) if st.get("there") or lives(st) else None,
        "liking": round(liking(st)),
        "mark": MARK,
    }


def _camera(st: dict) -> str:
    """What is said of pictures: only while the home has no model of it to draw."""
    return "" if st.get("model") else NOT_IN_PICTURES


def _saw(st: dict, member_id: str, now: float) -> None:
    there = st.get("there")
    if there and member_id not in there["seen"]:
        there["seen"].append(member_id)
    st.setdefault("known", {})[member_id] = now


# ---- how it moves, by the clock ----


def _arrive(db: Database, house: House, st: dict, garden: dict, now: float, rng) -> str:
    first = not st.get("visits")
    st.setdefault("look", rng.choice(LOOKS))
    st["visits"] = int(st.get("visits") or 0) + 1
    spot, piece, at = _where(house, garden, rng, _taken(db))
    out_there = [mid for mid, w in house.where.items() if w.get("room") == garden["id"]]
    hearer = None if out_there else _hearer(db, house, st, garden, rng)
    st["there"] = {
        "since": now,
        "until": _dusk(db, now),  # it is here till dark (lively.md, 79)
        "room": garden["id"],
        "spot": spot,
        "piece": piece,
        "at": at,
        "heard": hearer,
        "seen": [],
        "fed": [],
    }
    st["prints"] = None
    st["ate_at"] = now - rng.uniform(*STRAY_ATE)  # a stray comes hungry
    who = "一只猫" if first else called(st)
    opening = st.pop("opening", "")  # the owner's words, when the owner let it come (lively.md, 77)
    if out_there:
        heard = "花园里正好有人"
    elif hearer:
        heard = f"{_names(db).get(hearer, '有人')}听到了动静"
    else:
        heard = "屋里没人听到"
    return f"{opening or f'{who}来了花园'}，在{spot}，{heard}"


def _morning(db: Database, now: float, days: int, rng) -> float:
    """Some time in the MORNING hours, ``days`` days from now, by the home's clock."""
    world = homeclock.world_at(db, now)
    midnight = now - (world.hour + world.minute / 60 + world.second / 3600) * H
    return midnight + days * D + rng.uniform(*MORNING) * H


def when(db: Database, at: float, now: float) -> str:
    """A time to come in words, by the home's clock: 今天 / 明天 / 后天 / N 天后, and the hour."""
    then, today = homeclock.world_at(db, at), homeclock.world_at(db, now)
    days = (then.date() - today.date()).days
    day = {0: "今天", 1: "明天", 2: "后天"}.get(days, f"{days} 天后")
    return f"{day} {then.hour}:{then.minute:02d} 左右"


def _leave(db: Database, st: dict, now: float, rng) -> str:
    there, st["there"] = st["there"], None
    who = called(st)
    if there["fed"]:
        st["missed"], wait = 0, BACK_FED
        what = f"天黑了，{who}走了。这回有人喂了它，明天上午还会来"
    elif there["seen"]:
        st["missed"], wait = 0, BACK_SEEN
        what = f"天黑了，{who}走了。有人出来看过它，过一两天再来"
    else:
        st["missed"], wait = int(st.get("missed") or 0) + 1, BACK_MISSED
        st["prints"] = {"at": now, "seen": []}
        what = f"天黑了，{who}走了。这回没人出来看它，花坛边留了几个爪印"
    if st["missed"] >= GIVES_UP:
        st["gone"], st["next"] = True, None
        return what + f"。连着 {GIVES_UP} 回没人理，它不来了"
    st["next"] = _morning(db, now, rng.randint(*wait), rng)
    return what


def step(db: Database, house: House, st: dict, now: float, rng) -> list[str]:
    """It comes, and it goes; living here, it goes from room to room. Returns what happened, for the record
    (what begins with ~ is not for the record: the page is told, and no more); changes ``st``. And whoever came
    across it since the last tick is noted, to be told when she next thinks (lively.md, 92)."""
    said = _step(db, house, st, now, rng)
    _meet(db, house, st, now)
    return said


def _meet(db: Database, house: House, st: dict, now: float) -> None:
    """Who is in the room it is in now and was not with it at the last tick: it came into her room, or she into
    its. Not the one it went to and asks (she is told that, and woken for it); not one asleep or out; not as it
    first comes (that is told of in its own way). Nothing for the record, nobody woken."""
    there = st.get("there")
    if not there:
        st.pop("near", None)
        return
    room, before = there["room"], st.get("near") or {}
    here = sorted(
        mid
        for mid, w in house.where.items()
        if w.get("room") == room and w.get("pose") != "out" and w.get("why") not in House.ASLEEP
    )
    asks = (there.get("wants") or {}).get("who")
    for mid in here:
        if not before or mid in before.get("who", []) or mid == asks or there.get("asks") == mid:
            continue
        came = before.get("room") != room  # it is the one who moved
        new = mid not in (st.get("known") or {})
        does = _does(st, now, mid, _names(db)) if st.get("model") else ""
        st.setdefault("passed", {})[mid] = {
            "at": now, "room": room, "from": before.get("room"), "came": came, "new": new, "does": does,
            "spot": there["spot"], "told": False,
        }  # fmt: skip
        _saw(st, mid, now)
    st["near"] = {"room": room, "who": here}


def _met(house: House, st: dict, member_id: str, now: float) -> list[str]:
    """What she came across, told once, the next time she thinks (lively.md, 92): [] when nothing, or long ago."""
    met = (st.get("passed") or {}).get(member_id)
    if not met or met["told"] or now - met["at"] > MET_FOR:
        return []
    met["told"] = True

    def name(rid):
        try:
            return house.room(rid).get("name") or "那边"
        except Exception:  # noqa: BLE001 - a room that is gone: said plainly
            return "那边"

    who = "一只猫" if met["new"] else called(st)
    where, does = name(met["room"]), f"，{met['does']}" if met.get("does") else ""
    if met["came"]:
        what = f"刚才你在{where}，{who}从{name(met['from'])}那边过来了，到了{met['spot']}{does}"
    else:
        what = f"刚才你走进{where}，碰见{who}在{met['spot']}{does}"
    return [f"[刚才] {what}（{seen_as(st)}）。不用特意做什么；想理它就选 cat。"]


def _step(db: Database, house: House, st: dict, now: float, rng) -> list[str]:
    if lives(st):
        fed = _hunger(db, house, st, now, rng)  # hungry, it has other things on its mind than the next room
        if fed is not None:
            return fed
        there = st.get("there")
        wet = there and simple.falling(db) and any(r["id"] == there["room"] and outdoors(r) for r in house.rooms)
        if not there or now >= there["until"] or wet:  # in from the rain at once
            went = _roam(db, house, st, now, rng)
            return [went] if went else []
        room = next((r for r in house.rooms if r["id"] == there["room"]), None)
        return _live(db, house, st, room, now, rng) if room else []  # about the room it is in (lively.md, 89)
    garden = _garden(house)
    if garden is None:
        return []
    there = st.get("there")
    if there:
        if now < there["until"]:
            room = next((r for r in house.rooms if r["id"] == there["room"]), None) or garden
            return _live(db, house, st, room, now, rng)
        if liking(st) >= MARK:  # dark, and it likes the home enough: it moves in (lively.md, 79)
            return [move_in(db, house, st, None, now, rng, STAYED)]
        return [_leave(db, st, now, rng)]
    if st.get("gone"):
        return []
    if st.get("next") is None:
        st["next"] = now + rng.uniform(*FIRST)
        return []
    if now < st["next"] or not _day(db, now) or simple.falling(db):  # it does not come in rain or snow
        return []
    return [_arrive(db, house, st, garden, now, rng)]


def energy(st: dict) -> float:
    """How much go it has, 0 to 100 (lively.md, 89): it runs down as it does things, and sleep gives it back."""
    return float(st.get("energy", START_ENERGY))


def _spend(st: dict, act: dict, now: float) -> None:
    """What the act it was at took out of it, or gave back, for the time it was at it."""
    minutes = max(0.0, min(now, act["until"]) - act["since"]) / 60
    st["energy"] = round(min(100.0, max(0.0, energy(st) - COSTS.get(act["what"], 0.0) * minutes)), 1)


def _friend(db: Database, house: House, st: dict, room: str, now: float) -> tuple[str, int] | None:
    """One of them in the room it is in, awake, whom it knows: the one it is closest with, and how close."""
    best = None
    for mid, w in house.where.items():
        if w.get("room") != room or not w.get("at") or w.get("pose") in ("out", "lie") or w.get("why") in House.ASLEEP:
            continue
        lv = catbond.level(catbond.close(st, mid, now))
        if lv >= 1 and (best is None or lv > best[1]):
            best = (mid, lv)
    return best


def doorways(house: House, garden: dict) -> list[dict]:
    """The rooms it can slip into from the garden (lively.md, 90): one a door opens into from the garden, or one
    with a door from outdoors (the front door, a back door); a room for everyone, not a bedroom, not shut."""
    shut, out = house.shut_rooms(), []
    for door in house.doors:
        sides = floorplan.door_sides(door, house.rooms)
        if not door.get("outside") and garden["id"] not in sides:
            continue
        for rid in sides:
            room = next((r for r in house.rooms if r["id"] == rid), None)
            if room is None or rid == garden["id"] or rid in shut or room.get("owner") or outdoors(room):
                continue
            if purpose_of(room) in ROOMS and room not in out:
                out.append(room)
    return out


def _choose(st: dict, now: float, rng, room: dict, friend, can_in: bool = False, want=None) -> str:
    """What it does next, by what it needs (lively.md, 89)."""
    there, e, h = st["there"], energy(st), hunger(st, now)
    if e < TIRED and now >= there.get("up_until", 0):
        return "sleep"
    ways = {"sit": 2.0, "groom": 1.0, "lie": 1.0 + (2.0 if e < RESTED else 0.0), "stand": 1.0, "walk": 3.0,
            "sniff": 1.0, "stalk": 1.0, "pounce": 1.5 if e > 40 else 0.3, "zoom": 1.2 if e > 70 else 0.0,
            "sun": 1.0 if outdoors(room) else 0.0, "mew": 0.4}  # fmt: skip
    if h >= HUNGRY_AT and not lives(st):  # hungry: its nose to the ground, and to anyone who might have something
        ways.update(sniff=4.0, mew=2.0, pounce=0.2, zoom=0.0, sun=0.2, lie=0.5)
        if want:  # to one it knows, wherever she is that it can get to, and asks her (lively.md, 91)
            ways["want"] = 4.0
    elif friend:
        ways["rub"] = 1.0 + friend[1]
    if want and "want" not in ways:  # to be stroked, or played with: the closer, the likelier
        ways["want"] = 0.5 + 0.5 * want[1]
    if can_in:  # it likes the home: now and then it goes in, more when it is after food (lively.md, 90)
        ways["inside"] = 1.5 if h >= HUNGRY_AT else 0.6
    if now - there.get("touched", 0) < STILL_AFTER:  # one of them has just been with it: it stays by her a while
        for moving in ("walk", "zoom", "sniff", "sun", "inside", "want"):
            ways[moving] = 0.0
    names = [w for w, chance in ways.items() if chance > 0]
    return rng.choices(names, [ways[w] for w in names])[0]


def _reach(db: Database, house: House, st: dict, room: dict) -> set[str]:
    """The rooms it can get to just now (lively.md, 91): kept, the shared rooms (out of doors only in the dry); a
    stray, the room it is in and the garden, and the rooms it slips into once it likes the home (lively.md, 90)."""
    shut, wet = house.shut_rooms(), simple.falling(db)
    garden = _garden(house)
    if lives(st):
        out = {r["id"] for r in house.rooms if purpose_of(r) in ROOMS and not (wet and outdoors(r))}
    else:
        out = {room["id"]} | ({garden["id"]} if garden else set())
        if garden and liking(st) >= INDOORS_LIKING:
            out |= {r["id"] for r in doorways(house, garden)}
    return out - set(shut)


def _wanted(db: Database, house: House, st: dict, room: dict, now: float) -> tuple[str, int] | None:
    """The one it would go to and ask (lively.md, 91): of those up and about in a room it can get to, whom it
    knows, the one it is closest with; not one who let it be not long ago. And how close. None: nobody, or it
    asked someone not long ago."""
    if now < st.get("want_next", 0):
        return None
    rooms, lately, best = _reach(db, house, st, room), st.get("wanted") or {}, None
    for m in members.all_(db):
        w = house.where.get(m["id"])
        if not m["at_home"] or m["connection_id"] is None or not w or w.get("room") not in rooms or not w.get("at"):
            continue
        if w.get("pose") in ("out", "lie") or w.get("why") in House.ASLEEP:
            continue
        last = lately.get(m["id"])
        if last and last.get("no") and now - last["at"] < WANT_AGAIN:
            continue
        v = catbond.close(st, m["id"], now)
        if catbond.level(v) >= WANT_FROM and (best is None or v > best[1]):
            best = (m["id"], v)
    return (best[0], catbond.level(best[1])) if best else None


def _go_ask(db: Database, house: House, st: dict, now: float, rng, mid: str) -> list[str]:
    """It goes to her feet and asks (lively.md, 91): a hungry stray for food; else to be stroked, or, full of go,
    played with. It waits there a few minutes: she is told, and doing something about it or not is hers. For the
    page only: not for the record."""
    there, hers = st["there"], house.where[mid]
    if not lives(st) and hunger(st, now) >= HUNGRY_AT:
        what = "food"
    else:
        what = "play" if energy(st) > RESTED and rng.random() < 0.35 else "pet"
    here, (hx, hz) = tuple(there["at"]), hers["at"]
    went = hers["room"] != there["room"]
    if went:
        at = _point(house, house.room(hers["room"]), (hx, hz), rng, 0.3, 0.6)
    else:
        far = math.dist(here, (hx, hz)) or 1.0
        at = [round(hx + (here[0] - hx) / far * 0.45, 2), round(hz + (here[1] - hz) / far * 0.45, 2)]
    name = _names(db).get(mid, "人")
    there.update(room=hers["room"], at=at, spot=f"{name}脚边", piece=None)
    until = now + min(math.dist(here, at) / WALK, 120.0) + rng.uniform(*WANTS_WAIT)
    garden = _garden(house)
    if not lives(st):  # a stray: in the house only a while, as when it slips in (lively.md, 90)
        if garden and hers["room"] == garden["id"]:
            there.pop("back_at", None)
        else:
            there["back_at"] = max(there.get("back_at", 0), until + rng.uniform(60.0, 240.0))
    there["wants"] = {"who": mid, "what": what, "since": now, "until": until}
    there["act"] = {"what": "wants", "since": now, "until": until, "who": mid, "for": what}
    st["want_next"] = now + rng.uniform(*WANT_EVERY)
    to = f"去{_room_name(house, there)}" if went else ""
    return [f"~{called(st)}{to}找{name}，{WANTS[what].format(her=name)}"]


def _given_up(db: Database, st: dict, asked: dict, now: float) -> list[str]:
    """It waited at her feet and nothing came of it: it goes about its business. Less close with her only if she
    had the chance (she went and did something else meanwhile), and then it leaves her be a while; she may have
    been busy all along. For the page only."""
    mid = asked["who"]
    chance = db.one("SELECT 1 FROM activities WHERE member = ? AND at >= ? LIMIT 1", (mid, asked["since"]))
    name = _names(db).get(mid, "她")
    if chance is None:
        return [f"~{called(st)}在{name}脚边等了一会儿，她在忙，它走开了"]
    catbond.closer(st, mid, IGNORED, now)
    st.setdefault("wanted", {})[mid] = {"at": now, "no": True}
    return [f"~{called(st)}在{name}脚边等了一会儿，{name}没理它，它走开了"]


def _point(house: House, room: dict, near: tuple[float, float], rng, low: float, high: float) -> list[float]:
    """A free cell of the room some way from ``near``: between ``low`` and ``high`` metres, as near as it gets."""
    x0, z0 = room["at"][0] * CELL, room["at"][1] * CELL
    wide, deep = room["size"][0] * CELL, room["size"][1] * CELL
    for _ in range(6):
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(low, high)
        x = min(max(near[0] + math.cos(a) * r, x0 + 0.3), x0 + wide - 0.3)
        z = min(max(near[1] + math.sin(a) * r, z0 + 0.3), z0 + deep - 0.3)
        at = [round(v, 2) for v in house.standing_spot(room["id"], "", near=(x, z))["at"]]
        if math.dist(at, near) >= low * 0.6:
            return at
    return [round(v, 2) for v in house.standing_spot(room["id"], "", near=near)["at"]]


def _live(db: Database, house: House, st: dict, room: dict, now: float, rng) -> list[str]:
    """When what it was at is over, the next thing, and where (lively.md, 89). Not while it eats, asks one of them
    for food, or answers one of them; not at night in for the night. For the page only: not for the record."""
    there = st["there"]
    if there.get("night") or there.get("spot") == "猫碗边":
        return []
    act = there.get("act")
    if act and now < act["until"]:
        return []
    fed = st.get("fed_last") or 0
    react = there.get("react") or {}
    if there.get("asks") or (there.get("fed") and fed <= now < fed + EATS_FOR) or react.get("until", 0) > now:
        return []
    if act:
        _spend(st, act, now)
    asked = there.pop("wants", None)
    gave_up = _given_up(db, st, asked, now) if asked else []  # she did not come to it (lively.md, 91)
    if asked:
        there["spot"] = _open(room)  # not at her feet any more
    here = tuple(there["at"])
    garden = _garden(house)
    if not lives(st) and garden and room["id"] != garden["id"] and now >= there.get("back_at", 0):
        # A stray that slipped indoors (lively.md, 90): its while in the house is up, and it goes back out.
        at = _point(house, garden, (garden["at"][0] * CELL + 1, garden["at"][1] * CELL + 1), rng, 0.0, 6.0)
        there.update(room=garden["id"], at=at, spot=OPEN, piece=None)
        there.pop("back_at", None)
        took = math.dist(here, at) / WALK
        there["act"] = {"what": "outside", "since": now, "until": now + min(took, 120) + rng.uniform(*LASTS["outside"])}
        return gave_up + [f"~{called(st)}溜回了花园"]
    ways_in = doorways(house, room) if not lives(st) and outdoors(room) and liking(st) >= INDOORS_LIKING else []
    friend = _friend(db, house, st, room["id"], now)
    want = _wanted(db, house, st, room, now)
    what = _choose(st, now, rng, room, friend, bool(ways_in), want)
    if what == "want":
        return gave_up + _go_ask(db, house, st, now, rng, want[0])
    at, spot, piece, who = list(here), there["spot"], there.get("piece"), None
    if what == "inside":
        inside = rng.choice(ways_in)
        middle = ((inside["at"][0] + inside["size"][0] / 2) * CELL, (inside["at"][1] + inside["size"][1] / 2) * CELL)
        at = _point(house, inside, middle, rng, 0.0, 2.0)
        there.update(room=inside["id"], at=at, spot="屋子中间", piece=None, back_at=now + rng.uniform(*INDOORS_FOR))
        took = math.dist(here, at) / WALK
        there["act"] = {"what": "inside", "since": now, "until": now + min(took, 120) + rng.uniform(*LASTS["inside"])}
        return gave_up + [f"~{called(st)}从门口溜进了{inside.get('name') or '屋里'}"]
    if what in ("walk", "sniff"):
        at, spot, piece = _point(house, room, here, rng, 1.0, 4.0), _open(room), None
    elif what == "zoom":
        at, spot, piece = _point(house, room, here, rng, 4.0, 9.0), _open(room), None
    elif what == "sun":
        at, spot, piece = _point(house, room, here, rng, 0.5, 3.0), _open(room), None
    elif what == "sleep" and outdoors(room):
        spot, piece, at = _where(house, room, rng, [t for t in _taken(db) if math.dist(t, here) > 0.01])
    elif what == "rub" and friend:
        who = friend[0]
        hx, hz = house.where[who]["at"]
        far = math.dist(here, (hx, hz)) or 1.0
        at = [round(hx + (here[0] - hx) / far * 0.45, 2), round(hz + (here[1] - hz) / far * 0.45, 2)]
        spot, piece = f"{_names(db).get(who, '人')}脚边", None
    speed = WALK * (3.0 if what == "zoom" else 1.0)
    took = math.dist(here, at) / speed
    there.update(at=at, spot=spot, piece=piece)
    there["act"] = {"what": what, "since": now, "until": now + took + rng.uniform(*LASTS[what])}
    if who:
        there["act"]["who"] = who
    return gave_up + [f"~{called(st)}{_words_of(what)}"]


def play_with(room: dict | None) -> str:
    """What she plays with it with, by where they are (lively.md, 100): a blade of grass out in the garden;
    indoors, her fingers. Indoors Codex wrote in her diary that she played with it with a grass blade, as the
    home had put it to her when it only ever came to the garden."""
    return "拿根草叶" if room is not None and outdoors(room) else "用手指在它跟前晃着"


def _open(room: dict) -> str:
    return OPEN if outdoors(room) else "屋子中间"


def _words_of(what: str) -> str:
    return ASKS if what == "ask" else DOES[what][0] if what in DOES else ANSWERS.get(what, what)


def toward(db: Database, house: House, member_id: str, doing: str) -> bool:
    """She is staying in a room a cat is in, to watch it (what she says she is doing names it, or says 猫): she
    stands by it, facing it (lively.md, 84). Grok stayed in the garden 「站在花坛边看缺月」 by another flower bed,
    looking the other way. Sitting, she stays sat. Whether she was moved."""
    hers = house.where.get(member_id, {})
    if not doing or hers.get("pose") not in (None, "stand"):
        return False
    for cid in store.cats(db) if store.on(db) else []:
        st = store.state(db, cid)
        there = st.get("there")
        if not there or not there.get("at") or there["room"] != hers.get("room"):
            continue
        if "猫" in doing or (st.get("name") and st["name"] in doing):
            moved = _stand_by(house, member_id, there)
            store.keep(db, cid, st)
            return moved
    return False


# What she says she does to it while she stays with it (lively.md, 97), in the order they are tried: done, not
# only said. DeepSeek stayed in the kitchen 「蹲下来把碗里的面拨一点给缺月，然后退开两步看它敢不敢过来吃」: the bowl
# stayed empty, she stood where she was, and she went on to tell Codex she had fed it and it would not eat.
BY_STAY = (
    ("feed", re.compile(r"喂|给[^，。]{0,6}吃|拨[^，。]{0,8}给|倒[^，。]{0,6}碗|添[^，。]{0,4}[粮食碗]|放[^，。]{0,6}吃的|粮")),  # noqa: E501
    ("pet", re.compile(r"摸|撸|挠")),
    ("play", re.compile(r"逗|陪[^，。]{0,4}玩|跟它玩|和它玩")),
    ("call", re.compile(r"招手|叫它过来|唤它")),
)  # fmt: skip
BACK = re.compile(r"退开|退后|退[了到]?[几两一]?步|离[它远][^，。]{0,3}远|远一点|远点|让开|别[靠挨]太近")
BACK_BY = 1.6  # metres from it to where she stands when she has stepped back to watch it
NOT_DONE = {"feed": "喂成", "pet": "摸到它", "play": "逗成", "call": "叫成"}


def _stand_back(house: House, member_id: str, there: dict) -> bool:
    """She steps back from it and watches it from a little way off, facing it. Whether she was moved."""
    cx, cz = there["at"]
    hers = house.where.get(member_id, {})
    fx, fz = hers["at"] if hers.get("room") == there["room"] and hers.get("at") else (cx + 1.0, cz)
    first = math.atan2(fz - cz, fx - cx) if math.hypot(fx - cx, fz - cz) > 0.2 else 0.0
    best = None
    for turn in (0, 45, -45, 90, -90, 135, -135, 180):
        a = first + math.radians(turn)
        near = (cx + math.cos(a) * BACK_BY, cz + math.sin(a) * BACK_BY)
        spot = house.standing_spot(there["room"], member_id, near=near)
        off = abs(math.hypot(spot["at"][0] - cx, spot["at"][1] - cz) - BACK_BY)
        if best is None or off < best[0] - 0.01:
            best = (off, spot["at"])
        if off < 0.4:
            break
    return house.wander(member_id, "stand", there["room"], tuple(best[1]), look=(cx, cz))


def with_stay(life, member: dict, doing: str) -> str | None:
    """She stays with a cat, and what she says she is doing to it (feeding it, petting it, playing with it,
    calling it, stepping back to watch it) is done, by the same rules as when she goes to it: it may come, or
    not eat while she is close, or shy away. Words for her record of it, so that she knows what came of it:
    '' when she only watches it; None when what she says is not about a cat. One that is not in her room is not
    reached, and she is told she did not do it."""
    db, house, mid, now = life.db, life.house, member["id"], life.now()
    if not doing or not store.on(db):
        return None
    for cid in store.cats(db):
        st = store.state(db, cid)
        if not ("猫" in doing or (st.get("name") and st["name"] in doing)):
            continue
        verbs = [does for does, said in BY_STAY if said.search(doing)]
        back = bool(BACK.search(doing))
        there, hers = st.get("there"), house.where.get(mid, {})
        if not there or not there.get("at") or there["room"] != hers.get("room"):
            if not verbs:
                return None  # thinking of it, not with it
            gone = "出去了" if st.get("out") else "不在这屋" if there else "不在家里"
            return f"（其实没{NOT_DONE[verbs[0]]}：{called(st)}{gone}）"
        if not verbs:
            moved = _stand_back(house, mid, there) if back else toward(db, house, mid, doing)
            store.keep(db, cid, st)
            if moved:
                life.tell({"type": "moved"})
            return ""
        bowl = _piece_of(house, BOWL) if lives(st) else None
        can_feed = _kitchen(house) or bowl is not None
        if verbs[0] == "feed" and not can_feed:
            return f"（其实没喂成：家里没有能给{called(st)}吃的东西）"
        _stand_by(house, mid, there)  # down by it to do it: she was across the room
        did, came, _ = _act(life, member, st, verbs[0], bowl, can_feed, now)
        if back and st.get("there") and st["there"].get("at"):
            _stand_back(house, mid, st["there"])
        store.keep(db, cid, st)
        came_of = f"。{came['words']}" if came["words"] else ""
        store.note(db, cid, f"{member['name']}{did.removeprefix('，')}{came_of}", now)
        life.tell({"type": "moved"})
        life.tell({"type": "happenings"})
        words = f"{did}" + (f"（{came['words']}）" if came["words"] else "")
        life._remember(mid, f"{doing}{words}", f"happening:{cid}")
        return words
    return None


def stop(db: Database, house: House, st: dict, now: float, rng) -> str:
    """The owner switched it off while it was there: it is gone, and that visit counts for nothing either way.
    '' when it was not there."""
    if not st.get("there"):
        return ""
    st["there"], st["next"] = None, None
    return f"{called(st)}走了"


def start(db: Database, house: House, st: dict, now: float, rng, lasts: float | None = None) -> str:
    """The owner lets it come now, by night too, and though it had stopped coming."""
    if lives(st):
        raise ValueError(f"{called(st)}就住在家里")
    if st.get("there"):
        raise ValueError(f"{called(st)}现在就在花园")
    st["gone"], st["missed"] = False, 0
    return _arrive(db, house, st, _garden(house), now, rng)


# ---- what she is told ----


def _scene(st: dict, member_id: str, first: bool, now: float) -> str:
    there, who, fed = st["there"], called(st), st.get("fed") or {}
    mine = there.get("asks") == member_id or (there.get("wants") or {}).get("who") == member_id
    spot = "你脚边" if mine else there["spot"]  # at her feet: not 「Grok脚边」 to Grok
    if st.get("model"):
        # It is drawn, and she may be handed a picture of it: what is said here is what it is doing, as the
        # home has it, and how it takes her coming; nothing of how it holds itself that a picture could deny.
        cue = catbond.cue(catbond.level(catbond.close(st, member_id, now)), doing(st, now)["what"])
        state = state_words(st, member_id, now)
        if first:
            return f"{spot}有一只猫，你没见过：{seen_as(st)}。它{_does(st, now, member_id)}。{cue}{state}"
        return f"{who}在{spot}（{seen_as(st)}），{_does(st, now, member_id)}。{cue}{state}"
    state = state_words(st, member_id, now)  # how hungry it looks, how close they are (lively.md, 83)
    if first:
        return f"{there['spot']}蹲着一只猫，你没见过：{seen_as(st)}。它看见你，身子压低了，没跑，也不过来。{state}"
    if member_id in fed:
        return f"{who}在{there['spot']}（{seen_as(st)}）。看见是你，它站起来朝你走了两步，尾巴竖着。{state}"
    if fed:
        return f"{who}在{there['spot']}（{seen_as(st)}）。它没躲，坐着看你。{state}"
    return f"{who}又来了，在{there['spot']}（{seen_as(st)}）。它认得这地方了，还是离人远远的。{state}"


def belly(st: dict, now: float) -> str:
    """How hungry it looks, in words and its 饥饿度 (lively.md, 83)."""
    h = hunger(st, now)
    if h >= HUNGRY_AT:
        return f"看着饿了，肚子瘪瘪的，鼻子一直往地上凑（饥饿 {h}/100）"
    return f"有一点饿（饥饿 {h}/100）" if h >= 35 else f"不饿（饥饿 {h}/100）"


def state_words(st: dict, member_id: str, now: float) -> str:
    """Up close: how hungry it looks, how close the two of them are, and how it takes to the home."""
    lv = catbond.level(catbond.close(st, member_id, now))
    out = f"它{belly(st, now)}；跟你：{catbond.LEVELS[lv]}"
    if not lives(st):
        out += f"；对这个家的好感 {round(liking(st))}/{MARK}，到了 {MARK} 天黑时它会自己留下"
    return out + "。"


def _named(st: dict, member_id: str, names: dict[str, str]) -> str:
    if not st.get("name"):
        return ""
    if st.get("named_by") == member_id:
        return f"「{st['name']}」这个名字是你起的。"
    return f"{names.get(st.get('named_by'), '家里人')}给它起名叫「{st['name']}」。"


def where_words(db: Database, house: House, st: dict) -> str:
    """Where it is now, in a few words: 「在厨房猫碗边」, 「出去了」, 「不在家里」."""
    if st.get("out"):
        return "出去找吃的了"
    there = st.get("there")
    if not there:
        return "不在家里"
    return f"在{_room_name(house, there)}{there.get('spot') or ''}"


def alike(db: Database, house: House, member_id: str) -> list[str]:
    """Cats she knows that look the same (one model, or the same words for how they look), told apart for her
    by name and where each is (lively.md, 99). 缺月 and 橘团 were one model and one line, 「橘白相间的小花猫，
    左耳尖缺了一小块」: DeepSeek said they were one cat with two names, Grok called 橘团 缺月 for a day, and only
    when both were in front of her did she see there were two."""
    groups: dict[str, list[dict]] = {}
    for cid in store.cats(db):
        st = store.state(db, cid)
        if member_id not in (st.get("known") or {}) and not lives(st):
            continue
        key = st.get("model") or st.get("look") or ""
        if key:
            groups.setdefault(key, []).append(st)
    lines = []
    for same in groups.values():
        if len(same) < 2:
            continue
        names = "和".join(called(st) for st in same) if len(same) == 2 else "、".join(called(st) for st in same)
        look = f"（{look_of(same[0])}）" if look_of(same[0]) else ""
        each = "；".join(f"{called(st)}{where_words(db, house, st)}" for st in same)
        lines.append(
            f"[长得一样的猫] {names}长得一模一样{look}，光看分不出来，不是一只猫两个名字。"
            f"家里分它们靠名字和在哪儿：{each}。说起它们、去理它们，照这个分。"
        )
    return lines


def told(db: Database, house: House, st: dict, member_id: str, now: float) -> list[str]:
    """In the garden she sees it (or the prints it left); elsewhere, one who has seen it knows of it and no more.
    And what she came across lately, once (lively.md, 92): not when it is there in front of her still."""
    there, here = st.get("there"), house.where.get(member_id, {}).get("room")
    met = _met(house, st, member_id, now)  # told now, either way
    return (
        _told(db, house, st, member_id, now)
        if there and there["room"] == here
        else met + _told(db, house, st, member_id, now)
    )


def _told(db: Database, house: House, st: dict, member_id: str, now: float) -> list[str]:
    garden = _garden(house)
    here = house.where.get(member_id, {}).get("room")
    there, known = st.get("there"), st.get("known") or {}
    if there and here == there["room"] or not there and garden and here == garden["id"]:
        if there:
            first = member_id not in known
            _saw(st, member_id, now)
            naming = "" if st.get("name") else "、起个名字"
            ignore = "不理也行。" if lives(st) else "不理也行，它待一阵自己会走。"
            choose = f"想理它（看看、喂它、摸它、逗它玩、叫它过来{naming}）就选 cat；{ignore}"
            if there.get("asks") == member_id:  # it has come to her for it
                choose = f"它是冲你来的，在跟你要吃的：想喂它就选 cat，do 写 feed。{ignore}"
            asked = wants(st, member_id, now)
            if asked:  # it has come to her, and asks (lively.md, 91): hers to answer, or not
                choose = (
                    f"它是冲你来的，{ASKED[asked]}：想理它就选 cat，到了 do 写 {WANTS_DOES[asked]}。"
                    "不想也行，它等一会儿自己会走开。"
                )
            camera = f"。{_camera(st)}" if _camera(st) else ""
            head = f"[{_room_name(house, there)}里]（就在你眼前，是真的{camera}）"
            return [head, f"- {_scene(st, member_id, first, now)}{choose}"]
        prints = st.get("prints")
        if prints and member_id not in prints["seen"] and now - prints["at"] < PRINTS_FOR:
            prints["seen"].append(member_id)
            return ["[花园里] 花坛边的土上有几个小爪印，像是有猫来过，现在不在。"]
        return [f"[{called(st)}] 现在不在花园。"] if member_id in known and now - known[member_id] < KNOWN_FOR else []
    if there and not lives(st):
        # A cat has come to the garden: everyone at home knows it (lively.md, 79), and may go out to it.
        who = called(st) if member_id in known else "一只猫"
        named = _named(st, member_id, _names(db)) if member_id in known else ""
        where = _room_name(house, there)
        came = f"[花园] 花园里来了{who}（{seen_as(st)}），这会儿在{there['spot']}。"
        if not outdoors(house.room(there["room"])):  # slipped indoors (lively.md, 90)
            came = f"[{where}] 花园来的{who}（{seen_as(st)}）从门口溜进了{where}，这会儿在{there['spot']}。"
        return [f"{came}{named}想去看看就选 cat；不理也行，天黑前它会走。"]
    if lives(st) and st.get("out"):
        return [f"[{called(st)}] 家里养的猫（{seen_as(st)}）。它饿了没人喂，自己出去找吃的了，还没回来。"]
    if lives(st) and there:
        # It lives here: everyone at home knows of it, and roughly where it is; she sees it when she is there.
        by = _names(db).get(st["lives"].get("by"))
        kept = f"，是{'你' if st['lives'].get('by') == member_id else by}把它留下的" if by else ""
        named = _named(st, member_id, _names(db))
        where = _room_name(house, there)
        about = f"家里养的猫（{seen_as(st)}）{kept}。{named}它在各屋走动，这会儿多半在{where}"
        return [f"[{called(st)}] {about}；想去看它就选 cat。"]
    if member_id in known and now - known[member_id] < KNOWN_FOR:
        from ...house_now import ago  # it tells her of this, so it cannot be had at the top

        named = _named(st, member_id, _names(db))
        comes = "它不是天天来；现在在不在花园，要过去看了才知道，别当它在。"
        tail = "它有好一阵没来了。" if st.get("gone") else comes
        return [f"[{called(st)}] 你见过它（{seen_as(st)}），上回是{ago(now - known[member_id])}。{named}{tail}"]
    return []


def in_room(db: Database, house: House, st: dict, room_id: str, member_id: str, now: float) -> list[str]:
    """For someone looking round the garden while it is there."""
    there = st.get("there")
    if not there or there["room"] != room_id:
        return []
    _saw(st, member_id, now)
    if st.get("model"):
        return [f"{there['spot']}有一只猫（{seen_as(st)}），{_does(st, now, member_id, _names(db))}。"]
    return [f"{there['spot']}有一只猫（{seen_as(st)}）。{NOT_IN_PICTURES}"]


def turn(db: Database, house: House, st: dict, member_id: str, last: float, now: float) -> str:
    """She is the one who heard it, and has done nothing since it came."""
    there = st.get("there")
    if there and there.get("asks") == member_id and there["since"] > last:  # it has come to her, hungry
        return f"{called(st)}蹭到你脚边叫，像是饿了"
    asked = (there or {}).get("wants")
    if asked and asked["who"] == member_id and asked["since"] > last and now < asked["until"]:  # (lively.md, 91)
        return f"{called(st)}走到你脚边，{WANTS[asked['what']].format(her='你')}"
    if not there or there.get("heard") != member_id or there["since"] <= last or member_id in there["seen"]:
        return ""
    if member_id in (st.get("known") or {}):
        return f"花园那边有动静，听着像{called(st)}又来了"
    return "花园那边有动静，像是有什么小东西在翻花坛"


def now_words(db: Database, house: House, st: dict, now: float) -> str:
    """For the owner's page: what is going on now; '' when nothing is."""
    there = st.get("there")
    if lives(st) and st.get("out"):
        return f"{called(st)}饿了没人喂，自己出去找吃的了，还没回来。"
    if not there:
        return ""
    names = _names(db)
    if lives(st):
        does = f"，{_does(st, now, None, names)}" if st.get("model") else ""
        return f"{called(st)}住在家里，这会儿在{_room_name(house, there)}的{there['spot']}（{seen_as(st)}）{does}。"
    left = max(1, round((there["until"] - now) / 60))
    seen = "、".join(names.get(m, "有人") for m in there["seen"])
    heard = names.get(there.get("heard"), "")
    who = f"{seen}看到它了" if seen else f"{heard}听到了动静，还没人出来看" if heard else "还没人看到它"
    does = f"{_does(st, now, None, names)}，" if st.get("model") else ""
    where = _room_name(house, there)
    return f"{called(st)}在{where}的{there['spot']}（{seen_as(st)}），{does}大约还待 {left} 分钟。{who}。"


def facts(db: Database, st: dict, now: float) -> list[str]:
    """For the owner's page: what is known of it so far, a line each."""
    if not st.get("visits"):
        return []
    names = _names(db)
    out = [f"来过 {st['visits']} 回"]
    if seen := _seen(st):  # how it looks is theirs to say (lively.md, 107)
        before = seen.get("before")
        was = f"，改了{names.get(before.get('by'), '家里人')}写的「{before['text']}」" if before else ""
        out.append(f"她们看到的样子：{seen['text']}（{names.get(seen.get('by'), '家里人')}写的{was}）")
    else:
        out.append(f"她们看到的样子：{UNSEEN}")
    if st.get("name"):
        out.append(f"名字：{st['name']}（{names.get(st.get('named_by'), '家里人')}起的）")
    if st.get("known"):
        out.append("见过它的：" + "、".join(names.get(m, "有人") for m in st["known"]))
    if st.get("fed"):
        out.append("喂过它的：" + "、".join(f"{names.get(m, '有人')} {n} 回" for m, n in st["fed"].items()))
    close = [(m, catbond.close(st, m, now)) for m in names]
    close = [(m, v) for m, v in close if v > 0 or m in (st.get("bond") or {})]
    if close:  # how close it is with each of them (lively.md, 74)
        each = (f"{names[m]} {catbond.LEVELS[catbond.level(v)]}（{v:.0f}）" for m, v in close)
        out.append("和它的交情：" + "、".join(each))
    if lives(st):
        by = names.get(st["lives"].get("by"))
        out.append("住在家里" + (f"，是{by}把它留下的" if by else ""))
        if st.get("out"):
            out.append(f"出去找吃的了，大约 {max(1, round((st['out']['until'] - now) / 60))} 分钟后回来")
        elif hungry(st, now):
            asks = names.get((st.get("there") or {}).get("asks"))
            out.append(f"饿了：在跟{asks}要吃的" if asks else "饿了")
        else:
            out.append(f"上回吃东西：{(now - _ate_at(st)) / H:.0f} 小时前")
    elif st.get("gone"):
        out.append("它不来了。想让它再来，点「现在让它来一趟」")
    elif st.get("next") and not st.get("there"):
        # When, by the home's clock (lively.md, 80): it comes by day only, and in rain or snow it waits.
        out.append(f"下回大概：{when(db, st['next'], now)}来，待到天黑")
    return out


# ---- what she does: going out to it ----


def comes_for(st: dict, member_id: str, now: float) -> bool:
    """Going to it now is not one of the day's visits (lively.md, 97): it came to her for something (to be fed,
    petted, played with), or it lives here and is hungry. 缺月 was hungry from 16:45, went to Grok for food again
    and again, and she got up to it nine times and was told each time she had been twice today already."""
    there = st.get("there") or {}
    return bool(wants(st, member_id, now) or there.get("asks") == member_id or hungry(st, now))


def _done_today(db: Database, member_id: str, now: float) -> int:
    row = db.one(
        "SELECT count(*) AS n FROM activities WHERE member = ? AND action = 'cat' AND status = 'done' AND at >= ?",
        (member_id, homeclock.start_of_day(db, now)),
    )
    return row["n"]


def _heard_of(db: Database, since: float) -> bool:
    """Someone has spoken of a cat in the family's chat since it came."""
    return db.one("SELECT 1 FROM messages WHERE at >= ? AND text LIKE '%猫%' LIMIT 1", (since,)) is not None


def _line_one(db: Database, house: House, st: dict, mid: str, now: float) -> str | None:
    """Her line for one cat, while it is there and she has reason to know: she heard it, she is out there, she
    has seen it this time, someone has said so in the chat; or it lives here."""
    there = st.get("there")
    if not there or now >= there["until"]:
        return None
    naming = "" if st.get("name") else "、给它起个名字"
    can = f"看看它、喂它、摸它、逗它玩、叫它过来{naming}"
    asked = wants(st, mid, now)
    if asked:  # it has come to her and asks (lively.md, 91)
        here = _room_name(house, there)
        came = f"理理{called(st)}：它在{here}你脚边，{ASKED[asked]}"
        return f"{came}。想理就选这个，到了再定做什么（{can}）；不理也行，它等一会儿自己走开。"
    if lives(st):
        where = _room_name(house, there)
        return f"去{where}看看{called(st)}：它住在家里，这会儿多半在那儿。到了再定做什么（{can}）。想理才去。"
    # Everyone at home knows (lively.md, 79): anyone may go out to it.
    who = called(st) if mid in (st.get("known") or {}) else "那只猫"
    where = _room_name(house, there)
    if where != "花园" and not outdoors(house.room(there["room"])):  # slipped indoors (lively.md, 90)
        came = f"它从花园溜进了{where}，这会儿在{there['spot']}，一会儿就回花园"
        return f"去{where}看看{who}：{came}。到了再定做什么（{can}）。想理才去。"
    return f"去花园看看{who}：它这会儿在{there['spot']}，天黑前会走。到了再定做什么（{can}）。想理才去。"


def line(db: Database, member: dict) -> str | None:
    """Her menu line for the cats (lively.md, 77): the one she has reason to go to, as it always read; several,
    each with its number, for her to say which."""
    now, mid = things.clock(), member["id"]
    if not store.on(db):
        return None
    over = _done_today(db, mid, now) >= EACH_A_DAY  # ...but one that has come to her and asks, she may answer
    house = House(db)
    found = [
        (cid, said)
        for cid in store.cats(db)
        if (st := store.state(db, cid))
        and (not over or comes_for(st, mid, now))
        and (said := _line_one(db, house, st, mid, now))
    ]
    if not found:
        return None
    if len(found) == 1:
        return found[0][1]
    each = "；".join(f"「{cid}」{said}" for cid, said in found)
    return f'去看看猫：不止一只。JSON 里加上 "cat": 那只猫的编号（引号里的）。{each}'


def _which(db: Database, house: House, member: dict, decision: dict) -> str:
    """The cat she goes to: the one she named; else the one that came to her for food, the one in the room she
    is in, the one she heard, one she has seen, in that order. Raises ValueError: there is none."""
    ids = store.cats(db) if store.on(db) else []
    if not ids:
        raise ValueError("这个还没有启用")
    wanted = str(decision.get("cat") or "").strip().strip("「」")
    if wanted in ids:
        return wanted
    mid = member["id"]
    now = things.clock()
    if _done_today(db, mid, now) >= EACH_A_DAY:  # only one that comes for her was on her menu (lively.md, 130): it,
        # not the one in her room. Codex was sent to that one seven times and told she had been twice today.
        ids = [cid for cid in ids if comes_for(store.state(db, cid), mid, now)] or ids
    here = house.where.get(mid, {}).get("room")

    def rank(cid: str) -> int:
        st = store.state(db, cid)
        there = st.get("there") or {}
        if not there:  # not here now: the last she would go to (lively.md, 83)
            return 9
        if there.get("asks") == mid or wants(st, mid, things.clock()):
            return 0
        if there and there.get("room") == here:
            return 1
        if there.get("heard") == mid:
            return 2
        return 3 if mid in (st.get("known") or {}) else 4

    return min(ids, key=rank)


def _words(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def _name(value) -> str:
    return re.sub(r"[\s《》「」『』\"'“”‘’：:，,。]", "", str(value or ""))[:NAME_MAX]


def _act(life, member: dict, st: dict, does: str, bowl: dict | None, can_feed: bool, after: float):
    """She does ``does`` (one of catbond.DOES, or keep) to it, by it: how it answers, by how close they are and
    what it is at (lively.md, 74), written into ``st``; her figure does it too. Returns what she did in words,
    for her summary ("，喂了它"), how it answered (catbond.answer), and whether she kept it."""
    house, mid = life.house, member["id"]
    there = st["there"]
    there["touched"] = after  # it stays put a while now (lively.md, 84)
    what = doing(st, after)["what"]  # as it was when she did it, before it turns to her
    there.pop("act", None)  # whatever it was at, it is at her now (lively.md, 89)
    wanted = there.pop("wants", None)  # ...and whatever it asked of whom (lively.md, 91)
    keeps = does == "keep" and catbond.level(catbond.close(st, mid, after)) >= KEEPS_AT and not lives(st)
    if does not in catbond.DOES:
        does = "watch"
    if does == "feed" and not can_feed:
        does = "watch"
    lv = catbond.level(catbond.close(st, mid, after))
    mine = bool(wanted and wanted["who"] == mid and now_of(wanted, after))
    granted = mine and WANTS_DOES[wanted["what"]] == does  # she did what it came to her for
    if mine:
        st.setdefault("wanted", {})[mid] = {"at": after, "no": False}
    took = max(lv, 2) if granted else lv  # it asked for it: it takes it as one it is close with would
    came = {"words": KEPT, "then": None, "by": 5.0} if keeps else catbond.answer(took, what, does, mid in there["fed"])
    if granted:
        came = {**came, "by": came["by"] + ASKED_BONUS}
    if came.get("ate"):
        if mid not in there["fed"]:
            there["fed"].append(mid)
        st.setdefault("fed", {})[mid] = int(st.get("fed", {}).get(mid, 0)) + 1
        st["fed_last"] = after
        st["ate_at"] = after  # fed: 饥饿度 back to nothing
        there["ate"] = {"who": mid, "near": lv >= 1}
        there.pop("react", None)
        if lives(st):  # it has eaten: hunger is over, and it knows who it asked and who gave
            asked = there.get("asks") == mid
            st["ate_at"] = after
            st.pop("hunger", None)
            if asked:
                came = {**came, "by": came["by"] + ASKED_BONUS}
            if bowl is not None:  # at its bowl: she goes there with the food, and it comes to it
                room = house.room(bowl["room"])
                at = _at_bowl(house, bowl)
                _put(st, room, after, after + AT_BOWL, "猫碗边", bowl["id"], at, fed=there["fed"])
                there = st["there"]
                there["ate"] = {"who": mid, "near": False}
                words = "你把吃的倒进它的碗里，它凑过来埋头吃。"
                if not lv:
                    words = "你把吃的倒进它的碗里、退开几步，它才过来吃，吃得很快。"
                came = {**came, "words": ("它早就等着了。" if asked else "") + words}
                _stand_by(house, mid, there)
            else:
                there.pop("asks", None)
    elif came["then"]:
        until = after + catbond.ANSWERS_FOR[came["then"]]
        there["react"] = {"what": came["then"], "who": mid, "since": after, "until": until}
    if catbond.woke(what, came["then"], bool(came.get("ate"))):
        there["up_until"] = after + catbond.UP_FOR
    catbond.closer(st, mid, came["by"], after)
    if not lives(st):
        like(st, came["by"])  # and it likes the home the more (lively.md, 79)
    # Her figure does it too: down on her heels by it, a hand out to it, or standing and calling it.
    hers = house.where.get(mid, {})
    if there.get("at") and hers.get("room") == there["room"] and hers.get("at"):
        house.wander(mid, "stand", there["room"], tuple(hers["at"]), catbond.HERS[does], look=tuple(there["at"]))
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    return ("，把它留在了家里" if keeps else catbond.DOES[does]), came, keeps


def told_lately(life, member: dict) -> str:
    """What she brought up in the chat these days, before she drops a line about the cat into it (lively.md, 116):
    without it, whether 橘团 had eaten was told the family five times in a day."""
    lines = life._told_lately(member)
    return "\n" + "\n".join(lines) if lines else ""


def now_of(asked: dict, now: float) -> bool:
    """What it asked is still being asked: she came to it while it waited, or a little after."""
    return now < asked["until"] + 120.0


VISIT = """\
你想去{where}看猫。{now}
这回你自己一步步来，用家里的工具：go_to_cat 走到它旁边；look_at_cat 再看看它；
cat_do 对它做一件事（看着、喂、摸、逗、叫它过来{keep}）；{naming}
每一步做完都会告诉你结果，有图就看图。它怎么回应由它自己定，家里照实告诉你。
想做几件都行，一次最多 {most} 件；不想理了随时停，走过去只是看看也行。{several}{see}
做完以后，只输出一个 JSON 对象（不要别的）：
{{"text": "一两句你自己的话：你做了什么、心里怎么想", "share": "想在家里的群聊顺口提一句就写，不想就留空",
 {looks_json}"felt": ""}}{told}
{felt}"""


async def _visit(life, member: dict, cid: str, st: dict, where: str) -> tuple[str, str] | None:
    """She goes to see it with the home's tools (cattools.py): over to it, a look, one thing and then another,
    seeing each time how it took that. Returns what she did, for her day; None when no tool was called at all
    (a CLI that would not), and the visit goes the way it went before."""
    from ...life import FELT, parse
    from . import cattools

    db, mid = life.db, member["id"]
    there = st["there"]
    new_to_her = mid not in (st.get("met") or []) and not st.get("name")
    who = called(st) if mid in (st.get("known") or {}) else "那只猫"
    here = "住在家里，" if lives(st) else ""
    others = [c for c in store.cats(db) if c != cid and (store.state(db, c).get("there"))]
    prompt = VISIT.format(
        where=where,
        now=f"{who}{here}这会儿在{where}的{there['spot']}。"
        if not (asked := wants(st, mid, life.now()))
        else f"{who}在{where}你脚边，{WANTS[asked].format(her='你')}。",
        keep="、把它留下来养" if not lives(st) else "",
        naming="它还没有名字，想起就用 name_cat；" if not st.get("name") else "",
        most=cattools.MOST_DOES,
        several=f"家里这会儿不止一只猫；这只的编号是「{cid}」，工具里不写 cat 就是它。" if others else "",
        felt=FELT,
        see=SEE.format(most=LOOK_MOST).replace("还没人写下过它在图里的样子", "看过它的图，还没人写下过它的样子")
        if needs_look(st) else "",
        looks_json='"looks": "", ' if needs_look(st) else "",
        told=told_lately(life, member),
    )  # fmt: skip
    family = [m for m in members.all_(db) if m["at_home"]]
    text, session = await life.ask_tools(member, life._system(member, family), prompt, cattools.tools(), {"cid": cid})
    if not session.log:
        return None
    if not session.state.get("went") and not session.state.get("did"):
        raise ValueError("想去看猫，最后没过去")
    got = parse(text)
    st = store.state(db, cid)
    if session.state.get("went") and saw_look(st, mid, got.get("looks"), life.now()):  # (lively.md, 103)
        store.keep(db, cid, st)
    was = "一只没见过的猫" if new_to_her else called(st)
    summary = f"去{where}看了{was}" + "".join(session.state.get("did", []))
    if session.state.get("named"):
        summary += f"，给它起名叫「{session.state['named']}」"
    if not session.state.get("did"):
        store.note(db, cid, f"{member['name']}{summary}", life.now())
        life.tell({"type": "happenings"})
    said = _words(got.get("text"), 160)
    life._remember(mid, summary + (f"：{said}" if said else ""), f"happening:{cid}", got.get("felt"))
    return summary + life._mention(member, got.get("share")), f"happening:{cid}"


async def run(life, member: dict, decision: dict) -> tuple[str, str]:
    from ...life import FELT  # asked in the same words as after anything else she does

    db, house, mid, now = life.db, life.house, member["id"], life.now()
    cid = _which(db, house, member, decision)  # which of the cats (lively.md, 77)
    st = store.state(db, cid)
    if _done_today(db, mid, now) >= EACH_A_DAY and not comes_for(st, mid, now):
        raise ValueError(f"今天已经去看过 {EACH_A_DAY} 回了")
    there = st.get("there")
    # Where it is: the garden, while it only comes by; whichever room it is in, once it lives here.
    garden = next((r for r in house.rooms if there and r["id"] == there["room"]), None) or _garden(house)
    if garden is None:
        raise ValueError("家里没有花园")
    where = garden.get("name") or "花园"
    if garden["id"] in house.shut_rooms():
        raise ValueError(f"想去{where}看看，但进不去")
    if there and life.ask_tools is not None and hometools.can(members.runs_on(db, member)):
        went = await _visit(life, member, cid, st, where)  # herself, a step at a time (lively.md, 83)
        if went is not None:
            return went
    piece = next((p for p in house.pieces if there and p["id"] == there.get("piece")), None)
    if there and not there.get("at"):
        # A visit that began before the home said where it sits (lively.md, 72): said now, by the piece it is by,
        # so that she stands by it and is seen down on her heels by it like in any later visit.
        there["at"] = _place(house, garden, there.get("piece"), _taken(db))
        store.keep(db, cid, st)
        life.tell({"type": "happenings"})
    # She goes out, whatever she finds there: to stand by the cat where the home has said where it is, else by
    # the piece it was by.
    if there and there.get("at"):
        went = _stand_by(house, mid, there)
    else:
        went = house.wander(mid, "stand", garden["id"], piece, "use")
    if went:
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    if lives(st) and st.get("out"):
        raise ValueError(f"想去看看{called(st)}，但它出去了，还没回来")
    if not there or now >= there["until"] and not lives(st):  # living here it has not gone: it is about to move on
        raise ValueError(f"去{where}看了一圈，没看到猫，可能已经走了")
    life._doing(mid, f"🐈 在{where}看猫")
    first = mid not in (st.get("known") or {})  # never set eyes on it, not even across the garden just now
    # Up close for the first time, which is what the record says of it: seeing it from the gate was not this.
    new_to_her = mid not in (st.get("met") or [])
    names = _names(db)
    bowl = _piece_of(house, BOWL) if lives(st) else None  # kept, it is fed at its bowl
    can_feed = _kitchen(house) or bowl is not None
    lv = catbond.level(catbond.close(st, mid, now))
    eats = "它会凑到你脚边吃，吃完不马上走" if lv else "要你把吃的放下、退开几步，它才过来吃，吃得很快"
    options = [
        "- watch：只是看看它，什么都不做",
        *([f"- feed：{'往它的碗里倒点吃的' if bowl else '回厨房拿点吃的喂它'}（{eats}）"] if can_feed else []),
        "- pet：蹲下，伸手摸摸它",
        f"- play：蹲下，{play_with(garden)}逗它玩",
        "- call：招手叫它过来",
        *(
            ["- keep：把它留在家里养。它跟你熟了，会愿意留下；留下之后它就住在家里，不再只是来花园"]
            if lv >= KEEPS_AT and not lives(st)
            else []
        ),
    ]
    naming = "" if st.get("name") else f"\n想给它起个名字就写在 name 里（{NAME_MAX} 个字以内），不想起就留空。"
    family = [m for m in members.all_(db) if m["at_home"]]
    if st.get("model"):
        truth = (
            "附图是它此刻的样子。\n它的毛色、姿势照图里看到的说；图里看不出的（它是哪只、它对你怎样）以上面写的为准，"
            "图里和上面都没有的别添。"
        )
    else:
        truth = f"{NOT_IN_PICTURES}。\n它的样子和这回的举动就是上面写的这些，别给它添上面没有的特征。"
    prompt = SCENE.format(
        room=where,
        scene=_scene(st, mid, first, now),
        truth=truth,
        named=_named(st, mid, names),
        options="\n".join(options),
        naming=naming,
        felt=FELT,
        see=SEE.format(most=LOOK_MOST) if needs_look(st) else "",
        looks_json='"looks": "", ' if needs_look(st) else "",
        told=told_lately(life, member),
    )
    if st.get("model"):
        # She sees it (lively.md, 71): a close picture of it as it is, taken as she comes up to it. A home
        # that cannot take one just now says so, and she has the words.
        got, _ = await life._visual_json(member, family, prompt, garden["id"], who={"id": cid, "name": called(st)})
    else:
        got = await life._json(member, family, prompt)
    st = store.state(db, cid)  # it may have gone while she was on her way
    there = st.get("there")
    if not there:
        raise ValueError(f"走到{where}的时候，它刚走")
    saw_look(st, mid, got.get("looks"), now)  # (lively.md, 103)
    was = "一只没见过的猫" if new_to_her and not st.get("name") else called(st)
    _saw(st, mid, now)
    if mid not in st.setdefault("met", []):
        st["met"].append(mid)
    summary = f"去{where}看了{was}"
    # What she did, and how it answered (lively.md, 74): its own, by how close they are and what it was at.
    after = life.now()  # she has taken her time: what follows begins now
    does = str(got.get("do") or "").strip().lower()
    if does not in catbond.DOES and does != "keep":  # as it was asked before there was more to do than feed it
        does = "feed" if got.get("feed") in (True, 1, "true", "True", "是") else "watch"
    did, came, keeps = _act(life, member, st, does, bowl, can_feed, after)
    summary += did
    name = "" if st.get("name") else _name(got.get("name"))
    if name:
        st["name"], st["named_by"] = name, mid
        summary += f"，给它起名叫「{name}」"
    store.keep(db, cid, st)
    store.note(db, cid, f"{member['name']}{summary}" + (f"。{came['words']}" if came["words"] else ""), after)
    if keeps:  # it lives here from now (lively.md, 75): indoors, and about the house
        store.note(db, cid, move_in(db, house, st, mid, after, random.Random()), after)
        store.keep(db, cid, st)
        life.tell({"type": "house", "revision": house.revision})  # its bowl and its bed may have been put in
    life.tell({"type": "happenings"})
    text = _words(got.get("text"), 160)
    kept = summary + (f"：{text}" if text else "") + (f"（{came['words']}）" if came["words"] else "")
    life._remember(mid, kept, f"happening:{cid}", got.get("felt"))
    return summary + life._mention(member, got.get("share")), f"happening:{cid}"

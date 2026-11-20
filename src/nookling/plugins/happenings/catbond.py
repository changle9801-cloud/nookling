"""How close the cat is with each of them, and how it answers what she does (lively.md, 74).

It had one thing that could be done with it, feeding, and every visit to it was that. Now there are five (watching
it, feeding it, stroking it, playing with it, calling it over), and what comes of each is the cat's own: it goes by
how close it is with the one who does it, and by what it is at just then. A stranger's hand it backs away from;
with someone it knows well it pushes its head into the palm. Asleep, a stranger wakes it with a start and one it
is close to does not wake it at all. Nothing here asks a model: the rules are below, each a line.

How close is a number from 0 to 100 for each of them, in four steps (生, 认得, 熟, 亲). Feeding, stroking and
playing bring it up; days without her let it down again, slowly. It begins from what has already happened: a cat
that was fed before this was written knows who fed it.
"""

from __future__ import annotations

D = 86400.0
LEVELS = ("生", "认得", "熟", "亲")
STEPS = (20.0, 50.0, 80.0)  # where each next step begins
MOST = 100.0
KEPT_FOR = 2 * D  # after she was last with it: this long before it begins to forget
FADES = 1.0  # a day, after that
FED_BEFORE, MET_BEFORE = 12.0, 2.0  # what a feeding, and having been up to it, count for from before this was kept
FEEDS, FEEDS_AGAIN = 12.0, 4.0  # the first time she feeds it in a visit, and again in the same one
# What she may do out by it, in the order she is told of them: its word, and how the home says she did it.
DOES = {
    "watch": "",
    "feed": "，从厨房拿了点吃的喂它",
    "pet": "，伸手摸了摸它",
    "play": "，逗它玩了一会儿",
    "call": "，招手叫它过来",
}
# What her figure does for each (the uses of the actions: avatars.USES).
HERS = {"watch": "crouch", "feed": "feed", "pet": "pet", "play": "tease", "call": "beckon"}
# How long what it does in answer is drawn and told (seconds); after one that woke it, it stays up a while.
ANSWERS_FOR = {"back": 40.0, "startle": 60.0, "come": 90.0, "play": 45.0, "purr": 45.0, "roll": 45.0, "crouch": 30.0}
UP_FOR = 300.0


def before(st: dict, member_id: str) -> float:
    """How close it was with her from what happened before this was kept: who fed it, who went up to it."""
    fed = int((st.get("fed") or {}).get(member_id, 0))
    return min(MOST, fed * FED_BEFORE + (MET_BEFORE if member_id in (st.get("met") or []) else 0.0))


def close(st: dict, member_id: str, now: float) -> float:
    """How close it is with her now, 0 to 100."""
    kept = (st.get("bond") or {}).get(member_id)
    if kept is None:
        return before(st, member_id)
    idle = max(0.0, now - kept["at"] - KEPT_FOR)
    return max(0.0, kept["v"] - FADES * idle / D)


def level(value: float) -> int:
    return sum(value >= step for step in STEPS)


def closer(st: dict, member_id: str, by: float, now: float) -> None:
    """She was with it: closer by this much (or less close), as of now."""
    value = min(MOST, max(0.0, close(st, member_id, now) + by))
    st.setdefault("bond", {})[member_id] = {"v": round(value, 1), "at": now}


def cue(lv: int, what: str) -> str:
    """How it holds itself as she comes up, for her to read before she does anything: by how close they are and
    what it is at. Said of its manner, nothing a still picture of it could deny."""
    if what == "sleep":
        return (
            "它睡得不沉，耳朵朝你这边转着：动静一大多半会惊醒。",
            "它睡着，你走近时耳朵动了一下，没睁眼。",
            "它睡得很沉，肚子一起一伏，你走近了也没动。",
            "它睡得很沉，你走近了它也没动，尾巴尖轻轻摆了一下。",
        )[lv]
    return (
        "它眼睛一直跟着你，尾巴压低：伸手它多半会躲。",
        "它看着你，没躲，尾巴尖轻轻动：认得你，还不让多碰。",
        "它朝你这边抬起头，尾巴竖了起来：跟你熟了。",
        "它一见是你就叫了一声，尾巴竖得直直的。",
    )[lv]


def answer(lv: int, what: str, does: str, fed_this_visit: bool = False) -> dict:
    """What comes of her doing ``does`` (one of DOES) while it is at ``what`` and they are this close: how it
    answers, in words for her; what it is then seen doing (None: it goes on as it was); how much closer that
    brings them; and whether it ate (feeding is what the rest of the cat goes by: how long it stays, when it is
    back)."""
    asleep, eating = what == "sleep", what == "eat"
    if does == "feed":
        if lv == 0:
            words = (
                "你把吃的放下、退开几步，它醒了，等你走远才过来吃，吃得很快。"
                if asleep
                else "你把吃的放下、退开几步，它才过来吃，吃得很快。"
            )
        elif lv == 3:
            words = "它凑到你脚边吃，一边吃一边拿头蹭你的手。"
        else:
            words = "它闻到味道醒了，凑到你脚边吃。" if asleep else "它凑到你脚边吃，吃完没马上走。"
        return {"words": words, "then": None, "by": FEEDS_AGAIN if fed_this_visit else FEEDS, "ate": True}
    if does == "pet":
        if asleep:
            return (
                {"words": "你刚伸手，它惊醒了，一下子跳开，躲得远远地盯着你。", "then": "startle", "by": -2.0},
                {"words": "它醒了，看了你一眼，往旁边挪了挪，没让你碰到。", "then": "back", "by": 1.0},
                {"words": "你轻轻摸了摸它的背，它耳朵动了动，没醒。", "then": None, "by": 4.0},
                {"words": "你摸它的时候它没睁眼，把下巴往你手上搁了搁，接着睡。", "then": None, "by": 4.0},
            )[lv]
        if eating:
            if lv < 2:
                return {"words": "它正吃着，你一伸手它就停下嘴往旁边躲开了。", "then": "back", "by": 0.0}
            return {"words": "它一边吃一边让你摸，尾巴竖着。", "then": None, "by": 3.0}
        return (
            {"words": "你伸手，它往后退了两步，够不着。", "then": "back", "by": 1.0},
            {"words": "它让你摸了一下背，就躲开了。", "then": "back", "by": 4.0},
            {"words": "它让你摸，眯起眼，喉咙里呼噜呼噜的。", "then": "purr", "by": 5.0},
            {"words": "它把头往你手心里拱，翻过身露出肚子给你摸。", "then": "roll", "by": 5.0},
        )[lv]
    if does == "play":
        if asleep:
            words = "它睁开一只眼看了看，又闭上了。" if lv >= 2 else "它睡着，没理你。"
            return {"words": words, "then": None, "by": 0.0}
        if eating:
            return {"words": "它忙着吃，没理你手上的动静。", "then": None, "by": 0.0}
        return (
            {"words": "它盯着你手上的动静看，身子压低了，没过来。", "then": "crouch", "by": 2.0},
            {"words": "它扑了两下你手上的动静，又退回去。", "then": "play", "by": 5.0},
            {"words": "它玩疯了，追着你的手扑来扑去。", "then": "play", "by": 6.0},
            {"words": "它玩疯了，扑累了就躺在你脚边喘气。", "then": "play", "by": 6.0},
        )[lv]
    if does == "call":
        if asleep:
            if lv >= 2:
                return {"words": "它醒了，伸了个懒腰，慢慢走到你跟前。", "then": "come", "by": 2.0}
            return {"words": "它睡着，没醒。", "then": None, "by": 0.0}
        if eating:
            return {"words": "它抬头看了你一眼，接着吃。", "then": None, "by": 0.0}
        return (
            {"words": "它抬头看了你一眼，没动。", "then": None, "by": 1.0},
            {"words": "它竖起耳朵看着你，没过来。", "then": None, "by": 1.0},
            {"words": "它叫了一声，走到你脚边。", "then": "come", "by": 3.0},
            {"words": "它小跑过来，绕着你的腿蹭。", "then": "come", "by": 3.0},
        )[lv]
    return {"words": "", "then": None, "by": 1.0}  # she only watched: it has got a little more used to her


def woke(what: str, then: str | None, ate: bool) -> bool:
    """It was asleep, and what happened has it up."""
    return what == "sleep" and (ate or then in ("startle", "back", "come"))

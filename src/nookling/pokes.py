"""What the owner does to her on the desktop (lively.md, 117 and 120).

A small her stands in a corner of the owner's screen (desktop/, web/pet.js), doing what she is doing in the home.
Clicked, she shows the owner what they can do to her (ACTS, chosen in 设置): wave to her, pat her head, poke her,
make a heart at her, hand her a cup of tea. Her body answers at once, and that costs nothing. And she knows of it:
the next time she stops to think she is told, once, what the owner did and what she was doing then. What she does
about it is hers: say something to them, or go on with what she was doing.

The owner may add their own (desktop_pet.py, lively.md, 121): a name, a picture, and words that she is told were
sent to her ("小林在桌面上发来：「早点睡哦」").

What is done close together is told together ("跟你打了个招呼，又拍了拍你的头（2 下）"). It brings her next turn
forward (scheduler.due), at most once in half an hour, and only as the budget allows; asleep or out, she is not
woken or called back, and is told when she next thinks.
"""

from __future__ import annotations

import json
import time

from .db import Database
from .house import House
from .house_now import ago

KEY = "pokes"  # in the home table: {member id: {first, last, n, acts, words, doing, asleep, out, told, brought}}
# What the owner can do to her: what the button says, its picture until the owner gives it one, and what she is told.
ACTS = {
    "wave": {"label": "打招呼", "emoji": "👋", "did": "跟你打了个招呼"},
    "pat": {"label": "拍拍头", "emoji": "✋", "did": "拍了拍你的头"},
    "poke": {"label": "戳一戳", "emoji": "👉", "did": "戳了戳你"},
    "heart": {"label": "比个心", "emoji": "💗", "did": "朝你比了个心"},
    "tea": {"label": "递杯热茶", "emoji": "🍵", "did": "给你递了杯热茶（桌面上的，是份心意）"},
}
SENT = "发来：「{words}」"  # one of the owner's own
SHOWN = ("wave", "pat", "poke")  # shown when she is clicked, until the owner chooses others in 设置
TOGETHER = 10 * 60  # seconds: what is done this close to the last is told together
SOONER_EVERY = 30 * 60  # seconds: it brings her turn forward no more often than this
FORGOTTEN = 2 * 86400  # older than this when she next thinks, it is no longer worth telling
IN_CHAT = 30 * 60  # seen in the chat for this long after (lively.md, 128)
WHY = "{owner}在桌面上{did}"


def _all(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        got = json.loads(row["value"]) if row else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _save(db: Database, pokes: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(pokes, ensure_ascii=False)),
    )


def _acts(p: dict) -> dict[str, int]:
    """What was done, in the order it was first done: {act: times}. One kept before there were kinds was pokes."""
    acts = p.get("acts")
    if isinstance(acts, dict) and acts:
        return {a: int(n) for a, n in acts.items() if a in ACTS or a in (p.get("words") or {})}
    return {"poke": int(p.get("n") or 1)}


def _did(p: dict, act: str) -> str:
    words = (p.get("words") or {}).get(act)
    return SENT.format(words=words) if words else ACTS[act]["did"]


def poke(
    db: Database, house: House, member_id: str, now: float | None = None, act: str = "poke", words: str = ""
) -> dict:
    """The owner did ``act`` to her: one of ACTS, or one of their own that sends ``words``. Returns it as it stands:
    {first, last, n, acts, ...}."""
    if act not in ACTS and not words:
        raise ValueError(act)
    now = time.time() if now is None else now
    pokes = _all(db)
    was = pokes.get(member_id) or {}
    if was and not was.get("told") and now - float(was.get("last") or 0) < TOGETHER:
        said = {**(was.get("words") or {}), **({act: words} if words else {})}
        was["words"] = said
        acts = _acts(was)
        acts[act] = acts.get(act, 0) + 1
        was.update(last=now, n=int(was.get("n") or 1) + 1, acts=acts)
    else:
        w = house.where.get(member_id) or {}
        was = {
            "first": now,
            "last": now,
            "n": 1,
            "acts": {act: 1},
            "words": {act: words} if words else {},
            "doing": str(w.get("doing") or "")[:40],
            "asleep": w.get("why") == "sleep" or w.get("pose") == "lie",
            "out": w.get("pose") == "out",
            "told": False,
            "brought": was.get("brought", 0),
        }
    pokes[member_id] = was
    _save(db, pokes)
    return was


def turn(db: Database, member_id: str, owner_name: str, now: float | None = None) -> str | None:
    """Why it is her turn now, if something done to her she has not been told of may bring it forward."""
    now = time.time() if now is None else now
    p = _all(db).get(member_id)
    if not p or p.get("told") or now - float(p.get("last") or 0) > FORGOTTEN:
        return None
    if now - float(p.get("brought") or 0) < SOONER_EVERY:
        return None
    return WHY.format(owner=owner_name, did=_did(p, next(iter(_acts(p)))))


def _all_did(p: dict) -> str:
    return "，又".join(_did(p, a) + (f"（{n} 下）" if n > 1 else "") for a, n in _acts(p).items())


def lately(db: Database, member_id: str, owner_name: str, now: float | None = None) -> list[str]:
    """For her in the chat (lively.md, 128): what the owner did to her on the desktop a little while ago. She is told
    of it once as she stops to think; talking, she saw only what she said back ("小林，拍到了", her pat felt), and
    asked what she had been up to, made a photo of it."""
    now = time.time() if now is None else now
    p = _all(db).get(member_id)
    if not p or now - float(p.get("last") or 0) > IN_CHAT:
        return []
    return [f"- {owner_name}{ago(now - float(p.get('last') or now))}在桌面上{_all_did(p)}（对小小的你）"]


def told(db: Database, member_id: str, owner_name: str, now: float | None = None) -> list[str]:
    """For her as she stops to think: what was done to her that she has not been told of, once."""
    now = time.time() if now is None else now
    pokes = _all(db)
    p = pokes.get(member_id)
    if not p or p.get("told"):
        return []
    p["told"] = True
    p["brought"] = now
    _save(db, pokes)
    if now - float(p.get("last") or 0) > FORGOTTEN:
        return []
    did = _all_did(p)
    when = ago(now - float(p.get("first") or now))
    if p.get("asleep"):
        then = f"你睡着的时候，{owner_name}{when}在桌面上{did}。"
    elif p.get("out"):
        then = f"你不在家的时候，{owner_name}{when}在桌面上{did}。"
    else:
        doing = f"你那会儿正{p['doing']}。" if p.get("doing") else ""
        then = f"{owner_name}{when}在桌面上{did}。{doing}"
    return [
        f"[{owner_name}在桌面上找你]（{owner_name}的电脑桌面上有个小小的你，跟着你在家里的样子动）",
        f"- {then}想回应就回应，比如在群里跟{owner_name}说句话；不想也可以接着做你的事。",
    ]

"""How she looks in the house, as she has seen it herself (lively.md, 47).

All they knew of how they looked was a line the owner wrote on their cards (「你的外形：金发双马尾……」). The models
the owner gives them had nothing to do with that line, and nobody told them when a model changed. One of them, in
the small figures of a picture of a whole room, saw herself with dark brown hair, then white and long, then pale and
in two tails, all in a day; another took what she described for her own model. Shown a room with several people in
it, she was told who was there, and not which figure was who.

So she looks at herself. When the model she wears is not the one she last saw herself in (the owner changed it, or
she has never looked), one of her plain turns goes to it: a close picture of her from the front, and she writes
down what she looks like, in her own words. That is kept here and said back to her wherever it helps: on her card,
beside the owner's line, which stays as he wrote it; and with every picture, each figure in it by whose it is and
what she looks like. Words written of a model she no longer wears are not said to anyone.
"""

from __future__ import annotations

import json

from . import figures, members, photos
from .db import Database

WORD = "mirror"  # the scheduler's word for the turn (life.do); recorded as a look
CHANGED = "换了个样子，还没看过"  # what made it her turn, as the page shows it
FIRST = "还没看过自己在小窝里的样子"
AGAIN = 3 * 3600  # seconds before a look that got no picture is tried again
PLAIN = "plain"  # no model of her own: the simple figure in her colour
LENGTH = 90  # characters of what she wrote kept


def _key(member_id: str) -> str:
    return f"looks:{member_id}"


def kept(db: Database, member_id: str) -> dict:
    """What she has of it: ``text`` (her words), ``version`` (the model she saw), ``at``; ``tried``/``tried_at``,
    the model a look was last tried for. Empty: she has never looked."""
    row = db.one("SELECT value FROM home WHERE key = ?", (_key(member_id),))
    try:
        found = json.loads(row["value"]) if row else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _keep(db: Database, member_id: str, state: dict) -> None:
    db.execute(
        "INSERT OR REPLACE INTO home (key, value) VALUES (?, ?)",
        (_key(member_id), json.dumps(state, ensure_ascii=False)),
    )


def wearing(db: Database, member: dict) -> str:
    """The model she wears now, as something that changes when it does (the simple figure: by her colour)."""
    return figures.member_version(db.path.parent, member["id"]) or f"{PLAIN}:{member.get('color') or ''}"


def current(db: Database, member: dict) -> str:
    """How she looks now, in her own words; '' when she has not looked, or looked at a model she no longer wears."""
    state = kept(db, member["id"])
    return str(state.get("text") or "") if state.get("version") == wearing(db, member) else ""


def due(db: Database, member: dict, now: float) -> dict | None:
    """What her plain turn becomes when she wears a model she has not seen herself in, or None. Only in a home
    whose camera is set up: with no picture there is nothing to look at."""
    if not (db.path.parent / photos.FILE).is_file():
        return None
    state, worn = kept(db, member["id"]), wearing(db, member)
    if state.get("version") == worn:
        return None
    if state.get("tried") == worn and now - float(state.get("tried_at") or 0) < AGAIN:
        return None  # a look that got no picture: not asked again at once
    return {"word": WORD, "trigger": CHANGED if state.get("text") else FIRST}


def tried(db: Database, member: dict, now: float) -> str:
    """A look is being taken: remembered whatever comes of it. Returns the model it is of."""
    worn = wearing(db, member)
    _keep(db, member["id"], {**kept(db, member["id"]), "tried": worn, "tried_at": now})
    return worn


def saw(db: Database, member_id: str, text: str, version: str, now: float) -> str:
    """She saw herself in this model and wrote this down. Returns what was kept."""
    text = " ".join(str(text or "").split())[:LENGTH]
    if text:
        _keep(db, member_id, {"text": text, "version": version, "at": now, "tried": version, "tried_at": now})
    return text


SHOWN = "looks:shown"  # in the home table: the pictures of how one of them looks sent to the chat (lively.md, 99)
SHOWN_KEPT = 300


def shown(db: Database) -> list[dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (SHOWN,))
    try:
        found = json.loads(row["value"]) if row else []
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def show(db: Database, file: str, by: str, of: str, noticed: str, now: float, name: str = "", look: str = "") -> None:
    """She sent the picture of how one of them looks to the chat: kept, so those who read the chat in words are
    told what it is. ``name``, ``look``: one of the cats (lively.md, 103), by its name and how it looks."""
    one = {"file": file, "by": by, "of": of, "noticed": noticed, "at": now}
    if name:
        one.update(name=name, look=look)
    kept = [*shown(db), one][-SHOWN_KEPT:]
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (SHOWN, json.dumps(kept, ensure_ascii=False)),
    )


def picture_words(db: Database, file: str) -> str:
    """What such a picture in the chat is, for those who read it: whose, how it was taken, what she wrote of how
    she looks, what the one who sent it saw. '' when it is not one of them."""
    found = next((s for s in reversed(shown(db)) if s["file"] == file), None)
    if found is None:
        return ""
    names = {m["id"]: m for m in members.all_(db)}
    by, of = names.get(found["by"]), names.get(found["of"])
    who = by["name"] if by else "家里人"
    if found.get("name"):  # one of the cats
        said = f"附图：{who}发的{found['name']}的样子，家里单独给它拍的，素色的底"
        said += f"；它的样子：{found['look']}" if found.get("look") else ""
        return said + (f"；{who}看了说：{found['noticed']}" if found.get("noticed") else "")
    whose = (of["name"] if of else "家里人") if found["of"] != found["by"] else f"{who}自己"
    said = f"附图：{who}发的{whose}在小窝里的样子，家里拍的正面全身，素色的底，只有她一个人"
    look = current(db, of) if of else ""
    if look:
        said += f"；她自己写下的样子：{look}"
    if found.get("noticed"):
        said += f"；{who}看了说：{found['noticed']}"
    return said


def named(db: Database, member: dict, others: list[dict]) -> list[str]:
    """For what she is told of the home now: how she looks, and how each of the others does, as each saw herself.
    In the chat nobody has a picture, and one could say 「那应该是我的模型」 of another's hair."""
    mine = current(db, member)
    theirs = [f"{m['name']}：{w}" for m in others if m["id"] != member["id"] and (w := current(db, m))]
    if not mine and not theirs:
        return []
    lines = ["[大家在小窝里的样子]（各人自己看到、自己写下的；图里认人就靠这个）"]
    if mine:
        lines.append(f"- 你：{mine}")
    return lines + [f"- {line}" for line in theirs]

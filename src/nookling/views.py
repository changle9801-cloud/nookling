"""What she thinks of things, in her own words (lively.md, 69).

Asked, they answered (25 of 26 questions one put to another in three days); put to them, they agreed (the one
change ever put to the others got three 「行」); the leave to say no stood in every prompt and went unused. Nothing
of her own stood behind a no: what she read and talked over left a memory that she had, not a view that she held.

So a view is kept where she gives one herself: after reading, in her own answer; in the chat and in private talks,
as the one tidying up found it, copied letter for letter from her own lines (anything else is not kept). Said
once it is only something she said; said again on another occasion it is hers, and from then on she is told it as
hers whenever she talks or thinks. She may turn one round, and let one go when she looks back at herself. Nothing
here makes her disagree: she is only reminded of what she has said she thinks.
"""

from __future__ import annotations

import json
import re

from .db import Database

ABOUT = 16  # characters of what it is about
TEXT = 80  # characters of what she thinks
QUOTE_LEAST = 6  # characters a view copied out of the chat must have: shorter is a nod, not a view
GAP = 2 * 3600  # seconds: saying it again within this, or from the same talk, is the same occasion
HELD_MOST = 12  # views of hers at once; past this the one longest unsaid is let go
SHOWN = 8  # views of hers shown where she may say one again
OFTEN = 3  # at most this many times kept per view
LET_GO = "很久没再说起，放下了"

BLOCK = """\
[你自己的看法]（你不止一回说过、到现在还这么觉得的。是你自己的，不是谁替你定的）
{lines}
[/你自己的看法]
聊到、碰到这些，就照你的看法说。别人和你想的不一样很平常，不用为了和气改口，也不用硬顶；真被说动了，就说被说动了。"""

ASK = (
    '\n这回有没有你自己的看法：觉得谁做得对不对、写得好不好、信不信、换你会怎样。有就在 JSON 里多写 "view"'
    '（一句你自己的话）和 "about"（关于什么，几个字）；没有就不写，不用硬想，也不用跟谁一样。'
)
EARLIER = (
    '\n你之前说过的看法：\n{lines}\n这回的跟其中哪条是一个意思，多写 "again": 编号；'
    '正好改了主意、跟哪条反过来了，多写 "turned": 编号。'
)


def _bare(text: str) -> str:
    return re.sub(r"\s+", "", text or "").strip("「」『』\"'“”‘’")


def _words(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def _id(value) -> int | None:
    try:
        n = int(str(value).strip().lstrip("#"))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def get(db: Database, member_id: str, view_id) -> dict | None:
    """One of hers that still stands."""
    vid = _id(view_id)
    if vid is None:
        return None
    return db.one("SELECT * FROM views WHERE id = ? AND member = ? AND status != 'dropped'", (vid, member_id))


def held(db: Database, member_id: str) -> list[dict]:
    """Hers: said on two occasions or more, and not let go. Latest said first."""
    return db.all("SELECT * FROM views WHERE member = ? AND status = 'held' ORDER BY last DESC", (member_id,))


def standing(db: Database, member_id: str, most: int = SHOWN) -> list[dict]:
    """What she has said she thinks and has not let go, hers first, then the latest said once."""
    return db.all(
        "SELECT * FROM views WHERE member = ? AND status != 'dropped' ORDER BY status = 'held' DESC, last DESC LIMIT ?",
        (member_id, most),
    )


def line(v: dict) -> str:
    return f"#{v['id']} 关于{v['about']}：{v['text']}" + ("" if v["status"] == "held" else "（说过一回）")


# ---- what she says ----


def said(db: Database, member_id: str, text, about, source: str, now: float, *, same=None, turned=None) -> dict | None:
    """She said what she thinks of something. ``same``: one of hers it says again; ``turned``: one of hers it
    turns round. Returns the view as it now stands, or None when there was nothing to keep."""
    text, about = _words(text, TEXT), _words(about, ABOUT).strip("《》「」")
    if len(_bare(text)) < 2:
        return None
    about = about or "这件事"
    was = get(db, member_id, turned)
    again = get(db, member_id, same) if was is None else None
    if again is None and was is None:  # word for word what she said before is the same view, named or not
        again = next((v for v in standing(db, member_id, 200) if _bare(v["text"]) == _bare(text)), None)
    if again is not None:
        return _again(db, again, text, source, now)
    cur = db.execute(
        "INSERT INTO views (member, about, text, first, last, was, times) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            member_id,
            about,
            text,
            now,
            now,
            was["id"] if was else None,
            json.dumps([{"at": now, "source": source, "words": text}], ensure_ascii=False),
        ),
    )
    new = db.one("SELECT * FROM views WHERE id = ?", (cur.lastrowid,))
    if was is not None:
        drop(db, member_id, [was["id"]], f"改主意了：{text}")
    return new


def _again(db: Database, v: dict, text: str, source: str, now: float) -> dict:
    times = json.loads(v["times"] or "[]")
    if any(t.get("source") == source for t in times) or now - v["last"] < GAP:
        return v  # the same occasion: not a second time
    times = [*times, {"at": now, "source": source, "words": text}][-OFTEN:]
    db.execute(
        "UPDATE views SET text = ?, said = said + 1, last = ?, status = 'held', times = ? WHERE id = ?",
        (text, now, json.dumps(times, ensure_ascii=False), v["id"]),
    )
    _room(db, v["member"])
    return db.one("SELECT * FROM views WHERE id = ?", (v["id"],))


def _room(db: Database, member_id: str) -> None:
    """At most HELD_MOST of hers: the one she has gone longest without saying is let go."""
    for v in held(db, member_id)[HELD_MOST:]:
        db.execute("UPDATE views SET status = 'dropped', why = ? WHERE id = ?", (LET_GO, v["id"]))


def drop(db: Database, member_id: str, ids, why: str = "") -> list[str]:
    """She lets these go (or turned them round). Returns what they were about."""
    gone = []
    for vid in ids if isinstance(ids, list) else []:
        v = get(db, member_id, vid)
        if v is not None:
            db.execute("UPDATE views SET status = 'dropped', why = ? WHERE id = ?", (_words(why, TEXT * 2), v["id"]))
            gone.append(v["about"])
    return gone


# ---- asked where she speaks for herself ----


def ask(db: Database, member_id: str) -> str:
    """Added to what she is asked after reading: a view, if she has one, and what she has said before."""
    earlier = standing(db, member_id)
    return ASK + (EARLIER.format(lines="\n".join(line(v) for v in earlier)) if earlier else "")


def take(db: Database, member_id: str, got: dict, source: str, now: float, about: str = "") -> dict | None:
    """Her answer, when it gave a view of her own."""
    if not isinstance(got, dict):
        return None
    return said(
        db, member_id, got.get("view"), got.get("about") or about, source, now,
        same=got.get("again"), turned=got.get("turned"),
    )  # fmt: skip


def copied(db: Database, member_id: str, item: dict, hers: list[str], source: str, now: float) -> dict | None:
    """A view the one tidying up found in what she said: kept only when it was copied from her own lines."""
    quote = _words(item.get("quote"), TEXT)
    bare = _bare(quote)
    if len(bare) < QUOTE_LEAST or not any(bare in _bare(h) for h in hers):
        return None
    return said(db, member_id, quote, item.get("about"), source, now, same=item.get("same"), turned=item.get("turned"))


# ---- told to her ----


def block(db: Database, member_id: str) -> str:
    """Hers, as she is told them whenever she talks or thinks; '' while she has none."""
    mine = held(db, member_id)
    return BLOCK.format(lines="\n".join(f"- 关于{v['about']}：{v['text']}" for v in mine)) if mine else ""


def looking_back(db: Database, member_id: str) -> list[str]:
    """When she looks back at herself: what she has said she thinks, to keep or let go."""
    mine = standing(db, member_id, HELD_MOST + SHOWN)
    return [line(v) for v in mine]


def view(db: Database, member_id: str) -> dict:
    """For the family page."""

    def out(v: dict) -> dict:
        return {k: v[k] for k in ("id", "about", "text", "said", "first", "last", "status", "why")}

    return {
        "held": [out(v) for v in held(db, member_id)],
        "once": [out(v) for v in db.all(
            "SELECT * FROM views WHERE member = ? AND status = 'once' ORDER BY last DESC LIMIT 20", (member_id,))],
        "dropped": [out(v) for v in db.all(
            "SELECT * FROM views WHERE member = ? AND status = 'dropped' ORDER BY id DESC LIMIT 10", (member_id,))],
    }  # fmt: skip

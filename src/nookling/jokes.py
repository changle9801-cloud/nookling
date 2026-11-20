"""梗 (lively.md, 101): the funny moments of one another they want to keep, to tease each other with later.

Friends tease each other with what the other once got wrong: the one who said her hands were not tired and a
minute later that they ached from petting, the one who took the cat for two cats with one name. They had such
moments, a dozen in two days, and each was gone from the chat an hour later: there was nothing to tease with.

In the chat she may keep one, at the end of what she says, where nobody sees it: [梗:谁|什么事]. For a few days
everyone else is shown it with whoever kept it, as something she may tease her with; or not. Nothing is said of
one to the one it is about (she knows what she did), and nothing makes anyone use them.
"""

from __future__ import annotations

import json
import re

from .db import Database

KEY = "jokes"  # in the home table: [{by, about, text, at}], newest last
KEPT_FOR = 7 * 86400.0  # seconds one is shown for
SHOWN = 6  # shown to her at most, newest first
KEPT = 200  # kept at most
TEXT_MOST = 40  # characters of one
PER_DAY = 4  # kept by one of them in a day, at most: what is funny is a moment, not every line
MARK = re.compile(r"\[梗[:：]\s*([^\]|｜\n]{1,12}?)\s*[|｜]\s*([^\]\n]{1,80}?)\s*\]")


def take(text: str) -> tuple[str, list[tuple[str, str]]]:
    """[梗:谁|什么事] out of what she says: what the chat sees, and the moments she keeps (whose, what)."""
    found = [(who.strip(), what.strip()) for who, what in MARK.findall(text) if who.strip() and what.strip()]
    return MARK.sub("", text).strip(), found


def _read(db: Database) -> list[dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        found = json.loads(row["value"]) if row else []
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _write(db: Database, kept: list[dict]) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(kept[-KEPT:], ensure_ascii=False)),
    )


def keep(db: Database, by: str, who: str, what: str, family: list[dict], now: float) -> dict | None:
    """She keeps a funny moment of one of the family's. None, and nothing kept: nobody by that name (nor herself:
    one laughs at oneself without keeping score), nothing said, or the same again, or enough of hers today."""
    what = " ".join(str(what or "").split())[:TEXT_MOST]
    about = next((m for m in family if who and (m["name"] == who or who in m["name"] or m["name"] in who)), None)
    if not what or about is None or about["id"] == by:
        return None
    kept = _read(db)
    if any(j["about"] == about["id"] and (what in j["text"] or j["text"] in what) for j in kept):
        return None
    if sum(1 for j in kept if j["by"] == by and now - j["at"] < 86400) >= PER_DAY:
        return None
    one = {"by": by, "about": about["id"], "text": what, "at": now}
    _write(db, [*kept, one])
    return one


def lines(db: Database, member: dict, family: list[dict], now: float) -> list[str]:
    """For her, with what she knows of the home now: the moments the others kept of one another (not of her)."""
    names = {m["id"]: m["name"] for m in family}
    mine = [
        j for j in reversed(_read(db))
        if now - j["at"] < KEPT_FOR and j["about"] != member["id"] and j["about"] in names
    ][:SHOWN]  # fmt: skip
    if not mine:
        return []
    said = []
    for j in mine:
        by = "" if j["by"] == member["id"] else f"（{names.get(j['by'], '家里人')}记的）"
        said.append(f"- {names[j['about']]}：{j['text']}{by}")
    return ["[这几天的梗]（家里人出过的糗，想拿来逗她就逗，不逗也行；她不乐意就算了）", *said]

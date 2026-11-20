"""The family: each member's identity and role card, and which connection she runs on.

Who she is lives here and nowhere else, so pointing her at another connection or model changes how she thinks,
never who she is: her id, name, card and (later) memories stay put.
"""

from __future__ import annotations

import json
import re
import secrets
import time

from . import connections
from .db import Database

# Text fields and their longest length; the names match the old role cards so they import as they are.
TEXT = {
    "name": 20,
    "owner_calls": 20,
    "calls_owner": 20,
    "tagline": 120,
    "persona": 4000,
    "style": 2000,
    "relationships": 2000,
    "examples": 2000,
    "interests": 500,
    "appearance": 1000,
    "model": connections.MODEL_MAX,
}
LABELS = {
    "name": "名字",
    "owner_calls": "你叫她",
    "calls_owner": "她叫你",
    "tagline": "一句话介绍",
    "persona": "身份和性格",
    "style": "说话风格",
    "relationships": "关系",
    "examples": "说话的样子",
    "interests": "兴趣",
    "appearance": "外形",
    "model": "模型",
}
ACTIVITY = ("low", "normal", "high")
ALIASES_MAX = 8
SLEEP = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)\s*[-–~到]\s*([01]?\d|2[0-3]):([0-5]\d)$")


class BadMember(Exception):
    """A member that cannot be saved as given; the message is for the owner."""


def check(db: Database, body: dict) -> dict:
    out = {}
    for key, limit in TEXT.items():
        value = str(body.get(key) or "").strip()
        if len(value) > limit:
            raise BadMember(f"「{LABELS[key]}」最多 {limit} 个字")
        out[key] = value
    if not out["name"]:
        raise BadMember("要给她起个名字")
    aliases = body.get("aliases") or []
    if isinstance(aliases, str):
        aliases = re.split(r"[,，、\s]+", aliases)
    aliases = [a.strip() for a in aliases if str(a or "").strip()]
    if len(aliases) > ALIASES_MAX or any(len(a) > 20 for a in aliases):
        raise BadMember(f"别名最多 {ALIASES_MAX} 个，每个不超过 20 个字")
    out["aliases"] = json.dumps(list(dict.fromkeys(aliases)), ensure_ascii=False)
    color = str(body.get("color") or "#d9822b").lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", color):
        raise BadMember("颜色要是 #rrggbb 的样子")
    out["color"] = color
    activity = body.get("activity") or "normal"
    if activity not in ACTIVITY:
        raise BadMember("活跃程度只能是 low、normal、high")
    out["activity"] = activity
    cid = body.get("connection_id")
    if cid in (None, ""):
        out["connection_id"] = None
    else:
        try:
            cid = int(cid)
        except (TypeError, ValueError):
            raise BadMember("没有这个连接") from None
        if connections.get(db, cid) is None:
            raise BadMember("没有这个连接")
        out["connection_id"] = cid
    out["at_home"] = 0 if body.get("at_home") is False else 1
    sleep = str(body.get("sleep") or "").strip()
    match = SLEEP.match(sleep)
    if sleep and not match:
        raise BadMember("睡觉时间要写成 23:00-07:00 这样")
    out["sleep"] = f"{int(match[1]):02d}:{match[2]}-{int(match[3]):02d}:{match[4]}" if match else ""
    return out


def sleep_span(member: dict) -> tuple[int, int] | None:
    """Her sleep time as minutes after midnight (from, to), or None."""
    match = SLEEP.match(member.get("sleep") or "")
    if not match:
        return None
    return int(match[1]) * 60 + int(match[2]), int(match[3]) * 60 + int(match[4])


def asleep(member: dict, minute: int) -> bool:
    """Whether she is asleep at this minute of the (owner's) day."""
    span = sleep_span(member)
    if span is None or span[0] == span[1]:
        return False
    start, end = span
    return start <= minute < end if start < end else minute >= start or minute < end


def view(row: dict, db: Database) -> dict:
    shown = {**row, "aliases": json.loads(row["aliases"]), "at_home": bool(row["at_home"])}
    conn = connections.get(db, row["connection_id"]) if row["connection_id"] is not None else None
    shown["connection"] = conn["name"] if conn else None
    shown["runs_on"] = (row["model"] or conn["model"]) if conn else None
    return shown


def all_(db: Database) -> list[dict]:
    return db.all("SELECT * FROM members ORDER BY position, created_at")


def get(db: Database, mid: str) -> dict | None:
    return db.one("SELECT * FROM members WHERE id = ?", (mid,))


def _unique_name(db: Database, name: str, mid: str | None = None) -> None:
    if db.one("SELECT 1 FROM members WHERE name = ? AND id IS NOT ?", (name, mid)):
        raise BadMember(f"家里已经有一位「{name}」了")


def add(db: Database, body: dict) -> dict:
    fields = check(db, body)
    _unique_name(db, fields["name"])
    mid = "m-" + secrets.token_hex(3)
    while get(db, mid):
        mid = "m-" + secrets.token_hex(3)
    last = db.one("SELECT max(position) AS p FROM members")["p"]
    fields |= {"id": mid, "position": (last or 0) + 1, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    names = ", ".join(fields)
    marks = ", ".join(f":{k}" for k in fields)
    db.execute(f"INSERT INTO members ({names}) VALUES ({marks})", fields)
    return get(db, mid)


def change(db: Database, mid: str, body: dict) -> dict:
    if get(db, mid) is None:
        raise BadMember("没有这位家人")
    fields = check(db, body)
    _unique_name(db, fields["name"], mid)
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    db.execute(f"UPDATE members SET {sets} WHERE id = :id", {**fields, "id": mid})
    return get(db, mid)


def remove(db: Database, mid: str) -> None:
    """Her calls stay in the ledger under her id."""
    db.execute("DELETE FROM members WHERE id = ?", (mid,))


def runs_on(db: Database, member: dict) -> dict:
    """The connection she thinks with, her own model choice applied."""
    conn = connections.get(db, member["connection_id"]) if member["connection_id"] is not None else None
    if conn is None:
        raise BadMember(f"{member['name']}还没有模型连接：在「改」里给她选一个")
    return {**conn, "model": member["model"] or conn["model"]}

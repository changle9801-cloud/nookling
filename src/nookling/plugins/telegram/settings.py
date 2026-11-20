"""The bridge's settings, kept in the database: the bots' tokens (never shown whole), whose messages count as
the owner's, the group, and who looks at pictures."""

from __future__ import annotations

import json
import re

from ... import members
from ...db import Database

KEY = "plugin:telegram"
TOKEN = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


def load(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    saved = json.loads(row["value"]) if row else {}
    return {
        "controller": saved.get("controller", ""),  # the bot that listens in the group
        "bots": dict(saved.get("bots") or {}),  # member id -> the token of the bot she speaks with
        "owners": list(saved.get("owners") or []),  # Telegram user ids whose messages are the owner's
        "chat": saved.get("chat"),  # the group; None until the owner first speaks in one
        "look": saved.get("look", ""),  # member id who looks at pictures; "" the first who can; "off"
    }


def save(db: Database, s: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(s)),
    )


def hint(token: str) -> str:
    return f"…{token[-4:]}" if token else ""


def problems(s: dict) -> list[str]:
    out = []
    if not s["controller"]:
        out.append("还没填总控 bot 的 token")
    if not s["owners"]:
        out.append("还没填你的 Telegram 用户 id（私聊总控 bot 随便说一句，它会告诉你）")
    return out


def view(db: Database) -> dict:
    s = load(db)
    family = members.all_(db)
    return {
        "controller": hint(s["controller"]),
        "bots": [{"id": m["id"], "name": m["name"], "token": hint(s["bots"].get(m["id"], ""))} for m in family],
        "owners": s["owners"],
        "chat": s["chat"],
        "look": s["look"],
        "problems": problems(s),
    }


def _token(value) -> str:
    token = str(value or "").strip()
    if not TOKEN.fullmatch(token):
        raise ValueError("bot token 的样子不对：应该像 123456789:AA… 这样，从 @BotFather 那里拿")
    return token


def change(db: Database, body: dict) -> dict:
    """Empty tokens leave the saved ones as they are; ``clear`` (a list of "controller" or member ids) removes."""
    s = load(db)
    if body.get("controller"):
        s["controller"] = _token(body["controller"])
    for mid, token in (body.get("bots") or {}).items():
        if token:
            if members.get(db, mid) is None:
                raise ValueError("没有这位家人")
            s["bots"][mid] = _token(token)
    for what in body.get("clear") or []:
        if what == "controller":
            s["controller"] = ""
        else:
            s["bots"].pop(what, None)
    if "owners" in body:
        raw = body["owners"]
        parts = raw if isinstance(raw, list) else re.split(r"[\s,，、]+", str(raw or ""))
        try:
            s["owners"] = [int(p) for p in parts if str(p).strip()]
        except ValueError:
            raise ValueError("Telegram 用户 id 是一串数字") from None
    if "chat" in body:
        chat = str(body["chat"] or "").strip()
        if chat and not re.fullmatch(r"-?\d+", chat):
            raise ValueError("群 id 是一串数字（群的一般以 -100 开头）")
        s["chat"] = int(chat) if chat else None
    if "look" in body:
        look = str(body["look"] or "")
        if look not in ("", "off") and members.get(db, look) is None:
            raise ValueError("没有这位家人")
        s["look"] = look
    save(db, s)
    return view(db)


def set_chat(db: Database, chat: int) -> None:
    s = load(db)
    s["chat"] = chat
    save(db, s)

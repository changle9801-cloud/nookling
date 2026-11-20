"""The family's stickers, memes and kaomoji (from the old project's stickers.py, memes.py, kaomoji.py).

    stickers   pictures a member sends by writing [表情:名字]; each can be given to some members only
    memes      running jokes about the family and the AI world; members add new ones with [梗:内容|链接]
    kaomoji    text faces a member may drop into what she says; each has her own few

The lists are kept in the database, the pictures as ``images/st-<id>.<ext>`` in the data folder (so the
chat shows them like any picture).
"""

from __future__ import annotations

import base64
import json
import random
import re
import time
import uuid
from pathlib import Path

from ... import members
from ...db import Database

KEY = "plugin:stickers"
MAX_BYTES = 10 * 1024 * 1024
KINDS = {  # how Telegram sends each kind of file
    ".webp": "sticker", ".tgs": "sticker", ".webm": "sticker",
    ".gif": "animation", ".mp4": "animation",
    ".png": "photo", ".jpg": "photo", ".jpeg": "photo",
}  # fmt: skip
STICKER_TAG = re.compile(r"\[\s*(?:表情|sticker)\s*[:：]\s*([^\]\n]{1,30}?)\s*\]", re.IGNORECASE)
MEME_TAG = re.compile(r"\[\s*梗\s*[:：]\s*([^\]\n]{2,300}?)\s*\]")
URL = re.compile(r"https?://\S+")
IN_PROMPT = 80  # sticker names at most
MEMES_IN_PROMPT = 20
STARTER = [  # kaomoji for a home that has none yet
    ("(｡•́︿•̀｡)", "委屈"), ("(つд⊂)", "哭唧唧"), ("Σ(っ °Д °;)っ", "被吓到"), ("(・_・;)", "尴尬、无语"),
    ("( ´_ゝ`)", "敷衍"), ("(￣▽￣)", "得意、看戏"), ("(｀・ω・´)", "认真、来劲了"), ("( ˘ω˘ )", "满足、放松"),
    ("(≧▽≦)", "开心"), ("( •̀ ω •́ )✧", "有主意了"), ("(＞﹏＜)", "害羞、着急"), ("(╯°□°）╯︵ ┻━┻", "气炸了"),
]  # fmt: skip
rng = random.Random()


class BadSticker(ValueError):
    pass


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


def load(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    saved = json.loads(row["value"]) if row else {}
    return {
        "stickers": list(saved.get("stickers") or []),
        "memes": list(saved.get("memes") or []),
        "kaomoji": list(saved.get("kaomoji") if "kaomoji" in saved else
                        [{"id": _new_id(), "text": t, "mood": m, "members": [], "enabled": True} for t, m in STARTER]),
        "per_message": int(saved.get("per_message", 1)),
    }  # fmt: skip


def save(db: Database, lib: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(lib, ensure_ascii=False)),
    )


def kind(file: str) -> str:
    return KINDS.get(Path(file).suffix.lower(), "photo")


def allowed(item: dict, member_id: str | None) -> bool:
    return item.get("enabled", True) and (member_id is None or not item.get("members") or member_id in item["members"])


# ---- keeping stickers ----


def add_sticker(
    db: Database, filename: str, data: bytes, label: str, description: str = "", members_=(), tg_id: str = ""
) -> dict:
    ext = Path(filename).suffix.lower()
    if ext not in KINDS:
        raise BadSticker("表情包只能是 webp、tgs、webm、gif、mp4、png、jpg")
    if not data or len(data) > MAX_BYTES:
        raise BadSticker("文件是空的，或者超过 10 MB 了")
    label = " ".join(str(label or "").split())[:30]
    if not label:
        raise BadSticker("给它起个名字（家人们靠名字发它）")
    sticker = {
        "id": _new_id(),
        "file": "",
        "label": label,
        "description": " ".join(str(description or "").split())[:100],
        "enabled": True,
        "members": [m for m in members_ if members.get(db, m)],
        "tg_ids": [tg_id] if tg_id else [],
    }
    sticker["file"] = f"st-{sticker['id']}{ext}"
    folder = db.path.parent / "images"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sticker["file"]).write_bytes(data)
    lib = load(db)
    lib["stickers"].append(sticker)
    save(db, lib)
    return sticker


def find_tg(db: Database, unique_id: str) -> dict | None:
    """A sticker the owner sent over there that is in the library."""
    return next((s for s in load(db)["stickers"] if unique_id and unique_id in s.get("tg_ids", [])), None)


def remember_tg(db: Database, file: str, unique_id: str) -> None:
    """Telegram's id for a sticker once it has been sent there, so it is known when it comes back."""
    lib = load(db)
    for s in lib["stickers"]:
        if s["file"] == file and unique_id not in s["tg_ids"]:
            s["tg_ids"].append(unique_id)
            save(db, lib)


# ---- in the chat ----


def prompt(db: Database, member: dict) -> str:
    lib = load(db)
    parts = []
    names: dict[str, str] = {}
    for s in lib["stickers"]:
        if allowed(s, member["id"]) and s["label"] not in names:
            names[s["label"]] = s["description"]
    if names and lib["per_message"] > 0:
        listed = [f"{n}（{d}）" if d else n for n, d in list(names.items())[:IN_PROMPT]]
        parts.append(
            "表情包：\n"
            "- 你可以偶尔发表情包，写法是 [表情:名字]，名字必须是下面列表里的一个。\n"
            f"- 只在气氛合适时用，大多数消息不需要；一条消息最多 {lib['per_message']} 个。可以只发表情、不写文字。\n"
            f"- 可用的表情：{'、'.join(listed)}"
        )
    faces = [k for k in lib["kaomoji"] if allowed(k, member["id"])][:30]
    if faces:
        parts.append(
            "颜文字：\n"
            "- 你可以偶尔在话里带一个颜文字，像打字时顺手加上的那样；大多数消息不用，一条最多一个，不要连着几条都用。\n"
            "- 你常用的颜文字：" + "、".join(f"{k['text']}（{k['mood']}）" if k["mood"] else k["text"] for k in faces)
        )
    memes = [m for m in lib["memes"] if m.get("enabled", True)][-MEMES_IN_PROMPT:]
    lines = [
        "梗库（网上和群里流传的、关于你们和 AI 圈的梗；只是梗，不一定是真的）：",
        "这些是过去流传的玩笑，不是每次都要用的台词，也不是对谁的固定评价。话题自然相关时才偶尔接一下，别为了玩梗拐弯，玩的时候别把梗点破。",
        *(f"- {m['text']}" for m in memes),
        *([] if memes else ["- （还没有）"]),
        "记梗：群里出现新的、关于家里成员或 AI 圈的梗，可以在回复末尾写 [梗:梗的内容|来源链接] 记进梗库，没有链接就只写内容；群里看不到这个标记。已经有的别重复记。",
    ]
    parts.append("\n".join(lines))
    return "\n\n".join(parts)


def reply(db: Database, member: dict, text: str) -> tuple[str, list[dict]]:
    """Her answer without its [表情:…] and [梗:…] tags; the stickers to post after it."""
    lib = load(db)
    picked: list[dict] = []

    def sticker(m: re.Match) -> str:
        wanted = m.group(1).strip().lower()
        choices = [s for s in lib["stickers"] if allowed(s, member["id"]) and s["label"].lower() == wanted]
        if choices and len(picked) < lib["per_message"]:
            picked.append(rng.choice(choices))
        return " "

    new_memes = []

    def meme(m: re.Match) -> str:
        body, _, link = m.group(1).partition("|")
        url = (URL.search(link) or URL.search(body) or [""])[0]
        body = URL.sub("", body).strip(" |｜")
        if body and all(x["text"] != body for x in lib["memes"] + new_memes):
            new_memes.append(
                {
                    "id": _new_id(),
                    "text": body[:200],
                    "url": url,
                    "added_by": member["id"],
                    "ts": time.time(),
                    "enabled": True,
                }
            )
        return " "

    text = MEME_TAG.sub(meme, STICKER_TAG.sub(sticker, text))
    text = "\n".join(re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.splitlines()).strip()
    if new_memes:
        lib = load(db)
        lib["memes"] += new_memes
        save(db, lib)
    return text, [{"text": f"[表情:{s['label']}]", "image": s["file"]} for s in picked]


# ---- 设置 → 表情包 ----


def view(db: Database) -> dict:
    lib = load(db)
    family = members.all_(db)
    return {**lib, "kinds": {s["id"]: kind(s["file"]) for s in lib["stickers"]},
            "family": [{"id": m["id"], "name": m["name"]} for m in family]}  # fmt: skip


def _members(db: Database, value) -> list[str]:
    return [m for m in (value or []) if members.get(db, m)]


def change(db: Database, body: dict) -> dict:
    """One change at a time: add or change or delete a sticker, a meme or a kaomoji; or how many per message."""
    if "add_sticker" in body:
        new = body["add_sticker"]
        try:
            data = base64.b64decode(str(new.get("data") or ""), validate=True)
        except ValueError:
            raise BadSticker("文件没传好，再试一次") from None
        add_sticker(db, str(new.get("name") or ""), data, new.get("label"), new.get("description"),
                    _members(db, new.get("members")))  # fmt: skip
        return view(db)
    lib = load(db)
    for what in ("sticker", "meme", "kaomoji"):
        plural = "stickers" if what == "sticker" else "memes" if what == "meme" else "kaomoji"
        if f"delete_{what}" in body:
            gone = next((x for x in lib[plural] if x["id"] == body[f"delete_{what}"]), None)
            lib[plural] = [x for x in lib[plural] if x is not gone]
            if gone and what == "sticker":
                (db.path.parent / "images" / gone["file"]).unlink(missing_ok=True)
        if what in body:
            given = body[what]
            item = next((x for x in lib[plural] if x["id"] == given.get("id")), None)
            if item is None:
                if what == "sticker":
                    raise BadSticker("没有这个表情")
                item = {
                    "id": _new_id(),
                    "enabled": True,
                    **({"members": []} if what == "kaomoji" else {"ts": time.time(), "url": "", "added_by": ""}),
                }
                lib[plural].append(item)
            for field, limit in {
                "label": 30,
                "description": 100,
                "text": 200 if what == "meme" else 40,
                "mood": 20,
                "url": 300,
            }.items():
                if field in given:
                    item[field] = " ".join(str(given[field] or "").split())[:limit]
            if "enabled" in given:
                item["enabled"] = bool(given["enabled"])
            if "members" in given:
                item["members"] = _members(db, given["members"])
            if not (item.get("label") or item.get("text")):
                raise BadSticker("名字或内容不能是空的")
    if "per_message" in body:
        lib["per_message"] = max(0, min(3, int(body["per_message"])))
    save(db, lib)
    return view(db)

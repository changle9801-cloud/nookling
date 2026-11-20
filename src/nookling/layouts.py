"""Whole layouts of the house (lively.md, 108): kept under a name and put back, sent as a file and brought in
from one, and back to the house a new home starts with.

The house's own part (house.py) is taking a layout: ``House.layout()`` is the shape as it stands, and
``House.take_layout()`` puts the house in another, one change in 家里的变化 like any other. This module keeps
layouts in the ``layouts`` table, and makes and reads the file:

    a .zip
        layout.json        {"format": "nookling-layout", "version": 1, "name": ..., "rooms", "doors", "floors",
                            "pieces", "kinds"}
        models/<id>.glb    the model of each of the owner's own kinds of furniture standing in it

In a file nothing is anyone's: a bedroom says only that it is the first, second... bedroom (``bedroom``), and the
home that takes it in gives them to its own family in order. Furniture keeps where it stands and how it looks; the
tools on it and who last moved it stay with the home it came from.
"""

from __future__ import annotations

import io
import json
import re
import secrets
import time
import zipfile
from collections.abc import Callable

from .db import Database

FORMAT, VERSION = "nookling-layout", 1
NAME_MAX = 30  # characters in a layout's name
MOST_KEPT = 30  # layouts kept
FILE_MOST = 200 * 1024 * 1024  # bytes in a layout file, at most
MODELS_MOST = 100  # models in one layout file
MODEL_FILE = re.compile(r"models/([0-9a-f]{10})\.glb")
PRIVATE = ("tools", "changed_by", "change_reason")  # of a piece: this home's own, not sent


class BadLayout(ValueError):
    """Why a layout could not be kept, read or taken, in words for the owner."""


def clean_name(text) -> str:
    return " ".join(str(text or "").split())[:NAME_MAX]


# ---- kept in this home ----


def kept(db: Database) -> list[dict]:
    """The layouts kept, newest first: id, name, when, how many rooms and pieces of furniture."""
    return db.all("SELECT id, name, created, rooms, pieces FROM layouts ORDER BY created DESC")


def get(db: Database, lid: str) -> dict | None:
    row = db.one("SELECT id, name, doc, created FROM layouts WHERE id = ?", (lid,))
    return {**row, "doc": json.loads(row["doc"])} if row else None


def keep(db: Database, name: str, doc: dict, now: float | None = None) -> dict:
    name = clean_name(name)
    if not name:
        raise BadLayout("给这套布局起个名字")
    if db.one("SELECT COUNT(*) AS n FROM layouts")["n"] >= MOST_KEPT:
        raise BadLayout(f"最多存 {MOST_KEPT} 套布局，先删掉一套")
    lid = secrets.token_hex(5)
    db.execute(
        "INSERT INTO layouts (id, name, doc, created, rooms, pieces) VALUES (?, ?, ?, ?, ?, ?)",
        (lid, name, json.dumps(doc, ensure_ascii=False), time.time() if now is None else now,
         len(doc.get("rooms") or []), len(doc.get("pieces") or [])),
    )  # fmt: skip
    return next(x for x in kept(db) if x["id"] == lid)


def rename(db: Database, lid: str, name: str) -> dict:
    name = clean_name(name)
    if not name:
        raise BadLayout("名字不能是空的")
    if get(db, lid) is None:
        raise BadLayout("没有这套布局")
    db.execute("UPDATE layouts SET name = ? WHERE id = ?", (name, lid))
    return next(x for x in kept(db) if x["id"] == lid)


def remove(db: Database, lid: str) -> None:
    if get(db, lid) is None:
        raise BadLayout("没有这套布局")
    db.execute("DELETE FROM layouts WHERE id = ?", (lid,))


# ---- sent as a file ----


def for_file(doc: dict, members: list[dict]) -> dict:
    """A layout with nothing in it anyone's: each member's bedroom becomes the first, second... bedroom (by the
    family's order), the pieces in it nobody's, and what is this home's own taken off the furniture."""
    doc = json.loads(json.dumps(doc))
    order = {m["id"]: i for i, m in enumerate(members)}
    slots = sorted((r for r in doc["rooms"] if r.get("owner")), key=lambda r: order.get(r["owner"], len(order)))
    renamed = {}
    for i, room in enumerate(slots):
        room.pop("owner")
        room["bedroom"] = i
        renamed[room["id"]] = f"bedroom-{i + 1}"  # its id said whose it was
        room["id"] = renamed[room["id"]]
        if room.get("auto_name"):
            room["name"] = "卧室"
    for piece in doc["pieces"]:
        piece["room"] = renamed.get(piece["room"], piece["room"])
        piece["owner"] = ""
        for key in PRIVATE:
            piece.pop(key, None)
    return doc


def pack(doc: dict, name: str, model: Callable[[dict], bytes | None]) -> tuple[bytes, list[str]]:
    """The file for a layout (already made ``for_file``). ``model(kind)``: the bytes of one of the owner's own
    kinds of furniture, None when it cannot be had. A kind from the model library goes in as a model of its own,
    so the home taking it in needs no library. Returns the file, and the names of kinds left out (no model)."""
    doc = json.loads(json.dumps(doc))
    out, left, kinds, renamed = io.BytesIO(), [], {}, {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for kid, kind in doc.get("kinds", {}).items():
            data = model(kind)
            if not data:
                left.append(kind.get("name") or kid)
                continue
            file = kind["model"].get("file") if kind["model"].get("kit") == "glb" else ""
            if not re.fullmatch(r"[0-9a-f]{10}\.glb", file or ""):
                file = f"{secrets.token_hex(5)}.glb"
            new = f"own/{file[:-4]}"
            kinds[new] = {**kind, "id": new, "model": {**kind["model"], "kit": "glb", "file": file}}
            kinds[new]["model"].pop("path", None)
            renamed[kid] = new
            z.writestr(f"models/{file}", data)
        doc["kinds"] = kinds
        for piece in doc["pieces"]:
            piece["type"] = renamed.get(piece["type"], piece["type"])
        z.writestr("layout.json", json.dumps({"format": FORMAT, "version": VERSION, "name": clean_name(name), **doc},
                                             ensure_ascii=False, indent=1))  # fmt: skip
    return out.getvalue(), left


def unpack(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """What a layout file holds: the layout (its name in ``name``), and its models by file name. Raises
    BadLayout for anything that is not one of these files, or too big, or with things in it it should not have."""
    if len(data) > FILE_MOST:
        raise BadLayout(f"布局文件太大了（最多 {FILE_MOST // 1024 // 1024} MB）")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise BadLayout("这不是布局文件（要 .zip）") from None
    names = [i.filename for i in infos if not i.is_dir()]
    if "layout.json" not in names:
        raise BadLayout("这不是布局文件：里面没有 layout.json")
    models = [n for n in names if MODEL_FILE.fullmatch(n)]
    if len(models) + 1 != len(names) or len(models) > MODELS_MOST:
        raise BadLayout("布局文件里有不认识的东西")
    if sum(i.file_size for i in infos) > FILE_MOST:
        raise BadLayout("布局文件解开太大了")
    try:
        doc = json.loads(z.read("layout.json").decode("utf-8"))
        files = {n.split("/", 1)[1]: z.read(n) for n in models}
    except (KeyError, ValueError, UnicodeDecodeError, zipfile.BadZipFile, OSError):
        raise BadLayout("布局文件坏了，读不出来") from None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise BadLayout("这不是小窝的布局文件")
    if not isinstance(doc.get("version"), int) or doc["version"] > VERSION:
        raise BadLayout("这个布局文件是更新的版本做的，先更新小窝")
    doc["name"] = clean_name(doc.get("name")) or "带进来的布局"
    return doc, files


def preview(doc: dict, members: list[dict], known: dict[str, dict]) -> dict:
    """What taking a layout would do, before it is taken: rooms, furniture, bedrooms against the family, and the
    furniture this home has no kind for (left out). ``known``: the kinds of furniture this home has."""
    kinds = {**known, **(doc.get("kinds") or {})}
    unknown = sorted({p.get("type", "") for p in doc.get("pieces") or [] if p.get("type") not in kinds})
    beds = sum(1 for r in doc.get("rooms") or [] if r.get("owner") or "bedroom" in r)
    return {
        "name": doc.get("name", ""),
        "rooms": len(doc.get("rooms") or []),
        "pieces": len(doc.get("pieces") or []),
        "bedrooms": beds,
        "members": len(members),
        "unknown": unknown,
        "models": len(doc.get("kinds") or {}),
    }

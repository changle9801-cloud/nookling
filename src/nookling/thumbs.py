"""Pictures of the furniture for the cards in 模型管理 (pages.md, 2).

A browser draws each kind once (the 3D is there already), and sends the picture here; after that every device
uses the one kept. A picture is named after what the kind looks like (its model, shape, size, colour), so a
kind that comes to look different (a new model, another scale) simply has no picture yet, and is drawn again.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

FOLDER = "thumbs"
MAX = 400_000  # bytes: a small picture
PNG = b"\x89PNG\r\n\x1a\n"
KEY = re.compile(r"^[0-9a-f]{16}$")
NOT_LOOKS = ("id", "name", "category", "interactions", "uses", "tools", "placed", "can", "own", "tags")


class BadThumb(ValueError):
    """A picture that cannot be kept; the message is for the owner."""


def key(kind: dict) -> str:
    """What the kind looks like, as a name for its picture."""
    looks = {k: v for k, v in kind.items() if k not in NOT_LOOKS}
    return hashlib.sha1(json.dumps(looks, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def path(data_dir: Path, name: str) -> Path | None:
    """The picture's file, if ``name`` is one ("<key>.png")."""
    stem, dot, ext = name.partition(".")
    if not KEY.match(stem) or (dot and ext != "png"):
        return None
    return data_dir / FOLDER / f"{stem}.png"


def url(data_dir: Path, kind: dict) -> str | None:
    """Where the page finds the kind's picture, while there is one."""
    found = path(data_dir, key(kind))
    return f"/api/thumbs/{found.name}" if found and found.is_file() else None


def keep(data_dir: Path, name: str, body: bytes) -> str:
    """A picture a browser drew: kept, if it is a PNG of a sensible size. Returns its address."""
    found = path(data_dir, name)
    if found is None:
        raise BadThumb("图片的名字不对")
    if not body.startswith(PNG) or len(body) > MAX:
        raise BadThumb("只收不太大的 PNG 图片")
    found.parent.mkdir(exist_ok=True)
    part = found.with_suffix(".part")
    part.write_bytes(body)
    part.replace(found)
    return f"/api/thumbs/{found.name}"

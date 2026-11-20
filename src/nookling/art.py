"""Cover images for the cards in 扩展 (tool-cards.md, 5 and 6): one picture for each tool source and each plugin.

    <data_dir>/art/tool-<id>.png|jpg     uploaded by the owner, shrunk to WIDE px across
    <data_dir>/art/plugin-<name>.png|jpg

Without an upload: the built-in tool sources and plugins have icons drawn for them (web/art/<name>.svg), a
plugin someone else wrote may bring one (``"icon"`` in its nookling.json), and the page draws the name's first
character on a colour of its own for the rest.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

MAX_BYTES = 2 * 1024 * 1024
WIDE = 512
KINDS = ("tool", "plugin")
# web/art/<name>.svg
DRAWN = {
    "tool": ("reader", "browse", "video", "bilibili", "youtube", "xiaoheihe", "phone"),
    "plugin": ("cli", "telegram", "stickers", "spire", "drawing", "vectors", "helpers", "plants", "notebook", "frames",
               "books", "hearth"),  # fmt: skip
}


class BadArt(ValueError):
    """Why a picture was not taken; the message is for the owner."""


def _dir(data_dir: Path) -> Path:
    return data_dir / "art"


def _stored(data_dir: Path, kind: str, name: str) -> Path | None:
    return next((p for p in (_dir(data_dir) / f"{kind}-{name}.{e}" for e in ("png", "jpg")) if p.is_file()), None)


def keep(data_dir: Path, kind: str, name: str, data: bytes) -> None:
    """The owner's picture: checked, shrunk, kept as PNG (if it has see-through parts) or JPEG."""
    if kind not in KINDS:
        raise BadArt("没有这种卡片")
    if len(data) > MAX_BYTES:
        raise BadArt("图片太大了（最多 2 MB）")
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001 - Pillow raises many kinds; any of them means "not a picture we can read"
        raise BadArt("读不出这张图片：要 PNG、JPG 或 WebP") from None
    if img.format not in ("PNG", "JPEG", "WEBP"):
        raise BadArt("只认 PNG、JPG、WebP")
    if img.width > WIDE:
        img = img.resize((WIDE, max(1, round(img.height * WIDE / img.width))), Image.Resampling.LANCZOS)
    clear = img.mode in ("RGBA", "LA", "P") and "A" in img.convert("RGBA").getbands()
    forget(data_dir, kind, name)
    _dir(data_dir).mkdir(parents=True, exist_ok=True)
    out = _dir(data_dir) / f"{kind}-{name}.{'png' if clear else 'jpg'}"
    if clear:
        img.convert("RGBA").save(out, "PNG", optimize=True)
    else:
        img.convert("RGB").save(out, "JPEG", quality=88)


def forget(data_dir: Path, kind: str, name: str) -> None:
    for e in ("png", "jpg"):
        (_dir(data_dir) / f"{kind}-{name}.{e}").unlink(missing_ok=True)


def brought(data_dir: Path, name: str) -> Path | None:
    """The icon a plugin someone else wrote brings: ``"icon"`` in its nookling.json, a file beside it."""
    for d in (data_dir / "extensions").glob("*/nookling.json"):
        try:
            meta = json.loads(d.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if str(meta.get("name") or d.parent.name).lower().replace("-", "_") == name and meta.get("icon"):
            icon = (d.parent / str(meta["icon"])).resolve()
            if (
                icon.is_file()
                and d.parent.resolve() in icon.parents
                and icon.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")  # no SVG: it could carry a script
            ):
                return icon
    return None


def file(data_dir: Path, kind: str, name: str) -> Path | None:
    """The picture to send for a card: the owner's, else what a plugin brought."""
    return _stored(data_dir, kind, name) or (brought(data_dir, name) if kind == "plugin" else None)


def url(data_dir: Path, kind: str, name: str) -> str | None:
    """Where the page finds a card's picture, or None for the drawn letter."""
    found = file(data_dir, kind, name)
    if found is not None:
        return f"/api/art/{kind}/{name}?v={found.stat().st_mtime_ns}"
    if name in DRAWN.get(kind, ()):
        return f"/static/art/{name}.svg"
    return None

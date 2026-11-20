"""Opening and closing the small one on the desktop from the home (lively.md, 119).

The desktop shell (desktop/, an Electron app) used to be started by hand: ``npm start`` in its folder. Now 设置 has a
switch for it. On, the home starts the shell on the computer the home runs on, signed in already (a session of its
own, handed over in its environment, never on its command line). Off, the home tells the page in it to close
(Hub.tell_quiet): one started by hand closes too. The switch is kept: a home that starts with it on calls her up
again. Whether she is there is whether a page on the desktop is following the home (/api/ws?pet=1).

What can be done to her when she is clicked is set here too (lively.md, 121): the home's own (pokes.ACTS), each
with a name and an icon the owner may change, and the owner's own, each a name, an icon and some words that she is
told were sent to her. Icons are small pictures kept in the data folder (pet-icons/), never in the repository.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import secrets
import subprocess
from pathlib import Path

from PIL import Image

from . import pokes
from .db import Database

# in the home table: {"on", "member", "acts": [ids shown when she is clicked], "looks": {home's own id: {label, icon}},
# "custom": [{id, label, text, icon}]}
KEY = "desktop_pet"
ICONS = "pet-icons"  # in the data folder
ICON_BYTES = 256 * 1024
ICON_KINDS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}
ICON_NAME = re.compile(r"^[0-9a-f]{12}\.(png|jpg|gif|webp)$")
LABEL, WORDS, CUSTOM_MOST = 12, 200, 12  # characters of a name and of the words; how many of the owner's own
CUSTOM_EMOJI = "💬"
SHELL = Path(__file__).resolve().parents[2] / "desktop"  # beside the code, where it was installed
COOKIE_ENV = "NOOKLING_PET_COOKIE"  # name=value of the session the shell starts signed in with
log = logging.getLogger(__name__)


class PetError(RuntimeError):
    pass


def shell() -> Path | None:
    """The shell's program, if it was installed here (npm install in desktop/); else None."""
    package = SHELL / "node_modules" / "electron"
    try:
        exe = package / "dist" / (package / "path.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return exe if exe.is_file() else None


def state(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        got = json.loads(row["value"]) if row else {}
    except ValueError:
        got = {}
    got = got if isinstance(got, dict) else {}
    custom = [c for c in got.get("custom") or [] if isinstance(c, dict) and str(c.get("id", "")).startswith("c-")]
    looks = got.get("looks") if isinstance(got.get("looks"), dict) else {}
    known = [*pokes.ACTS, *(c["id"] for c in custom)]
    acts = got.get("acts")
    acts = [a for a in known if a in acts] if isinstance(acts, list) else list(pokes.SHOWN)
    looks = {k: v for k, v in looks.items() if k in pokes.ACTS and isinstance(v, dict)}
    return {"on": bool(got.get("on")), "member": str(got.get("member") or ""), "acts": acts, "looks": looks,
            "custom": custom}  # fmt: skip


def _label(value, default: str) -> str:
    return " ".join(str(value or "").split())[:LABEL] or default


def _icon(value) -> str:
    value = str(value or "")
    return value if ICON_NAME.match(value) else ""


def items(db: Database) -> list[dict]:
    """Everything that can be done to her, in the order it shows: {id, label, icon, emoji, text, builtin, on}."""
    s = state(db)
    out = []
    for a, d in pokes.ACTS.items():
        look = s["looks"].get(a, {})
        out.append({"id": a, "label": _label(look.get("label"), d["label"]), "icon": _icon(look.get("icon")),
                    "emoji": d["emoji"], "text": "", "builtin": True, "on": a in s["acts"]})  # fmt: skip
    for c in s["custom"]:
        out.append({"id": c["id"], "label": _label(c.get("label"), "自定义"), "icon": _icon(c.get("icon")),
                    "emoji": CUSTOM_EMOJI, "text": str(c.get("text") or ""), "builtin": False,
                    "on": c["id"] in s["acts"]})  # fmt: skip
    return out


def set_items(db: Database, given: list) -> list[dict]:
    """The owner's list as it now stands: the home's own may be renamed and given an icon, the owner's own added,
    changed or (left out) taken away. Shown are those marked on, in this order."""
    s = state(db)
    had = {c["id"] for c in s["custom"]}
    looks, custom, on = {}, [], []
    for g in given if isinstance(given, list) else []:
        if not isinstance(g, dict):
            continue
        gid = str(g.get("id") or "")
        if gid in pokes.ACTS:
            looks[gid] = {"label": _label(g.get("label"), pokes.ACTS[gid]["label"]), "icon": _icon(g.get("icon"))}
        else:
            text = " ".join(str(g.get("text") or "").split())[:WORDS]
            if not text or len(custom) >= CUSTOM_MOST:
                continue  # words are what it is: one without any sends nothing
            gid = gid if gid in had else f"c-{secrets.token_hex(4)}"
            label, icon = _label(g.get("label"), "自定义"), _icon(g.get("icon"))
            custom.append({"id": gid, "label": label, "text": text, "icon": icon})
        if g.get("on"):
            on.append(gid)
    known = [*pokes.ACTS, *(c["id"] for c in custom)]
    keep(db, looks=looks, custom=custom, acts=[a for a in known if a in on])
    return items(db)


def words_of(db: Database, act: str) -> str | None:
    """The words one of the owner's own sends; '' for the home's own; None if there is no such thing."""
    if act in pokes.ACTS:
        return ""
    return next((c["text"] for c in state(db)["custom"] if c["id"] == act and c.get("text")), None)


def keep_icon(data_dir: Path, data: bytes) -> str:
    """A small picture for a button: checked to be one, kept by its content. Returns its name."""
    if len(data) > ICON_BYTES:
        raise PetError(f"图片太大了（最多 {ICON_BYTES // 1024} KB）")
    try:
        with Image.open(io.BytesIO(data)) as im:
            kind = ICON_KINDS.get(im.format or "")
            im.verify()
    except Exception:  # noqa: BLE001 - whatever it is, it is not a picture we keep
        kind = None
    if not kind:
        raise PetError("只认 png、jpg、gif、webp 图片")
    name = f"{hashlib.sha256(data).hexdigest()[:12]}.{kind}"
    folder = data_dir / ICONS
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return name


def icon_path(data_dir: Path, name: str) -> Path | None:
    path = data_dir / ICONS / name
    return path if ICON_NAME.match(name) and path.is_file() else None


def keep(db: Database, **changes) -> dict:
    s = {**state(db), **changes}
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(s)),
    )
    return s


def launch(home: str, cookie: tuple[str, str], member: str = "") -> None:
    """Start the shell on this computer, on the home at ``home``, signed in with ``cookie`` (name, value)."""
    exe = shell()
    if exe is None:
        raise PetError("这台电脑上还没装桌面小人：在 desktop 文件夹里运行一次 npm install")
    args = [str(exe), str(SHELL), f"--home={home}"] + ([f"--member={member}"] if member else [])
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    env[COOKIE_ENV] = f"{cookie[0]}={cookie[1]}"
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        # Not one of the home's own: it stays when the home restarts, and comes back to it when it is up again.
        apart = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        away = apart | subprocess.CREATE_BREAKAWAY_FROM_JOB
        try:
            subprocess.Popen(args, cwd=SHELL, env=env, creationflags=away, **quiet)
            return
        except OSError:  # the job the home runs in lets nothing break away: started inside it, then
            subprocess.Popen(args, cwd=SHELL, env=env, creationflags=apart, **quiet)
            return
    subprocess.Popen(args, cwd=SHELL, env=env, start_new_session=True, **quiet)

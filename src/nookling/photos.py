"""A photo of the home as it is right now (phone.md): who is where, in the 3D the page draws. Only a browser can draw
it, so the tablet's tool opens a hidden one at a page of its own, which draws, sends the picture here, and is closed.

That browser isn't signed in. The tool reads a key from the data folder, written when the home starts, and the key lets
it in with a cookie good for what drawing the house takes, and nothing else.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode, urlparse

from PIL import Image

COOKIE = "nookling_photo"
FILE = "photo.json"
MINUTES = 5  # the cookie
MAX_BYTES = 12_000_000
NAME = re.compile(r"^ph-[\w-]{1,70}$")
# What the hidden browser reads to draw the house: the house itself, and the models it is drawn with (the owner's
# own, and those lying in the models folder).
READS = (
    "/api/house", "/api/things", "/api/actions", "/api/kinds/models/", "/api/library/files/", "/api/images/",
    "/api/thumbs/", "/api/happenings/cats/", "/api/happenings/cat-actions/",
)  # fmt: skip
CAPTURE_SECONDS = 90
BROWSERS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
)
AVATAR = re.compile(r"^/api/members/[\w-]+/avatar$")
UPLOAD = re.compile(r"^/api/photos/[\w-]+$")
# A member's id, as it goes into the address the hidden browser opens; several with commas between: a row of
# them standing for one picture (lively.md, 52).
CAT = re.compile(r"^cat(-[\w]{1,20})?:[\w-]{1,40}$")  # a cat's id and its model, for its picture
WHO = re.compile(r"^[\w-]{1,40}(,[\w-]{1,40}){0,11}$")


class BadPhoto(ValueError):
    """Why a picture was not kept."""


def start(data_dir: Path, port: int) -> None:
    """Written each time the home starts: where it is, and a new key."""
    path = data_dir / FILE
    path.write_text(json.dumps({"url": f"http://127.0.0.1:{port}", "key": secrets.token_urlsafe(24)}), encoding="utf-8")


def key(data_dir: Path) -> str:
    try:
        return json.loads((data_dir / FILE).read_text(encoding="utf-8")).get("key", "")
    except (OSError, ValueError):
        return ""


def right(data_dir: Path, given: str | None) -> bool:
    known = key(data_dir)
    return bool(known and given) and hmac.compare_digest(known, given)


def may(data_dir: Path, given: str | None, method: str, path: str) -> bool:
    """What the hidden browser may ask for: what drawing the house takes, and handing the picture back."""
    if not right(data_dir, given):
        return False
    if method == "PUT":
        return bool(UPLOAD.match(path))
    return method == "GET" and (path == "/api/clock" or path.startswith(READS) or bool(AVATAR.match(path)))


def keep(data_dir: Path, name: str, body: bytes) -> str:
    """The picture it drew, in images/ with the family's other pictures. Returns its file name."""
    if not NAME.match(name):
        raise BadPhoto("照片的名字不对")
    if len(body) > MAX_BYTES:
        raise BadPhoto("照片太大了")
    try:
        with Image.open(io.BytesIO(body)) as image:
            if image.format != "PNG":
                raise BadPhoto("照片要是 PNG")
            image.verify()
    except BadPhoto:
        raise
    except Exception:  # noqa: BLE001 - Pillow raises many kinds; any of them means "not a picture"
        raise BadPhoto("读不出这张照片") from None
    folder = data_dir / "images"
    folder.mkdir(parents=True, exist_ok=True)
    # Captures wait for this name; they must never read a partly written PNG.
    pending = folder / f"{name}-{secrets.token_hex(4)}.tmp"
    try:
        pending.write_bytes(body)
        pending.replace(folder / f"{name}.png")
    finally:
        pending.unlink(missing_ok=True)
    return f"{name}.png"


def _browser() -> str:
    choices = [os.environ.get("PHONE_BROWSER", ""), shutil.which("chrome"), shutil.which("msedge"), *BROWSERS]
    return next((str(p) for p in choices if p and Path(p).is_file()), "")


def _stop_browser(process) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        # Chromium has renderer children. Stop only the process tree started for this capture.
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _capture(
    data_dir: Path,
    member_id: str,
    room_id: str,
    cancelled: threading.Event,
    who: str = "",
    *,
    figure: str = "",
    cat: str = "",
    held: bool = False,
) -> Path:
    """``figure``: the name a picture of her model alone is kept under (portrait), instead of a room."""
    try:
        home = json.loads((data_dir / FILE).read_text(encoding="utf-8"))
        url = urlparse(home["url"])
        if url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1") or not home["key"]:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        raise BadPhoto("家里的拍照入口还没准备好") from None
    browser = _browser()
    if not browser:
        raise BadPhoto("这台电脑上没有能拍照的浏览器")
    name = figure or f"ph-observe-{secrets.token_hex(12)}"
    picture = data_dir / "images" / f"{name}.png"
    if figure:
        query = urlencode({"member": member_id, "name": name, "portrait": "1", **({"cat": cat} if cat else {})})
    else:
        query = urlencode(
            {
                "member": member_id,
                "name": name,
                "room": room_id,
                **({"who": who} if who else {}),
                **({"held": "1"} if held else {}),
            }
        )
    complete = False
    try:
        with tempfile.TemporaryDirectory(prefix="nookling-observe-", ignore_cleanup_errors=True) as profile:
            args = [
                browser,
                "--headless=new",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--mute-audio",
                "--use-angle=swiftshader",
                "--enable-unsafe-swiftshader",
                "--ignore-gpu-blocklist",
                "--window-size=1280,800",
                # In a container (the Docker image sets it, lively.md, 111) Chromium cannot sandbox itself.
                *(["--no-sandbox"] if os.environ.get("NOOKLING_NO_SANDBOX") else []),
                f"{home['url']}/photo/{home['key']}?{query}",
            ]
            if cancelled.is_set():
                raise BadPhoto("这次观察已经取消")
            process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            try:
                deadline = time.monotonic() + CAPTURE_SECONDS
                while time.monotonic() < deadline:
                    if cancelled.is_set():
                        raise BadPhoto("这次观察已经取消")
                    if picture.is_file():
                        break
                    if process.poll() is not None:
                        raise BadPhoto("拍照浏览器提前退出了，没有收到房间画面")
                    cancelled.wait(0.1)
                else:
                    raise BadPhoto("这次没拍到房间画面，稍后可以再看看")
            finally:
                _stop_browser(process)
        complete = True
        return picture
    except (OSError, subprocess.SubprocessError):
        raise BadPhoto("拍照浏览器没能完成这次观察") from None
    finally:
        if not complete:
            picture.unlink(missing_ok=True)


async def capture(data_dir: Path, member_id: str, room_id: str, who: str = "", held: bool = False) -> Path:
    """Draw a real room without opening a visible window. The caller must unlink the returned PNG after use.
    ``who``: the member she went over to look at (herself, to look at herself): the picture is close, on her.
    Several ids with commas between: they stand in a row, and the picture is of them all from in front.

    The worker has no model or database access. Cancellation waits for its dedicated browser to close, so
    a stopped activity cannot leave a hidden renderer or a late photo behind.
    """
    if not member_id or not room_id:
        raise BadPhoto("观察房间需要明确的家人和房间")
    if who and not WHO.match(who):
        raise BadPhoto("不知道要看的是谁")
    work = lambda cancelled: _capture(Path(data_dir), member_id, room_id, cancelled, who, held=held)  # noqa: E731
    return await _shielded(work)


def portrait_name(member_id: str, version: str) -> str:
    """What the picture of her model is kept under: hers, and this model of hers (lively.md, 95)."""
    return f"ph-figure-{member_id}-{hashlib.sha1(version.encode()).hexdigest()[:10]}"


async def portrait(data_dir: Path, member_id: str, version: str, cat: bool = False) -> Path:
    """Her model alone, standing, from in front, in daylight on a plain ground (lively.md, 95): drawn once for
    each model she wears and kept in images/, so looking again draws nothing. ``version``: the model she wears
    (looks.wearing). The picture is kept: the caller must not unlink it. The one of a model she no longer wears
    goes when the new one is drawn."""
    if not member_id or not WHO.match(member_id) or "," in member_id:
        raise BadPhoto("不知道要看的是谁")
    name = portrait_name(member_id, version)
    kept = Path(data_dir) / "images" / f"{name}.png"
    if kept.is_file():
        return kept
    # ``cat``: member_id is a cat's id and version its model (lively.md, 103): the page draws the cat
    work = lambda cancelled: _capture(  # noqa: E731
        Path(data_dir), member_id, "", cancelled, figure=name, cat=f"{member_id}:{version}" if cat else ""
    )
    picture = await _shielded(work)
    for old in (Path(data_dir) / "images").glob(f"ph-figure-{member_id}-*.png"):
        if old.name != picture.name:
            old.unlink(missing_ok=True)
    return picture


async def _shielded(work) -> Path:
    """``work(cancelled)`` in a thread; cancelled, it is told and waited for, and what it drew is not left."""
    cancelled = threading.Event()
    task = asyncio.create_task(asyncio.to_thread(work, cancelled))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        cancelled.set()
        try:
            picture = await asyncio.shield(task)
            picture.unlink(missing_ok=True)
        except BadPhoto:
            pass
        raise

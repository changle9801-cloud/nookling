"""What this computer has of the programs and files some parts of the home need (lively.md, 111), for 设置 → 环境:
each one found or not, what it is for, and how to get it. Nothing here is needed to talk to the family; each is
needed by one part (pictures, watching videos, the tablet, the command-line members...).

The speech model for watching videos is the home's own setting (``speech_models``, a folder holding ``sensevoice/``
and ``silero_vad.onnx``). It used to be looked for only where another program on the author's computer had put
it; the home now tells the video tool where it is, through the environment its tools inherit.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .db import Database

SPEECH_KEY = "speech_models"  # the home's own setting: the folder the speech model is in
SPEECH_LINK = "https://k2-fsa.github.io/sherpa/onnx/sense-voice/index.html"
VAD_LINK = "https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models"
# Given by whoever started the home: then it is theirs, and left as it is.
GIVEN = {k: os.environ.get(k, "") for k in ("SENSEVOICE_DIR", "SILERO_VAD")}
CLI = ("claude", "codex", "grok", "opencode")


def _setting(db: Database) -> str:
    row = db.one("SELECT value FROM home WHERE key = ?", (SPEECH_KEY,))
    return row["value"] if row else ""


def _has_model(folder: Path) -> bool:
    sense = folder / "sensevoice"
    return (sense / "tokens.txt").is_file() and any((sense / n).is_file() for n in ("model.int8.onnx", "model.onnx"))


def speech_places(db: Database, data_dir: Path) -> list[tuple[Path, str]]:
    """Where the speech model may be, in order: the folder set here, the home's own ``speech`` folder, and where
    the Blurt app keeps it (a model already downloaded there is used rather than fetched again)."""
    out = []
    if _setting(db):
        out.append((Path(_setting(db)).expanduser(), "set"))
    out.append((data_dir / "speech", "home"))
    out.append((Path.home() / ".blurt" / "models", "blurt"))
    return out


def speech_folder(db: Database, data_dir: Path) -> tuple[Path | None, str]:
    """The first of those that has the model, and which it is; (None, '') when none has."""
    return next(((p, why) for p, why in speech_places(db, data_dir) if _has_model(p)), (None, ""))


def apply_speech(db: Database, data_dir: Path) -> None:
    """Tell the video tool where the model is (its tools inherit this process's environment), unless whoever
    started the home said so themselves."""
    folder, _ = speech_folder(db, data_dir)
    wanted = {"SENSEVOICE_DIR": folder and folder / "sensevoice", "SILERO_VAD": folder and folder / "silero_vad.onnx"}
    for key, path in wanted.items():
        if GIVEN[key]:
            continue
        if path:
            os.environ[key] = str(path)
        else:
            os.environ.pop(key, None)


def keep_speech(db: Database, data_dir: Path, text: str) -> None:
    """The folder the speech model is in, as the owner gives it ('' to stop saying); ValueError when it is not
    a folder with the model in it."""
    text = str(text or "").strip()
    if text and not _has_model(Path(text).expanduser()):
        raise ValueError(
            "这个文件夹里没有语音模型：要有 sensevoice/model.int8.onnx（或 model.onnx）和 sensevoice/tokens.txt"
        )
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (SPEECH_KEY, text),
    )
    apply_speech(db, data_dir)


def adb_path(data_dir: Path) -> str:
    """The adb program: one unpacked in the home's own folder, else adb on PATH; '' when there is none."""
    name = "adb.exe" if os.name == "nt" else "adb"
    own = data_dir / "android" / "sdk" / "platform-tools" / name
    return str(own) if own.is_file() else shutil.which("adb") or ""


def checks(db: Database, data_dir: Path) -> list[dict]:
    """A row for each thing: ``id``, ``found`` (bool), ``where`` (path or ''), ``needed`` (which part needs it).
    The page says what each is for and how to get it, in the owner's language."""
    from . import photos

    rows = []
    browser = photos._browser()
    rows.append({"id": "browser", "found": bool(browser), "where": browser, "needed": "pictures"})
    ffmpeg = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or ""
    rows.append({"id": "ffmpeg", "found": bool(ffmpeg), "where": ffmpeg, "needed": "videos"})
    folder, why = speech_folder(db, data_dir)
    vad = bool(folder and (folder / "silero_vad.onnx").is_file())
    missing = ([] if folder else ["sensevoice"]) + ([] if vad else ["vad"])
    rows.append({"id": "speech", "found": not missing, "where": str(folder or ""), "needed": "videos", "from": why,
                 "setting": _setting(db), "home_folder": str(data_dir / "speech"), "missing": missing})  # fmt: skip
    uv = shutil.which("uv") or ""
    rows.append({"id": "uv", "found": bool(uv), "where": uv, "needed": "tools"})
    adb = adb_path(data_dir)
    rows.append({"id": "adb", "found": bool(adb), "where": adb, "needed": "tablet"})
    for name in CLI:
        from .plugins.cli import run

        try:
            where = run.command(name)[-1]
        except Exception:  # noqa: BLE001 - not there, however it says so
            where = ""
        rows.append({"id": f"cli-{name}", "found": bool(where), "where": where, "needed": "cli"})
    return rows

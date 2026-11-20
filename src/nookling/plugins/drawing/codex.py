"""The brush: one picture from the Codex CLI's image tool (from the old project's codex_cli.draw).

A separate, one-off run with the owner's Codex subscription: the session not saved, read-only, no web search,
the owner's own Codex settings and rules skipped, and every tool off but the image tool (which needs the
code-mode host). Codex keeps what it drew under <CODEX_HOME>/generated_images/<thread id>/; the newest picture
there is the drawing.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from ...db import Database
from ...gateway import ModelError
from ...ledger import Usage, record
from ..cli import codex, run

TIMEOUT = 300.0
INSTRUCTIONS = "你是画师。只用画图工具画用户要的那一张图，画完就结束，不要写解释、不要追问。"
KEEP_ON = ("image_generation", "code_mode_host")  # the image tool needs both
PICTURES = (".png", ".jpg", ".jpeg", ".webp")


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def build(program: list[str]) -> list[str]:
    cmd = [
        *program, "exec",
        "--json", "--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules",
        "-c", 'sandbox_mode="read-only"',
        "-c", 'web_search="disabled"',
        "-c", f"developer_instructions={codex._toml(INSTRUCTIONS)}",
        "-c", 'model_reasoning_effort="low"',
    ]  # fmt: skip
    for feature in codex.DISABLED_FEATURES:
        if feature not in KEEP_ON:
            cmd += ["--disable", feature]
    return [*cmd, "-"]


def parse(out: str) -> tuple[str | None, Usage, str]:
    """The run's thread, what it used, and why it failed ('' if it didn't say)."""
    thread, usage, error = None, Usage(), ""
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "thread.started":
            thread = event.get("thread_id")
        elif kind == "turn.completed":
            u = event.get("usage") or {}
            cached = u.get("cached_input_tokens") or 0
            usage = Usage(
                input_tokens=max((u.get("input_tokens") or 0) - cached, 0),
                cache_read_tokens=cached,
                output_tokens=u.get("output_tokens") or 0,
            )
        elif kind in ("turn.failed", "error"):
            err = event.get("error") or event
            error = str(err.get("message", err) if isinstance(err, dict) else err)
    return thread, usage, error


def drawn(thread: str | None, since: float) -> Path | None:
    """The newest picture the run left, if any."""
    if not thread or "/" in thread or "\\" in thread or ".." in thread:
        return None
    folder = codex_home() / "generated_images" / thread
    if not folder.is_dir():
        return None
    found = [p for p in folder.iterdir() if p.suffix.lower() in PICTURES and p.is_file() and p.stat().st_mtime >= since]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


async def draw(db: Database, conn: dict, prompt: str, *, member: str, by_owner: bool) -> Path:
    """Draw one picture; the file Codex saved. In the ledger as one call on the brush's connection."""
    started, clock = time.time(), time.monotonic()
    folder = db.path.parent / "plugins" / "drawing"
    folder.mkdir(parents=True, exist_ok=True)
    usage, error = Usage(), ""
    try:
        out = await run.run(build(run.command("codex", conn.get("command", ""))), prompt, folder, timeout=TIMEOUT)
        thread, usage, error = parse(out)
        picture = drawn(thread, started - 5)
        if picture is None:
            error = error or "没有画出图片"
            raise ModelError(error)
        return picture
    except ModelError as e:
        error = str(e)
        raise
    finally:
        record(db, conn, conn.get("model") or "codex", usage, purpose="draw", by_owner=by_owner,
               ms=int((time.monotonic() - clock) * 1000), member=member, error=error or None)  # fmt: skip

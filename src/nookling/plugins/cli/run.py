"""Running a CLI: finding the program, feeding it the prompt, reading what it printed (from the old project's
participants/base.py)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import subprocess
from contextlib import suppress
from pathlib import Path

from ...db import Database
from ...gateway import ModelError

TIMEOUT = 300.0  # seconds: a CLI starts slower than an API call
log = logging.getLogger(__name__)

# On Windows, npm installs .cmd shims; passing free text through cmd.exe is fragile, so the real entry point
# behind the shim is called when it is one of these.
NPM_ENTRYPOINTS = {
    "claude": ("@anthropic-ai/claude-code/bin/claude.exe", False),
    "codex": ("@openai/codex/bin/codex.js", True),
}
# Installers that put the program where a freshly updated PATH may not reach yet.
KNOWN_LOCATIONS = {
    "grok": [Path.home() / ".grok" / "bin" / ("grok.exe" if os.name == "nt" else "grok")],
}


def command(name: str, given: str = "") -> list[str]:
    """How to start ``name``: the program the owner gave, else the one on PATH."""
    if given.strip():
        return [given.strip()]
    path = shutil.which(name)
    if not path:
        known = next((p for p in KNOWN_LOCATIONS.get(name, []) if p.exists()), None)
        if known:
            return [str(known)]
        raise ModelError(f"这台电脑上找不到 {name}：先装好它、登录，或者在连接里填它的位置")
    if os.name == "nt" and path.lower().endswith((".cmd", ".bat")) and name in NPM_ENTRYPOINTS:
        rel, needs_node = NPM_ENTRYPOINTS[name]
        entry = Path(path).parent / "node_modules" / rel
        node = shutil.which("node")
        if entry.exists() and (not needs_node or node):
            return [node, str(entry)] if needs_node else [str(entry)]
    return [path]


def clean_env() -> dict[str, str]:
    """What the program inherits: this computer's environment, without anything that would tie it to a Claude
    Code session Nookling itself may have been started from (its session, messaging and settings variables)."""
    return {k: v for k, v in os.environ.items() if not (k == "CLAUDECODE" or k.upper().startswith("CLAUDE_"))}


def work_dir(db: Database, member: str | None) -> Path:
    """Each member's own folder in the data directory: where the program runs, with nothing in it of the owner's."""
    path = db.path.parent / "plugins" / "cli" / (member or "home")
    path.mkdir(parents=True, exist_ok=True)
    return path


def images_of(messages: list[dict]) -> list[dict]:
    """The pictures handed over with the turns ({"type": "image", "path": ..., "media_type": ...})."""
    return [
        part
        for m in messages
        if isinstance(m.get("content"), list)
        for part in m["content"]
        if isinstance(part, dict) and part.get("type") == "image" and part.get("path")
    ]


def prompt_of(messages: list[dict]) -> str:
    """The turns as one prompt: a CLI takes a single message."""

    def text(content) -> str:
        if isinstance(content, str):
            return content
        return "\n".join(p["text"] for p in content or [] if isinstance(p, dict) and p.get("type", "text") == "text")

    if len(messages) == 1:
        return text(messages[0]["content"])
    return "\n\n".join(f"[{'你' if m['role'] == 'assistant' else '对方'}] {text(m['content'])}" for m in messages)


async def run(cmd: list[str], stdin_text: str, cwd: Path, env: dict | None = None, timeout: float = TIMEOUT) -> str:
    """Run the program with the prompt on stdin; its output. The whole process tree is ended on a timeout."""
    log.debug("run: %s", cmd[:2])
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=cwd,
            env=env if env is not None else clean_env(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=16 * 1024 * 1024,  # JSON lines can be long
        )
    except OSError as e:
        raise ModelError(f"启动不了 {Path(cmd[0]).name}：{e}") from None

    async def feed() -> None:
        proc.stdin.write(stdin_text.encode("utf-8"))
        with suppress(ConnectionError):
            await proc.stdin.drain()
        proc.stdin.close()

    try:
        out, err, _ = await asyncio.wait_for(asyncio.gather(proc.stdout.read(), proc.stderr.read(), feed()), timeout)
        await proc.wait()
    except TimeoutError:
        await _end(proc)
        raise ModelError(f"超过 {timeout:.0f} 秒没有回应") from None
    except asyncio.CancelledError:
        await _end(proc)
        raise
    stdout = out.decode("utf-8", "replace")
    if proc.returncode != 0:
        detail = err.decode("utf-8", "replace").strip() or stdout.strip()
        raise ModelError(f"{Path(cmd[0]).stem} 出错了（退出码 {proc.returncode}）：{_tail(detail)}")
    return stdout


async def _end(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if os.name == "nt":  # node-based CLIs start a native child: end the whole tree
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    else:
        proc.kill()
    try:
        await asyncio.wait_for(proc.wait(), 10)
    except TimeoutError:
        log.warning("process %s did not end in time", proc.pid)


def _tail(text: str, limit: int = 300) -> str:
    text = re.sub(r"\s+", " ", text)
    return text if len(text) <= limit else "…" + text[-limit:]

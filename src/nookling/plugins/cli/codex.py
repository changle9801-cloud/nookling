"""GPT through the Codex CLI the owner is logged in to (their ChatGPT subscription).

Plain chat: every tool removed (not only sandboxed), the owner's own Codex settings and rules skipped, and the
session not saved."""

from __future__ import annotations

import json

from ... import tools
from ...db import Database
from ...gateway import Answer, ModelError
from ...ledger import Usage
from . import run

# Unknown names in a newer Codex are ignored.
DISABLED_FEATURES = [
    "shell_tool", "unified_exec", "code_mode_host", "view_image", "image_generation",
    "browser_use", "browser_use_external", "in_app_browser", "computer_use", "apps",
]  # fmt: skip


def _toml(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)  # JSON string escapes are valid TOML ones


def build(program: list[str], conn: dict, system: str, pictures: list[str] = (), servers=()) -> list[str]:
    cmd = [*program, "exec"]
    for picture in pictures:  # each followed by another option, so the "-" at the end is never read as one
        cmd += ["--image", picture]
    cmd += [
        "--json",
        "--ephemeral",
        "--skip-git-repo-check",
        "--ignore-user-config",  # not the owner's ~/.codex/config.toml: no MCP servers, memories, plugins
        "--ignore-rules",
        "-c", 'sandbox_mode="read-only"',
        "-c", 'web_search="disabled"',
        "-c", f"developer_instructions={_toml(system)}",
    ]  # fmt: skip
    for feature in DISABLED_FEATURES:
        # MCP tools run through the code-mode host; with the shell and exec tools off it can reach nothing else.
        if feature == "code_mode_host" and servers:
            continue
        cmd += ["--disable", feature]
    cmd += tools.codex_overrides(list(servers))
    if conn.get("model"):
        cmd += ["-m", conn["model"]]
    if conn.get("effort"):
        cmd += ["-c", f"model_reasoning_effort={_toml(conn['effort'])}"]
    return [*cmd, "-"]  # the prompt on stdin


def parse(out: str, asked: str) -> Answer:
    model = asked or "codex"
    usage = Usage()
    said: list[str] = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "item.completed" and (event.get("item") or {}).get("type") == "agent_message":
            said.append(str(event["item"].get("text", "")))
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
            raise ModelError(str(err.get("message", err) if isinstance(err, dict) else err), usage, model)
    text = said[-1].strip() if said else ""
    if not text:
        raise ModelError("Codex 没有回话", usage, model)
    return Answer(text, model, usage)


async def complete(
    conn: dict, system: str, messages: list[dict], max_tokens: int, *, db: Database, member=None, servers=()
):
    program = run.command("codex", conn.get("command", ""))
    pictures = [p["path"] for p in run.images_of(messages)]
    out = await run.run(
        build(program, conn, system, pictures, servers),
        run.prompt_of(messages),
        run.work_dir(db, member),
        timeout=max([run.TIMEOUT, *(s.get("timeout", 600) + 60 for s in servers)]),
    )
    return parse(out, conn.get("model", ""))


async def list_models(conn: dict) -> list[str]:
    return []

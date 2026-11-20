"""Grok through the Grok Build CLI the owner is logged in to (their grok.com subscription).

Plain chat: every built-in tool removed, web search off, none of the owner's Claude Code or Cursor setup (which
Grok reads by default), no cross-session memory, no self-update while running. Grok always saves the session
in the owner's ~/.grok; the one each turn made is deleted again right after, with Grok's own command."""

from __future__ import annotations

import json
import logging
import uuid

from ... import tools
from ...db import Database
from ...gateway import Answer, ModelError
from . import run

log = logging.getLogger(__name__)

DISALLOWED_TOOLS = ",".join([
    "run_terminal_cmd", "read_file", "write", "search_replace", "list_dir", "grep",
    "task", "Agent", "get_task_output", "wait_tasks", "kill_task", "todo_write",
    "scheduler_create", "scheduler_delete", "scheduler_list", "monitor", "workflow",
    "search_tool", "use_tool", "enter_plan_mode", "exit_plan_mode", "ask_user_question",
    "send_feedback", "image_gen", "image_edit", "image_to_video", "reference_to_video", "web_fetch",
])  # fmt: skip


def env() -> dict:
    out = {**run.clean_env(), "GROK_MEMORY": "0", "GROK_DISABLE_AUTOUPDATER": "1"}
    for cell in ("AGENTS", "HOOKS", "MCPS", "RULES", "SKILLS"):
        out[f"GROK_CLAUDE_{cell}_ENABLED"] = "0"
        out[f"GROK_CURSOR_{cell}_ENABLED"] = "0"
    return out


def build(program: list[str], conn: dict, system: str, prompt_file: str, servers=()) -> list[str]:
    cmd = [
        *program,
        "--prompt-file", prompt_file,
        "--verbatim",
        "--output-format", "streaming-json",
        # MCP tools are called through search_tool / use_tool: those stay off without tools.
        "--disallowed-tools", DISALLOWED_TOOLS if not servers else ",".join(
            t for t in DISALLOWED_TOOLS.split(",") if t not in ("search_tool", "use_tool")),
        "--no-subagents",
        "--no-plan",
        "--permission-mode", "default",
        "--system-prompt-override", system,
        "--disable-web-search",
    ]  # fmt: skip
    if servers:  # her servers are in her folder's .grok/config.toml, which it must trust to load them
        cmd += ["--trust", *tools.grok_rules(list(servers))]
    if conn.get("model"):
        cmd += ["--model", conn["model"]]
    if conn.get("effort"):
        cmd += ["--effort", conn["effort"]]
    return cmd


def session_of(out: str) -> str:
    """The session this run saved, from its last event."""
    for line in reversed(out.splitlines()):
        if '"end"' in line:
            try:
                return str(json.loads(line).get("sessionId") or "")
            except ValueError:
                return ""
    return ""


def parse(out: str, asked: str) -> Answer:
    """The text after the last tool call (text before one is usually "let me look")."""
    model = asked or "grok"
    parts: list[list[str]] = [[]]
    ended = False
    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "text":
            parts[-1].append(str(event.get("data", "")))
        elif kind == "tool_call":
            parts.append([])
        elif kind == "end":
            ended = True
        elif kind == "error":
            raise ModelError(str(event.get("message", "Grok 出错了")), model=model)
    if not ended:
        raise ModelError(f"看不懂 Grok 的输出：{out[:200]}", model=model)
    text = next((t for t in reversed(["".join(p).strip() for p in parts]) if t), "")
    if not text:
        raise ModelError("Grok 没有回话", model=model)
    return Answer(text, model)


async def complete(
    conn: dict, system: str, messages: list[dict], max_tokens: int, *, db: Database, member=None, servers=()
):
    if run.images_of(messages):
        raise ModelError("用 Grok CLI 的家人还不能看图", model=conn.get("model") or "grok")
    folder = run.work_dir(db, member)
    prompt_file = folder / f"prompt-{uuid.uuid4().hex}.txt"  # Grok does not read stdin; turns can overlap
    prompt_file.write_text(run.prompt_of(messages), encoding="utf-8")
    try:
        program = run.command("grok", conn.get("command", ""))
        config = folder / ".grok" / "config.toml"
        if servers:
            config.parent.mkdir(exist_ok=True)
            config.write_text(tools.grok_config(list(servers)), encoding="utf-8")
        else:
            config.unlink(missing_ok=True)
        out = await run.run(
            build(program, conn, system, str(prompt_file), servers),
            "",
            folder,
            env=env(),
            timeout=max([run.TIMEOUT, *(s.get("timeout", 600) + 60 for s in servers)]),
        )
    finally:
        prompt_file.unlink(missing_ok=True)
    session = session_of(out)
    if session:  # leave nothing of this turn in the owner's Grok history
        try:
            await run.run([*program, "sessions", "delete", session], "", folder, env=env(), timeout=30)
        except ModelError as e:
            log.warning("could not delete Grok session %s: %s", session, e)
    return parse(out, conn.get("model", ""))


async def list_models(conn: dict) -> list[str]:
    return []

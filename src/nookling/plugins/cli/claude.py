"""Claude through the Claude Code CLI the owner is logged in to (their Claude subscription).

Plain chat: no built-in tools, none of the owner's MCP servers, settings, hooks or plugins (only this member's
empty folder is read), and the session is not saved."""

from __future__ import annotations

import base64
import json
import uuid
from pathlib import Path

from ... import tools
from ...db import Database
from ...gateway import Answer, ModelError
from ...ledger import Usage
from . import run

MODELS = ["opus", "sonnet", "haiku", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1"]


def build(
    program: list[str], conn: dict, system_file: str, pictures: bool = False, servers=(), mcp_file=""
) -> list[str]:
    cmd = [
        *program,
        "-p",
        # Pictures go in as a JSON message on stdin, which wants the streamed output; its last line is the result.
        *(["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"] if pictures
          else ["--output-format", "json"]),
        "--no-session-persistence",
        "--setting-sources", "project",  # her folder's, which has none: not the owner's own settings
        "--strict-mcp-config",
        "--tools", "",
        "--system-prompt-file", system_file,
    ]  # fmt: skip
    if servers:  # her tools, from her own file (--strict-mcp-config ignores every other), allowed up front
        cmd += ["--mcp-config", mcp_file, "--allowedTools", ",".join(tools.claude_allowed(servers))]
    if conn.get("model"):
        cmd += ["--model", conn["model"]]
    if conn.get("effort"):
        cmd += ["--effort", conn["effort"]]
    return cmd


def parse(out: str, asked: str) -> Answer:
    """The ``result`` the run ends with."""
    data = None
    for line in reversed(out.strip().splitlines()):
        try:
            candidate = json.loads(line)
        except ValueError:
            continue
        if isinstance(candidate, dict) and candidate.get("type", "result") == "result":
            data = candidate
            break
    if data is None:
        raise ModelError(f"看不懂 Claude Code 的输出：{out[:200]}")
    # Claude Code also uses a small model for its own upkeep: the one that answered wrote the most.
    used = data.get("modelUsage") or {}
    model = max(used, key=lambda m: (used[m] or {}).get("outputTokens") or 0, default="") or asked or "claude"
    u = data.get("usage") or {}
    usage = Usage(
        input_tokens=u.get("input_tokens") or 0,
        cache_read_tokens=u.get("cache_read_input_tokens") or 0,
        cache_write_tokens=u.get("cache_creation_input_tokens") or 0,
        output_tokens=u.get("output_tokens") or 0,
    )
    if data.get("is_error"):
        raise ModelError(str(data.get("result") or data.get("subtype") or "Claude Code 出错了"), usage, model)
    text = str(data.get("result") or "").strip()
    if not text:
        raise ModelError("Claude Code 没有回话", usage, model)
    return Answer(text, model, usage)


async def complete(
    conn: dict, system: str, messages: list[dict], max_tokens: int, *, db: Database, member=None, servers=()
):
    folder = run.work_dir(db, member)
    turn = uuid.uuid4().hex  # several turns can run at once
    system_file = folder / f"system-{turn}.md"
    system_file.write_text(system, encoding="utf-8")
    mcp_file = folder / f"mcp-{turn}.json"
    env = None
    if servers:
        mcp_file.write_text(json.dumps(tools.claude_config(servers), ensure_ascii=False), encoding="utf-8")
        env = {**run.clean_env(), "MCP_TOOL_TIMEOUT": str(1000 * max(s.get("timeout", 600) for s in servers))}
    pictures = run.images_of(messages)
    stdin = run.prompt_of(messages)
    if pictures:
        content = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": p.get("media_type") or "image/jpeg",
                    "data": base64.b64encode(Path(p["path"]).read_bytes()).decode("ascii"),
                },
            }
            for p in pictures
        ]
        line = {"type": "user", "message": {"role": "user", "content": [*content, {"type": "text", "text": stdin}]}}
        stdin = json.dumps(line, ensure_ascii=False) + "\n"
    try:
        program = run.command("claude", conn.get("command", ""))
        out = await run.run(
            build(program, conn, str(system_file), bool(pictures), servers, str(mcp_file)),
            stdin,
            folder,
            env=env,
            timeout=max([run.TIMEOUT, *(s.get("timeout", 600) + 60 for s in servers)]),
        )
    finally:
        system_file.unlink(missing_ok=True)
        mcp_file.unlink(missing_ok=True)
    return parse(out, conn.get("model", ""))


async def list_models(conn: dict) -> list[str]:
    return MODELS

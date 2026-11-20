"""A model through opencode, the open-source command-line agent (plug-points.md, 3), with whatever providers the
owner has logged it in to (DeepSeek, Kimi, a local model...).

Plain chat: one ``opencode run`` per turn, the prompt on stdin, its JSON events read back. Every tool is denied
through its own permission settings, both for the whole run and for the agent made for her ("nookling", whose
prompt is her system prompt); none of the owner's Claude Code setup, project config or external plugins, and no
self-update. What can't be switched off: opencode still reads the owner's global config and AGENTS.md, if
there are any (its tools stay denied all the same), and keeps the session in its own database."""

from __future__ import annotations

import json

from ...db import Database
from ...gateway import Answer, ModelError
from ...ledger import Usage
from . import run

AGENT = "nookling"
DENY_ALL = {"*": "deny"}


def config(system: str) -> dict:
    return {
        "$schema": "https://opencode.ai/config.json",
        "permission": DENY_ALL,
        "agent": {AGENT: {"description": "家里的一位家人说话用，不带任何工具", "mode": "primary", "prompt": system,
                          "permission": DENY_ALL}},
        "snapshot": False,
        "autoupdate": False,
    }  # fmt: skip


def env(system: str) -> dict:
    return {
        **run.clean_env(),
        "OPENCODE_CONFIG_CONTENT": json.dumps(config(system), ensure_ascii=False),
        "OPENCODE_PERMISSION": json.dumps(DENY_ALL),
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",  # not the owner's ~/.claude prompt and skills
        "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_PURE": "1",  # no external plugins
        "OPENCODE_DISABLE_AUTOUPDATE": "1",
    }


def build(program: list[str], conn: dict) -> list[str]:
    cmd = [*program, "run", "--format", "json", "--agent", AGENT]
    if conn.get("model"):
        cmd += ["--model", conn["model"]]  # provider/model, as opencode names them
    if conn.get("effort"):
        cmd += ["--variant", conn["effort"]]
    return cmd


def parse(out: str, asked: str) -> Answer:
    """Its events, one JSON object a line: the text parts make the answer; each finished step, what it used."""
    model = asked or "opencode"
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
        kind, part = event.get("type"), event.get("part") or {}
        if kind == "text":
            said.append(str(part.get("text") or ""))
        elif kind == "step_finish":
            t = part.get("tokens") or {}
            cache = t.get("cache") or {}
            usage = Usage(
                input_tokens=usage.input_tokens + (t.get("input") or 0),
                cache_read_tokens=usage.cache_read_tokens + (cache.get("read") or 0),
                cache_write_tokens=usage.cache_write_tokens + (cache.get("write") or 0),
                output_tokens=usage.output_tokens + (t.get("output") or 0) + (t.get("reasoning") or 0),
            )
        elif kind == "error":
            err = event.get("error") or {}
            raise ModelError(str(err.get("message", err) if isinstance(err, dict) else err), usage, model)
    text = "".join(said).strip()
    if not text:
        raise ModelError("opencode 没有回话", usage, model)
    return Answer(text, model, usage)


async def complete(
    conn: dict, system: str, messages: list[dict], max_tokens: int, *, db: Database, member=None, servers=()
):
    """``servers`` (the furniture's tools) are not handed over: opencode runs with every tool denied."""
    if run.images_of(messages):
        raise ModelError("用 opencode 的家人还不能看图", model=conn.get("model") or "opencode")
    program = run.command("opencode", conn.get("command", ""))
    out = await run.run(build(program, conn), run.prompt_of(messages), run.work_dir(db, member), env=env(system))
    return parse(out, conn.get("model", ""))


async def list_models(conn: dict) -> list[str]:
    return []

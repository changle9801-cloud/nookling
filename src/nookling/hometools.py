"""The home's own tools (lively.md, 83): what she does in the home, as tools she calls herself.

Until now a turn of hers was one choice from a list, and the home did the rest: she chose to go and see the cat,
was walked over, picked one thing to do from six, and that was the visit. She did not see what came of it, and
could not do a second thing. With these she goes about it a step at a time: she walks over, looks, feeds it, sees
how it took that (in words, and in a picture when her model can look at one), and decides what next.

A session is one go at something (a visit to the cat): the tools for it, a key good for it alone, and what she did
in it. A member on an API calls them through her model's tool calls (gateway.with_tools_of); one on a CLI through
the MCP server ``nookling.mcp_servers.home``, which the CLI runs and which asks the home, over its own address,
with the session's key. Either way the tool runs here, in the home, on the house as it is.
"""

from __future__ import annotations

import base64
import json
import secrets
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from . import gateway, members, photos
from .tool_output import ToolOutput, output

HEADER = "x-home-key"
KINDS = ("openai", "anthropic", "claude_cli", "codex_cli", "grok_cli")  # connections that can call tools
SEES = ("anthropic", "claude_cli", "codex_cli")  # ...and that are handed the pictures the tools take
LASTS = 20 * 60  # seconds a session's key is good for
STEPS = 10  # tool calls in one session on an API, at most
SAID_MAX = 300  # characters of what a tool said, kept in the session's record


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    run: Callable[[Session, dict], Awaitable[str | ToolOutput]]


@dataclass
class Session:
    key: str
    life: Any
    member: dict
    tools: list[Tool]
    sees: bool
    until: float
    log: list[dict] = field(default_factory=list)  # each call: {tool, args, said}
    state: dict = field(default_factory=dict)  # what the tools keep between calls


SESSIONS: dict[str, Session] = {}


def can(conn: dict) -> bool:
    """Whether a member on this connection can call the home's tools."""
    return conn.get("kind") in KINDS


def open_(life, member: dict, conn: dict, tools: list[Tool], state: dict | None = None) -> Session:
    for key in [k for k, s in SESSIONS.items() if s.until < time.time()]:
        SESSIONS.pop(key, None)
    session = Session(
        key=secrets.token_urlsafe(24),
        life=life,
        member=member,
        tools=tools,
        sees=conn.get("kind") in SEES,
        until=time.time() + LASTS,
        state=dict(state or {}),
    )
    SESSIONS[session.key] = session
    return session


def close(session: Session) -> None:
    SESSIONS.pop(session.key, None)


def find(key: str | None) -> Session | None:
    session = SESSIONS.get(key or "")
    if session is None or session.until < time.time():
        return None
    return session


def specs(session: Session) -> list[dict]:
    return [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in session.tools]


async def call(session: Session, name: str, arguments: dict | None) -> ToolOutput:
    """One call of hers: what came of it. What she cannot do is said, not raised: she reads it and goes on."""
    tool = next((t for t in session.tools if t.name == name), None)
    args = arguments if isinstance(arguments, dict) else {}
    if tool is None:
        got = ToolOutput(f"没有这个工具：{name}")
    else:
        try:
            got = output(await tool.run(session, args))
        except ValueError as e:
            got = ToolOutput(f"做不了：{e}")
    if not session.sees:
        got = ToolOutput(got.text)
    session.log.append({"tool": name, "args": args, "said": got.text[:SAID_MAX]})
    return got


def as_json(got: ToolOutput) -> dict:
    """For the MCP server, over the home's address."""
    return {"text": got.text, "images": got.images}


def server(session: Session) -> dict:
    """The home's tools as an MCP server a CLI runs for this session (tools.claude_config and the rest)."""
    data_dir = session.life.db.path.parent
    try:
        url = json.loads((data_dir / photos.FILE).read_text(encoding="utf-8")).get("url", "")
    except (OSError, ValueError):
        url = ""
    return {
        "id": "home",
        "name": "家",
        "transport": "stdio",
        "command": sys.executable,
        "args": ["-m", "nookling.mcp_servers.home"],
        "env": {"NOOKLING_HOME_URL": url, "NOOKLING_HOME_KEY": session.key, "NOOKLING_MEMBER": session.member["id"]},
        "allowed": [t.name for t in session.tools],
        "timeout": 300,
    }


async def picture(session: Session, room: str, who: str | None = None) -> list[dict]:
    """A picture of the room as it is now (``who``: close, on that one), for a tool's answer; none for a member
    whose model is not handed pictures, or when the home cannot take one just now."""
    if not session.sees:
        return []
    life = session.life
    shot = None
    try:
        shot = await life.capture(life.db.path.parent, session.member["id"], room, **({"who": who} if who else {}))
        data = base64.b64encode(shot.read_bytes()).decode("ascii")
        return [{"data": data, "mime_type": "image/png" if shot.suffix.lower() == ".png" else "image/jpeg"}]
    except (photos.BadPhoto, OSError):
        return []
    finally:
        if shot is not None:
            shot.unlink(missing_ok=True)


async def run(life, member: dict, system: str, prompt: str, tools: list[Tool], *, by_owner: bool,
              state: dict | None = None) -> tuple[str, Session]:  # fmt: skip
    """She goes about something with these tools: her model calls them as it likes, then ends in words. Returns
    those words and the session (what she did in it)."""
    db = life.db
    conn = members.runs_on(db, member)
    session = open_(life, member, conn, tools, state)
    messages = [{"role": "user", "content": prompt}]
    try:
        if conn["kind"] in ("openai", "anthropic"):

            async def use(name: str, arguments: dict) -> ToolOutput:
                return await call(session, name, arguments)

            answer = await gateway.with_tools_of(
                db, conn, system, messages, specs(session), use, purpose="life", by_owner=by_owner,
                member=member["id"], steps=STEPS, max_tokens=1500,
            )  # fmt: skip
        else:
            answer = await gateway.ask(
                db, conn, system, messages, purpose="life", by_owner=by_owner, member=member["id"], max_tokens=1500,
                servers=[server(session)],
            )  # fmt: skip
        return answer.text, session
    finally:
        close(session)

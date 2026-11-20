"""家: the home's own tools (hometools.py; lively.md, 83), for a member on a CLI.

The CLI runs this for one go at something; it lists the tools the home has for her this time and passes each call
on to the home, which does it there, on the house as it is, and says what came of it (and shows it, in a picture,
when there is one). Nothing is done here.

Settings come from environment variables:
    NOOKLING_HOME_URL   the home's own address
    NOOKLING_HOME_KEY   the key for this one go: good for it alone, and for a while
    NOOKLING_MEMBER     who is doing it
"""

from __future__ import annotations

import asyncio
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

HEADER = "x-home-key"  # hometools.HEADER
WAIT = 280  # seconds: walking over and a picture can take a while


def _ask(method: str, path: str, body: dict | None = None) -> dict:
    url = os.environ.get("NOOKLING_HOME_URL", "").rstrip("/") + path
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = Request(url, data=data, method=method, headers={HEADER: os.environ.get("NOOKLING_HOME_KEY", "")})
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urlopen(request, timeout=WAIT) as response:  # noqa: S310 - the home's own address, on this computer
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as e:
        if e.code in (401, 404):
            return {"tools": [], "text": "这回的事已经结束了，家里的工具用不了了。"}
        return {"tools": [], "text": f"家里没回应（{e.code}）。"}
    except (URLError, OSError, ValueError) as e:
        return {"tools": [], "text": f"联系不上家里：{e}"}


async def list_tools(ctx, params) -> types.ListToolsResult:
    got = await asyncio.to_thread(_ask, "GET", "/api/hometools/tools")
    return types.ListToolsResult(
        tools=[
            types.Tool(name=t["name"], description=t["description"], input_schema=t["input_schema"])
            for t in got.get("tools", [])
        ]
    )


async def call_tool(ctx, params) -> types.CallToolResult:
    got = await asyncio.to_thread(
        _ask, "POST", "/api/hometools/call", {"name": params.name, "arguments": params.arguments or {}}
    )
    content: list = [types.TextContent(type="text", text=str(got.get("text") or ""))]
    content += [
        types.ImageContent(type="image", data=im["data"], mime_type=im["mime_type"]) for im in got.get("images", [])
    ]
    return types.CallToolResult(content=content)


server = Server("home", on_list_tools=list_tools, on_call_tool=call_tool)


async def main() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())

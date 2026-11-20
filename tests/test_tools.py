"""Tools (n4-takeover.md 5, models.md 5 and 6): MCP servers, the furniture they sit on and who may use it, API
members calling them, CLI configurations, the settings from before moved over. A tiny MCP server runs as a real
subprocess; models are fakes."""

import asyncio
import json
import sys
import textwrap

import httpx2
import pytest
from fastapi.testclient import TestClient

from nookling import connections, gateway, members, owner, tools
from nookling.app import create_app
from nookling.db import Database
from nookling.furniture import PlacementError
from nookling.house import House
from nookling.plugins.cli import claude, codex, grok

SERVER = textwrap.dedent(
    """
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("测试工具")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def echo(text: str) -> str:
        "把话说回来"
        return f"你说：{text}"

    @server.tool()
    def write_note(text: str) -> str:
        "写一条笔记"
        return "写好了"

    if __name__ == "__main__":
        server.run()
    """
)


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


@pytest.fixture
def server_file(tmp_path):
    path = tmp_path / "echo_server.py"
    path.write_text(SERVER, encoding="utf-8")
    return path


def family(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    return conn, a, b


def add_echo(db, server_file, members_=()):
    """回声: TVs can carry it, and the fun room's TV has it on, for ``members_`` only."""
    tools.change(db, {"add": {"id": "echo", "name": "回声", "command": sys.executable, "args": [str(server_file)],
                              "env": "SECRET_TOKEN=abcdefghijklmnop"}})  # fmt: skip
    house = House(db)
    house.ensure(members.all_(db))
    house.set_kind_tools("base/tv", ["echo"])
    tv = next(p for p in house.pieces if p["type"] == "base/tv")
    house.edit_piece(tv["id"], {"tool": "echo", "on": True, "users": list(members_)})
    return house, tv


def test_a_server_is_registered_and_its_secrets_never_shown(db, server_file):
    add_echo(db, server_file)
    view = tools.view(db)
    assert view["servers"][0]["env"] == {"SECRET_TOKEN": "…mnop"} and "abcdefghijklmnop" not in json.dumps(view)
    for bad in ({"add": {"id": "Bad_id", "command": "x"}}, {"add": {"id": "echo", "command": "x"}},
                {"add": {"id": "web", "transport": "http", "url": "ftp://x"}}, {"add": {"id": "nocmd"}},
                {"server": {"id": "echo", "modes": {"x": "sometimes"}}}):  # fmt: skip
        with pytest.raises(tools.ToolError):
            tools.change(db, bad)
    tools.change(db, {"server": {"id": "echo", "env": ""}})  # empty: kept
    assert tools.get(db, "echo")["env"] == {"SECRET_TOKEN": "abcdefghijklmnop"}
    tools.change(db, {"delete": "echo"})
    assert tools.servers(db) == []


def test_asking_the_server_finds_its_tools_read_only_ones_ready(db, server_file):
    add_echo(db, server_file)
    asyncio.run(tools.discover(db, "echo"))
    found = {t["name"]: t for t in tools.get(db, "echo")["tools"]}
    assert found["echo"]["mode"] == "read" and found["write_note"]["mode"] == "approve"
    assert found["echo"]["schema"]["properties"]["text"]["type"] == "string"
    tools.change(db, {"server": {"id": "echo", "modes": {"echo": "off"}}})
    asyncio.run(tools.discover(db, "echo"))  # again: the owner's choice stays
    assert {t["name"]: t["mode"] for t in tools.get(db, "echo")["tools"]}["echo"] == "off"


def test_she_uses_only_read_only_tools_given_to_her(db, server_file):
    _, a, b = family(db)
    add_echo(db, server_file, [a["id"]])
    asyncio.run(tools.discover(db, "echo"))
    assert [s["name"] for s in tools.specs(db, a["id"])] == ["echo__echo"] and tools.specs(db, b["id"]) == []
    assert tools.cli_servers(db, a["id"])[0]["allowed"] == ["echo"]
    got = asyncio.run(tools.call(db, members.get(db, a["id"]), "echo__echo", {"text": "木星"}))
    assert got.startswith(tools.NOTICE) and "你说：木星" in got
    refused = asyncio.run(tools.call(db, members.get(db, a["id"]), "echo__write_note", {"text": "x"}))
    assert "不能给你用" in refused
    act = db.one("SELECT * FROM activities WHERE action = 'tool'")
    assert (act["member"], act["status"]) == (a["id"], "done") and "回声" in act["summary"] and "木星" in act["reason"]


def test_an_api_member_calls_a_tool_before_she_answers(db, monkeypatch):
    conn, a, _ = family(db)
    seen, calls = [], []

    def provider(request):
        body = json.loads(request.content)
        seen.append(body)
        if len(seen) == 1:
            call = {"id": "c1", "type": "function", "function": {"name": "echo__echo", "arguments": '{"text": "木星"}'}}
            return httpx2.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [call]}}]})
        return httpx2.Response(200, json={"choices": [{"message": {"content": "原来如此"}}]})

    async def fake_call(db_, member, name, arguments, *, house=None, tell=None):
        calls.append((member["id"], name, arguments))
        return "你说：木星"

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(provider))
    monkeypatch.setattr(
        tools,
        "specs",
        lambda db_, mid, house=None: [
            {"name": "echo__echo", "description": "回声", "input_schema": {"type": "object"}}
        ],
    )
    monkeypatch.setattr(tools, "call", fake_call)
    msgs = [{"role": "user", "content": "木星怎么了"}]
    answer = asyncio.run(
        gateway.ask(db, conn, "你是大阪", msgs, purpose="chat", by_owner=True, member=a["id"], with_tools=True)
    )
    assert answer.text == "原来如此" and calls == [(a["id"], "echo__echo", {"text": "木星"})]
    assert seen[0]["tools"][0]["function"]["name"] == "echo__echo"
    assert seen[1]["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": "你说：木星"}
    assert db.one("SELECT count(*) AS n FROM calls")["n"] == 2  # each step in the ledger
    asyncio.run(gateway.ask(db, conn, "x", msgs, purpose="chat", by_owner=True, member=a["id"]))
    assert "tools" not in seen[-1]  # without with_tools, no tools


def test_she_stops_calling_after_a_few_and_answers(db, monkeypatch):
    conn, a, _ = family(db)
    seen = []

    def provider(request):
        body = json.loads(request.content)
        seen.append(body)
        if "tools" in body:
            call = {"id": f"c{len(seen)}", "type": "function", "function": {"name": "echo__echo", "arguments": "{}"}}
            return httpx2.Response(200, json={"choices": [{"message": {"content": "", "tool_calls": [call]}}]})
        return httpx2.Response(200, json={"choices": [{"message": {"content": "好了"}}]})

    async def fake_call(*args, **kw):
        return "又一次"

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(provider))
    monkeypatch.setattr(
        tools, "specs", lambda db_, mid, house=None: [{"name": "echo__echo", "description": "", "input_schema": {}}]
    )
    monkeypatch.setattr(tools, "call", fake_call)
    answer = asyncio.run(gateway.ask(db, conn, "s", [{"role": "user", "content": "x"}], purpose="chat", by_owner=True,
                                     member=a["id"], with_tools=True))  # fmt: skip
    assert answer.text == "好了" and len(seen) == tools.STEPS + 1


def test_anthropic_tool_results_go_back_as_one_turn():
    from nookling.gateway import anthropic_api

    (turn,) = anthropic_api.tool_results([{"id": "t1"}, {"id": "t2"}], ["一", "二"])
    assert turn["role"] == "user" and [b["tool_use_id"] for b in turn["content"]] == ["t1", "t2"]


def test_tools_brought_over_with_only_their_names_are_asked_once(db, server_file):
    family(db)
    tools.change(db, {"add": {"id": "echo", "name": "回声", "command": sys.executable, "args": [str(server_file)]}})
    asyncio.run(tools.discover(db, "echo"))
    items = tools.servers(db)
    name = items[0]["tools"][0]["name"]
    items[0]["tools"] = [
        {"name": name, "description": "", "schema": {"type": "object", "properties": {}}, "mode": "off"}
    ]
    tools._save(db, items)
    asyncio.run(tools.ask_the_unasked(db))
    tool = next(t for t in tools.get(db, "echo")["tools"] if t["name"] == name)
    assert tool["title"] and tool["schema"]["properties"] and tool["mode"] == "off"  # the owner's choice stays
    before = tools.servers(db)
    asyncio.run(tools.ask_the_unasked(db))
    assert tools.servers(db) == before


def test_cli_members_get_their_tools_in_their_own_configuration():
    servers = [{"id": "reader", "transport": "stdio", "command": "uv", "args": ["run", "x.py"], "env": {"K": "v"},
                "headers": {}, "allowed": ["read_post"], "timeout": 120}]  # fmt: skip
    cmd = claude.build(["claude"], {}, "sys.md", False, servers, "mcp.json")
    assert (
        cmd[cmd.index("--mcp-config") + 1] == "mcp.json"
        and cmd[cmd.index("--allowedTools") + 1] == "mcp__reader__read_post"
    )
    assert tools.claude_config(servers)["mcpServers"]["reader"]["command"] == "uv"
    cx = codex.build(["codex"], {}, "sys", [], servers)
    assert 'mcp_servers.reader.enabled_tools=["read_post"]' in cx and "code_mode_host" not in cx
    assert "code_mode_host" in codex.build(["codex"], {}, "sys")
    gk = grok.build(["grok"], {}, "sys", "p.txt", servers)
    assert "MCPTool(reader__read_post)" in gk and "use_tool" not in gk[gk.index("--disallowed-tools") + 1]
    assert "[mcp_servers.reader]" in tools.grok_config(servers) and '"K" = "v"' in tools.grok_config(servers)


def test_a_tool_on_furniture_takes_her_there(db, server_file):
    _, a, b = family(db)
    house, tv = add_echo(db, server_file, [a["id"]])
    assert tools.house_go(house, a["id"], "echo")
    where = house.where[a["id"]]
    assert where["room"] == tv["room"] and "why" not in where  # nothing left for anyone to undo
    sofa = next(p for p in house.pieces if p["id"] == where["piece"])  # the TV is watched from the sofa
    assert sofa["type"] == "base/sofa" and where["does"] == "watch"
    assert not tools.house_go(house, b["id"], "echo")  # not hers to use
    assert not tools.house_go(house, a["id"], "reader")  # nothing has that here


def test_in_the_middle_of_an_activity_walking_over_keeps_her_busy(db, server_file):
    _, a, _ = family(db)
    house, _ = add_echo(db, server_file, [a["id"]])
    house.hold(a["id"], "activity")
    assert tools.house_go(house, a["id"], "echo")
    assert house.where[a["id"]]["why"] == "activity"


def test_a_seat_taken_sends_her_to_the_next_piece_with_the_tool(db, server_file):
    _, a, b = family(db)
    house, _ = add_echo(db, server_file, [a["id"]])
    first, second = [p for p in house.pieces if [s.get("pose") for s in house.spots(p)] == ["sit"]][:2]
    house.tool_pieces = lambda sid, mid: [first, second]
    house.wander(b["id"], "seat", first, 0)
    assert tools.house_go(house, a["id"], "echo")
    assert house.where[a["id"]]["piece"] == second["id"]


def test_each_piece_turns_a_tool_on_for_whom_it_says(db, server_file):
    _, a, b = family(db)
    house, tv = add_echo(db, server_file)
    asyncio.run(tools.discover(db, "echo"))
    assert tools.specs(db, a["id"]) == []  # on, but for nobody
    house.edit_piece(tv["id"], {"tool": "echo", "users": None})  # the fun room: everyone's
    assert [s["name"] for s in tools.specs(db, b["id"])] == ["echo__echo"]
    house.edit_piece(tv["id"], {"tool": "echo", "on": False})  # this TV does without it
    assert tools.specs(db, a["id"]) == [] and "echo" not in tv["tools"]
    house.set_kind_tools("base/desk", ["echo"])  # desks can carry it: none has it yet
    assert house.tool_pieces("echo", a["id"]) == []
    mine = next(p for p in house.pieces if p["type"] == "base/desk" and house.room(p["room"]).get("owner") == a["id"])
    house.edit_piece(mine["id"], {"tool": "echo", "on": True})  # her bedroom's desk: hers alone by default
    assert [p["id"] for p in house.tool_pieces("echo", a["id"])] == [mine["id"]]
    assert house.tool_pieces("echo", b["id"]) == []
    with pytest.raises(PlacementError, match="接不了"):
        house.edit_piece(mine["id"], {"tool": "reader", "on": True})
    house.set_kind_tools("base/desk", [])  # desks can no longer carry it: it goes off hers
    assert "echo" not in mine["tools"]


def test_the_settings_from_before_move_onto_the_furniture(db):
    _, a, b = family(db)
    house = House(db)
    house.ensure(members.all_(db))
    tv = next(p for p in house.pieces if p["type"] == "base/tv")
    tv["functions"] = ["video.watch"]
    tool = [{"name": "go", "description": "", "schema": {}, "mode": "read"}]
    old = [
        {"id": "video", "name": "看视频", "function": "video.watch", "members": [a["id"]], "enabled": True, "tools": tool},
        {"id": "reader", "name": "读网页", "function": "web.read", "members": [a["id"], b["id"]], "enabled": True,
         "tools": tool},
    ]  # fmt: skip
    tools._save(db, old)
    assert tools.move_over(db, house) and not tools.move_over(db, house)  # once
    assert all("function" not in s and "members" not in s for s in tools.servers(db))
    kinds = house.all_kinds()
    assert kinds["base/tv"]["tools"] == ["video"] and "reader" in kinds["base/computer"]["tools"]
    assert tv["users"] == [a["id"]] and "functions" not in tv  # only she could watch
    computers = [p for p in house.pieces if p["type"] == "base/computer"]
    for p in computers:  # both could read: the bedrooms' stay their owners', the rest everyone's
        assert p.get("users") is None
    assert tools.move_to_pieces(db, house) and not tools.move_to_pieces(db, house)  # then each piece, once
    assert tv["tools"] == {"video": {"users": [a["id"]]}} and "users" not in tv
    assert all(p["tools"] == {"reader": {"users": None}} for p in computers)
    assert {s["id"] for s, _ in tools.usable(db, a["id"], house)} == {"video", "reader"}
    assert {s["id"] for s, _ in tools.usable(db, b["id"], house)} == {"reader"}
    sofa = house.put("base/sofa", "living")
    house.save()
    assert not tools.move_to_pieces(db, House(db)) and "tools" not in sofa  # a new piece has none on


def test_the_settings_page(db, server_file):
    family(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    view = c.get("/api/tools").json()
    assert {p["id"] for p in view["presets"]} == {"reader", "browse", "bilibili", "youtube", "xiaoheihe", "phone"}
    assert view["on"] == {}
    assert (tools.BUILT_IN / "reader.py").is_file() and (tools.BUILT_IN / "video.py").is_file()
    made = c.put(
        "/api/tools",
        json={"add": {"id": "echo", "name": "回声", "command": sys.executable, "args": [str(server_file)]}},
    )
    assert made.json()["servers"][0]["id"] == "echo"
    assert c.put("/api/tools", json={"add": {"id": "echo", "command": "x"}}).status_code == 400
    assert [t["name"] for t in c.post("/api/tools/echo/discover").json()["servers"][0]["tools"]] == [
        "echo",
        "write_note",
    ]
    assert c.post("/api/tools/nothing/discover").status_code == 400


def test_a_pasted_configuration_adds_every_server_in_it(db, server_file):
    config = json.dumps({"mcpServers": {
        "Echo Server": {"command": sys.executable, "args": [str(server_file)], "env": {"SECRET_TOKEN": "abcdefghijklmnop"}},
        "remote": {"url": "https://mcp.example.test/mcp", "headers": {"Authorization": "Bearer abcdefghijklmnop"}},
        "old": {"type": "sse", "url": "https://x.test/sse"},
        "broken": {"args": ["x"]},
        "9lives": {"command": "uvx", "args": ["nine"]},
    }})  # fmt: skip
    done = tools.import_config(db, config)
    assert done["added"] == ["echo-server", "remote", "mcp-9lives"]
    assert any("SSE" in s for s in done["skipped"]) and any(s.startswith("broken：") for s in done["skipped"])
    echo, remote, nine = tools.servers(db)
    assert (echo["name"], echo["env"]) == ("Echo Server", {"SECRET_TOKEN": "abcdefghijklmnop"})
    assert (remote["transport"], remote["url"]) == ("http", "https://mcp.example.test/mcp")
    assert "abcdefghijklmnop" not in json.dumps(tools.view(db))
    again = tools.import_config(db, {"Echo Server": {"command": "x"}})  # the names alone; the id is taken
    assert again["added"] == ["echo-server-2"]
    for bad in ("not json", "[1, 2]", "{}"):
        with pytest.raises(tools.ToolError):
            tools.import_config(db, bad)


def test_the_overview_shows_each_tool_where_it_is_and_who_may_use_it(db, server_file):
    _, a, b = family(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    made = c.post(
        "/api/tools/import",
        json={"config": {"mcpServers": {"echo": {"command": sys.executable, "args": [str(server_file)]}}}},
    )
    assert made.json()["added"] == ["echo"] and made.json()["servers"][0]["id"] == "echo"
    first = c.get("/api/extensions").json()
    assert first["servers"][0]["problem"] == "还没问过它有哪些工具" and {p["name"] for p in first["plugins"]} >= {"cli"}
    c.post("/api/tools/echo/discover")
    assert c.get("/api/extensions").json()["servers"][0]["problem"] == "还没在哪件家具上打开"
    c.put("/api/kinds/tools", json={"kind": "base/tv", "tools": ["echo"]})
    tv = next(p for p in c.get("/api/interactions").json()["kinds"] if p["id"] == "base/tv")["placed"][0]
    c.put(f"/api/house/pieces/{tv['id']}", json={"tool": "echo", "on": True, "users": [a["id"]]})
    echo = c.get("/api/extensions").json()["servers"][0]
    assert echo["problem"] == "" and echo["kinds"] == ["电视"] and echo["who"] == ["大阪"]
    assert echo["places"] == [{"kind": "电视", "room": tv["room"], "users": ["大阪"]}]
    assert [t["mode"] for t in echo["tools"]] == ["read", "approve"]
    assert c.post("/api/tools/import", json={"config": "nope"}).status_code == 400


def test_a_new_home_never_has_tools_turned_on_behind_its_back(db):
    family(db)
    house = House(db)
    house.ensure(members.all_(db))
    tools.move_to_pieces(db, house)  # the first start: nothing carried yet, nothing to move; done
    house.set_kind_tools("base/sofa", ["video"])  # later the owner says sofas can carry it
    assert not tools.move_to_pieces(db, House(db))  # a restart turns it on nowhere
    assert all("video" not in (p.get("tools") or {}) for p in House(db).pieces)


def test_grok_may_reach_her_tools_and_nothing_else():
    rules = tools.grok_rules(
        [{"id": "pad", "allowed": ["read_it"], "tools": [{"name": "read_it"}, {"name": "post_it"}]}]
    )
    assert rules[:4] == ["--allow", "search_tool", "--allow", "use_tool"]
    assert "MCPTool(pad__read_it)" in rules and rules[rules.index("MCPTool(pad__post_it)") - 1] == "--deny"
    assert "Read" not in rules  # Grok counts search_tool as reading; its file tools are removed in cli/grok.py
    assert "read_file" in grok.DISALLOWED_TOOLS and "run_terminal_cmd" in grok.DISALLOWED_TOOLS

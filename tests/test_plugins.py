"""Plugins and the CLI subscriptions (n4-takeover.md, 1 and 2). The CLIs are a fake program that writes down
how it was run and answers in each one's format."""

import asyncio
import json
import sqlite3
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from nookling import connections, gateway, members, owner, plugins
from nookling import db as dbmod
from nookling.app import create_app
from nookling.db import Database
from nookling.plugins.cli import claude, codex, grok, run

FAKE = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path
    sys.stdin.reconfigure(encoding="utf-8")  # as the real programs read and write
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    stdin = sys.stdin.read()
    if args[:2] == ["sessions", "delete"]:
        with open(os.environ["FAKE_SEEN"] + ".deleted", "a", encoding="utf-8") as f:
            f.write(args[2] + ";")
        sys.exit(0)
    seen = {"args": args, "cwd": os.getcwd(), "stdin": stdin, "memory": os.environ.get("GROK_MEMORY")}
    if "--system-prompt-file" in args:
        seen["system"] = Path(args[args.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
    if "--prompt-file" in args:
        seen["prompt"] = Path(args[args.index("--prompt-file") + 1]).read_text(encoding="utf-8")
    Path(os.environ["FAKE_SEEN"]).write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    mode = os.environ.get("FAKE_MODE", "")
    if mode == "fail":
        sys.stderr.write("not logged in")
        sys.exit(3)
    if "exec" in args:
        print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
        print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "（Codex）在呢"}}))
        used = {"input_tokens": 900, "cached_input_tokens": 400, "output_tokens": 20}
        print(json.dumps({"type": "turn.completed", "usage": used}))
    elif "--prompt-file" in args:
        print(json.dumps({"type": "text", "data": "我查一下"}))
        print(json.dumps({"type": "tool_call", "toolName": "x"}))
        print(json.dumps({"type": "text", "data": "（Grok）在呢"}))
        print(json.dumps({"type": "end", "sessionId": "s1"}))
    else:
        print(json.dumps({"type": "result", "is_error": mode == "error", "result": "（Claude）在呢",
                          "usage": {"input_tokens": 10, "cache_read_input_tokens": 500, "output_tokens": 30},
                          "modelUsage": {"claude-haiku-5-5": {"outputTokens": 9},
                                         "claude-opus-5-5": {"outputTokens": 30}},
                          "session_id": "x"}, ensure_ascii=False))
    """
)


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """The fake CLI, standing in for claude / codex / grok; returns what it saw on its last run."""
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE, encoding="utf-8")
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_SEEN", str(seen))
    monkeypatch.setattr(run, "command", lambda name, given="": [sys.executable, str(script)])
    return lambda: json.loads(seen.read_text(encoding="utf-8"))


def cli_home(db, kind="claude_cli", **conn):
    plugins.switch(db, "cli", True)
    c = connections.add(db, {"name": kind, "kind": kind, "model": "", **conn})
    m = members.add(db, {"name": "大阪", "connection_id": c["id"]})
    return c, m


def ask(db, conn, member):
    msgs = [{"role": "user", "content": "@大阪 在吗"}]
    return asyncio.run(gateway.ask(db, conn, "你是大阪。", msgs, purpose="chat", by_owner=True, member=member["id"]))


def test_plugins_are_off_until_turned_on(db):
    assert "cli" in plugins.available() and plugins.enabled(db) == set() and plugins.kinds(db) == {}
    with pytest.raises(connections.BadConnection):
        connections.add(db, {"name": "c", "kind": "claude_cli", "model": ""})
    plugins.switch(db, "cli", True)
    assert set(plugins.kinds(db)) == {"claude_cli", "codex_cli", "grok_cli", "opencode_cli", "other_cli"}
    c = connections.add(db, {"name": "c", "kind": "claude_cli", "model": "", "base_url": "x", "api_key": "k"})
    assert (c["base_url"], c["api_key"], c["price_in"], c["price_out"], c["command"]) == ("", "", 0.0, 0.0, "")
    plugins.switch(db, "cli", False)
    assert plugins.view(db)[0]["on"] is False
    with pytest.raises(KeyError):
        plugins.switch(db, "no-such-plugin", True)


def test_claude_code_runs_in_her_folder_with_nothing_of_the_owners(db, fake):
    c, m = cli_home(db, "claude_cli", model="opus", effort="high")
    answer = ask(db, c, m)
    seen = fake()
    assert (answer.text, answer.model, answer.cost) == ("（Claude）在呢", "claude-opus-5-5", 0.0)
    assert answer.usage.cache_read_tokens == 500
    args = seen["args"]
    for flag in ("-p", "--no-session-persistence", "--strict-mcp-config"):
        assert flag in args
    assert args[args.index("--setting-sources") + 1] == "project" and args[args.index("--tools") + 1] == ""
    assert args[args.index("--model") + 1] == "opus" and args[args.index("--effort") + 1] == "high"
    assert seen["system"] == "你是大阪。" and seen["stdin"] == "@大阪 在吗"
    folder = db.path.parent / "plugins" / "cli" / m["id"]
    assert seen["cwd"] == str(folder) and list(folder.iterdir()) == []  # the system prompt file is gone
    call = db.one("SELECT * FROM calls ORDER BY id DESC LIMIT 1")
    assert (call["member"], call["cost"], call["error"]) == (m["id"], 0.0, None)


def test_codex_runs_with_every_tool_off_and_nothing_saved(db, fake):
    c, m = cli_home(db, "codex_cli")
    answer = ask(db, c, m)
    args = fake()["args"]
    assert answer.text == "（Codex）在呢" and answer.usage.input_tokens == 500 and answer.model == "codex"
    for flag in ("--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check"):
        assert flag in args
    assert 'web_search="disabled"' in args and 'developer_instructions="你是大阪。"' in args
    assert {args[i + 1] for i, a in enumerate(args) if a == "--disable"} >= {"shell_tool", "code_mode_host"}
    assert args[-1] == "-" and "-m" not in args


def test_grok_reads_its_prompt_from_a_file_with_memory_off(db, fake, tmp_path):
    c, m = cli_home(db, "grok_cli")
    answer = ask(db, c, m)
    seen = fake()
    assert answer.text == "（Grok）在呢"  # what it said before looking something up is dropped
    assert seen["prompt"] == "@大阪 在吗" and seen["memory"] == "0" and "--disable-web-search" in seen["args"]
    assert (tmp_path / "seen.json.deleted").read_text(encoding="utf-8") == "s1;"  # its session, deleted again
    assert list((db.path.parent / "plugins" / "cli" / m["id"]).iterdir()) == []


def test_what_goes_wrong_is_said_and_written_down(db, fake, monkeypatch):
    c, m = cli_home(db, "claude_cli")
    monkeypatch.setenv("FAKE_MODE", "fail")
    with pytest.raises(gateway.ModelError, match="not logged in"):
        ask(db, c, m)
    monkeypatch.setenv("FAKE_MODE", "error")
    with pytest.raises(gateway.ModelError, match="在呢"):
        ask(db, c, m)
    plugins.switch(db, "cli", False)
    with pytest.raises(gateway.ModelError, match="插件"):
        ask(db, c, m)
    errors = [r["error"] for r in db.all("SELECT error FROM calls ORDER BY id")]
    assert len(errors) == 3 and all(errors)


def test_a_program_that_is_not_there(tmp_path, monkeypatch):
    monkeypatch.setattr(run.shutil, "which", lambda name: None)
    monkeypatch.setattr(run, "KNOWN_LOCATIONS", {})
    with pytest.raises(gateway.ModelError, match="找不到 claude"):
        run.command("claude")
    assert run.command("claude", " D:/tools/claude.exe ") == ["D:/tools/claude.exe"]


def test_turns_become_one_prompt():
    assert run.prompt_of([{"role": "user", "content": "你好"}]) == "你好"
    two = run.prompt_of(
        [{"role": "user", "content": "a"}, {"role": "assistant", "content": [{"type": "text", "text": "b"}]}]
    )
    assert two == "[对方] a\n\n[你] b"
    assert claude.parse('noise\n{"type": "result", "result": "嗯"}', "").text == "嗯"
    assert codex.parse('{"type": "item.completed", "item": {"type": "agent_message", "text": "嗯"}}', "m").text == "嗯"
    with pytest.raises(gateway.ModelError):
        grok.parse('{"type": "text", "data": "嗯"}', "")  # never ended


def test_the_old_table_is_rebuilt_without_losing_whose_connection_is_whose(tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    con = sqlite3.connect(folder / dbmod.FILE)
    for number, _, sql in dbmod.migrations()[:12]:
        con.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")
    con.execute("PRAGMA foreign_keys = ON")
    con.execute(
        "INSERT INTO connections (id, name, kind, model, created_at) VALUES (1, 'x', 'openai', 'm', '2026-10-31')"
    )
    con.execute("INSERT INTO members (id, name, connection_id, created_at) VALUES ('m-1', '大阪', 1, '2026-10-31')")
    con.commit()
    con.close()
    d = Database.open(folder)
    assert d.version >= 13 and d.one("SELECT connection_id FROM members")["connection_id"] == 1
    assert connections.get(d, 1)["command"] == ""
    d.close()


def test_the_settings_page_switches_plugins_and_lists_kinds(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    kinds = ["Claude Code（订阅）", "Codex（订阅）", "Grok（订阅）", "opencode", "其他命令行 agent"]
    assert c.get("/api/plugins").json()["plugins"][0] == {
        "name": "cli",
        "title": "CLI 订阅",
        "about": plugins.available()["cli"].about,
        "tagline": "用电脑上登录好的 CLI 订阅说话",
        "i18n": plugins.available()["cli"].i18n,
        "on": False,
        "kinds": kinds,
        "brings": [{"what": "connection", "label": k} for k in kinds],
        "settings": False,
        "outside": False,
        "source": "",
        "trouble": "",
        "art": "/static/art/cli.svg",
    }
    kinds = {k["id"]: k for k in c.get("/api/connections").json()["kinds"]}
    assert kinds["openai"]["on"] and not kinds["claude_cli"]["on"] and kinds["claude_cli"]["command"]
    # paid by subscription, said as a flag the page reads, not found in the label's words
    assert [k for k, v in kinds.items() if v.get("subscription")] == ["claude_cli", "codex_cli", "grok_cli"]
    assert c.post("/api/connections", json={"name": "c", "kind": "codex_cli", "model": ""}).status_code == 400
    assert c.put("/api/plugins/cli", json={"on": True}).json()["plugins"][0]["on"] is True
    made = c.post("/api/connections", json={"name": "c", "kind": "codex_cli", "model": "", "command": "D:/codex"})
    assert made.json()["command"] == "D:/codex" and made.json()["key_hint"] == ""
    assert c.put("/api/plugins/nothing", json={"on": True}).status_code == 404


def test_a_picture_reaches_claude_and_codex_but_not_grok(db, fake, tmp_path):
    picture = tmp_path / "cat.jpg"
    picture.write_bytes(b"\xff\xd8 cat")
    c, m = cli_home(db, "claude_cli")
    asyncio.run(gateway.look(db, c, picture, "这是什么？", member=m["id"]))
    seen = fake()
    line = json.loads(seen["stdin"])
    assert "--input-format" in seen["args"] and line["message"]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert line["message"]["content"][1]["text"] == "这是什么？"
    codex_conn = connections.add(db, {"name": "cx", "kind": "codex_cli", "model": ""})
    asyncio.run(gateway.look(db, codex_conn, picture, "这是什么？"))
    args = fake()["args"]
    assert args[args.index("--image") + 1] == str(picture) and args[-1] == "-"
    grok_conn = connections.add(db, {"name": "gk", "kind": "grok_cli", "model": ""})
    with pytest.raises(gateway.ModelError, match="不能看图"):
        asyncio.run(gateway.look(db, grok_conn, picture, "这是什么？"))


def test_a_card_without_a_tagline_takes_the_first_sentence_of_what_it_says():
    assert plugins.first_sentence("家人们可以画画：群里有人请她画。") == "家人们可以画画"
    assert plugins.first_sentence("A recall engine: finds memories.") == "A recall engine"
    assert plugins.first_sentence("没有句号") == "没有句号"
    assert all(p.tagline and p.i18n["en"]["title"] for p in plugins.built_in().values())

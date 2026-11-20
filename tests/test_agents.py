"""Other command-line agents as a member's mind (plug-points.md, 3): opencode, and any agent the owner describes."""

import asyncio
import json
import sys
import textwrap

import pytest

from nookling import connections, gateway, members, owner, plugins
from nookling.db import Database
from nookling.plugins.cli import opencode, run

# Stands in for the program: says back what it was given, and answers the way it is told to.
FAKE = textwrap.dedent(
    """
    import json, os, sys
    from pathlib import Path
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    seen = {"args": sys.argv[1:], "cwd": os.getcwd(), "stdin": sys.stdin.read(),
            "env": {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_")}}
    Path(os.environ["FAKE_SEEN"]).write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    sys.stdout.write(os.environ.get("FAKE_OUT", ""))
    """
)


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    plugins.switch(d, "cli", True)
    yield d
    d.close()


@pytest.fixture
def program(tmp_path, monkeypatch):
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE, encoding="utf-8")
    seen = tmp_path / "seen.json"
    monkeypatch.setenv("FAKE_SEEN", str(seen))
    monkeypatch.setattr(run, "command", lambda name, given="": [sys.executable, str(script)])

    def says(out: str):
        monkeypatch.setenv("FAKE_OUT", out)

    program.says = says
    program.seen = lambda: json.loads(seen.read_text(encoding="utf-8"))
    return program


def ask(db, conn, member, with_tools=False):
    msgs = [{"role": "user", "content": "@大阪 在吗"}]
    return asyncio.run(gateway.ask(db, conn, "你是大阪。", msgs, purpose="chat", by_owner=True,
                                   member=member["id"], with_tools=with_tools))  # fmt: skip


def lines(*events) -> str:
    return "\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n"


def test_opencode_runs_with_every_tool_denied_and_her_prompt_as_its_agent(db, program):
    conn = connections.add(db, {"name": "oc", "kind": "opencode_cli", "model": "deepseek/deepseek-chat"})
    m = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    program.says(lines(
        {"type": "step_start", "part": {}},
        {"type": "text", "part": {"text": "（opencode）"}},
        {"type": "text", "part": {"text": "在呢"}},
        {"type": "step_finish", "part": {"tokens": {"input": 900, "output": 20, "reasoning": 5, "cache": {"read": 400, "write": 0}}}},
    ))  # fmt: skip
    answer = ask(db, conn, m)
    assert answer.text == "（opencode）在呢"
    seen = program.seen()
    assert seen["args"] == ["run", "--format", "json", "--agent", "nookling", "--model", "deepseek/deepseek-chat"]
    assert "@大阪 在吗" in seen["stdin"] and seen["cwd"].endswith(m["id"])  # in her own folder
    env = seen["env"]
    assert json.loads(env["OPENCODE_PERMISSION"]) == {"*": "deny"}
    given = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert given["permission"] == {"*": "deny"} and given["agent"]["nookling"]["permission"] == {"*": "deny"}
    assert given["agent"]["nookling"]["prompt"] == "你是大阪。"
    assert {env[k] for k in ("OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_PROJECT_CONFIG", "OPENCODE_PURE")} == {
        "1"
    }
    call = db.one("SELECT * FROM calls")
    assert (call["input_tokens"], call["cache_read_tokens"], call["output_tokens"], call["cost"]) == (900, 400, 25, 0.0)


def test_opencode_says_what_went_wrong(db, program):
    conn = connections.add(db, {"name": "oc", "kind": "opencode_cli", "model": ""})
    m = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    program.says(lines({"type": "error", "error": {"type": "unknown", "message": "没有登录 deepseek"}}))
    with pytest.raises(gateway.ModelError, match="没有登录 deepseek"):
        ask(db, conn, m)
    program.says(lines({"type": "step_finish", "part": {"tokens": {}}}))
    with pytest.raises(gateway.ModelError, match="没有回话"):
        ask(db, conn, m)
    assert "--model" not in program.seen()["args"]  # no model given: its own default
    with pytest.raises(gateway.ModelError, match="不能看图"):
        asyncio.run(
            opencode.complete(
                conn, "x", [{"role": "user", "content": [{"type": "image", "path": "a.png"}]}], 100, db=db
            )
        )


def test_another_agent_needs_the_owner_to_confirm_it(db):
    body = {
        "name": "aider",
        "kind": "other_cli",
        "model": "",
        "command": "aider",
        "options": {"args": "--message-file\n-"},
    }
    with pytest.raises(connections.BadConnection, match="确认了才能加"):
        connections.add(db, body)
    c = connections.add(db, {**body, "confirm_risk": True})
    assert json.loads(c["options"]) == {
        "args": ["--message-file", "-"],
        "prompt_via": "stdin",
        "answer": "text",
        "field": "",
    }
    for bad in ({"answer": "json"}, {"prompt_via": "pipe"}, {"args": ["x" * 400]}):
        with pytest.raises(connections.BadConnection):
            connections.change(db, c["id"], {**body, "options": bad})
    kinds = {k: v for k, v in plugins.kinds(db).items()}
    assert kinds["other_cli"].risky and not kinds["opencode_cli"].risky


def test_another_agent_gets_its_prompt_and_answers_the_way_it_was_described(db, program):
    def agent(**options):
        c = connections.add(db, {"name": f"a{len(connections.all_(db))}", "kind": "other_cli", "model": "m1",
                                 "command": "my-agent", "confirm_risk": True, "options": options})  # fmt: skip
        return c, members.add(db, {"name": f"大阪{c['id']}", "connection_id": c["id"]})

    c, m = agent(args=["chat", "--model", "{model}"])
    program.says("  （它）在呢\n")
    assert ask(db, c, m).text == "（它）在呢"
    seen = program.seen()
    assert seen["args"] == ["chat", "--model", "m1"]
    assert seen["stdin"].startswith("[你的设定]\n你是大阪。\n[/你的设定]") and "@大阪 在吗" in seen["stdin"]
    c, m = agent(args=["-p"], prompt_via="arg", answer="json", field="choices.0.message.content")
    program.says(json.dumps({"choices": [{"message": {"content": "（JSON）在呢"}}]}, ensure_ascii=False))
    assert ask(db, c, m).text == "（JSON）在呢"
    seen = program.seen()
    assert seen["args"][0] == "-p" and "@大阪 在吗" in seen["args"][1] and seen["stdin"] == ""
    c, m = agent(answer="jsonl", field="part.text")
    program.says(
        lines({"type": "text", "part": {"text": "一"}}, {"type": "tool"}, {"type": "text", "part": {"text": "二"}})
    )
    assert ask(db, c, m).text == "一二"
    program.says(lines({"type": "tool"}))
    with pytest.raises(gateway.ModelError, match="没有回话"):
        ask(db, c, m)


def test_another_agent_is_never_handed_the_furnitures_tools(db, program, monkeypatch):
    from nookling import tools

    handed = []
    monkeypatch.setattr(tools, "cli_servers", lambda db, member, house: handed.append(member) or [{"id": "reader"}])
    c = connections.add(db, {"name": "a", "kind": "other_cli", "model": "", "command": "x", "confirm_risk": True})
    m = members.add(db, {"name": "大阪", "connection_id": c["id"]})
    program.says("在呢")
    assert ask(db, c, m, with_tools=True).text == "在呢"
    assert "reader" not in json.dumps(program.seen())  # nothing of them reaches the program

"""The extensions folder and plugins others wrote (extensions.md, 2 and 3)."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nookling import extensions, members, owner, plugins, tools
from nookling.app import create_app
from nookling.db import Database

EXAMPLE = Path(__file__).parent.parent / "examples" / "plugin-hello"


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()
    plugins._outside.clear()  # what was loaded stays loaded for the process; not between tests
    plugins._trouble.clear()


def put(base: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        (base / name).write_text(text, encoding="utf-8")


def test_what_is_in_the_folder_is_recognised_and_added_with_a_click(db):
    where = extensions.folder(db.path.parent)
    put(where, {
        "weather.py": "# /// script\n# dependencies = ['mcp']\n# ///\nprint('hi')\n",
        "notes.txt": "just notes",
        "mine/nookling.json": json.dumps({"name": "我的", "command": "python", "args": ["./server.py", "--fast"]}),
        "node-thing/package.json": json.dumps({"name": "node-thing", "bin": {"x": "x.js"}, "description": "节点"}),
        "py-thing/pyproject.toml": "[project]\nname = 'py-thing'\n[project.scripts]\npy-thing = 'py_thing:main'\n",
        "empty-py/pyproject.toml": "[project]\nname = 'empty'\n",
        "hello/plugin.py": "PLUGIN = None\n",
    })  # fmt: skip
    seen = extensions.scan(db)
    found = {f["key"]: f for f in seen["found"]}
    assert set(found) == {"weather.py", "mine", "node-thing", "py-thing"}  # the plugin is listed with plugins
    assert found["weather.py"]["start"].startswith("uv run --script") and found["mine"]["name"] == "我的"
    assert str(where / "mine" / "server.py") in found["mine"]["start"] and "--fast" in found["mine"]["start"]
    assert found["node-thing"]["start"] == f"npx --yes {where / 'node-thing'}"
    assert found["py-thing"]["start"] == f"uvx --from {where / 'py-thing'} py-thing"
    assert {u["key"] for u in seen["unknown"]} == {"notes.txt", "empty-py"}
    sid = extensions.add(db, "node-thing")
    assert tools.get(db, sid)["command"] == "npx" and tools.get(db, sid)["description"] == "节点"
    assert {f["key"]: f["added"] for f in extensions.scan(db)["found"]}["node-thing"] == sid
    for bad in ("../nookling.db", "notes.txt", "hello", "nothing"):
        with pytest.raises(tools.ToolError):
            extensions.add(db, bad)


def test_someone_elses_plugin_runs_only_once_the_owner_trusts_it(db):
    shutil.copytree(EXAMPLE, extensions.folder(db.path.parent) / "plugin-hello")
    listed = next(p for p in plugins.view(db) if p["name"] == "hello")
    assert (listed["on"], listed["outside"], listed["source"]) == (False, True, "extensions/plugin-hello")
    assert "hello" not in plugins.available()  # found, not loaded: none of its code has run
    with pytest.raises(plugins.PluginError, match="信得过"):
        plugins.switch(db, "hello", True)
    plugins.switch(db, "hello", True, trusted=True)
    assert "hello" in plugins.enabled(db) and plugins.available()["hello"].title == "每日一句"
    plugins.available()["hello"].settings.change(db, {"line": "今天早点睡"})
    member = members.add(db, {"name": "大阪"})
    assert "今天早点睡" in plugins.chat_prompt(db, member)
    plugins.switch(db, "hello", False)
    assert plugins.chat_prompt(db, member) == ""
    with pytest.raises(KeyError):
        plugins.switch(db, "nobody", True, trusted=True)


def test_a_plugin_that_breaks_says_why_and_never_stops_the_chat(db):
    where = extensions.folder(db.path.parent)
    put(where, {"broken/plugin.py": "raise RuntimeError('少了一个文件')\n", "wrong/plugin.py": "PLUGIN = 42\n"})
    with pytest.raises(plugins.PluginError, match="少了一个文件"):
        plugins.switch(db, "broken", True, trusted=True)
    assert next(p for p in plugins.view(db) if p["name"] == "broken")["trouble"].startswith("载入时出错")
    with pytest.raises(plugins.PluginError, match="PLUGIN"):
        plugins.switch(db, "wrong", True, trusted=True)
    assert "broken" not in plugins.enabled(db)
    put(where, {"loud/plugin.py": (
        "from nookling.plugins import Plugin\n"
        "class Chat:\n"
        "    def prompt(db, member): raise ValueError('oops')\n"
        "    def reply(db, member, text): raise ValueError('oops')\n"
        "PLUGIN = Plugin(name='loud', title='吵', about='', chat=Chat)\n"
    )})  # fmt: skip
    plugins.switch(db, "loud", True, trusted=True)
    member = members.add(db, {"name": "大阪"})
    assert plugins.chat_prompt(db, member) == "" and plugins.chat_reply(db, member, "好") == ("好", [])


def test_the_page_turns_it_on_and_its_settings_come_and_go(db):
    shutil.copytree(EXAMPLE, extensions.folder(db.path.parent) / "plugin-hello")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.put("/api/plugins/hello", json={"on": True}).status_code == 400  # not trusted yet
    on = c.put("/api/plugins/hello", json={"on": True, "trusted": True}).json()["plugins"]
    assert next(p for p in on if p["name"] == "hello")["settings"] is True
    assert c.put("/api/plugins/hello/settings", json={"line": "多喝水"}).json()["line"] == "多喝水"
    off = c.put("/api/plugins/hello", json={"on": False}).json()["plugins"]
    assert next(p for p in off if p["name"] == "hello")["on"] is False  # the page shows its settings only while on
    assert plugins.chat_prompt(db, members.add(db, {"name": "大阪"})) == ""
    folder = c.get("/api/extensions/folder").json()
    assert folder["found"] == [] and folder["folder"].endswith("extensions")  # a plugin isn't a tool source


def test_a_plugin_turned_on_is_loaded_again_when_the_home_starts(db):
    shutil.copytree(EXAMPLE, extensions.folder(db.path.parent) / "plugin-hello")
    plugins.switch(db, "hello", True, trusted=True)
    plugins._outside.clear()  # as after a restart
    assert "hello" not in plugins.enabled(db)
    create_app(db, "123456")
    assert "hello" in plugins.enabled(db)

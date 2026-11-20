"""帮手 (plug-points.md, 4): a job handed to a helper that can only touch its own folder, and her note on it."""

import asyncio
import json
import random

import httpx2
import pytest

from nookling import connections, gateway, homeclock, members, owner, plugins
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import helpers
from nookling.plugins.helpers import folder


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    plugins.switch(d, "helpers", True)
    yield d
    d.close()


@pytest.fixture
def model(monkeypatch):
    """The helper's model: answers from a script, one per call; what it was sent is kept."""
    sent = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        sent.append(body)
        step = model.script.pop(0) if model.script else {"say": "做完了"}
        if "call" in step:
            name, args = step["call"]
            message = {"content": None, "tool_calls": [{"id": f"c{len(sent)}", "type": "function",
                                                         "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}  # fmt: skip
        else:
            message = {"content": step["say"]}
        return httpx2.Response(
            200, json={"choices": [{"message": message}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}
        )

    model.script, model.sent = [], sent
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(handle))
    return model


def household(db):
    api = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    zi = members.add(db, {"name": "阿紫", "connection_id": api["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        ask.prompts.append(prompt)
        if "现在想做什么" in prompt:
            return json.dumps({"action": "helper", "reason": "想弄清楚", "topic": "整理一份周末爬山的装备清单"})
        if "你决定请帮手做一件事" in prompt:
            return json.dumps(ask.job, ensure_ascii=False)
        if "交回来了" in prompt:
            return json.dumps({"title": "爬山装备", "text": "清单挺全，水带得多了点。"}, ensure_ascii=False)
        return "{}"

    ask.prompts = []
    ask.job = {"title": "装备清单", "task": "列一份周末爬山的装备清单，写成 Markdown", "result": "gear.md"}
    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001))
    return Life(db, house, chat, ask=ask), zi, ask


def test_the_folder_lets_nothing_out(tmp_path):
    root = tmp_path / "work" / "task"
    root.mkdir(parents=True)
    (tmp_path / "work" / "secret.txt").write_text("别人的", encoding="utf-8")
    for bad in (
        "../secret.txt",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "a/../../secret.txt",
        "",
        "a//b.md",
        "x.md:stream",
    ):
        with pytest.raises(folder.Refused):
            folder.inside(root, bad)
    assert folder.inside(root, "notes/a.md") == (root / "notes" / "a.md").resolve()
    call = lambda name, **args: asyncio.run(folder.call(root, False, name, args))  # noqa: E731
    assert call("write_file", path="notes/a.md", content="你好").startswith("写好了 notes/a.md")
    assert call("read_file", path="notes/a.md") == "你好" and "notes/a.md" in call("list_files")
    assert (
        call("write_file", path="../escape.md", content="x").startswith("不行")
        and not (tmp_path / "work" / "escape.md").exists()
    )
    assert call("read_file", path="../secret.txt").startswith("不行")
    assert call("write_file", path="run.exe", content="x").startswith("不行：只能写文本文件")
    assert call("write_file", path="big.md", content="x" * (folder.FILE_MAX + 1)).startswith("不行")
    assert call("read_page", url="https://a.test").startswith("不行：没有这个工具")  # the web is off
    assert [t["name"] for t in folder.specs(True)][-1] == "read_page" and len(folder.specs(False)) == 3


def test_she_hands_a_job_to_the_helper_and_writes_up_what_came_back(db, model):
    life, zi, ask = household(db)
    helpers.Settings.change(db, {"members": [zi["id"]]})
    assert "- helper：请帮手做一件事" in asyncio.run(life._context(members.get(db, zi["id"]), members.all_(db), []))
    model.script = [
        {"call": ("write_file", {"path": "../../outside.md", "content": "越界"})},
        {"call": ("write_file", {"path": "gear.md", "content": "# 装备\n- 登山鞋\n- 水 3 升"})},
        {"say": "清单写在 gear.md 了"},
    ]
    done = asyncio.run(life.run(members.get(db, zi["id"])))
    assert (done["status"], done["action"]) == ("done", "helper")
    assert done["summary"] == "请帮手做了「装备清单」（2 步），写成笔记《爬山装备》"
    note = db.one("SELECT * FROM notes")
    assert (note["kind"], note["title"], note["text"]) == ("helper", "爬山装备", "清单挺全，水带得多了点。")
    (source,) = json.loads(note["sources"])
    root = helpers.work_root(db) / source["work"].rsplit("/", 1)[0]
    assert source["work"].startswith(f"{zi['id']}/") and (root / "gear.md").read_text(encoding="utf-8").startswith(
        "# 装备"
    )
    assert "列一份周末爬山的装备清单" in (root / "task.md").read_text(encoding="utf-8")
    assert not list(db.path.parent.rglob("outside.md"))  # its try at getting out was refused
    steps = json.loads((root / "steps.json").read_text(encoding="utf-8"))
    assert steps[0]["got"].startswith("不行") and steps[1]["args"] == {"path": "gear.md", "content": "（18 字）"}
    assert steps[-1] == {"said": "清单写在 gear.md 了"}
    first = model.sent[0]
    assert "只能用给你的工具" in first["messages"][0]["content"] and "gear.md" in first["messages"][0]["content"]
    assert [t["function"]["name"] for t in first["tools"]] == ["list_files", "read_file", "write_file"]  # no web
    assert "下面是它交回的 gear.md" in ask.prompts[-1] and "登山鞋" in ask.prompts[-1]
    calls = db.all("SELECT purpose, member, by_owner FROM calls WHERE purpose = 'helper'")
    assert len(calls) == 3 and all(c["member"] == zi["id"] and not c["by_owner"] for c in calls)


def test_nothing_handed_back_is_said_so(db, model):
    life, zi, ask = household(db)
    helpers.Settings.change(db, {"members": [zi["id"]], "steps": 2})
    model.script = [{"call": ("list_files", {})}, {"call": ("list_files", {})}, {"say": "我没来得及写"}]
    done = asyncio.run(
        life.do(members.get(db, zi["id"]), "helper", trigger="主人让她请帮手", details={"topic": "爬山"})
    )
    assert done["status"] == "failed" and "帮手没交回 gear.md" in done["reason"]
    assert "tools" not in model.sent[-1]  # its steps used up: the last ask had no tools, so it had to stop
    assert not db.all("SELECT id FROM notes")


def test_only_while_she_may_and_has_some_left(db, model):
    life, zi, ask = household(db)
    menu = lambda: life.plugin_menu(members.get(db, zi["id"]))  # noqa: E731
    assert "helper" not in menu()
    helpers.Settings.change(db, {"members": [zi["id"]], "per_day": 1, "web": True})
    assert "能上网读网页" in menu()["helper"]
    model.script = [{"call": ("write_file", {"path": "gear.md", "content": "x"})}, {"say": "好了"}]
    asyncio.run(life.do(members.get(db, zi["id"]), "helper", trigger="主人让她请帮手"))
    assert "read_page" in [t["function"]["name"] for t in model.sent[0]["tools"]]
    assert "helper" not in menu()  # her one for today
    for bad in ({"brain": 99}, {"minutes": 0}, {"members": ["m-nobody"]}):
        with pytest.raises(ValueError):
            helpers.Settings.change(db, bad)
    plugins.switch(db, "cli", True)
    cx = connections.add(db, {"name": "cx", "kind": "codex_cli", "model": ""})
    assert [b["kind"] for b in helpers.brains(db)] == ["openai"]  # only API connections think for it
    with pytest.raises(ValueError):
        helpers.Settings.change(db, {"brain": cx["id"]})


def test_the_page_starts_one_and_shows_only_whats_in_the_work_folder(db, model):
    from fastapi.testclient import TestClient

    from nookling.app import create_app

    life, zi, ask = household(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    said = c.post("/api/helpers/start", json={"member": zi["id"]})
    assert said.status_code == 400 and "请不了帮手" in said.json()["detail"]
    task = helpers.work_root(db) / zi["id"] / "t1"
    task.mkdir(parents=True)
    (task / "gear.md").write_text("# 装备", encoding="utf-8")
    got = c.get(f"/api/work/{zi['id']}/t1/gear.md")
    assert got.status_code == 200 and got.text == "# 装备"
    for bad in ("../nookling.db", f"{zi['id']}/t1/../../../nookling.db", "nothing.md"):
        assert c.get(f"/api/work/{bad}").status_code == 404

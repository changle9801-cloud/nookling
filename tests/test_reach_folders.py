"""对外 as folders (2026-11-10): each feed of the reading list and each place of 逛逛 switched on its own; and
Hindsight's model calls done by a connection of the home, through the relay, in its ledger."""

import asyncio
import json
import time

import httpx2
import pytest
from fastapi.testclient import TestClient

from nookling import connections, gateway, members, owner, plugins, reach, reading, tools
from nookling.app import create_app
from nookling.db import Database
from nookling.mcp_servers import browse
from nookling.plugins import hindsight
from nookling.plugins.hindsight import relay


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def two_feeds(db):
    now = time.time()
    ids = []
    for n, word in enumerate(("星", "猫")):
        fid = db.execute(
            "INSERT INTO feeds (url, title, added) VALUES (?, ?, ?)", (f"https://feeds.test/{n}", word, now)
        ).lastrowid
        db.execute(
            "INSERT INTO items (feed, url, title, published, fetched) VALUES (?, ?, ?, ?, ?)",
            (fid, f"https://news.test/{n}", f"{word}的文章", now, now),
        )
        ids.append(fid)
    return ids


# ---- the reading list, a feed at a time ----


def test_a_feed_switched_off_is_neither_offered_nor_fetched(db, monkeypatch):
    stars, cats = two_feeds(db)
    a = members.add(db, {"name": "大阪"})
    assert {r["feed"] for r in reading.for_her(db, a)} == {stars, cats}

    reach.change(db, {"feed": {"id": cats, "on": False}})
    assert reach.settings(db)["feeds_off"] == [cats]
    assert {r["feed"] for r in reading.for_her(db, a)} == {stars}
    fetched = []

    async def refresh(_db, feed, now=None):
        fetched.append(feed["id"])
        return 0

    monkeypatch.setattr(reading, "refresh", refresh)
    asyncio.run(reading.refresh_all(db))
    assert fetched == [stars]

    view = reach.view(db)
    assert [(f["id"], f["on"]) for f in view["feed_list"]] == [(stars, True), (cats, False)]
    reach.change(db, {"feed": {"id": cats, "on": True}})
    assert reach.settings(db)["feeds_off"] == []
    with pytest.raises(ValueError):
        reach.change(db, {"feed": {"id": 999, "on": False}})


def test_a_removed_feed_drops_out_of_the_switches(db):
    stars, cats = two_feeds(db)
    reach.change(db, {"feed": {"id": cats, "on": False}})
    reading.remove(db, cats)
    reach.change(db, {"feed": {"id": stars, "on": False}})
    assert reach.settings(db)["feeds_off"] == [stars]


# ---- 逛逛, a place at a time ----


def browse_server(db):
    tools.change(db, {"add": {"id": "browse", "name": "逛逛", "command": "uv", "args": "run\n--script\nx/browse.py"}})
    items = tools.servers(db)
    items[0]["tools"] = [
        {"name": n, "mode": "read", "description": "逛", "schema": {"type": "object"}}
        for n in ("browse", "read_replies", "read_page")
    ]
    tools._save(db, items)


def test_places_of_browse_switch_one_by_one_and_reach_the_server(db):
    browse_server(db)
    shown = tools.view(db)["servers"][0]
    assert [s["id"] for s in shown["sites"]] == list(tools.SITES) and all(s["on"] for s in shown["sites"])

    tools.change(db, {"server": {"id": "browse", "sites": {"reddit": False, "bluesky": False}}})
    server = tools.servers(db)[0]
    assert server["sites_off"] == ["reddit", "bluesky"]
    assert json.loads(tools._env(server)["NOOKLING_BROWSE_OFF"]) == ["reddit", "bluesky"]
    told = {x["name"]: x["description"] + tools._closed(server, x) for x in server["tools"]}
    assert "Reddit" in told["browse"] and "Reddit" not in told["read_page"]

    tools.change(db, {"server": {"id": "browse", "sites": {"reddit": True}}})
    assert tools.servers(db)[0]["sites_off"] == ["bluesky"]
    with pytest.raises(tools.ToolError):
        tools.change(db, {"server": {"id": "browse", "sites": {"myspace": False}}})


def test_other_sources_have_no_places(db):
    tools.change(db, {"add": {"id": "echo", "name": "回声", "command": "python", "args": "echo.py"}})
    assert tools.view(db)["servers"][0]["sites"] == []
    with pytest.raises(tools.ToolError):
        tools.change(db, {"server": {"id": "echo", "sites": {"reddit": False}}})


def test_the_server_refuses_a_closed_place_and_leaves_it_out(monkeypatch):
    monkeypatch.setenv("NOOKLING_BROWSE_OFF", '["reddit"]')
    about = asyncio.run(browse.create_server().list_tools())[0].description
    assert "- reddit" not in about and "- v2ex" in about
    with pytest.raises(Exception, match="关着"):
        browse.browse("reddit")
    with pytest.raises(Exception, match="关着"):
        browse.read_replies("reddit", "abc")


# ---- 谁来处理: Hindsight through the home ----


class Upstream:
    def __init__(self):
        self.seen = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.seen.append((str(request.url), request.headers.get("authorization"), body))
        return httpx2.Response(
            200,
            json={
                "model": body["model"],
                "choices": [{"message": {"role": "assistant", "content": '{"facts": []}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            },
        )


@pytest.fixture
def relayed(db, monkeypatch):
    up = Upstream()
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(up.handle))
    plugins.switch(db, "hindsight", True)
    deepseek = connections.add(
        db, {"name": "DeepSeek", "kind": "openai", "base_url": "https://api.deepseek.test/v1", "model": "flash",
             "api_key": "sk-deepseek-123456"}
    )  # fmt: skip
    members.add(db, {"name": "小蓝", "connection_id": deepseek["id"]})
    cli = db.execute(
        "INSERT INTO connections (name, kind, model, created_at) VALUES ('Claude Code', 'claude_cli', 'sonnet', '2026')"
    ).lastrowid
    return db, up, deepseek, cli


def test_workers_say_who_can_do_it_and_who_runs_on_it(relayed):
    db, _, deepseek, cli = relayed
    shown = hindsight.Settings.view(db)
    by_id = {w["id"]: w for w in shown["workers"]}
    assert by_id[deepseek["id"]]["why_not"] == "" and by_id[deepseek["id"]]["used_by"] == ["小蓝"]
    assert "命令行" in by_id[cli]["why_not"]
    assert shown["worker"] is None and shown["relay_token"].startswith("nk-")
    with pytest.raises(ValueError):
        hindsight.Settings.change(db, {"worker": cli})
    shown = hindsight.Settings.change(db, {"worker": deepseek["id"]})
    assert shown["worker"] == deepseek["id"] and "DeepSeek" in shown["where"]
    assert "sk-deepseek" not in json.dumps(shown)


def test_the_relay_passes_a_request_on_with_her_connection_and_puts_it_in_the_ledger(relayed):
    db, up, deepseek, _ = relayed
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    url = "/api/hindsight/llm/v1/chat/completions"
    ask = {"model": "nookling", "messages": [{"role": "user", "content": "抽事实"}], "stream": True,
           "response_format": {"type": "json_object"}}  # fmt: skip

    assert client.post(url, json=ask).status_code == 401  # no key, not signed in
    key = relay.token(db)
    head = {"Authorization": f"Bearer {key}"}
    r = client.post(url, json=ask, headers=head)
    assert r.status_code == 503 and "还没选" in r.json()["error"]["message"]

    hindsight.Settings.change(db, {"worker": deepseek["id"]})
    r = client.post(url, json=ask, headers=head)
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == '{"facts": []}'
    sent_to, auth, body = up.seen[-1]
    assert sent_to == "https://api.deepseek.test/v1/chat/completions" and auth == "Bearer sk-deepseek-123456"
    assert body["model"] == "flash" and body["stream"] is False and body["response_format"] == {"type": "json_object"}
    call = db.one("SELECT * FROM calls ORDER BY id DESC LIMIT 1")
    assert (call["connection_id"], call["purpose"], call["input_tokens"], call["output_tokens"]) == (
        deepseek["id"], "hindsight", 100, 20,
    )  # fmt: skip
    assert client.get("/api/hindsight/llm/v1/models", headers=head).json()["data"][0]["id"] == "nookling"

    hindsight.Settings.change(db, {"new_relay_token": True})
    assert client.post(url, json=ask, headers=head).status_code == 401  # the old key no longer works
    plugins.switch(db, "hindsight", False)
    assert client.post(url, json=ask, headers={"Authorization": f"Bearer {relay.token(db)}"}).status_code == 503


def test_the_relay_stops_at_the_connection_limits(relayed, monkeypatch):
    db, up, deepseek, _ = relayed
    hindsight.Settings.change(db, {"worker": deepseek["id"]})
    monkeypatch.setattr(relay.budget, "connection_ok", lambda *_: "这个月的额度用完了")
    with pytest.raises(relay.RelayError) as e:
        asyncio.run(relay.complete(db, deepseek["id"], {"messages": []}))
    assert e.value.status == 429 and not up.seen


# ---- 总览: what each of the family can reach, what is wrong first ----


def test_overview_says_what_each_member_runs_on_and_what_is_wrong(db):
    conn = connections.add(
        db, {"name": "DeepSeek", "kind": "openai", "base_url": "https://llm.test/v1", "model": "flash"}
    )
    members.add(db, {"name": "小蓝", "connection_id": conn["id"]})
    members.add(db, {"name": "小红"})
    browse_server(db)
    db.execute("INSERT INTO feeds (url, title, added, error) VALUES ('https://feeds.test/x', '坏的', 1, '打不开')")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    r = c.get("/api/extensions").json()
    by_name = {m["name"]: m for m in r["family"]}
    assert by_name["小蓝"]["connection"] == {"name": "DeepSeek", "model": "flash"} and by_name["小蓝"]["why_not"] == ""
    assert by_name["小红"]["connection"] is None and by_name["小红"]["why_not"]
    whats = {(p["what"], p["go"]) for p in r["problems"]}
    assert ("小红", "family") in whats and ("逛逛", "sources") in whats and ("坏的", "sources") in whats
    assert r["recall"] and r["reach"]["offline"] is False

"""Things that don't work reach the owner, and everyone can see how they stand (lively.md, 13)."""

import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp.server.mcpserver.exceptions import ToolError

from nookling import members, owner, repairs, tools
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.mcp_servers import xiaoheihe

TREE = "/bbs/app/link/tree"


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def xhh(db):
    tools.change(db, {"add": {"id": "xiaoheihe", "preset": "xiaoheihe"}})
    path = Path(tools.get(db, "xiaoheihe")["env"]["XHH_CREDENTIALS"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"cookie": {"user_pkey": "fake-session", "heybox_id": "123"}}), encoding="utf-8")
    return path


def site(*, captcha_on):
    asked = []

    def provider(request):
        asked.append(request.url.path)
        if request.url.path == captcha_on:
            return httpx2.Response(200, json={"status": "show_captcha"})
        return httpx2.Response(200, json={"status": "ok", "result": {}})

    return httpx2.MockTransport(provider), asked


def test_a_post_that_wants_a_captcha_stops_only_reading_and_is_reported(db):
    path = xhh(db)
    transport, asked = site(captcha_on=TREE)
    client = xiaoheihe.Client(path, transport=transport)
    for _ in range(3):
        with pytest.raises(ValueError, match="已经报修了"):
            client.tree("7")
    assert asked.count(TREE) == 1  # once told, it doesn't ask again
    client.get("/bbs/app/feeds")  # the front page goes on working
    assert "/bbs/app/feeds" in asked

    assert repairs.sync(db) is True
    assert repairs.sync(db) is False  # one is enough
    row = db.one("SELECT * FROM repairs")
    assert (row["thing"], row["what"], row["who"]) == ("小黑盒", "读帖子要验证码", "[]")


def test_she_hears_why_through_the_server_too(db):
    """The library would otherwise tell her only "Error executing tool"."""
    path = xhh(db)
    transport, _ = site(captcha_on=TREE)
    server = xiaoheihe.create_server(xiaoheihe.Client(path, transport=transport))
    with pytest.raises(ToolError, match="已经报修了"):
        asyncio.run(server.call_tool("read_post", {"post_id": "7"}))

    def broken(request):
        raise RuntimeError("https://example.com/?secret=1")

    server = xiaoheihe.create_server(xiaoheihe.Client(path, transport=httpx2.MockTransport(broken)))
    with pytest.raises(ToolError, match="没有回应") as said:
        asyncio.run(server.call_tool("browse_feed", {}))
    assert "secret" not in str(said.value)


def test_fixed_tries_again_and_reports_again_if_it_is_not(db):
    path = xhh(db)
    transport, asked = site(captcha_on=TREE)
    client = xiaoheihe.Client(path, transport=transport)
    with pytest.raises(ValueError):
        client.tree("7")
    repairs.sync(db)
    repairs.answer(db, db.one("SELECT id FROM repairs")["id"], True, "试试看")
    assert not path.with_name("trouble.json").exists()
    with pytest.raises(ValueError):
        client.tree("7")
    assert asked.count(TREE) == 2
    assert repairs.sync(db) is True
    assert db.one("SELECT count(*) AS n FROM repairs")["n"] == 2


def test_wont_stays_stopped_and_quiet_until_a_new_login(db):
    path = xhh(db)
    transport, asked = site(captcha_on=TREE)
    client = xiaoheihe.Client(path, transport=transport)
    with pytest.raises(ValueError):
        client.tree("7")
    repairs.sync(db)
    repairs.answer(db, db.one("SELECT id FROM repairs")["id"], False)
    assert repairs.sync(db) is False
    with pytest.raises(ValueError):
        client.tree("7")
    assert asked.count(TREE) == 1
    path.with_name("trouble.json").unlink()  # what logging in again does
    with pytest.raises(ValueError):
        client.tree("7")
    assert asked.count(TREE) == 2 and repairs.sync(db) is True


def test_a_captcha_on_the_front_page_still_pauses_everything_and_does_not_stop_reading_for_good(db):
    path = xhh(db)
    transport, _ = site(captcha_on="/bbs/app/feeds")
    with pytest.raises(ValueError, match="验证码"):
        xiaoheihe.Client(path, transport=transport).get("/bbs/app/feeds")
    assert path.with_name("cooldown.json").exists()
    assert json.loads(path.with_name("trouble.json").read_text(encoding="utf-8"))["reading"] is False
    repairs.sync(db)
    assert db.one("SELECT what FROM repairs")["what"] == "刷首页或搜索要验证码"


def test_what_she_says_joins_the_one_already_open(db):
    first = repairs.report(db, "小黑盒", "读帖子要验证码", server="xiaoheihe")
    assert repairs.report(db, "电脑上的小黑盒", "帖子点不开", "m-a") == first
    assert repairs.report(db, "小黑盒", "帖子点不开", "m-b") == first
    row = db.one("SELECT * FROM repairs")
    assert json.loads(row["who"]) == ["m-a", "m-b"] and row["what"] == "读帖子要验证码；帖子点不开"
    assert repairs.report(db, "电视", "没声音", "m-a") != first


def test_everyone_sees_how_it_stands_and_the_answer_stays_news_for_a_while(db):
    assert repairs.words(db, "小林", now=1000.0) == []
    rid = repairs.report(db, "小黑盒", "读帖子要验证码", now=1000.0)
    open_now = "\n".join(repairs.words(db, "小林", now=1000.0))
    assert "[家里报修的东西]" in open_now and "读帖子要验证码" in open_now and "小林还没回" in open_now
    repairs.answer(db, rid, True, "验证过了", now=2000.0)
    fixed = "\n".join(repairs.words(db, "小林", now=2000.0))
    assert "小林说修好了" in fixed and "验证过了" in fixed
    assert repairs.words(db, "小林", now=2000.0 + repairs.TOLD_WITHIN + 1) == []


def test_the_owner_answers_on_the_page(db):
    xhh(db)
    a = members.add(db, {"name": "大阪"})
    rid = repairs.report(db, "电视", "没声音", a["id"])
    app = create_app(db, "123456", chat=Conversation(db, ask=None))
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    shown = c.get("/api/repairs").json()["repairs"]
    assert "repairs" not in c.get("/api/wishes").json()  # a page of their own, no longer in 布置
    with c.websocket_connect("/api/ws") as ws:
        hello = ws.receive_json()
    assert (hello["repairs"], hello["wishes"]) == (1, 0)  # each its own red dot
    assert [(r["thing"], r["names"], r["status"]) for r in shown] == [("电视", ["大阪"], "open")]
    answered = c.post(f"/api/repairs/{rid}", json={"answer": "wont", "note": "先这样"}).json()["repairs"]
    assert answered[0]["status"] == "wont"
    assert c.post(f"/api/repairs/{rid}", json={"answer": "fixed"}).status_code == 400  # answered already

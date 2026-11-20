"""对外 (reach.py): one place over all the family can reach out there, and nothing else said as seen."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, memory, owner, reach, reading, sayings, tools
from nookling.app import create_app
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def family(db, kind="openai"):
    if kind == "openai":
        conn = connections.add(db, {"name": "api", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    else:  # a CLI's kind comes with its plugin; its row is all that matters here
        cid = db.execute(
            "INSERT INTO connections (name, kind, model, created_at) VALUES ('cli', ?, '', '2026-11-10')", (kind,)
        ).lastrowid
        conn = {"id": cid}
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    return a, b


def an_article(db):
    now = time.time()
    fid = db.execute("INSERT INTO feeds (url, title, added) VALUES ('https://feeds.test/x', '星', ?)", (now,)).lastrowid
    db.execute(
        "INSERT INTO items (feed, url, title, published, fetched) VALUES (?, 'https://news.test/a', '木星', ?, ?)",
        (fid, now, now),
    )


def did_use(db, member_id, at=None):
    db.execute(
        "INSERT INTO activities (at, ended, member, action, status, summary) VALUES (?, ?, ?, 'use', 'done', ?)",
        (at or time.time(), at or time.time(), member_id, "在客厅用B站：看了猫孵蛋的视频"),
    )


def test_by_default_everything_is_on_and_offline_turns_it_all_off(db, monkeypatch):
    a, _ = family(db)
    an_article(db)
    monkeypatch.setattr(sayings, "lines", lambda *_, **__: ["一句说法"])
    assert reach.settings(db) == {"offline": False, "reading": True, "sayings": True, "feeds_off": []}
    assert reading.for_her(db, a) and sayings.words(db) == ["一句说法"]

    reach.change(db, {"offline": True})
    monkeypatch.setattr(tools, "_house", lambda *_: pytest.fail("offline: no tool is even looked at"))
    assert tools.usable(db, a["id"]) == [] and reading.for_her(db, a) == [] and sayings.words(db) == []
    assert asyncio.run(reading.refresh_all(db)) == 0  # not fetched either


def test_the_reading_list_and_the_sayings_have_switches_of_their_own(db, monkeypatch):
    a, _ = family(db)
    an_article(db)
    monkeypatch.setattr(sayings, "lines", lambda *_, **__: ["一句说法"])
    reach.change(db, {"reading": False})
    assert reading.for_her(db, a) == [] and sayings.words(db) == ["一句说法"]
    reach.change(db, {"reading": True, "sayings": False})
    assert reading.for_her(db, a) and sayings.words(db) == []
    reach.change(db, {"offline": "yes", "nonsense": True})  # only the known switches, as true or false
    assert reach.settings(db) == {"offline": True, "reading": True, "sayings": False, "feeds_off": []}


def test_she_is_told_what_she_can_reach_and_what_she_really_did(db):
    a, _ = family(db)
    nothing = reach.told(db, a["id"], tools=False, reading=False)
    assert "都打不开" in nothing and "阅读清单也读不了" in nothing and "没用过工具" in nothing
    assert "不要说成看过" in nothing
    assert "只有家里的阅读清单还能读" in reach.told(db, a["id"], tools=False, reading=True)
    did_use(db, a["id"])
    with_tools = reach.told(db, a["id"], tools=True, reading=False)
    assert "都打不开" not in with_tools and "猫孵蛋" in with_tools
    did_use(db, a["id"], at=time.time() - 3 * 86400)  # long ago: not what she did lately
    assert len(reach.did(db, a["id"])) == 1


def test_seeing_what_she_cant_have_seen_is_set_aside_not_lived(db):
    a, _ = family(db)
    claim = "刷到一条抹香鲸的视频，竖着睡"
    kept = memory.add(db, a["id"], "experience", claim, source="message:1")
    assert kept["status"] == "stale"  # nothing could be reached: made up
    assert memory.add(db, a["id"], "experience", "和阿紫聊了晚饭吃什么", source="message:2")["status"] == "active"
    assert memory.add(db, a["id"], "experience", "看了视频" * 3, source="owner")["status"] == "active"  # not checked
    did_use(db, a["id"])
    assert memory.add(db, a["id"], "experience", "看了猫孵蛋的视频，好笑", source="talk:3")["status"] == "active"


def test_with_tools_out_there_only_her_own_unbacked_claim_is_set_aside(db, monkeypatch):
    a, _ = family(db)
    monkeypatch.setattr(reach, "any_tools", lambda _db: True)
    assert memory.add(db, a["id"], "experience", "在B站看了做饭视频", source="message:1")["status"] == "stale"
    told = "阿紫说她在B站看了做饭视频"  # someone else's: she may well have
    assert memory.add(db, a["id"], "experience", told, source="message:2")["status"] == "active"


def test_on_a_cli_with_tools_her_chat_steps_are_not_recorded_so_she_is_believed(db, monkeypatch):
    a, _ = family(db, kind="codex_cli")
    monkeypatch.setattr(reach, "any_tools", lambda _db: True)
    assert memory.add(db, a["id"], "experience", "在B站看了做饭视频", source="message:1")["status"] == "active"
    monkeypatch.setattr(reach, "any_tools", lambda _db: False)
    assert memory.add(db, a["id"], "experience", "在B站看了修车视频", source="message:2")["status"] == "stale"


def test_the_owner_switches_them_in_one_place(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    seen = c.get("/api/reach").json()
    assert {k: seen[k] for k in ("offline", "reading", "sayings", "feeds", "feed_list", "sayings_kept")} == {
        "offline": False,
        "reading": True,
        "sayings": True,
        "feeds": 0,
        "feed_list": [],
        "sayings_kept": 0,
    }
    assert c.put("/api/reach", json={"offline": True}).json()["offline"] is True
    assert reach.offline(db)


def test_she_knows_it_was_the_owner_and_may_say_so_or_ask(db):
    a, _ = family(db)
    reach.change(db, {"offline": True})
    told = reach.told(db, a["id"], tools=False, reading=False)
    assert "[家里刚变的] 刚才小林把家里断网了" in told
    assert "这是小林关的" in told and "找小林问能不能打开" in told and "不用老提" in told
    reach.change(db, {"offline": False})
    assert "刚才小林把网又打开了" in reach.told(db, a["id"], tools=False, reading=False)


def test_news_of_a_switch_fades_after_half_a_day(db):
    a, _ = family(db)
    reach.switched(db, "reading", False, now=time.time() - 13 * 3600)
    assert "[家里刚变的]" not in reach.told(db, a["id"], tools=False, reading=False)
    reach.switched(db, "reading", False, now=time.time() - 3 * 3600)
    assert "3 小时前小林关了阅读清单" in reach.told(db, a["id"], tools=False, reading=False)


def test_out_of_reach_by_the_furniture_is_not_the_owners_doing(db, monkeypatch):
    a, _ = family(db)
    monkeypatch.setattr(tools, "servers", lambda _db: [{"id": "b", "enabled": True, "tools": []}])
    told = reach.told(db, a["id"], tools=False, reading=False)
    assert "都打不开" in told and "小林关的" not in told
    monkeypatch.setattr(tools, "servers", lambda _db: [{"id": "b", "enabled": False, "tools": []}])
    assert "这是小林关的" in reach.told(db, a["id"], tools=False, reading=False)


def test_the_last_tool_switched_off_is_news_and_the_first_back_on(db):
    reach.tools_switched(db, 2, 1)
    assert reach.news(db, "小林") == ""
    reach.tools_switched(db, 1, 0)
    reach.tools_switched(db, 0, 1)
    assert reach.news(db, "小林") == "刚才小林把工具都关了；刚才小林把工具打开了"

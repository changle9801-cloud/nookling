"""逛逛: open places, read through a fake web; and how a home comes to have it."""

import asyncio
import json
import random
import time

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from nookling import members, owner, tools
from nookling.db import Database
from nookling.house import House
from nookling.mcp_servers import browse, reader


@pytest.fixture
def web(monkeypatch):
    """What each address answers; what was asked is kept."""
    pages, asked = {}, []
    monkeypatch.setattr(browse, "GAP", 0)

    def fetch(url):
        asked.append(url)
        for part, body in pages.items():
            if part in url:
                if isinstance(body, Exception):
                    raise body
                return body, "application/json", url
        raise reader.ReadError("网站返回 HTTP 404；可能需要登录、内容不可用或暂时限制访问")

    monkeypatch.setattr(reader, "fetch", fetch)
    return pages, asked


def test_hacker_news_front_page_and_going_on(web):
    pages, asked = web
    pages["hn.algolia.com/api/v1/search"] = json.dumps(
        {"nbPages": 3, "hits": [{"title": "A <b>rocket</b>", "url": "https://a.test/1", "objectID": "7", "points": 12}]}
    )
    got = browse.browse("hackernews")
    assert got["items"][0]["title"] == "A rocket" and got["items"][0]["item"] == "7" and got["next"] == "1"
    assert "front_page" in asked[0]
    browse.browse("hackernews", "rocket", next="1")
    assert "query=rocket" in asked[1] and "page=1" in asked[1]


def test_v2ex_hot_and_a_node(web):
    pages, asked = web
    topic = {"id": 9, "title": "红警", "url": "https://www.v2ex.com/t/9", "content": "能玩", "replies": 2,
             "member": {"username": "lin"}, "node": {"title": "游戏"}}  # fmt: skip
    pages["v2ex.com/api/topics"] = json.dumps([topic])
    assert browse.browse("v2ex")["items"][0]["node"] == "游戏"
    got = browse.browse("v2ex", "games")
    assert "node_name=games" in asked[1] and got["next"] == "2"
    with pytest.raises(reader.ReadError, match="节点名"):
        browse.browse("v2ex", "../secret")


def test_reddit_reads_its_feed(web):
    pages, _ = web
    pages["reddit.com/r/space"] = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>t3_abc</id>
        <title>Comet</title><author><name>/u/pat</name></author><category term="space"/>
        <link href="https://www.reddit.com/r/space/comments/abc/comet/"/><content>&lt;p&gt;so dirty&lt;/p&gt;</content>
        </entry></feed>"""
    got = browse.browse("reddit", "space", limit=1)
    first = got["items"][0]
    assert (first["title"], first["author"], first["item"], first["excerpt"]) == ("Comet", "/u/pat", "abc", "so dirty")
    assert got["next"] == "t3_abc"  # a full page: there may be more


def test_steam_shelves_a_game_and_a_search(web):
    pages, asked = web
    pages["featuredcategories"] = json.dumps(
        {"top_sellers": {"items": [{"id": 1, "name": "甲"}]}, "new_releases": {"items": [{"id": 2, "name": "乙"}]}}
    )
    assert [(x["title"], x["shelf"]) for x in browse.browse("steam")["items"]] == [("甲", "热销"), ("乙", "新品")]
    pages["appdetails"] = json.dumps(
        {"413150": {"data": {"name": "星露谷", "short_description": "种田", "genres": [{"description": "模拟"}]}}}
    )
    pages["GetNewsForApp"] = json.dumps({"appnews": {"newsitems": [{"title": "新版本", "url": "https://a.test/n"}]}})
    got = browse.browse("steam", "413150")["items"]
    assert got[0]["genres"] == "模拟" and got[1]["title"] == "新版本"
    pages["storesearch"] = json.dumps({"items": [{"id": 3, "name": "Stardew"}]})
    assert browse.browse("steam", "Stardew")["items"][0]["item"] == "3"
    pages["appdetails"] = json.dumps({"999": {"success": False}})
    with pytest.raises(reader.ReadError, match="没有这个游戏"):
        browse.browse("steam", "999")


def test_replies(web):
    pages, _ = web
    said = [{"author": "pat", "text": "<p>nice</p>"}, {"text": ""}]
    pages["hn.algolia.com/api/v1/items/7"] = json.dumps({"children": said})
    got = browse.read_replies("hackernews", "7")
    assert got["replies"] == [{"who": "pat", "said": "nice"}] and "共拿到 1 条" in got["read_level"]
    with pytest.raises(reader.ReadError, match="看不了讨论"):
        browse.read_replies("wikipedia", "7")


def test_a_refusal_is_reported_and_nothing_tries_again(web):
    pages, asked = web
    pages["v2ex.com"] = "<html>请完成验证</html>"
    pages["reddit.com"] = reader.ReadError("网站返回 HTTP 429；可能需要登录、内容不可用或暂时限制访问")
    server = browse.create_server()
    with pytest.raises(ToolError, match="可能要验证"):
        asyncio.run(server.call_tool("browse", {"source": "v2ex"}))
    with pytest.raises(ToolError, match="HTTP 429"):
        asyncio.run(server.call_tool("browse", {"source": "reddit"}))
    with pytest.raises(ToolError, match="能去的有"):
        asyncio.run(server.call_tool("browse", {"source": "tieba"}))
    assert len(asked) == 2


def test_asking_the_same_site_waits_a_moment(monkeypatch):
    monkeypatch.setattr(browse, "GAP", 1.0)
    monkeypatch.setattr(browse, "_last", {})
    slept = []
    now = [100.0]
    monkeypatch.setattr(browse.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(browse.time, "sleep", slept.append)
    browse._wait("https://a.test/1")
    browse._wait("https://a.test/2")
    browse._wait("https://b.test/1")
    assert slept == [1.0]


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def furnished(db):
    a = members.add(db, {"name": "大阪"})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    return house, a


def test_a_home_using_tools_gets_it_once_on_the_computers(db):
    house, a = furnished(db)
    tools.change(db, {"add": {"id": "other", "name": "别的", "transport": "stdio", "command": "x"}})
    assert tools.bring_browsing(db, house)
    server = tools.get(db, "browse")
    assert server["enabled"] and [t["mode"] for t in server["tools"]] == ["read"] * 3
    assert "title" not in server["tools"][0]  # asked about at start, so her tool gets its parameters
    assert house.tool_pieces("browse", a["id"])
    assert house.history()[0]["what"] == "给家里的电脑和电脑桌打开了「逛逛」"
    tools.change(db, {"delete": "browse"})
    assert not tools.bring_browsing(db, house)  # taken off stays off
    assert tools.get(db, "browse") is None


def test_a_new_home_is_left_to_choose(db):
    house, _ = furnished(db)
    assert not tools.bring_browsing(db, house)
    assert tools.get(db, "browse") is None


# ---- one gap, one shelf, one 「too many」 for the whole family ----


def test_the_gap_to_a_site_is_kept_by_every_copy_together(monkeypatch, tmp_path):
    import threading

    monkeypatch.setenv("BROWSE_STATE", str(tmp_path))
    monkeypatch.setattr(browse, "GAP", 0.3)
    back = []

    def copy():  # each member's CLI runs a copy of its own: nothing kept in memory is shared
        browse._wait("https://www.reddit.com/r/space/.rss")
        back.append(time.time())

    started = time.time()
    threads = [threading.Thread(target=copy) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    back.sort()
    assert back[0] - started < 0.25 and all(b - a > 0.25 for a, b in zip(back, back[1:], strict=False))
    browse._wait("https://hn.algolia.com/api/v1/search")  # another site keeps its own gap
    assert not (tmp_path / "times.lock").exists()


def test_a_page_fetched_a_moment_ago_is_not_fetched_again(web, monkeypatch, tmp_path):
    pages, asked = web
    monkeypatch.setenv("BROWSE_STATE", str(tmp_path))
    pages["v2ex.com/api/topics/hot.json"] = json.dumps([{"title": "早", "url": "https://v2ex.test/1", "id": 1}])
    assert browse.browse("v2ex")["items"] == browse.browse("v2ex")["items"]
    assert len(asked) == 1
    monkeypatch.setattr(browse, "CACHE_FOR", 0)
    browse.browse("v2ex")
    assert len(asked) == 2


def test_a_site_that_said_too_many_is_left_alone_by_everyone_for_a_while(web, monkeypatch, tmp_path):
    pages, asked = web
    monkeypatch.setenv("BROWSE_STATE", str(tmp_path))
    pages["reddit.com"] = reader.ReadError(reader.REFUSED[429])
    with pytest.raises(ToolError, match="HTTP 429"):
        browse.told(browse.read_replies)("reddit", "1xmmb48")
    with pytest.raises(ToolError, match="全家先别去"):
        browse.told(browse.browse)("reddit", "space")
    assert len(asked) == 1  # the second one never reached it
    pages["hn.algolia.com"] = json.dumps({"nbPages": 1, "hits": []})
    assert browse.browse("hackernews")["items"] == []  # others are not held up


def test_the_home_gives_browsing_its_shared_folder(db):
    script = str(tools.BUILT_IN / "browse.py")
    tools.change(db, {"add": {"id": "browse", "command": "uv", "args": ["run", "--script", script]}})
    assert not tools.get(db, "browse").get("env", {}).get("BROWSE_STATE")
    assert tools.share_browsing(db)
    assert tools.get(db, "browse")["env"]["BROWSE_STATE"].endswith("browse")
    assert not tools.share_browsing(db)  # once

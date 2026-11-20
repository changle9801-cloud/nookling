"""Platform separation, capability enforcement, browsing, and picture transport."""

import asyncio
import base64
import io
import json
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nookling import connections, gateway, members, owner, platforms, tools
from nookling.app import create_app
from nookling.db import Database
from nookling.gateway import anthropic_api, openai_compat
from nookling.house import House
from nookling.mcp_servers import reader, video, xiaoheihe
from nookling.tool_output import ToolOutput


def test_a_feed_quoting_a_page_can_be_read_and_one_declaring_things_cannot(monkeypatch):
    quoting = (
        '<?xml version="1.0"?><rss version="2.0"><channel><item><title>彗星</title><link>https://a.test/1</link>'
        "<description><![CDATA[<!DOCTYPE html><p>正文</p>]]></description></item></channel></rss>"
    )
    monkeypatch.setattr(reader, "fetch", lambda url: (quoting, "application/xml", url))
    got = reader.read_feed("https://a.test/feed")
    assert got["status"] == "ok" and got["items"][0]["title"] == "彗星"
    declaring = '<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x "y">]><rss version="2.0"><channel/></rss>'
    monkeypatch.setattr(reader, "fetch", lambda url: (declaring, "application/xml", url))
    assert reader.read_feed("https://a.test/feed")["status"] == "unavailable"


@pytest.fixture
def db(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    yield db
    db.close()


def family(db):
    conn = connections.add(db, {"name": "test", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    member = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db)
    house.ensure(members.all_(db))
    return conn, member, house


def grant(house, sid, member):
    house.set_kind_tools("base/computer", [*house.all_kinds()["base/computer"].get("tools", []), sid])
    piece = next(p for p in house.pieces if p["type"] == "base/computer")
    house.edit_piece(piece["id"], {"tool": sid, "on": True, "users": [member["id"]]})
    return piece


def save_login(server):
    path = Path(server["env"]["XHH_CREDENTIALS"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"cookie": {"user_pkey": "fake-session", "heybox_id": "123"}}), encoding="utf-8")
    return path


def test_split_keeps_permissions_modes_and_history_and_never_overwrites_existing_card(db):
    _, member, house = family(db)
    legacy = {
        "id": "video",
        "name": "看视频",
        "transport": "stdio",
        "enabled": False,
        "command": "uv",
        "args": ["run", "--script", str(tools.BUILT_IN / "video.py")],
        "env": {"VIDEO_PROXY": "http://proxy.test"},
        "headers": {},
        "timeout": 400,
        "tools": [{"name": "search_videos", "mode": "off"}, {"name": "watch_video", "mode": "read"}],
    }
    tools._save(db, [legacy])
    piece = grant(house, "video", member)
    snapshot = db.one("SELECT doc FROM house")["doc"]
    db.execute("INSERT INTO house_history (at, what, doc) VALUES (0, 'before', ?)", (snapshot,))
    tools.change(db, {"add": {"id": "youtube", "preset": "youtube"}})
    assert platforms.split_video(db, house)
    assert not platforms.split_video(db, house)
    assert tools.get(db, "video") is None
    for sid in ("bilibili", "youtube-2"):
        server = tools.get(db, sid)
        assert server["enabled"] is False and server["timeout"] == 400
        assert server["env"]["VIDEO_PROXY"] == "http://proxy.test"
        modes = {
            "search_videos": "off",
            "watch_video": "read",
            "view_video_frames": "read",
        }
        if sid == "bilibili":
            modes.update(browse_videos="off", read_video_comments="off")
        assert {t["name"]: t["mode"] for t in server["tools"]} == modes
        assert piece["tools"][sid] == {"users": [member["id"]]}
    assert tools.get(db, "youtube")["enabled"] is True  # existing independent card unchanged
    assert "video" not in house.all_kinds()["base/computer"]["tools"]
    history = json.loads(db.one("SELECT doc FROM house_history WHERE what = 'before'")["doc"])
    assert "video" not in next(p for p in history["pieces"] if p["id"] == piece["id"])["tools"]
    assert len(list((db.path.parent / "backups").glob("before-video-split-*"))) == 1


def test_platform_switches_reach_api_and_cli_and_unlogged_account_is_not_offered(db):
    _, member, house = family(db)
    tools.change(db, {"add": {"id": "xiaoheihe", "preset": "xiaoheihe"}})
    grant(house, "xiaoheihe", member)
    assert tools.specs(db, member["id"]) == []
    save_login(tools.get(db, "xiaoheihe"))
    tools.change(db, {"server": {"id": "xiaoheihe", "modes": {"search_posts": "off", "read_comments": "off"}}})
    names = {s["name"] for s in tools.specs(db, member["id"])}
    assert "xiaoheihe__browse_feed" in names and "xiaoheihe__search_posts" not in names
    assert "不能给你用" in asyncio.run(tools.call(db, member, "xiaoheihe__read_comments", {"post_id": "1"}))
    (server,) = tools.cli_servers(db, member["id"])
    assert set(json.loads(server["env"]["NOOKLING_ALLOWED_TOOLS"])) == set(server["allowed"])

    async def remote_tools():
        async with tools._session(tools.get(db, "xiaoheihe"), restrict=True) as session:
            names = {t.name for t in (await session.list_tools()).tools}
            denied = await session.call_tool("search_posts", {"keyword": "test"})
            return names, denied

    names, denied = asyncio.run(remote_tools())
    assert names == {"browse_feed", "read_post", "view_post_images"} and denied.is_error
    asyncio.run(tools.discover(db, "xiaoheihe"))  # discovery lists all without resetting owner choices
    assert next(t for t in tools.get(db, "xiaoheihe")["tools"] if t["name"] == "search_posts")["mode"] == "off"


def test_video_platforms_cannot_cross_and_picture_reading_does_not_transcribe(monkeypatch):
    for url in ("https://bilibili.com/video/BV1", "file:///tmp/a.mp4", "https://youtube.com.evil.test/watch?v=a"):
        with pytest.raises(ValueError):
            video.check_url(url, "youtube")
    video.check_url("https://www.youtube.com/watch?v=a", "youtube")
    video.check_url("https://b23.tv/abc", "bilibili")
    seen = []

    def read(url, frames, folder, **kwargs):
        seen.append((url, frames, kwargs))
        return ["ok"]

    monkeypatch.setattr(video, "_watch", read)

    async def go():
        server = video.platform_server("youtube", {"view_video_frames"})
        assert [t.name for t in await server.list_tools()] == ["view_video_frames"]
        await server.call_tool("view_video_frames", {"url": "https://youtu.be/abc", "frames": 2})

    asyncio.run(go())
    assert seen == [("https://youtu.be/abc", 2, {"transcribe": False, "platform": "youtube"})]


def test_xiaoheihe_signatures_match_the_upstream_protocol_vectors():
    nonce = "D4DDFEAD7CBBD88223D35C5CF6D7C9AE"
    assert xiaoheihe.sign("/bbs/app/feeds", now=1750000000, nonce=nonce)["hkey"] == "U1V1I44"
    assert xiaoheihe.sign("/api/x", now=1750000000, nonce=nonce)["hkey"] == "7VWPI35"


def test_feed_cursor_keeps_the_items_when_the_live_api_ignores_limit():
    class Feed:
        def get(self, path, **query):
            return {
                "links": [{"linkid": str(i), "title": str(i)} for i in range(query["offset"], query["offset"] + 10)]
            }

    server = xiaoheihe.create_server(Feed())

    async def pages():
        first = await server.call_tool("browse_feed", {"limit": 6})
        first = json.loads(first.content[0].text)
        second = await server.call_tool("browse_feed", {"offset": first["next_offset"], "limit": 6})
        second = json.loads(second.content[0].text)
        return [p["id"] for p in first["posts"] + second["posts"]]

    assert asyncio.run(pages()) == [str(i) for i in range(12)]


def test_post_images_have_a_normal_referrer_but_never_account_cookies():
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), "blue").save(buffer, "PNG")
    requests = []

    def provider(request):
        requests.append(request)
        return httpx2.Response(200, content=buffer.getvalue())

    transport = httpx2.MockTransport(provider)
    picture = xiaoheihe.image_bytes("https://imgheybox.max-c.com/post/image.png", transport=transport)
    assert requests[0].headers["referer"] == "https://www.xiaoheihe.cn/"
    assert "cookie" not in requests[0].headers
    with Image.open(io.BytesIO(picture)) as image:
        assert image.size == (32, 24) and image.format == "JPEG"
    with pytest.raises(ValueError):
        xiaoheihe.image_bytes("https://unrelated.test/image.png", transport=transport)
    assert len(requests) == 1


def test_xiaoheihe_feed_pagination_and_read_post_do_not_leak_comments_or_images(db):
    tools.change(db, {"add": {"id": "xiaoheihe", "preset": "xiaoheihe"}})
    path = save_login(tools.get(db, "xiaoheihe"))
    requests = []

    def provider(request):
        requests.append(request)
        if request.url.path.endswith("feeds"):
            result = {"links": [{"linkid": "7", "title": "偶然看到的", "text": "正文", "user": {"username": "作者"}}]}
        else:
            result = {
                "link": {
                    "linkid": "7",
                    "title": "标题",
                    "text": '[{"type":"text","text":"正文"},{"type":"img","url":"https://cdn.max-c.com/a.jpg"}]',
                },
                "comments": [{"comment": [{"commentid": "9", "text": "只有评论工具才返回"}]}],
            }
        return httpx2.Response(200, json={"status": "ok", "result": result})

    server = xiaoheihe.create_server(xiaoheihe.Client(path, transport=httpx2.MockTransport(provider)))

    async def call(name, args):
        result = await server.call_tool(name, args)
        return json.loads(result.content[0].text)

    feed = asyncio.run(call("browse_feed", {"offset": 6}))
    assert feed["next_offset"] == 7 and feed["posts"][0]["id"] == "7"
    post = asyncio.run(call("read_post", {"post_id": "7"}))
    assert post["text"] == "正文" and post["image_count"] == 1
    assert "只有评论工具" not in json.dumps(post, ensure_ascii=False) and "cdn.max-c" not in json.dumps(post)
    comments = asyncio.run(call("read_comments", {"post_id": "7", "page": 2}))
    assert comments["comments"][0]["text"] == "只有评论工具才返回" and comments["next_page"] == 3
    assert requests[0].url.host == "api.xiaoheihe.cn" and requests[0].headers["cookie"]
    assert "hkey" in requests[0].url.params


def test_captcha_persists_across_mcp_processes_without_repeated_requests(db):
    tools.change(db, {"add": {"id": "xiaoheihe", "preset": "xiaoheihe"}})
    path = save_login(tools.get(db, "xiaoheihe"))
    count = []

    def provider(request):
        count.append(1)
        return httpx2.Response(200, json={"status": "show_captcha"})

    transport = httpx2.MockTransport(provider)
    for _ in range(2):
        with pytest.raises(ValueError, match="验证码"):
            xiaoheihe.Client(path, transport=transport).get("/bbs/app/feeds")
    assert len(count) == 1


def test_mcp_picture_bytes_survive_text_truncation_and_both_provider_formats(db, monkeypatch):
    _, member, house = family(db)
    tools.change(db, {"add": {"id": "youtube", "preset": "youtube"}})
    grant(house, "youtube", member)
    data = base64.b64encode(b"test-image-bytes").decode()

    @asynccontextmanager
    async def session(server, **kwargs):
        async def call_tool(*args):
            return SimpleNamespace(
                is_error=False,
                content=[
                    SimpleNamespace(type="text", text="长" * 9000),
                    SimpleNamespace(type="image", data=data, mime_type="image/png"),
                ],
            )

        yield SimpleNamespace(call_tool=call_tool)

    monkeypatch.setattr(tools, "_session", session)
    result = asyncio.run(tools.call(db, member, "youtube__view_video_frames", {"url": "https://youtu.be/a"}))
    assert isinstance(result, ToolOutput) and result.images[0]["data"] == data and "截掉了" in result.text
    calls = [{"id": "a"}, {"id": "b"}]
    openai = openai_compat.tool_results(calls, [result, "第二个结果"])
    assert [m["role"] for m in openai] == ["tool", "tool", "user"]
    assert openai[-1]["content"][-1]["image_url"]["url"] == f"data:image/png;base64,{data}"
    claude = anthropic_api.tool_results(calls, [result, "第二个结果"])
    assert claude[0]["content"][0]["content"][1]["source"]["data"] == data


def test_pictures_reach_the_next_actual_api_request(db, monkeypatch):
    conn, member, house = family(db)
    tools.change(db, {"add": {"id": "youtube", "preset": "youtube"}})
    grant(house, "youtube", member)
    requests = []

    def provider(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            message = {
                "content": "",
                "tool_calls": [
                    {
                        "id": "pic",
                        "type": "function",
                        "function": {"name": "youtube__view_video_frames", "arguments": "{}"},
                    }
                ],
            }
        else:
            message = {"content": "看到了"}
        return httpx2.Response(200, json={"choices": [{"message": message}]})

    async def call(*args, **kwargs):
        return ToolOutput("图片来自视频", [{"mime_type": "image/png", "data": "aW1hZ2U="}])

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(provider))
    monkeypatch.setattr(tools, "call", call)
    asyncio.run(
        gateway.ask(
            db,
            conn,
            "s",
            [{"role": "user", "content": "看看"}],
            purpose="chat",
            by_owner=True,
            member=member["id"],
            with_tools=True,
        )
    )
    assert requests[1]["messages"][-1]["content"][-1]["image_url"]["url"].endswith("aW1hZ2U=")


def test_platform_management_never_returns_cookies_and_requires_owner_session(db):
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    assert client.post("/api/tools/xiaoheihe/login").status_code == 401
    client.post("/api/login", json={"password": "a long password"})
    for sid in ("xiaoheihe", "bilibili", "youtube"):
        assert client.put("/api/tools", json={"add": {"id": sid, "preset": sid}}).status_code == 200
    cookie = "# Netscape HTTP Cookie File\n.bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\tsecret-test-value\n"
    response = client.put("/api/tools/bilibili/cookies", content=cookie)
    assert response.status_code == 200 and "secret-test-value" not in response.text
    assert tools.get(db, "youtube")["env"] == {}  # the other platform's account stays separate
    assert client.put("/api/tools/youtube/cookies", content="bad").status_code == 400
    shown = client.get("/api/tools").json()["servers"]
    xhh = next(s for s in shown if s["id"] == "xiaoheihe")
    assert xhh["account"]["state"] == "login_required"
    assert not next(f for f in xhh["features"] if f["id"] == "publish_comment")["supported"]


def test_a_long_video_is_watched_from_its_start_and_she_is_told_so(monkeypatch, tmp_path):
    import sys
    import types

    ranges = []
    utils = types.ModuleType("yt_dlp.utils")
    utils.download_range_func = lambda chapters, spans: ranges.append(spans) or spans
    monkeypatch.setitem(sys.modules, "yt_dlp", types.ModuleType("yt_dlp"))
    monkeypatch.setitem(sys.modules, "yt_dlp.utils", utils)

    class Downloader:
        params = {}

        def extract_info(self, url, download=False):
            return {"duration": 52 * 60, "title": "讲座", "webpage_url": url}

        def download(self, urls):
            (tmp_path / "video.mp4").write_bytes(b"x")

    @contextmanager
    def downloader(**extra):
        yield Downloader()

    monkeypatch.setattr(video, "_downloader", downloader)
    monkeypatch.setattr(video, "_frames", lambda v, seconds, count: [])
    got = json.loads(video._watch("https://www.bilibili.com/video/BV1", 0, tmp_path, transcribe=False)[0])
    assert ranges == [[(0, video.MAX_MINUTES * 60)]]
    assert got["seconds"] == 52 * 60 and got["read_level"].startswith("视频共 52 分钟，只看了前 30 分钟")


def test_a_dropped_connection_is_tried_once_more_and_nothing_else_is(monkeypatch):
    monkeypatch.setattr(video, "AGAIN_AFTER", 0)
    tries = []

    def dropped():
        tries.append(1)
        if len(tries) == 1:
            raise RuntimeError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol")
        return ["ok"]

    assert video._again(dropped) == ["ok"] and len(tries) == 2

    def bot():
        tries.append(1)
        raise RuntimeError("Sign in to confirm you're not a bot")

    tries.clear()
    with pytest.raises(RuntimeError):
        video._again(bot)
    assert len(tries) == 1
    assert "导入 cookies" in video._problem(RuntimeError("Sign in to confirm you're not a bot"))
    assert "网络不稳" in video._problem(RuntimeError("Read timed out"))


def test_a_page_is_tried_twice_and_a_site_saying_no_is_not_a_broken_tool(monkeypatch):
    from urllib.error import HTTPError, URLError

    monkeypatch.setattr(reader, "AGAIN_AFTER", 0)
    monkeypatch.setattr(reader, "public_url", lambda url: url)
    answers = []

    class Response(io.BytesIO):
        headers = SimpleNamespace(get_content_type=lambda: "text/plain", get_content_charset=lambda: "utf-8")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def open(self, request, timeout):
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return Response(got)

    monkeypatch.setattr(reader, "build_opener", lambda *a: Opener())
    answers[:] = [URLError("reset"), b"hello"]
    assert reader.fetch("https://a.test/")[0] == "hello"
    answers[:] = [URLError("reset"), URLError("reset")]
    with pytest.raises(reader.ReadError, match="连了两次"):
        reader.fetch("https://a.test/")
    answers[:] = [HTTPError("https://a.test/", 429, "Too Many", {}, None)]
    with pytest.raises(reader.ReadError, match="不用报修"):
        reader.fetch("https://a.test/")


def test_a_page_drawn_by_its_script_is_said_to_be_unreadable(monkeypatch):
    page = (
        "<html><head><title>Launches</title></head><body><div id=app>Up Next Launches | Next Spaceflight</div>"
        + "<script>x</script>" * 3000
    )
    monkeypatch.setattr(reader, "public_url", lambda url: url)
    monkeypatch.setattr(reader, "fetch", lambda url: (page, "text/html", url))
    got = reader.read_post("https://a.test/launches")
    assert got["status"] == "unavailable" and "网页脚本" in got["reason"]

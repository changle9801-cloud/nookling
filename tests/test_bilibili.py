"""Bilibili QR state transitions, read protocol, and independently enforced capabilities."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from nookling import platforms, tools
from nookling.db import Database
from nookling.mcp_servers import bilibili, bilibili_login, video
from nookling.platform_accounts import Accounts

NAV = {
    "isLogin": False,
    "wbi_img": {
        "img_url": "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png",
        "sub_url": "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png",
    },
}


def ok(data, **kwargs):
    return httpx2.Response(200, json={"code": 0, "data": data}, **kwargs)


def test_wbi_matches_documented_vector_and_encodes_spaces_without_plus():
    params = {"foo": "114", "bar": "514", "zab": 1919810}
    query = bilibili.signed_query(params, "ea1db124af3c7062474693fa704f4ff8", now=1702204169)
    assert query == "bar=514&foo=114&wts=1702204169&zab=1919810&w_rid=8f6f2b5b3d485fe1886cec6a0be8c5d4"
    assert "one%20two" in bilibili.signed_query({"q": "one two!"}, "key", now=1)
    assert params == {"foo": "114", "bar": "514", "zab": 1919810}


def test_recommendations_need_no_keyword_and_only_return_video_candidates():
    requests = []

    def provider(request):
        requests.append(request)
        if request.url.path.endswith("nav"):
            return httpx2.Response(200, json={"code": -101, "data": NAV})
        assert request.url.path.endswith("feed/rcmd") and "w_rid" in request.url.params
        assert request.url.params["fresh_idx"] == "2" and "keyword" not in request.url.params
        return ok(
            {
                "item": [
                    {"goto": "live", "id": 123, "title": "直播"},
                    {
                        "goto": "av",
                        "bvid": "BV1xx411c7m9",
                        "title": "测试视频",
                        "duration": 30,
                        "owner": {"name": "作者"},
                        "rcmd_reason": {"content": "推荐"},
                    },
                    {"goto": "av", "bvid": "BV1xx411c7m9", "title": "重复"},
                ]
            }
        )

    data = bilibili.Client(transport=httpx2.MockTransport(provider)).recommendations(page=2)
    assert len(data["videos"]) == 1 and data["next_page"] == 3
    assert data["videos"][0]["url"] == "https://www.bilibili.com/video/BV1xx411c7m9"
    assert not data["account_context"]
    assert all(r.url.host == "api.bilibili.com" for r in requests)


def test_comment_sort_cursor_replies_and_end_of_list():
    seen = []
    offset = '{"type":3,"Data":{"cursor":123}}'

    def provider(request):
        seen.append(request)
        if request.url.path.endswith("nav"):
            return ok(NAV)
        if request.url.path.endswith("view"):
            assert request.url.params["bvid"] == "BV1xx411c7m9"
            return ok({"aid": 7, "bvid": "BV1xx411c7m9"})
        query = dict(request.url.params)
        assert query["oid"] == "7" and query["type"] == "1" and query["mode"] == "2"
        assert json.loads(query["pagination_str"])["offset"] == offset
        return ok(
            {
                "replies": [
                    {
                        "rpid": 1,
                        "member": {"uname": "甲"},
                        "content": {"message": "评论"},
                        "replies": [{"member": {"uname": "乙"}, "content": {"message": "回复"}}],
                    }
                ],
                "cursor": {"is_end": True, "pagination_reply": {"next_offset": "unused"}},
            }
        )

    data = bilibili.Client(transport=httpx2.MockTransport(provider)).comments(
        "https://www.bilibili.com/video/BV1xx411c7m9/?x=1", cursor=offset, sort="new"
    )
    assert data["next_cursor"] is None and data["comments"][0]["replies"][0]["text"] == "回复"
    assert all(r.method == "GET" for r in seen)
    with pytest.raises(bilibili.BilibiliError):
        bilibili.video_id("https://www.bilibili.com.evil.test/video/BV1xx411c7m9")


def test_search_returns_usable_https_links_titles_and_durations():
    def provider(request):
        if request.url.path.endswith("nav"):
            return ok(NAV)
        assert request.url.path.endswith("search/type")
        assert request.url.params["search_type"] == "video" and request.url.params["keyword"] == "猫咪"
        return ok(
            {
                "result": [
                    {
                        "bvid": "BV1xx411c7m9",
                        "title": '<em class="keyword">猫咪</em>&amp;玩具',
                        "duration": "1:02",
                        "author": "作者",
                        "arcurl": "http://www.bilibili.com/video/av7",
                    }
                ]
            }
        )

    result = bilibili.Client(transport=httpx2.MockTransport(provider)).search("猫咪")
    item = result["videos"][0]
    assert item["title"] == "猫咪&玩具" and item["seconds"] == 62
    video.check_url(item["url"], "bilibili")


@pytest.mark.parametrize(
    "payload, message",
    [
        ({"code": 12002}, "评论区已关闭"),
        ({"code": -352}, "访问验证"),
        ({"code": 0, "data": {"v_voucher": "not-for-models"}}, "访问验证"),
        ({"code": -101}, "登录已失效"),
    ],
)
def test_platform_restrictions_are_reported_and_never_retried(payload, message):
    with pytest.raises(bilibili.BilibiliError, match=message):
        bilibili.response_data(httpx2.Response(200, json=payload))


@pytest.mark.parametrize("qr_host", ["passport.bilibili.com", "account.bilibili.com"])
def test_qr_scan_confirmation_saves_a_valid_cookie_file_without_exposing_tokens(tmp_path, qr_host):
    states, pictures, requests = [], [], []
    polls = iter([86101, 86090, 0])
    cookie_path = tmp_path / "cookies.txt"

    def provider(request):
        requests.append(request)
        if request.url.path.endswith("generate"):
            return ok(
                {
                    "url": f"https://{qr_host}/h5/account-h5/auth/scan-web?qrcode_key=private-key",
                    "qrcode_key": "private-key",
                }
            )
        if request.url.path.endswith("poll"):
            assert request.url.host == "passport.bilibili.com"
            code = next(polls)
            headers = (
                {"set-cookie": "SESSDATA=secret-cookie; Domain=.bilibili.com; Path=/; Max-Age=3600"}
                if code == 0
                else {}
            )
            return ok(
                {"code": code, "refresh_token": "secret-refresh", "url": "https://passport.biligame.com/private"},
                headers=headers,
            )
        if request.url.path.endswith("spi"):
            return ok({"b_3": "device-three", "b_4": "device-four"})
        assert request.url.path.endswith("nav") and "SESSDATA=secret-cookie" in request.headers["cookie"]
        return ok({"isLogin": True})

    bilibili_login.login(
        tmp_path,
        cookie_path,
        transport=httpx2.MockTransport(provider),
        sleep=lambda seconds: states.append(json.loads((tmp_path / "status.json").read_text())["state"]),
        picture=lambda url, path: pictures.append((url, path)),
    )
    assert states == ["waiting", "scanned"] and pictures
    saved = json.loads((tmp_path / "status.json").read_text())
    assert saved == {"state": "saved"} and "secret" not in json.dumps(saved)
    jar = bilibili.cookie_jar(cookie_path)
    assert {c.name for c in jar} == {"SESSDATA", "buvid3", "buvid4"}
    assert all(r.method == "GET" for r in requests)
    assert not any(r.url.host == "passport.biligame.com" for r in requests)


def test_expired_qr_preserves_existing_login(tmp_path):
    cookie_path = tmp_path / "cookies.txt"
    cookie_path.write_text("existing-session", encoding="utf-8")

    def provider(request):
        if request.url.path.endswith("generate"):
            return ok({"url": "https://passport.bilibili.com/scan?k=key", "qrcode_key": "key"})
        return ok({"code": 86038})

    bilibili_login.login(tmp_path, cookie_path, transport=httpx2.MockTransport(provider), picture=lambda *args: None)
    assert json.loads((tmp_path / "status.json").read_text())["state"] == "expired"
    assert cookie_path.read_text() == "existing-session"


def test_upgrade_preserves_switches_and_grants_and_only_runs_once(tmp_path):
    db = Database.open(tmp_path)
    old = platforms.configuration(db, "bilibili")
    old.pop("capability_version")
    old["tools"] = [t for t in old["tools"] if t["name"] in ("search_videos", "watch_video", "view_video_frames")]
    old["tools"][0]["mode"] = "off"
    old["enabled"] = False
    old["env"]["VIDEO_COOKIES"] = "keep-existing-path"
    tools._save(db, [old])
    assert platforms.upgrade_bilibili(db)
    server = tools.get(db, "bilibili")
    modes = {t["name"]: t["mode"] for t in server["tools"]}
    assert modes["search_videos"] == "off" and modes["browse_videos"] == modes["read_video_comments"] == "read"
    assert server["enabled"] is False and server["env"]["VIDEO_COOKIES"] == "keep-existing-path"
    tools.change(db, {"server": {"id": "bilibili", "modes": {"browse_videos": "off"}}})
    assert not platforms.upgrade_bilibili(db)
    assert next(t for t in tools.get(db, "bilibili")["tools"] if t["name"] == "browse_videos")["mode"] == "off"
    db.close()


def test_disabled_comment_tool_is_absent_from_the_actual_mcp_server(tmp_path):
    db = Database.open(tmp_path)
    tools.change(db, {"add": {"id": "bilibili", "preset": "bilibili"}})
    tools.change(db, {"server": {"id": "bilibili", "modes": {"read_video_comments": "off", "search_videos": "off"}}})

    async def run():
        async with tools._session(tools.get(db, "bilibili"), restrict=True) as session:
            names = {t.name for t in (await session.list_tools()).tools}
            refused = await session.call_tool("read_video_comments", {"video": "BV1xx411c7m9"})
            return names, refused

    names, refused = asyncio.run(run())
    assert names == {"browse_videos", "watch_video", "view_video_frames"} and refused.is_error
    assert "browse_videos" not in [t.name for t in asyncio.run(video.platform_server("youtube").list_tools())]
    db.close()


def test_account_manager_commits_managed_cookie_path_after_success_only(tmp_path):
    db = Database.open(tmp_path)
    tools.change(db, {"add": {"id": "bilibili", "preset": "bilibili", "env": {"VIDEO_COOKIES": "old-path"}}})
    manager = Accounts(db)
    folder = tmp_path / "accounts" / "bilibili" / "login" / "test"
    folder.mkdir(parents=True)
    (folder / "status.json").write_text('{"state":"saved"}')
    manager.sessions["bilibili"] = (SimpleNamespace(poll=lambda: 0), folder, 0)
    assert manager.status("bilibili")["state"] == "saved"
    assert tools.get(db, "bilibili")["env"]["VIDEO_COOKIES"] == str(folder.parent.parent / "cookies.txt")
    db.close()


def test_video_reader_cannot_overwrite_a_new_qr_login(tmp_path, monkeypatch):
    source = tmp_path / "cookies.txt"
    source.write_text("old-session")
    monkeypatch.setattr(video, "COOKIES", str(source))
    copies = []

    class Downloader:
        def __init__(self, options):
            self.path = Path(options["cookiefile"])
            assert self.path != source and self.path.read_text() == "old-session"
            copies.append(self.path)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.path.write_text("stale-cookies-saved-by-downloader")

    monkeypatch.setitem(sys.modules, "yt_dlp", SimpleNamespace(YoutubeDL=Downloader))
    with video._downloader():
        source.write_text("new-confirmed-qr-session")
    assert source.read_text() == "new-confirmed-qr-session"
    assert not copies[0].exists()

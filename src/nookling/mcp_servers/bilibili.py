"""Bilibili web reads and account checks. No posting, likes, watch-history reporting, or paid-content bypass.

Protocol references: bilibili-plugins/bilibili-api-collect, docs/video/recommend.md,
docs/comment/list.md, docs/misc/sign/wbi.md, docs/login/login_action/QR.md.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
from http.cookiejar import CookieJar, MozillaCookieJar
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

import httpx2

API = "https://api.bilibili.com"
PASSPORT = "https://passport.bilibili.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://www.bilibili.com/",
}
# The published WBI protocol's permutation (only the first 32 positions form the signing key).
KEY_POSITIONS = (
    46,
    47,
    18,
    2,
    53,
    8,
    23,
    32,
    15,
    50,
    10,
    31,
    58,
    3,
    45,
    35,
    27,
    43,
    5,
    49,
    33,
    9,
    42,
    19,
    29,
    28,
    14,
    39,
    12,
    38,
    41,
    13,
)
BV = re.compile(r"BV[0-9A-Za-z]{10}")


class BilibiliError(ValueError):
    pass


def response_data(response, *, allow_anonymous: bool = False) -> dict:
    if response.status_code != 200:
        raise BilibiliError(f"B 站暂时无法访问（HTTP {response.status_code}），请稍后再试")
    try:
        payload = response.json()
        code = int(payload.get("code", -1))
        data = payload.get("data") or {}
    except (ValueError, TypeError, AttributeError):
        raise BilibiliError("B 站返回的数据无法识别") from None
    if code == -101 and not allow_anonymous:
        raise BilibiliError("B 站登录已失效，请在平台卡片里重新扫码登录")
    if code in (-352, -412) or isinstance(data, dict) and data.get("v_voucher"):
        raise BilibiliError("B 站要求访问验证，请在 B 站网页完成验证后再试；本次没有读取成功")
    if code == 12002:
        raise BilibiliError("这个视频的评论区已关闭")
    if code != 0 and not (allow_anonymous and code == -101):
        raise BilibiliError(f"B 站没有返回可读取的内容（错误码 {code}）")
    if not isinstance(data, dict):
        raise BilibiliError("B 站返回的数据格式已变化")
    return data


def cookie_jar(path: Path | None) -> MozillaCookieJar:
    jar = MozillaCookieJar()
    if path and path.is_file():
        try:
            jar.load(str(path), ignore_discard=True)
        except (OSError, ValueError):
            raise BilibiliError("B 站登录文件无法读取，请重新扫码或导入 cookies.txt") from None
    for cookie in list(jar):
        domain = cookie.domain.lstrip(".").lower()
        if domain != "bilibili.com" and not domain.endswith(".bilibili.com"):
            jar.clear(cookie.domain, cookie.path, cookie.name)
    return jar


def save_cookies(jar: CookieJar, destination: Path) -> None:
    """Atomic Netscape export, also understood by the existing yt-dlp video tools."""
    saved = MozillaCookieJar()
    for cookie in jar:
        domain = cookie.domain.lstrip(".").lower()
        if domain == "bilibili.com" or domain.endswith(".bilibili.com"):
            saved.set_cookie(cookie)
    if not any(c.name == "SESSDATA" and c.value for c in saved):
        raise BilibiliError("扫码后没有取得 B 站登录状态，请重试")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = destination.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w"):
        pass
    saved.save(str(temporary), ignore_discard=True)
    temporary.replace(destination)


def signed_query(params: dict, key: str, *, now: int | None = None) -> str:
    clean = {k: re.sub(r"[!'()*]", "", str(v)) for k, v in params.items()}
    clean["wts"] = str(int(time.time()) if now is None else now)
    query = urlencode(sorted(clean.items()), quote_via=quote)
    signature = hashlib.md5((query + key).encode()).hexdigest()
    return f"{query}&w_rid={signature}"


def video_id(value: str) -> dict:
    value = value.strip()
    if BV.fullmatch(value):
        return {"bvid": value}
    if re.fullmatch(r"av[0-9]{1,20}", value):
        return {"aid": value[2:]}
    parts = urlsplit(value)
    if (
        parts.scheme == "https"
        and parts.hostname in ("www.bilibili.com", "bilibili.com", "m.bilibili.com")
        and not parts.username
        and not parts.password
        and parts.port in (None, 443)
    ):
        match = re.fullmatch(r"/video/(BV[0-9A-Za-z]{10}|av[0-9]{1,20})/?", parts.path)
        if match:
            return video_id(match[1])
    raise BilibiliError("请用推荐结果中的 B 站视频链接，或 BV 号 / av 号")


def text(value, size=600) -> str:
    return html.unescape(str(value or ""))[:size]


class Client:
    def __init__(self, cookies: str | Path = "", *, transport=None):
        self.jar = cookie_jar(Path(cookies) if cookies else None)
        self.transport = transport
        self.has_session = any(c.name == "SESSDATA" and c.value for c in self.jar)
        self.key = ""
        self.logged_in = False

    def get(self, path: str, params: dict | None = None, *, signed=False, allow_anonymous=False) -> dict:
        if signed and not self.key:
            self.navigation()
        query = signed_query(params or {}, self.key) if signed else urlencode(params or {})
        try:
            with httpx2.Client(
                timeout=20, headers=HEADERS, cookies=self.jar, transport=self.transport, follow_redirects=False
            ) as client:
                response = client.get(f"{API}{path}?{query}")
            return response_data(response, allow_anonymous=allow_anonymous)
        except httpx2.HTTPError:
            raise BilibiliError("连接 B 站失败，请检查网络后再试") from None

    def navigation(self) -> dict:
        nav = self.get("/x/web-interface/nav", allow_anonymous=True)
        self.logged_in = bool(nav.get("isLogin"))
        if self.has_session and not self.logged_in:
            raise BilibiliError("B 站登录已失效，请重新扫码登录")
        images = nav.get("wbi_img") or {}
        raw = "".join(Path(urlsplit(images.get(k, "")).path).stem for k in ("img_url", "sub_url"))
        if len(raw) != 64 or not re.fullmatch(r"[a-fA-F0-9]{64}", raw):
            raise BilibiliError("B 站没有返回请求所需的信息，请稍后再试")
        self.key = "".join(raw[i] for i in KEY_POSITIONS)
        return nav

    def session(self) -> dict:
        self.navigation()
        if not self.logged_in:
            raise BilibiliError("B 站尚未登录，请在平台卡片里扫码登录")
        return {"state": "connected"}

    def search(self, query: str, limit: int = 5) -> dict:
        if not query.strip():
            raise BilibiliError("搜索需要关键词；随便看看请用刷推荐视频")
        limit = max(1, min(limit, 10))
        data = self.get(
            "/x/web-interface/wbi/search/type",
            {
                "search_type": "video",
                "keyword": query[:200],
                "page": 1,
            },
            signed=True,
        )
        videos = []
        for item in data.get("result") or []:
            if not isinstance(item, dict) or not BV.fullmatch(str(item.get("bvid") or "")):
                continue
            duration = str(item.get("duration") or "0")
            seconds = 0
            if re.fullmatch(r"[0-9]+(?::[0-9]+){0,2}", duration):
                for part in duration.split(":"):
                    seconds = seconds * 60 + int(part)
            videos.append(
                {
                    "bvid": item["bvid"],
                    "title": text(re.sub(r"<[^>]+>", "", str(item.get("title") or "")), 160),
                    "author": text(item.get("author"), 80),
                    "seconds": seconds,
                    "url": f"https://www.bilibili.com/video/{item['bvid']}",
                }
            )
        return {"videos": videos[:limit], "read_level": "搜索结果的标题和元信息，尚未观看视频"}

    def recommendations(self, page: int = 1, limit: int = 6) -> dict:
        page, limit = max(1, min(page, 100)), max(1, min(limit, 12))
        data = self.get(
            "/x/web-interface/wbi/index/top/feed/rcmd",
            {
                "fresh_type": 4,
                "fresh_idx": page,
                "fresh_idx_1h": page,
                "brush": page,
                "ps": limit,
                "feed_version": "V8",
                "homepage_ver": 1,
                "web_location": 1430650,
            },
            signed=True,
        )
        videos, seen = [], set()
        for item in data.get("item") or []:
            bvid = item.get("bvid", "")
            if item.get("goto") != "av" or not BV.fullmatch(bvid) or bvid in seen:
                continue
            seen.add(bvid)
            videos.append(
                {
                    "bvid": bvid,
                    "title": text(item.get("title"), 160),
                    "author": text((item.get("owner") or {}).get("name"), 80),
                    "seconds": item.get("duration") or item.get("duraion") or 0,
                    "reason": text((item.get("rcmd_reason") or {}).get("content"), 100),
                    "url": f"https://www.bilibili.com/video/{bvid}",
                }
            )
        return {
            "videos": videos[:limit],
            "next_page": page + 1 if data.get("item") else None,
            "account_context": self.logged_in,
            "read_level": "首页推荐的视频标题和元信息，尚未观看视频或读取评论；可继续换一批",
        }

    def comments(self, video: str, cursor: str = "", sort: str = "hot", limit: int = 6) -> dict:
        if sort not in ("hot", "new"):
            raise BilibiliError("评论排序只能是 hot（热评）或 new（最新评论）")
        if len(cursor) > 6000:
            raise BilibiliError("评论分页标记太长，请从第一页重新读取")
        limit = max(1, min(limit, 12))
        info = self.get("/x/web-interface/view", video_id(video))
        aid = info.get("aid")
        if not isinstance(aid, int) or aid <= 0:
            raise BilibiliError("没有找到这个视频的评论区")
        data = self.get(
            "/x/v2/reply/wbi/main",
            {
                "oid": aid,
                "type": 1,
                "mode": 3 if sort == "hot" else 2,
                "plat": 1,
                "pagination_str": json.dumps({"offset": cursor}, separators=(",", ":")),
                "web_location": 1315875,
            },
            signed=True,
        )
        comments, seen = [], set()
        pinned = (data.get("top_replies") or []) if not cursor else []
        for comment in [*pinned, *(data.get("replies") or [])]:
            rid = str(comment.get("rpid", ""))
            if not rid or rid in seen:
                continue
            seen.add(rid)
            comments.append(
                {
                    "id": rid,
                    "author": text((comment.get("member") or {}).get("uname"), 60),
                    "text": text((comment.get("content") or {}).get("message")),
                    "likes": comment.get("like", 0),
                    "replies": [
                        {
                            "author": text((r.get("member") or {}).get("uname"), 60),
                            "text": text((r.get("content") or {}).get("message"), 250),
                        }
                        for r in (comment.get("replies") or [])[:2]
                    ],
                }
            )
        paging = data.get("cursor") or {}
        return {
            "video": f"https://www.bilibili.com/video/{info.get('bvid') or 'av' + str(aid)}",
            "comments": comments[:limit],
            "next_cursor": None if paging.get("is_end") else (paging.get("pagination_reply") or {}).get("next_offset"),
            "read_level": "本批部分评论及少量楼中楼回复，不代表全部评论；未观看视频",
        }

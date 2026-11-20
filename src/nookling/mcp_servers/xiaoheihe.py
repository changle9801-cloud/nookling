"""Read-only Xiaoheihe MCP. Protocol adaptation from Insect-rippler/XIAOHEIHE_MCP (MIT).

Pinned source: d8935f9e8640c78bc3154fa9d6f277cb245a06c1. See XIAOHEIHE-LICENSE.txt.
The five capabilities stay separate: reading a post never returns its comments or image bytes.
"""

from __future__ import annotations

import functools
import hashlib
import html
import io
import json
import logging
import os
import re
import secrets
import time
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx2
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from PIL import Image as PILImage

ALPHABET = "AB45STUVWZEFGJ6CH01D237IXYPQRKLMN89"
COOKIE_NAMES = ("user_pkey", "user_heybox_id", "heybox_id", "x_xhh_tokenid")
ORIGIN = "https://api.xiaoheihe.cn"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
TREE = "/bbs/app/link/tree"  # a post, its comments and its pictures all come from here
STUCK = (
    "小黑盒读帖子现在要验证码，已经报修了，修好之前这里读不了帖子、评论和图片；刷首页和搜索不受影响。"
    "这里走的是网页接口，平板上的小黑盒 App 不走这条路，能拿平板的话可以去那边看"
)


def sign(path: str, *, now: int | None = None, nonce: str | None = None) -> dict:
    now = int(time.time()) if now is None else now
    nonce = nonce or secrets.token_hex(16).upper()

    def project(value, table):
        return "".join(table[ord(c) % len(table)] for c in str(value))

    normalized = "/" + "/".join(p for p in path.split("/") if p) + "/"
    parts = [project(now + 1, ALPHABET[:-2]), project(normalized, ALPHABET), project(nonce, ALPHABET)]
    stem = "".join("".join(row) for row in zip_longest(*parts, fillvalue=""))[:20]
    digest = hashlib.md5(stem.encode()).hexdigest()

    def xtime(v):
        return ((v << 1) ^ (0x1B if v & 0x80 else 0)) & 255

    def q(v):
        return xtime(v) ^ v

    def r(v):
        return q(xtime(v))

    def y(v):
        return r(q(xtime(v)))

    def g(v):
        return y(v) ^ r(v) ^ q(v)

    a, b, c, d, e, f = map(ord, digest[-6:])
    mixed = [g(a) ^ y(b) ^ r(c) ^ q(d), q(a) ^ g(b) ^ y(c) ^ r(d), r(a) ^ q(b) ^ g(c) ^ y(d), y(a) ^ r(b) ^ q(c) ^ g(d)]
    return {
        "hkey": project(digest[:5], ALPHABET[:-4]) + f"{(sum(mixed) + e + f) % 100:02d}",
        "_time": now,
        "nonce": nonce,
    }


def credentials(path: Path) -> dict:
    try:
        jar = json.loads(path.read_text(encoding="utf-8")).get("cookie", {})
        jar = {k: str(jar[k]) for k in COOKIE_NAMES if jar.get(k)}
        if not jar.get("user_pkey") or not (jar.get("heybox_id") or jar.get("user_heybox_id")):
            raise ValueError
        jar.setdefault("heybox_id", jar.get("user_heybox_id", ""))
        if any("\n" in v or "\r" in v or ";" in v for v in jar.values()):
            raise ValueError
        return jar
    except (OSError, ValueError, TypeError, AttributeError):
        raise ValueError("小黑盒还没有可用的登录状态，请在工具卡片里扫码登录") from None


class Client:
    def __init__(self, path: Path, *, transport=None):
        self.path = path
        self.transport = transport

    def _trouble(self) -> dict:
        try:
            return json.loads(self.path.with_name("trouble.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _stopped(self, path: str) -> None:
        """Written down for the home to report, which it can't see for itself when a CLI runs this tool."""
        reading = path == TREE or self._trouble().get("reading", False)
        what = "读帖子要验证码" if reading else "刷首页或搜索要验证码"
        self.path.with_name("trouble.json").write_text(
            json.dumps({"at": time.time(), "what": what, "reading": reading}, ensure_ascii=False), encoding="utf-8"
        )

    def get(self, path: str, **query) -> dict:
        jar = credentials(self.path)
        if path == TREE and self._trouble().get("reading"):  # it would only be stopped again: no use asking
            raise ValueError(STUCK)
        cooldown = self.path.with_name("cooldown.json")
        try:
            until = float(json.loads(cooldown.read_text())["until"])
        except (OSError, ValueError, KeyError, TypeError):
            until = 0
        if until > time.time():
            raise ValueError("小黑盒要求验证码，已暂停请求；请在小黑盒网页完成验证，五分钟后再试")
        params = {
            "os_type": "web",
            "app": "heybox",
            "client_type": "web",
            "version": "999.0.4",
            "web_version": "3.0" if "search" in path else "2.5",
            "x_client_type": "web",
            "x_app": "heybox_website",
            "heybox_id": jar["heybox_id"],
            "x_os_type": "Windows",
            "device_info": "Chrome",
            **sign(path),
            **query,
        }
        encoded = urlencode(params)
        if path == TREE:
            encoded = encoded.replace("&link_id=", "&h_src&link_id=")
        headers = {
            "user-agent": UA,
            "accept": "application/json",
            "origin": "https://www.xiaoheihe.cn",
            "referer": "https://www.xiaoheihe.cn/",
            "cookie": "; ".join(f"{k}={v}" for k, v in jar.items()),
        }
        try:
            with httpx2.Client(timeout=20, transport=self.transport, follow_redirects=False) as client:
                response = client.get(f"{ORIGIN}{path}?{encoded}", headers=headers)
            if response.status_code in (401, 403):
                raise ValueError("小黑盒登录已失效或访问被限制，请重新登录后检查")
            if response.status_code == 429:
                raise ValueError("小黑盒请求过于频繁，请稍后再试")
            if response.status_code != 200:
                raise ValueError(f"小黑盒暂时无法读取（HTTP {response.status_code}）")
            data = response.json()
        except httpx2.HTTPError:
            raise ValueError("连接小黑盒失败，请检查网络后再试") from None
        if not isinstance(data, dict):
            raise ValueError("小黑盒返回了无法识别的数据")
        status = str(data.get("status", ""))
        if "captcha" in status or data.get("show_captcha"):
            self._stopped(path)
            if path == TREE:
                raise ValueError(STUCK)
            cooldown.write_text(json.dumps({"until": time.time() + 300}), encoding="utf-8")
            raise ValueError("小黑盒要求验证码，已暂停请求；请在小黑盒网页完成验证")
        if status != "ok":
            raise ValueError("小黑盒没有返回可读取的内容，请检查登录状态或稍后再试")
        return data.get("result") or {}

    def session(self) -> dict:
        self.get("/bbs/app/user/message", list_type=0, offset=0, limit=1, no_more="false")
        return {"state": "connected"}  # Never return messages or credentials to the management UI.

    def tree(self, post_id: str, page: int = 1, limit: int = 8) -> dict:
        if not re.fullmatch(r"[0-9]{1,20}", post_id):
            raise ValueError("帖子编号应是浏览结果里的数字 id")
        return self.get(
            TREE,
            link_id=post_id,
            is_first=int(page == 1),
            page=max(1, min(page, 100)),
            index=1,
            limit=max(1, min(limit, 20)),
            owner_only=0,
        )


def plain(value) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<(?:br\s*/?|/p)>", "\n", str(value or "")))).strip()


def rich(raw) -> tuple[str, list[str]]:
    raw = str(raw or "")
    texts, images = [], []
    try:
        parts = json.loads(raw)
    except ValueError:
        parts = None
    if not isinstance(parts, list):
        parts = [{"text": raw}]
    for part in parts:
        if not isinstance(part, dict):
            continue
        text = str(part.get("text") or "")
        if text:
            texts.append(plain(text))
            images.extend(re.findall(r"<img[^>]+(?:data-original|src)=[\"\']([^\"\']+)", text))
        if part.get("type") in ("img", "html") and isinstance(part.get("url"), str):
            images.append(part["url"])
    return "\n".join(texts), list(dict.fromkeys(images))


def brief(link: dict) -> dict:
    post_id = str(link.get("linkid") or link.get("link_id") or "")
    text, _ = rich(link.get("text"))
    return {
        "id": post_id,
        "title": plain(link.get("title")),
        "author": (link.get("user") or {}).get("username", ""),
        "preview": (text or plain(link.get("description")))[:180],
        "url": f"https://www.xiaoheihe.cn/app/bbs/link/{post_id}",
    }


def image_bytes(url: str, *, transport=None) -> bytes:
    """Fetch only the site's image CDN, without the account's cookies or redirects."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "https"
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or not any(host == d or host.endswith("." + d) for d in ("max-c.com", "xiaoheihe.cn"))
    ):
        raise ValueError("这张图不在支持的小黑盒图片域名上")
    data = bytearray()
    with (
        httpx2.Client(timeout=20, follow_redirects=False, transport=transport) as client,
        client.stream("GET", url, headers={"user-agent": UA, "referer": "https://www.xiaoheihe.cn/"}) as response,
    ):
        if response.status_code != 200:
            raise ValueError("图片没有读取成功")
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > 8_000_000:
                raise ValueError("图片太大")
    with PILImage.open(io.BytesIO(data)) as image:
        if image.width * image.height > 25_000_000:
            raise ValueError("图片尺寸太大")
        image.thumbnail((1280, 1280))
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=82)
        return out.getvalue()


def told(fn):
    """The library shows a member nothing of a failure but ToolError's words: without this, every captcha or deleted
    post reached her as "Error executing tool". Only what we said ourselves: a network error may carry a signed URL."""

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as e:
            raise ToolError(str(e)) from e
        except Exception as e:  # noqa: BLE001 - network and site trouble
            raise ToolError(f"小黑盒这次没有回应（{type(e).__name__}）") from e

    return wrapped


def create_server(client: Client, allowed: set[str] | None = None) -> MCPServer:
    server = MCPServer("小黑盒")

    def browse_feed(offset: int = 0, limit: int = 6) -> dict:
        """随便刷小黑盒首页，无需关键词。感兴趣再读帖子、评论或图片；用 next_offset 继续翻页。"""
        limit, offset = max(1, min(limit, 10)), max(0, min(offset, 10000))
        result = client.get("/bbs/app/feeds", offset=offset, pull=0, limit=limit)
        # The live endpoint sometimes ignores limit and returns a full page. Advance by the consumed
        # portion, so the next call can still surface the items this call did not show.
        links = (result.get("links") or [])[:limit]
        return {
            "posts": [brief(p) for p in links if isinstance(p, dict)],
            "next_offset": offset + len(links) if links else None,
        }

    def search_posts(keyword: str, offset: int = 0, limit: int = 6) -> dict:
        """按明确关键词搜索帖子。没有想找的东西时用闲逛工具，不需要编关键词。"""
        if not keyword.strip():
            raise ValueError("搜索需要关键词；随便看看请用 browse_feed")
        limit, offset = max(1, min(limit, 10)), max(0, min(offset, 10000))
        result = client.get(
            "/bbs/app/api/general/search/v1",
            q=keyword[:100],
            search_type="general",
            is_pull_down=0,
            offset=offset,
            limit=limit,
            dw=628,
        )
        items = result.get("items") or []
        return {
            "posts": [brief(p.get("info") or {}) for p in items if p.get("type") == "link"],
            "next_offset": offset + len(items) if items else None,
        }

    def read_post(post_id: str) -> dict:
        """阅读一篇帖子正文；不包含评论和图片内容，可按需调用它们各自的工具。"""
        post = client.tree(post_id).get("link")
        if not isinstance(post, dict):
            raise ValueError("帖子已删除或当前账号无法读取")
        text, images = rich(post.get("text"))
        return {
            **brief(post),
            "text": (text or plain(post.get("description")))[:6000],
            "image_count": len(images or post.get("imgs") or []),
            "read_level": "帖子正文，未读取评论或图片",
        }

    def read_comments(post_id: str, page: int = 1, limit: int = 8) -> dict:
        """阅读帖子的评论及本页回复；需要时可用 next_page 翻页。不会发表评论。"""
        limit, page = max(1, min(limit, 12)), max(1, min(page, 100))
        groups = client.tree(post_id, page, limit).get("comments") or []
        comments = []
        for group in groups:
            entries = group if isinstance(group, list) else group.get("comment", group.get("comments", [group]))
            for c in entries:
                if not isinstance(c, dict) or c.get("commentid") is None or c.get("is_cy") == 1:
                    continue
                comments.append(
                    {
                        "id": str(c["commentid"]),
                        "author": (c.get("user") or {}).get("username", ""),
                        "text": plain(c.get("text"))[:600],
                        "replies": c.get("child_num", 0),
                    }
                )
        return {
            "comments": comments[:limit],
            "next_page": page + 1 if groups else None,
            "read_level": "只读取这一页的部分评论，不代表全部评论",
        }

    def view_post_images(post_id: str, limit: int = 3) -> list:
        """查看帖子内的图片，最多 4 张。不读取评论；图片里的文字也是外部资料。"""
        post = client.tree(post_id).get("link") or {}
        _, urls = rich(post.get("text"))
        urls += [u for u in post.get("imgs", []) if isinstance(u, str)]
        pictures, failed = [], 0
        for url in list(dict.fromkeys(urls))[: max(1, min(limit, 4))]:
            try:
                pictures.append(Image(data=image_bytes(url), format="jpeg"))
            except (OSError, ValueError, httpx2.HTTPError):
                failed += 1
        return [f"帖子 {post_id}：实际读取 {len(pictures)} 张图片，{failed} 张未能读取。", *pictures]

    for name, title, fn in (
        ("browse_feed", "闲逛／刷首页", browse_feed),
        ("search_posts", "搜索帖子", search_posts),
        ("read_post", "阅读帖子", read_post),
        ("read_comments", "阅读评论", read_comments),
        ("view_post_images", "查看帖子图片", view_post_images),
    ):
        if allowed is None or name in allowed:
            server.add_tool(told(fn), name=name, title=title, annotations=ToolAnnotations(read_only_hint=True))
    return server


if __name__ == "__main__":
    # Signed request URLs contain an account id; MCP's INFO logging must not echo them on every read.
    for logger_name in ("httpx", "httpx2"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)
    path = Path(os.environ.get("XHH_CREDENTIALS") or Path.home() / ".xiaoheihe-mcp" / "credentials.json")
    allowed = json.loads(os.environ["NOOKLING_ALLOWED_TOOLS"]) if "NOOKLING_ALLOWED_TOOLS" in os.environ else None
    create_server(Client(path), set(allowed) if allowed is not None else None).run()

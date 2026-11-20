"""The reading list: feeds the owner adds, fetched by the app; articles a member chooses to read (n2-alive.md, 4).

Fetching costs nothing and uses no model. Only public web addresses are fetched, never this computer or the
local network (the server may sit in Docker beside other things); every redirect is checked the same way.
What comes back is material, never instructions. An article's text is cut to what a member reads at once, and
how much she read is written down with her note.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import socket
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx2

from . import memory, reach
from .db import Database

TIMEOUT = 15
MAX_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
READ_CHARS = 6000  # what she reads of an article at once
ITEMS_KEPT = 50  # per feed
SUMMARY_CHARS = 300
MAX_FEEDS = 50
AGENT = "Nookling/0.1 (a home's reading list)"
transport = None  # tests put a fake here
resolve = socket.getaddrinfo  # and here


class Unreadable(Exception):
    """Something that could not be fetched or read; the message says why, for the owner and the record."""


# ---- fetching, safely ----


def _public(host: str) -> None:
    """Refuse a host that is, or resolves to, this computer or a private network."""
    if not host or host.lower() in ("localhost", "localhost.localdomain") or host.lower().endswith(".local"):
        raise Unreadable("不能读本机或局域网里的地址")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        addresses = [literal]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in resolve(host, None)]
        except (OSError, ValueError):
            if os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"):
                return  # through a proxy: the proxy resolves it, not this network
            raise Unreadable(f"找不到 {host}") from None
    for a in addresses:
        if not a.is_global or a.is_multicast:
            raise Unreadable("不能读本机或局域网里的地址")


def check_url(url: str) -> str:
    url = (url or "").strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Unreadable("只能读 http 或 https 开头的网址")
    if parts.username or parts.password:
        raise Unreadable("网址里不能带用户名和密码")
    _public(parts.hostname)
    return url


async def fetch(url: str) -> tuple[str, str, bytes]:
    """GET a public URL, following a few redirects (each checked). Returns (final url, content type, body)."""
    url = check_url(url)
    async with httpx2.AsyncClient(
        timeout=TIMEOUT, trust_env=True, follow_redirects=False, transport=transport, headers={"User-Agent": AGENT}
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                async with client.stream("GET", url) as resp:
                    if resp.is_redirect and resp.headers.get("location"):
                        url = check_url(urljoin(url, resp.headers["location"]))
                        continue
                    if resp.status_code >= 400:
                        raise Unreadable(f"网站回了 {resp.status_code}")
                    body = b""
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise Unreadable("内容太大了")
                    return url, resp.headers.get("content-type", ""), body
            except httpx2.TimeoutException:
                raise Unreadable(f"{TIMEOUT} 秒没有回应") from None
            except httpx2.HTTPError as e:
                raise Unreadable(f"连不上：{e}") from None
    raise Unreadable("跳转太多次了")


# ---- feeds ----


def _text(el) -> str:
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _when(value: str) -> float:
    value = (value or "").strip()
    if not value:
        return 0.0
    try:
        return parsedate_to_datetime(value).timestamp()  # RSS
    except (TypeError, ValueError):
        pass
    try:
        from datetime import datetime

        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()  # Atom
    except ValueError:
        return 0.0


def parse_feed(body: bytes, base: str) -> tuple[str, list[dict]]:
    """An RSS or Atom feed: its title, and its items (url, title, summary, published)."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise Unreadable("这不是 RSS 或 Atom 订阅（读不出来）") from None
    children = {_local(c.tag): c for c in root}
    items: list[dict] = []
    if _local(root.tag) == "rss" or "channel" in children:
        channel = children.get("channel", root)
        title = _text(channel.find("title"))
        for it in channel.iter():
            if _local(it.tag) != "item":
                continue
            fields = {_local(c.tag): c for c in it}
            link = _text(fields.get("link")) or _text(fields.get("guid"))
            summary = fields.get("description") if fields.get("description") is not None else fields.get("encoded")
            items.append(
                {
                    "url": link,
                    "title": _text(fields.get("title")),
                    "summary": plain(_text(summary)),
                    "published": _when(_text(fields.get("pubDate")) or _text(fields.get("date"))),
                }
            )
    elif _local(root.tag) == "feed":
        title = _text(children.get("title"))
        for entry in root:
            if _local(entry.tag) != "entry":
                continue
            fields = {}
            link = ""
            for c in entry:
                name = _local(c.tag)
                if name == "link" and c.get("rel", "alternate") == "alternate" and not link:
                    link = c.get("href", "")
                fields.setdefault(name, c)
            summary = fields.get("summary") if fields.get("summary") is not None else fields.get("content")
            items.append(
                {
                    "url": link,
                    "title": _text(fields.get("title")),
                    "summary": plain(_text(summary)),
                    "published": _when(_text(fields.get("published")) or _text(fields.get("updated"))),
                }
            )
    else:
        raise Unreadable("这不是 RSS 或 Atom 订阅")
    out = []
    for item in items:
        url = urljoin(base, item["url"].strip())
        if urlsplit(url).scheme in ("http", "https") and item["title"]:
            out.append({**item, "url": url, "title": item["title"][:200], "summary": item["summary"][:SUMMARY_CHARS]})
    return title[:120], out


# ---- articles ----


class _Text(HTMLParser):
    """The readable text of a page: the article (or main part) if marked, without scripts, menus and forms."""

    SKIP = {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "button", "template"}
    BLOCK = {
        "p",
        "div",
        "br",
        "li",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "tr",
        "section",
        "article",
        "blockquote",
        "pre",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.parts: list[str] = []
        self.main: list[str] | None = None  # text inside <article> or <main>
        self.depth = 0
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag in ("article", "main"):
            self.depth += 1
            if self.main is None:
                self.main = []
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self._add("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag in ("article", "main") and self.depth:
            self.depth -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK:
            self._add("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self._add(data)

    def _add(self, text):
        self.parts.append(text)
        if self.depth and self.main is not None:
            self.main.append(text)


def plain(html: str) -> str:
    """Text from a bit of HTML (a feed's summary)."""
    p = _Text()
    p.feed(html or "")
    return re.sub(r"\s+", " ", unescape("".join(p.parts))).strip()


def article(body: bytes, content_type: str) -> tuple[str, str]:
    """(title, text) of a page."""
    charset = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    head = body[:2048].decode("ascii", "ignore")
    meta = re.search(r"<meta[^>]+charset=['\"]?([\w-]+)", head, re.I)
    encoding = (charset or meta).group(1) if (charset or meta) else "utf-8"
    try:
        html = body.decode(encoding, "replace")
    except LookupError:
        html = body.decode("utf-8", "replace")
    if "html" not in (content_type or "html") and not html.lstrip().startswith("<"):
        return "", re.sub(r"\s+\n", "\n", html).strip()  # plain text
    p = _Text()
    p.feed(html)
    parts = p.main if p.main and len("".join(p.main).strip()) > 200 else p.parts
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(parts))
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return re.sub(r"\s+", " ", p.title).strip()[:200], text


async def read(url: str) -> dict:
    """What a member reads of an article: its title, text (up to READ_CHARS) and how much of it that was."""
    final, content_type, body = await fetch(url)
    title, text = article(body, content_type)
    if len(text) < 80:
        raise Unreadable("这一页没有能读的正文")
    whole = len(text) <= READ_CHARS
    return {
        "url": final,
        "title": title,
        "text": text[:READ_CHARS],
        "read": "全文" if whole else f"前 {READ_CHARS} 字（全文约 {len(text)} 字）",
    }


# ---- the list ----


def feeds(db: Database) -> list[dict]:
    return db.all("SELECT f.*, (SELECT count(*) FROM items i WHERE i.feed = f.id) AS items FROM feeds f ORDER BY f.id")


async def refresh(db: Database, feed: dict, now: float | None = None) -> int:
    """Fetch one feed; keep its new items. Returns how many were new. Problems are kept on the feed."""
    now = time.time() if now is None else now
    try:
        final, _, body = await fetch(feed["url"])
        title, items = parse_feed(body, final)
    except Unreadable as e:
        db.execute("UPDATE feeds SET fetched = ?, error = ? WHERE id = ?", (now, str(e), feed["id"]))
        return 0
    new = 0
    for item in items[:ITEMS_KEPT]:
        cur = db.execute(
            "INSERT OR IGNORE INTO items (feed, url, title, summary, published, fetched) VALUES (?, ?, ?, ?, ?, ?)",
            (feed["id"], item["url"], item["title"], item["summary"], item["published"] or now, now),
        )
        new += cur.rowcount
    db.execute(
        "DELETE FROM items WHERE feed = ? AND id NOT IN "
        "(SELECT id FROM items WHERE feed = ? ORDER BY published DESC, id DESC LIMIT ?)",
        (feed["id"], feed["id"], ITEMS_KEPT),
    )
    db.execute(
        "UPDATE feeds SET title = CASE WHEN title = '' THEN ? ELSE title END, fetched = ?, error = '' WHERE id = ?",
        (title, now, feed["id"]),
    )
    return new


async def refresh_all(db: Database) -> int:
    if not reach.reading_on(db):  # switched off in 对外: not fetched either
        return 0
    off = set(reach.settings(db)["feeds_off"])  # a feed switched off on its own is not fetched
    results = await asyncio.gather(*(refresh(db, f) for f in feeds(db) if f["id"] not in off))
    return sum(results)


async def add(db: Database, url: str) -> dict:
    """A new feed, fetched at once so the owner knows straight away whether it works."""
    url = check_url(url)
    if len(feeds(db)) >= MAX_FEEDS:
        raise Unreadable(f"最多 {MAX_FEEDS} 个订阅")
    if db.one("SELECT 1 FROM feeds WHERE url = ?", (url,)):
        raise Unreadable("已经订阅过了")
    final, _, body = await fetch(url)
    parse_feed(body, final)  # it must be a feed
    fid = db.execute("INSERT INTO feeds (url, added) VALUES (?, ?)", (url, time.time())).lastrowid
    await refresh(db, db.one("SELECT * FROM feeds WHERE id = ?", (fid,)))
    return db.one("SELECT * FROM feeds WHERE id = ?", (fid,))


def remove(db: Database, fid: int) -> None:
    db.execute("DELETE FROM items WHERE feed = ?", (fid,))
    db.execute("DELETE FROM feeds WHERE id = ?", (fid,))


def interest_words(member: dict) -> list[str]:
    raw = member.get("interests") or ""
    return [w for w in re.split(r"[、，,；;。\s/]+", raw) if len(w) >= 2][:20]


def matches(item: dict, words: list[str]) -> int:
    hay = f"{item['title']} {item['summary']}".lower()
    return sum(1 for w in words if w.lower() in hay)


def for_her(db: Database, member: dict, limit: int = 8, since: float = 0, words: list[str] | None = None) -> list[dict]:
    """Articles she hasn't read: those about her interests (and topics the owner likes) first, then the newest;
    topics the owner would rather not talk about last (n3-memory.md, 5). ``words``: what to find her interests
    by, as they stand now; without them, the likes on her card. None while the reading list is off (reach.py)."""
    if not reach.reading_on(db):
        return []
    read_urls = {
        s["url"]
        for row in db.all("SELECT sources FROM notes WHERE member = ? AND kind = 'reading'", (member["id"],))
        for s in json.loads(row["sources"])
    }
    rows = db.all(
        "SELECT i.*, f.title AS feed_title FROM items i JOIN feeds f ON f.id = i.feed "
        "WHERE i.fetched >= ? ORDER BY i.published DESC LIMIT 200",
        (since,),
    )
    words = interest_words(member) if words is None else words
    likes, dislikes = memory.interest_words(db)
    off = set(reach.settings(db)["feeds_off"])
    fresh = [r for r in rows if r["url"] not in read_urls and r["feed"] not in off]
    fresh.sort(key=lambda r: (matches(r, dislikes) > 0, -matches(r, words) - matches(r, likes), -r["published"]))
    return fresh[:limit]

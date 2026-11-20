"""小黑盒 on the tablet, the way the family worked it out by hand, done in one go (phone.md).

She could always look, tap and swipe; reading a few posts took her twenty steps, and she never once got as far as
posting. These are those steps put together: the feed, a post with its comments, a comment of hers, and what came
back. The plain ones stay: when a recipe can't go on it says why, and she does that part by hand.

Found on the real tablet (2026-11-06, app 小黑盒):
- The app opens on its home page with ``am start --activity-clear-task``; a sign-in or notification sheet may cover it.
- A post card is ``epoxy_model_group_child_container`` (home) or ``ll_container`` (search), with ``bbs_name``,
  ``tv_title`` and ``tv_content`` in it. The home tabs are ``tv_tab_name`` 关注 / 推荐; ``iv_home_msg`` opens messages.
- A post opens by its share link: ``https://c.xiaoheihe.cn/v3/bbs/app/api/web/share?link_id=…``.
- Most posts are picture posts that never stop moving, so the screen can't be read as text there: pictures instead.
  A text post can; its comment box is ``et_editor``.
- Pressing the comment box opens an editor over the page; its 发送 is the lowest dark button on the right.
- Messages: 所有评论 (with 评论我的 / 我评论的), 赞和收藏, @我的; Flutter pages, words in content-desc. An
  item reads 「玩家12345678 / 53秒前·回复内容 / 就叫黑馗吧 / FAQ:」 (who, when·what kind, the words, to whom); the
  post it was under is an item of its own.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
from xml.etree import ElementTree as ET

from mcp.server.mcpserver import Image
from PIL import Image as PILImage

APP = "com.max.xiaoheihe"
LAUNCH = f"{APP}/.SplashActivity"
SHARE = "https://c.xiaoheihe.cn/v3/bbs/app/api/web/share?link_id={}"
LINK = re.compile(r"link_id=([0-9a-fA-F]{6,32})|^\s*([0-9a-fA-F]{8,32})\s*$")
CARDS = ("epoxy_model_group_child_container", "ll_container")
POST_PAGE = "PostPage"  # in the name of the page a post opens in
MESSAGES = "MessageAndFriends"
WAIT = 3.5  # seconds for a page of the app to come up
FEED_SCREENS = 4
FEED_MOST = 12
EXCERPT = 80  # characters of a post's opening, in the feed
OPEN_PICTURES = 3
COMMENT_SCREENS = 2  # of a post's comments, the most liked first
FIND_SCREENS = 5
INBOX_PAGES = ("所有评论", "赞和收藏", "@我的")
NOT_ITEMS = {"评论我的", "我评论的", "暂无内容", "所有评论", "赞和收藏", "关注", "@我的", "好友", "消息"}
SEEN_KEPT = 500
CHECK_CHARS = 12  # of her comment, looked for in 我评论的 to know it went out


class Xhh:
    def __init__(self, phone):
        self.p = phone

    # ---- what is on the screen ----

    def _focus(self) -> str:
        """The page in front. Not the focused window: the tablet keeps two, and the first one named was the home page
        while a post was open (2026-11-07)."""
        return self.p.shell("dumpsys activity activities | grep -m1 mResumedActivity").decode("utf-8", "replace")

    def _size(self) -> tuple[int, int]:
        found = re.findall(r"(\d+)x(\d+)", self.p.shell("wm size").decode("utf-8", "replace"))
        return (int(found[-1][0]), int(found[-1][1])) if found else (1600, 2560)

    def _nodes(self) -> list[dict] | None:
        xml = self.p.hierarchy()
        if xml is None:
            return None
        nodes = []
        for n in ET.fromstring(xml).iter("node"):
            box = [int(v) for v in re.findall(r"-?\d+", n.get("bounds", ""))]
            if len(box) != 4:
                continue
            nodes.append(
                {
                    "id": (n.get("resource-id") or "").rsplit("/", 1)[-1],
                    "text": " ".join((n.get("text") or "").split()),
                    "desc": (n.get("content-desc") or "").strip(),
                    "box": box,
                }
            )
        return nodes

    @staticmethod
    def _at(node: dict) -> tuple[int, int]:
        x1, y1, x2, y2 = node["box"]
        return (x1 + x2) // 2, (y1 + y2) // 2

    def _tap(self, x: int, y: int, wait: float = WAIT) -> None:
        self.p.shell(f"input keyevent KEYCODE_WAKEUP; input tap {int(x)} {int(y)}")
        self.p.sleep(wait)

    def _swipe(self, up: bool = False) -> None:
        wide, high = self._size()
        ends = (high // 4, high * 3 // 4) if up else (high * 3 // 4, high // 4)
        self.p.shell(f"input swipe {wide // 2} {ends[0]} {wide // 2} {ends[1]} 400")
        self.p.sleep(1.5)

    def _picture(self) -> Image:
        return Image(data=self.p.picture(), format="jpeg")

    # ---- the home page ----

    def home(self) -> list[dict]:
        """The app on its home page, whatever it was showing; a sheet over it is closed, never agreed to."""
        self.p.take()
        self.p.shell(f"input keyevent KEYCODE_WAKEUP; am start -W --activity-clear-task -n {LAUNCH} >/dev/null 2>&1")
        self.p.sleep(WAIT)
        for _ in range(3):
            nodes = self._nodes() or []
            if any(n["id"] == "tl_home" for n in nodes):
                return nodes
            close = next((n for n in nodes if n["id"] == "iv_close"), None)
            if close:
                self._tap(*self._at(close), wait=1.5)
            else:
                self.p.shell("input keyevent KEYCODE_BACK")
                self.p.sleep(1.5)
        from .phone import PhoneError

        raise PhoneError("小黑盒首页没打开，可能有弹窗挡着；用 look 看看，自己点掉")

    @staticmethod
    def _cards(nodes: list[dict]) -> list[dict]:
        posts = []
        for card in (n for n in nodes if n["id"] in CARDS):
            x1, y1, x2, y2 = card["box"]
            inside = [
                n for n in nodes if n is not card and x1 <= n["box"][0] and n["box"][3] <= y2 and n["box"][1] >= y1
            ]
            part = {
                k: next((n for n in inside if n["id"] == k and n["text"]), None)
                for k in ("bbs_name", "tv_title", "tv_content")
            }
            if part["tv_title"] is None:
                continue
            posts.append(
                {
                    "title": part["tv_title"]["text"],
                    "author": part["bbs_name"]["text"] if part["bbs_name"] else "",
                    "excerpt": part["tv_content"]["text"][:EXCERPT] if part["tv_content"] else "",
                    "at": Xhh._at(part["tv_title"]),
                }
            )
        return posts

    def feed(self, tab: str = "推荐", count: int = 8) -> str:
        count = max(1, min(int(count), FEED_MOST))
        nodes = self.home()
        if tab == "关注":
            follow = next((n for n in nodes if n["id"] == "tv_tab_name" and n["text"] == "关注"), None)
            if follow:
                self._tap(*self._at(follow))
                nodes = self._nodes() or []
        seen: dict[str, dict] = {}
        for i in range(FEED_SCREENS):
            for post in self._cards(nodes):
                seen.setdefault(post["title"], post)
            if len(seen) >= count or i == FEED_SCREENS - 1:
                break
            self._swipe()
            nodes = self._nodes() or []
        posts = list(seen.values())[:count]
        self._keep("feed.json", [{k: p[k] for k in ("title", "author", "excerpt")} for p in posts])
        self.p.logged("hb_feed", tab, got=f"{len(posts)} 条")
        if not posts:
            return "这一屏没认出帖子，可能页面改版了；用 look 自己看。"
        lines = [f"[小黑盒·{tab}] 刷到 {len(posts)} 条（只是标题和开头，不等于看过）"]
        lines += [
            f"{i}. {p['title']}"
            + (f"（{p['author']}）" if p["author"] else "")
            + (f"：{p['excerpt']}" if p["excerpt"] else "")
            for i, p in enumerate(posts, 1)
        ]
        lines.append("想看哪条：hb_open 写编号或标题；有链接也可以直接给链接。")
        return "\n".join(lines)

    # ---- one post ----

    def open(self, post: str, screens: int = 3) -> list:
        from .phone import NOT_READABLE, PhoneError

        post = " ".join(str(post or "").split())
        if not post:
            raise PhoneError("post 写 hb_feed 里的编号、标题，或者帖子链接")
        self.p.take()
        link = LINK.search(post)
        if link:
            self.p.shell(
                f"am start -W -a android.intent.action.VIEW -d '{SHARE.format(link[1] or link[2])}' {APP} >/dev/null"
            )
            self.p.sleep(WAIT)
            title = f"链接 {link[1] or link[2]}"
        else:
            title = post
            if post.isdigit():
                kept = self._kept("feed.json", [])
                if not 1 <= int(post) <= len(kept):
                    raise PhoneError("没有这个编号；先用 hb_feed 刷一下")
                title = kept[int(post) - 1]["title"]
            self._find(title)
        if POST_PAGE not in self._focus():
            raise PhoneError("点了，但打开的不是帖子页；用 look 看看现在在哪")
        self._keep("opened.json", {"title": title})
        self.p.logged("hb_open", title)
        if self.p.screen() != NOT_READABLE:
            return [self.p.read_down(screens), *self._comments()]
        shots = [self._picture()]
        for _ in range(max(0, min(int(screens), OPEN_PICTURES) - 1)):
            self._swipe()
            shots.append(self._picture())
        said = f"打开了「{title}」。这种帖子页一直在动，读不出文字，下面是 {len(shots)} 张截图（从上往下）。"
        return [said, *shots, *self._comments()]

    def _comments(self) -> list:
        """The comments tab of the open post: how people out there talk, read before she says anything herself."""
        from .phone import NOT_READABLE

        wide, high = self._size()
        tab = next((n for n in self._nodes() or [] if n["text"] == "评论" and n["box"][1] < high // 10), None)
        self._tap(*(self._at(tab) if tab else (wide * 555 // 1000, high * 52 // 1000)), wait=2.0)
        said = (
            "[评论区]（热门的在前）看看这里的人怎么说话：多短、怎么接话、怎么开玩笑、怎么抬杠。"
            "有说得好、像人话的，可以用 saying 照原话记一句给全家；想说两句就用 hb_comment。"
        )
        if self.p.screen() != NOT_READABLE:
            return [said, self.p.read_down(COMMENT_SCREENS)]
        shots = [self._picture()]
        for _ in range(COMMENT_SCREENS - 1):
            self._swipe()
            shots.append(self._picture())
        return [f"{said}这一页读不出字，下面是 {len(shots)} 张截图。", *shots]

    def _find(self, title: str) -> None:
        """Press the post with this title wherever it is on the feed now: it may have moved, or gone."""
        from .phone import PhoneError

        want = title[:16]
        if not self._cards(self._nodes() or []):  # not on a feed at all: the home page (which may have moved on)
            self.home()
        for up in (True, False):
            for _ in range(FIND_SCREENS):
                for post in self._cards(self._nodes() or []):
                    if want in post["title"] or post["title"][:16] in title:
                        self._tap(*post["at"])
                        return
                self._swipe(up=up)
        raise PhoneError("首页上找不到这条了（推荐会刷新）；用 hb_feed 再刷一遍，或者给链接")

    # ---- a comment of hers ----

    def comment(self, text: str, picture: bool = False) -> str:
        from .phone import TEXT_MAX, PhoneError

        text = str(text or "").strip()
        if not text or len(text) > TEXT_MAX:
            raise PhoneError(f"text 写要发的话，1 到 {TEXT_MAX} 个字")
        if picture:
            raise PhoneError("配图还没做进来：先不带图发，或者自己点评论框旁边的图片按钮")
        self.p.take()
        if POST_PAGE not in self._focus():
            raise PhoneError("先用 hb_open 打开要评论的帖子")
        wide, high = self._size()
        nodes = self._nodes()
        box = next((n for n in nodes or [] if n["id"] == "et_editor"), None)
        self._tap(*(self._at(box) if box else (wide * 19 // 100, high * 961 // 1000)), wait=2.0)
        self.p.copy(text)
        self.p.shell("input keyevent 279")  # paste
        self.p.sleep(1.5)
        send = next((n for n in self._nodes() or [] if n["text"] == "发送"), None)
        at = self._at(send) if send else self._dark_button()
        if at is None:
            raise PhoneError("字已经在评论框里了，但找不到发送键；用 look（picture 设为 true）看看，自己点发送")
        self._tap(*at)
        where = f"小黑盒「{self._kept('opened.json', {}).get('title', '一个帖子')}」下面"
        if not self._mine_has(text):
            self.p.logged("hb_comment", text, where, "没在「我评论的」里看到")
            return (
                "点了发送，但在「我评论的」里没看到，可能没发出去，也可能还没刷出来。"
                "用 look 看看；确实发了再用 i_posted 记一下。"
            )
        posted = self.p.i_posted(where, text)
        self.p.logged("hb_comment", text, where, "发出去了")
        return f"发出去了，在「我评论的」里看到了。{posted}"

    def _dark_button(self) -> tuple[int, int] | None:
        """发送 on a page that can't be read: the lowest dark button at the right, above the keyboard."""
        image = PILImage.open(io.BytesIO(self.p.run(["-s", self.p.device(), "exec-out", "screencap -p"]))).convert("L")
        wide, high = image.size
        px = image.load()
        runs, rows = [], []
        for y in range(high * 3 // 10, high * 95 // 100):
            xs = [x for x in range(wide * 8 // 10, wide) if px[x, y] < 70]
            if wide * 4 // 100 < len(xs) < wide * 16 // 100:
                rows.append((y, min(xs), max(xs)))
                continue
            if len(rows) >= high * 15 // 1000:
                runs.append(rows)
            rows = []
        if not runs:
            return None
        last = runs[-1]
        return (min(r[1] for r in last) + max(r[2] for r in last)) // 2, (last[0][0] + last[-1][0]) // 2

    def _mine_has(self, text: str) -> bool:
        """Did it go out: is it in 我评论的."""
        items = self._list("所有评论", mine=True)
        want = "".join(text.split())[:CHECK_CHARS]
        return any(want in "".join(item.split()) for item in items)

    # ---- what came back ----

    def _messages(self) -> None:
        nodes = self.home()
        bell = next((n for n in nodes if n["id"] == "iv_home_msg"), None)
        wide, _ = self._size()
        self._tap(*(self._at(bell) if bell else (wide - 55, 145)))
        close = next((n for n in self._nodes() or [] if n["id"] == "iv_close"), None)
        if close:  # a sheet asking to turn on notices: closed, not agreed to
            self._tap(*self._at(close), wait=1.5)

    def _list(self, page: str, mine: bool = False) -> list[str]:
        """The items of one page of messages, as words."""
        from .phone import PhoneError

        if MESSAGES not in self._focus():
            self._messages()
        entry = next((n for n in self._nodes() or [] if n["text"] == page), None)
        if entry is None:
            raise PhoneError("消息页没认出来，可能改版了；用 look 自己看")
        self._tap(*self._at(entry))
        if mine:
            tab = next((n for n in self._nodes() or [] if n["desc"] == "我评论的"), None)
            if tab:
                self._tap(*self._at(tab))
        nodes = self._nodes() or []
        self.p.shell("input keyevent KEYCODE_BACK")
        self.p.sleep(1.5)
        items = []
        for n in nodes:
            words = n["desc"] or n["text"]
            if words and words not in NOT_ITEMS and len(words) > 3:
                items.append(words)
        return items

    def inbox(self) -> str:
        """What came back since she last looked: replies, likes, mentions. Each one once, and each one heard."""
        self.p.take()
        seen = set(self._kept("inbox_seen.json", []))
        new = []
        for page in INBOX_PAGES:
            for item in self._list(page):
                entry = self.entry(item)
                key = hashlib.sha1(f"{page}|{item}".encode()).hexdigest()[:16]
                if entry and key not in seen:
                    seen.add(key)
                    new.append((page, item, entry))
        self._keep("inbox_seen.json", sorted(seen)[-SEEN_KEPT:])
        self.p.logged("hb_inbox", "", got=f"{len(new)} 条新的")
        if not new:
            return "消息里没有新的回复、点赞或 @。没人理也正常。"
        for _, item, (who, kind, words) in new:
            whose = self.p.whose(item)
            if whose and not whose.startswith("("):  # the home looking for them is no member to remember it
                self.p._echo("heard", who=whose, from_who=who, what=f"{kind}：{words}" if kind else words)
        shown = [f"- {who}（{kind or page}）：{words}" for page, _, (who, kind, words) in new]
        return "\n".join(["[小黑盒新消息]（已经记下，会变成你的记忆；想回就打开那条去回）", *shown])

    @staticmethod
    def entry(item: str) -> tuple[str, str, str] | None:
        """(who, what kind, the words) of a message; None for what is no message (the post it was under)."""
        lines = [x.strip() for x in item.splitlines() if x.strip()]
        if len(lines) < 3 or "·" not in lines[1]:
            return None
        return lines[0][:60], lines[1].split("·", 1)[1][:20], lines[2][:300]

    # ---- notes beside the tablet ----

    def _keep(self, name: str, value) -> None:
        with contextlib.suppress(OSError, ValueError):  # a note that can't be kept never stops her
            self.p._beside(name).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def _kept(self, name: str, default):
        try:
            return json.loads(self.p._beside(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default

"""小黑盒 recipes on a pretend app: the feed, a post, a comment that is checked to have gone out, and what came back
(phone_xhh.py)."""

import asyncio
import base64
import io
import json

import pytest
from PIL import Image, ImageDraw

from nookling.mcp_servers.phone import NOT_READABLE, Phone, PhoneError, create_server
from nookling.mcp_servers.phone_xhh import SHARE, Xhh


def node(id_="", text="", desc="", box=(0, 0, 10, 10), goes=None):
    return {"id": id_, "text": text, "desc": desc, "box": box, "goes": goes}


def card(y, title, author, excerpt):
    return [
        node("epoxy_model_group_child_container", box=(0, y, 1600, y + 700), goes="post"),
        node("bbs_name", author, box=(91, y + 20, 255, y + 60)),
        node("tv_title", title, box=(30, y + 90, 1570, y + 150), goes="post"),
        node("tv_content", excerpt, box=(30, y + 160, 1570, y + 260)),
    ]


class App:
    """小黑盒 as adb sees it: pages, what a tap on each thing opens, back, and what was sent."""

    def __init__(self, popup=True, moving=()):
        self.page, self.stack, self.sent, self.commands = "popup" if popup else "home", [], [], []
        self.moving = set(moving)  # pages that never stop moving: no screen to read
        self.clip = self.copied = ""
        self.pages = {
            "popup": (
                "MainActivity",
                [
                    node("tv_confirm", "去做任务", box=(441, 1402, 1159, 1502), goes="tasks"),
                    node("iv_close", box=(1500, 1000, 1580, 1080), goes="home"),
                ],
            ),
            "home": (
                "MainActivity",
                [
                    node("tl_home", box=(8, 80, 288, 190)),
                    node("tv_tab_name", "关注", box=(33, 122, 113, 175)),
                    node("iv_home_msg", box=(1500, 100, 1590, 190), goes="messages"),
                    *card(200, "我家金鱼只活了四天", "小鱼干", "她只活了四天"),
                    *card(1000, "某款新游戏的差评盘点", "路人甲", ""),
                ],
            ),
            "post": (
                "PicturePostPageActivityV2",
                [
                    node("tv_title", "我家金鱼只活了四天", box=(30, 300, 1570, 360)),
                    node("", "评论", box=(850, 100, 930, 170), goes="post_comments"),
                    node("tv_comment", "为什么现在还给我推荐", box=(140, 1447, 1570, 1502)),
                    node("et_editor", "来说点什么吧!", box=(30, 2417, 1255, 2507), goes="editor"),
                ],
            ),
            "post_comments": (
                "PicturePostPageActivityV2",
                [
                    node("", "评论", box=(850, 100, 930, 170)),
                    node("", "可不可以加MOD，我要把角色换成我最喜欢的战队选手", box=(140, 600, 1570, 660)),
                    node("et_editor", "来说点什么吧!", box=(30, 2417, 1255, 2507), goes="editor"),
                ],
            ),
            "editor": ("PicturePostPageActivityV2", [node("", "发送", box=(1430, 1504, 1549, 1578), goes="sent")]),
            "messages": (
                "MessageAndFriendsActivity",
                [
                    node("tv_name", "所有评论", box=(134, 371, 266, 416), goes="comments"),
                    node("tv_name", "赞和收藏", box=(534, 371, 666, 416), goes="likes"),
                    node("tv_name", "@我的", box=(1353, 371, 1447, 416), goes="at"),
                ],
            ),
            "comments": (
                "BaseFlutterActivity",
                [
                    node(desc="评论我的", box=(500, 83, 800, 188)),
                    node(desc="我评论的", box=(800, 83, 1100, 188), goes="mine"),
                ],
            ),
            "likes": ("BaseFlutterActivity", [node(desc="暂无内容", box=(0, 190, 1600, 2560))]),
            "at": ("BaseFlutterActivity", [node(desc="暂无内容", box=(0, 190, 1600, 2560))]),
            "mine": ("BaseFlutterActivity", []),
        }
        self.replies = []

    def nodes(self):
        if self.page == "mine":
            return [
                node(desc=f"我\n{s}\n刚刚", box=(0, 300 + 200 * i, 1600, 480 + 200 * i))
                for i, s in enumerate(self.sent)
            ]
        if self.page == "comments":
            replies = [node(desc=r, box=(0, 300 + 200 * i, 1600, 480 + 200 * i)) for i, r in enumerate(self.replies)]
            return [*self.pages["comments"][1], *replies]
        return self.pages[self.page][1]

    def xml(self):
        def one(n):
            x1, y1, x2, y2 = n["box"]
            desc = n["desc"].replace(chr(10), "&#10;")  # as the device writes it
            return (
                f'<node resource-id="com.max.xiaoheihe:id/{n["id"]}" text="{n["text"]}" content-desc="{desc}" '
                f'bounds="[{x1},{y1}][{x2},{y2}]"/>'
            )

        return "<?xml version='1.0' ?><hierarchy>" + "".join(one(n) for n in self.nodes()) + "</hierarchy>"

    def go(self, page):
        self.stack.append(self.page)
        self.page = page

    def __call__(self, args, timeout=30):
        if args == ["devices"]:
            return b"List of devices attached\nABC123\tdevice\n"
        command = args[-1]
        self.commands.append(command)
        if command.startswith("uiautomator dump"):
            return b"ERROR: could not get idle state." if self.page in self.moving else self.xml().encode()
        if command == "wm size":
            return b"Physical size: 1600x2560\n"
        if command == "screencap -p":
            out = io.BytesIO()
            Image.new("RGB", (1600, 2560), "white").save(out, "PNG")
            return out.getvalue()
        if "mCurrentFocus" in command:  # the tablet names the home page first, whatever is in front
            return b"mCurrentFocus=Window{1 u0 com.max.xiaoheihe/x.MainActivity}"
        if "mResumedActivity" in command:
            page = self.pages[self.page][0]
            return f"mResumedActivity: ActivityRecord{{1 u0 com.max.xiaoheihe/x.{page} t3}}".encode()
        if command.startswith("CLASSPATH="):  # what is put on the clipboard
            self.copied = base64.b64decode(command.split()[-1]).decode()
            return b"ok\n"
        for part in command.split(";"):
            part = part.strip()
            if "--activity-clear-task" in part:
                self.page, self.stack = ("popup" if self.page == "popup" else "home"), []
            elif part.startswith("am start") and "VIEW" in part:
                self.go("post")
            elif part.startswith("input tap"):
                x, y = (int(v) for v in part.split()[2:4])
                hit = [
                    n
                    for n in self.nodes()
                    if n["goes"] and n["box"][0] <= x <= n["box"][2] and n["box"][1] <= y <= n["box"][3]
                ]
                if hit and hit[-1]["goes"] == "sent":
                    self.sent.append(self.clip)
                    self.page = "post"
                elif hit:
                    self.go(hit[-1]["goes"])
            elif part == "input keyevent 279" and self.page == "editor":
                self.clip = self.copied
            elif part == "input keyevent KEYCODE_BACK" and self.stack:
                self.page = self.stack.pop()
        return b""


def tablet(tmp_path, app, member="m-a"):
    return Phone(run=app, sleep=lambda _: None, lease=str(tmp_path / "lease.json"), member=member)


def test_the_feed_comes_back_in_one_go_and_a_sheet_over_it_is_closed_not_agreed_to(tmp_path):
    app = App(popup=True)
    got = Xhh(tablet(tmp_path, app)).feed(count=2)
    assert "1. 我家金鱼只活了四天（小鱼干）：她只活了四天" in got and "2. 某款新游戏的差评盘点（路人甲）" in got
    assert app.stack == [] or "tasks" not in app.stack  # 去做任务 was never pressed
    assert json.loads((tmp_path / "feed.json").read_text(encoding="utf-8"))[0]["title"] == "我家金鱼只活了四天"


def test_a_post_is_opened_by_its_number_and_read_as_text(tmp_path):
    app = App(popup=False)
    xhh = Xhh(tablet(tmp_path, app))
    xhh.feed(count=2)
    got = xhh.open("1")
    assert "为什么现在还给我推荐" in got[0]
    assert app.page == "post_comments" and "saying" in got[1] and "最喜欢的战队选手" in got[2]  # and its comments
    with pytest.raises(PhoneError, match="没有这个编号"):
        xhh.open("9")


def test_a_post_that_never_stops_moving_comes_back_as_pictures_and_a_link_opens_it_directly(tmp_path):
    app = App(popup=False, moving={"post", "post_comments"})
    got = Xhh(tablet(tmp_path, app)).open("https://api.xiaoheihe.cn/v3/bbs/app/api/web/share?link_id=759e72bf7f1b")
    assert any(SHARE.format("759e72bf7f1b") in c for c in app.commands)
    assert "读不出文字" in got[0] and all(not isinstance(x, str) for x in got[1:4])  # three pictures of the post
    assert "读不出字" in got[4] and len(got) == 7 and app.page == "post_comments"  # then two of its comments


def test_a_comment_goes_out_is_checked_and_written_down(tmp_path):
    app = App(popup=False)
    phone = tablet(tmp_path, app)
    xhh = Xhh(phone)
    with pytest.raises(PhoneError, match="先用 hb_open"):
        xhh.comment("好可惜")
    xhh.feed(count=1)
    xhh.open("1")
    said = xhh.comment("好可惜，四天也是一辈子 ——Claude")
    assert app.sent == ["好可惜，四天也是一辈子 ——Claude"]
    assert said.startswith("发出去了")
    posted = [json.loads(x) for x in (tmp_path / "posted.jsonl").read_text(encoding="utf-8").splitlines()]
    assert posted[0]["where"] == "小黑盒「我家金鱼只活了四天」下面" and posted[0]["who"] == "m-a"
    assert '"kind": "posted"' in (tmp_path / "echoes.jsonl").read_text(encoding="utf-8")


def test_a_comment_that_cannot_be_seen_to_have_gone_out_is_not_written_down(tmp_path):
    app = App(popup=False)
    xhh = Xhh(tablet(tmp_path, app))
    xhh.feed(count=1)
    xhh.open("1")
    app.pages["editor"] = ("PicturePostPageActivityV2", [])  # no 发送 to read, and a blank picture
    with pytest.raises(PhoneError, match="找不到发送键"):
        xhh.comment("好可惜")
    assert not (tmp_path / "posted.jsonl").exists()


def test_the_send_button_is_found_in_a_picture_when_the_page_cannot_be_read():
    shot = Image.new("RGB", (1600, 2560), "white")
    draw = ImageDraw.Draw(shot)
    draw.rectangle((1432, 1196, 1569, 1255), fill=(20, 20, 20))  # something dark in the dimmed page
    draw.rectangle((1430, 1504, 1549, 1578), fill=(30, 30, 30))  # 发送, just above the keyboard
    out = io.BytesIO()
    shot.save(out, "PNG")

    def run(args, timeout=30):
        return b"List of devices attached\nABC123\tdevice\n" if args == ["devices"] else out.getvalue()

    assert Xhh(Phone(run=run, sleep=lambda _: None))._dark_button() == (1489, 1541)


def test_what_came_back_is_told_once_and_heard_by_whoever_it_answers(tmp_path):
    app = App(popup=False)
    a, b = tablet(tmp_path, app, "m-a"), tablet(tmp_path, app, "m-b")
    a.i_posted("小黑盒「金鱼」下面", "好可惜")
    b.i_posted("小黑盒「新游戏」下面", "差评都在说手感")
    app.replies = ["路过的人\n5分钟前·回复内容\n是啊\n玩家12345678: 好可惜", "我家金鱼只活了四天"]
    home = tablet(tmp_path, app, "(家里)")
    got = Xhh(home).inbox()
    assert "- 路过的人（回复内容）：是啊" in got and "金鱼只活了" not in got  # the post it was under is no message
    heard = [json.loads(x) for x in (tmp_path / "echoes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(e["kind"], e["who"], e["from_who"]) for e in heard if e["kind"] == "heard"] == [
        ("heard", "m-a", "路过的人")
    ]
    assert Xhh(home).inbox().startswith("消息里没有新的")  # once


def test_the_recipes_are_tools_on_the_tablet(tmp_path):
    async def names():
        return [t.name for t in await create_server(tablet(tmp_path, App())).list_tools()]

    assert {"hb_feed", "hb_open", "hb_comment", "hb_inbox", "saying"} <= set(asyncio.run(names()))
    assert NOT_READABLE

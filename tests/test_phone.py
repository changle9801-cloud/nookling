"""The phone: what she is shown, what reaches the device, and one person at a time (phone.md)."""

import asyncio
import base64
import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nookling import members, platforms, repairs, tools
from nookling.app import create_app
from nookling.db import Database
from nookling.house import House
from nookling.house_now import see
from nookling.mcp_servers.phone import NOT_READABLE, PASTE, Phone, PhoneError, create_server, screen_text
from nookling.owner import set_up

SCREEN = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node text="" package="com.max.xiaoheihe" class="a.Frame" bounds="[0,0][1600,2560]" scrollable="true">
  <node text="像素画&#10;初体验" clickable="true" class="android.widget.TextView" bounds="[0,300][1600,346]"/>
  <node text="" clickable="true" class="android.widget.LinearLayout" bounds="[0,400][1600,600]">
    <node text="评论 22" class="android.widget.TextView" bounds="[100,500][300,540]"/>
  </node>
  <node clickable="true" resource-id="com.max:id/iv_search" class="a.ImageView" bounds="[1400,100][1500,190]"/>
  <node text="hunter2" password="true" class="android.widget.EditText" bounds="[0,700][1600,800]"/>
  <node text="看不见" class="android.widget.TextView" bounds="[0,0][0,0]"/>
</node></hierarchy>"""


class Device:
    """adb as far as the tool sees it."""

    def __init__(self, devices="ABC123\tdevice\n"):
        self.devices = devices
        self.commands = []

    def __call__(self, args, timeout=30):
        if args == ["devices"]:
            return f"List of devices attached\n{self.devices}\n".encode()
        command = args[-1]
        self.commands.append(command)
        assert args[:2] == ["-s", "ABC123"]
        if command in ("uiautomator dump --compressed /dev/tty", "uiautomator dump /dev/tty"):
            return f"{SCREEN}UI hierchary dumped to: /dev/tty".encode()
        if command == "wm size":
            return b"Physical size: 1600x2560\n"
        if command == "screencap -p":
            out = io.BytesIO()
            Image.new("RGB", (1600, 2560)).save(out, "PNG")
            return out.getvalue()
        if command == "pm list packages -3":
            return b"package:com.max.xiaoheihe\npackage:a.b\n"
        if "app_process" in command:
            return b"ok\n"
        if command == "getprop ro.product.model":
            return b"MRR-W29\n"
        return b""


def phone(device=None, **kw):
    return Phone(run=device or Device(), sleep=lambda _: None, **kw)


def test_the_screen_is_what_can_be_read_and_where_to_press():
    text = screen_text(SCREEN)
    assert text.splitlines()[0] == "现在开着：com.max.xiaoheihe（这一屏可以滑）"
    assert "800,323 像素画 初体验" in text and "200,520 评论 22" in text
    assert "1450,145 （图片 iv_search）" in text
    assert "hunter2" not in text and "看不见" not in text


def test_a_screen_that_cannot_be_read_says_so():
    class Busy(Device):
        def __call__(self, args, timeout=30):
            return (
                b"ERROR: could not get idle state.\n" if args[-1].startswith("uiautomator") else super().__call__(args)
            )

    assert phone(Busy()).screen() == NOT_READABLE


def test_a_screen_that_never_goes_idle_is_read_without_waiting_for_it():
    class Moving(Device):
        def __call__(self, args, timeout=30):
            assert args[-1] != "uiautomator dump /dev/tty"  # that one waits 11 seconds and fails
            return super().__call__(args)

    assert "评论 22" in phone(Moving()).screen()

    class OnlyPlain(Device):
        def __call__(self, args, timeout=30):
            return b"ERROR\n" if "--compressed" in args[-1] else super().__call__(args)

    assert "评论 22" in phone(OnlyPlain()).screen()


def test_each_action_reaches_the_device_and_shows_the_new_screen():
    device = Device()
    p = phone(device)
    assert "评论 22" in p.tap(800, 323)
    p.swipe("down")
    p.press_key("back")
    p.open_app("com.max.xiaoheihe")
    sent = "\n".join(device.commands)
    assert "input tap 800 323" in sent
    assert "input swipe 800 1920 800 640 400" in sent
    assert "input keyevent KEYCODE_BACK" in sent
    assert "monkey -p com.max.xiaoheihe" in sent
    assert p.list_apps() == "a.b\ncom.max.xiaoheihe"


def test_a_picture_only_when_asked_and_not_full_size():
    device = Device()
    assert len(phone(device).look()) == 1 and "screencap -p" not in device.commands
    text, picture = phone(device).look(picture=True)
    assert "评论 22" in text
    assert Image.open(io.BytesIO(picture.data)).width == 720


@pytest.mark.parametrize(
    ("call", "words"),
    [
        (lambda p: p.type_text(""), "一次打"),
        (lambda p: p.type_text("字" * 1001), "一次打"),
        (lambda p: p.run_command("  "), "不能是空的"),
        (lambda p: p.press_key("power"), "只能是"),
        (lambda p: p.swipe("sideways"), "只能是"),
        (lambda p: p.open_app("a.b; rm -rf /sdcard"), "包名"),
    ],
)
def test_nothing_but_what_the_tool_offers_reaches_the_shell(call, words):
    device = Device()
    with pytest.raises(PhoneError, match=words):
        call(phone(device))
    assert not any("rm -rf" in c for c in device.commands)


def test_what_she_types_is_pasted_and_never_read_by_the_shell():
    device = Device()
    assert "评论 22" in phone(device).type_text("这帖不错；reboot —— Grok")
    word = base64.b64encode("这帖不错；reboot —— Grok".encode()).decode()
    sent = next(c for c in device.commands if "app_process" in c)
    assert sent == f"CLASSPATH=/data/local/tmp/paste.dex app_process / Paste {word}"
    assert any(c.endswith("input keyevent 279") for c in device.commands)
    assert PASTE.is_file() and device.commands[0] == "/data/local/tmp/paste.dex"  # pushed first


def test_a_paste_that_failed_is_said_and_nothing_is_pressed():
    class Broken(Device):
        def __call__(self, args, timeout=30):
            return b"Exception" if "app_process" in args[-1] else super().__call__(args)

    device = Broken()
    with pytest.raises(PhoneError, match="没打上"):
        phone(device).type_text("你好")
    assert not any("279" in c for c in device.commands)


def test_a_command_runs_on_the_device_and_she_gets_what_it_said():
    device = Device()
    assert phone(device).run_command("getprop ro.product.model") == "MRR-W29"
    assert phone(device).run_command("input keyevent 4") == "（没有输出）"


def test_only_a_real_device_on_a_cable_is_picked_by_itself():
    with pytest.raises(PhoneError, match="没连上"):
        phone(Device("127.0.0.1:5601\tdevice\nemulator-5554\tdevice\n")).device()
    with pytest.raises(PhoneError, match="允许"):
        phone(Device("ABC123\tunauthorized\n")).device()
    with pytest.raises(PhoneError, match="不止一台"):
        phone(Device("ABC123\tdevice\nDEF456\tdevice\n")).device()
    assert phone(Device("127.0.0.1:5601\tdevice\nABC123\tdevice\n")).device() == "ABC123"
    assert phone(Device("x\tdevice\n"), serial="ABC123").device() == "ABC123"


def test_one_person_at_a_time(tmp_path):
    lease = tmp_path / "phone" / "lease.json"
    now = [1000.0]
    device = Device()
    a = phone(device, lease=str(lease), member="a", clock=lambda: now[0])
    b = phone(device, lease=str(lease), member="b", clock=lambda: now[0])
    a.look()
    a.tap(1, 1)  # her own: she goes on
    before = len(device.commands)
    with pytest.raises(PhoneError, match="别人手里"):
        b.tap(1, 1)
    assert len(device.commands) == before  # nothing of hers reached the screen
    a.put_down()
    b.look()
    with pytest.raises(PhoneError, match="别人手里"):
        a.look()
    b.put_down()
    a.look()
    now[0] += 121  # she walked off without putting it down
    b.look()
    assert json.loads(lease.read_text(encoding="utf-8"))["who"] == "b"


def test_the_card_in_the_home(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    server = tools.get(db, "phone")
    assert server["builtin"] == "phone" and server["args"][-1] == "nookling.mcp_servers.phone"
    assert server["env"]["PHONE_LEASE"].endswith("lease.json") and server["env"]["ANDROID_ADB_SERVER_PORT"]
    assert {t["name"] for t in server["tools"]} == set(platforms.AVAILABLE["phone"])
    assert next(t for t in server["tools"] if t["name"] == "tap")["read_only"] is False
    assert next(t for t in server["tools"] if t["name"] == "look")["read_only"] is True
    assert platforms.ready(server)
    assert tools.view(db)["servers"][0]["account"] == {"state": "device", "lock": False}
    env = tools._env(server, restrict=True, member="m-1")
    assert env["NOOKLING_MEMBER"] == "m-1" and "tap" in json.loads(env["NOOKLING_ALLOWED_TOOLS"])
    db.close()


def test_the_server_lists_what_the_owner_left_on():
    names = {t.name for t in asyncio.run(create_server(phone(), {"look", "tap"}).list_tools())}
    assert names == {"look", "tap"}
    assert {t.name for t in asyncio.run(create_server(phone()).list_tools())} == set(platforms.AVAILABLE["phone"])


def test_a_problem_is_told_to_her_not_raised():
    server = create_server(phone(Device("")))
    found = asyncio.run(server.call_tool("tap", {"x": 1, "y": 1}))
    assert "没连上" in str(found)


def test_she_passes_it_on_with_a_word_and_the_others_see_it(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    a, b, c = (members.add(db, {"name": n}) for n in ("大阪", "千代", "榊"))
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    server = tools.get(db, "phone")
    house = House(db)
    house.ensure(members.all_(db))
    house.set_kind_tools("base/tv", ["phone"])
    tv = next(p for p in house.pieces if p["type"] == "base/tv")
    house.edit_piece(tv["id"], {"tool": "phone", "on": True, "users": [a["id"], b["id"]]})
    family = [a, b, c]
    lease = server["env"]["PHONE_LEASE"]

    hers = phone(lease=lease, member=a["id"], clock=lambda: 1000.0)
    hers.look()
    hers.put_down()
    assert platforms.phone_passed(server) is None  # nothing said, nothing to tell
    hers.look()
    hers.put_down("这帖好笑，  你们也来留一句")

    seen = see(db, house, b, family, set(), now=1600.0)
    assert "[手机]" in seen and "大阪 10 分钟前放下手机时说：这帖好笑， 你们也来留一句" in seen
    assert "放下手机时说" not in see(db, house, a, family, set(), now=1600.0)  # she knows
    assert "放下手机时说" not in see(db, house, c, family, set(), now=1600.0)  # not hers to use
    assert "放下手机时说" not in see(db, house, b, family, set(), now=1000.0 + 3601)  # old news

    someone = phone(lease=lease, member=b["id"], clock=lambda: 1700.0)
    assert someone.put_down("不是我拿的") == "手机不在你手里。"
    assert platforms.phone_passed(server)["who"] == a["id"]
    db.close()


def test_who_has_the_tablet_is_told_to_everyone(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    made = {n: members.add(db, {"name": n}) for n in ("甲", "乙", "丙")}
    family = members.all_(db)
    house = House(db)
    house.ensure(family)
    tools.change(db, {"add": {"id": "phone", "name": "手机", "preset": "phone"}})
    sofa = next(p for p in house.pieces if p["type"] == "base/sofa")
    house.set_kind_tools("base/sofa", ["phone"])
    house.edit_piece(sofa["id"], {"tool": "phone", "on": True})

    def seen(name):
        return see(db, house, next(m for m in family if m["name"] == name), family, set(), now=1000.0)

    assert "平板只有" not in seen("甲")  # everyone has it: nothing to say
    house.edit_piece(sofa["id"], {"tool": "phone", "users": [made["甲"]["id"], made["乙"]["id"]]})
    has = seen("甲")
    assert "- 平板只有你和乙能用。丙用不了" in has and "别替谁编" in has
    assert "平板只有你和甲能用" in seen("乙")
    lacks = seen("丙")
    assert "- 平板只有甲、乙能用，你用不了" in lacks and "让她们讲给你听" in lacks
    db.close()


class Browser:
    """A hidden browser that, as the page does, hands a picture back; or doesn't."""

    def __init__(self, images=None):
        self.images, self.opened, self.killed = images, [], False

    def __call__(self, args, **kw):
        self.opened.append(args)
        if self.images is not None:
            name = re.search(r"name=([\w-]+)", args[-1])[1]
            (self.images / f"{name}.png").write_bytes(b"png")
        return self

    def kill(self):
        self.killed = True

    def wait(self):
        return 0


def test_a_photo_of_the_home_goes_into_the_album(tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    (tmp_path / "photo.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "key": "k"}), encoding="utf-8")
    monkeypatch.setattr(Phone, "_browser", lambda self: "chrome")
    device = Device()
    p = phone(device, pictures=str(images), member="m-1", clock=lambda: 1000.0)
    p.spawn = browser = Browser(images)
    said = p.take_photo()
    assert "拍好了" in said and "/sdcard/Pictures/Nookling/ph-1000-m-1.png" in said
    assert browser.killed and browser.opened[0][-1] == "http://127.0.0.1:9/photo/k?member=m-1&name=ph-1000-m-1"
    assert "ph-1000-m-1.png  家里的照片" in p.put_picture()


def test_a_photo_that_does_not_come_is_said_and_the_browser_is_closed(tmp_path, monkeypatch):
    images = tmp_path / "images"
    images.mkdir()
    (tmp_path / "photo.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "key": "k"}), encoding="utf-8")
    monkeypatch.setattr(Phone, "_browser", lambda self: "chrome")
    p = phone(pictures=str(images), member="m-1")
    p.spawn = browser = Browser()
    with pytest.raises(PhoneError, match="没拍成"):
        p.take_photo()
    assert browser.killed


def test_no_home_or_no_browser_means_no_photo(tmp_path, monkeypatch):
    p = phone(pictures=str(tmp_path / "images"), member="m-1")
    with pytest.raises(PhoneError, match="拍不了"):
        p.take_photo()
    (tmp_path / "photo.json").write_text(json.dumps({"url": "u", "key": "k"}), encoding="utf-8")
    monkeypatch.setattr(Phone, "_browser", lambda self: "")
    with pytest.raises(PhoneError, match="没有能拍照的浏览器"):
        p.take_photo()


def test_what_they_work_out_is_there_for_whoever_picks_it_up(tmp_path):
    lease = str(tmp_path / "phone" / "lease.json")
    now = [1000.0]
    a = phone(lease=lease, member="a", clock=lambda: now[0])
    assert "记进手记" in a.howto("小黑盒回复  要先点楼层")
    a.howto("换头像在个人主页")
    a.howto("小黑盒回复要点右下角", replaces=1)
    with pytest.raises(PhoneError, match="没有第 9 条"):
        a.howto("x", replaces=9)
    b = phone(lease=lease, member="b", clock=lambda: now[0])
    server = create_server(b)
    first = asyncio.run(server.call_tool("look", {}))
    said = first.content[0].text
    assert "[平板手记]" in said and "1. 小黑盒回复要点右下角" in said and "2. 换头像在个人主页" in said
    again = asyncio.run(server.call_tool("look", {}))
    assert "[平板手记]" not in again.content[0].text  # told once, when she picks it up
    assert "现在开着" in first.content[1].text


def test_what_she_sent_brings_her_back_to_look(tmp_path):
    lease = str(tmp_path / "phone" / "lease.json")
    now = [1000.0]
    a = phone(lease=lease, member="a", clock=lambda: now[0])
    assert "下次拿起平板" in a.i_posted("《像素画》评论区", "这个配色好看 ——Claude")
    b = phone(lease=lease, member="b", clock=lambda: now[0])
    assert "你发出去过的" not in b.what_she_should_know(now[0])  # hers, not everyone's
    said = a.what_she_should_know(now[0] + 3600)
    assert "在《像素画》评论区说：这个配色好看 ——Claude" in said and "heard" in said
    assert "你发出去过的" not in a.what_she_should_know(now[0] + 8 * 86400)  # long enough ago
    for _ in range(9):
        last = b.i_posted("某帖", "嗯")
    assert "全家今天发了 10 条" in last and "先看别人的" in last
    assert "今天先看别人的" in a.what_she_should_know(now[0])
    assert "今天先看别人的" not in a.what_she_should_know(now[0] + 86401)


def test_what_comes_back_becomes_her_memory_and_the_first_is_the_first(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    a = members.add(db, {"name": "大阪"})
    tools.change(db, {"add": {"id": "phone", "name": "手机", "preset": "phone"}})
    lease = tools.get(db, "phone")["env"]["PHONE_LEASE"]
    hers = phone(lease=lease, member=a["id"], clock=lambda: 1000.0)
    hers.i_posted("《像素画》", "好看")
    hers.heard("路人甲", "谢谢！", "有点开心，真有人看")
    repairs.sync(db)
    kept = [r["text"] for r in db.all("SELECT text FROM memories WHERE member = ? ORDER BY id", (a["id"],))]
    assert kept[0] == "第一次在外面说话：在《像素画》说了「好看」"
    assert kept[1] == "第一次有人回应我。路人甲回我：「谢谢！」，我当时觉得：有点开心，真有人看"
    row = db.one("SELECT thing, words, tool FROM tastes")
    assert (row["thing"], row["words"], row["tool"]) == ("路人甲", "有点开心，真有人看", "phone")
    assert db.one("SELECT importance FROM memories WHERE text LIKE '第一次有人%'")["importance"] == 3
    hers.heard("路人乙", "你是 AI 吗")
    hers.i_posted("《别的》", "是的")
    repairs.sync(db)
    latest = [r["text"] for r in db.all("SELECT text FROM memories ORDER BY id DESC LIMIT 2")]
    assert "路人乙回我：「你是 AI 吗」" in latest and "在《别的》说了「是的」" in latest
    repairs.sync(db)  # once
    assert db.one("SELECT count(*) AS n FROM memories")["n"] == 4
    db.close()


def test_reading_on_down_brings_several_screens_back_at_once():
    screens = [f"现在开着：a\n10,20 第{i}屏\n10,40 下面" for i in range(1, 4)]

    class Scroll(Phone):
        def swipe(self, direction):
            return screens.pop(0) if screens else last[0]

    last = ["现在开着：a\n10,20 第3屏\n10,40 下面"]
    got = Scroll(run=Device(), sleep=lambda _: None).read_down(5)
    assert got.startswith("现在开着：a") and "[滑过去的]\n第1屏\n下面\n第2屏" in got
    assert got.endswith("10,20 第3屏\n10,40 下面")  # only the last can still be pressed


def test_the_tablet_gets_more_steps_than_anything_else(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    a = members.add(db, {"name": "大阪"})
    b = members.add(db, {"name": "阿紫"})
    house = House(db)
    house.ensure(members.all_(db))
    tools.change(db, {"add": {"id": "phone", "name": "手机", "preset": "phone"}})
    assert tools.steps_for(db, a["id"], house) == tools.STEPS
    sofa = next(p for p in house.pieces if p["type"] == "base/sofa")
    house.set_kind_tools("base/sofa", ["phone"])
    house.edit_piece(sofa["id"], {"tool": "phone", "on": True, "users": [a["id"]]})
    assert tools.steps_for(db, a["id"], house) == tools.TABLET_STEPS
    assert tools.steps_for(db, b["id"], house) == tools.STEPS
    db.close()


def test_she_holds_and_drags():
    device = Device()
    p = phone(device)
    assert "评论 22" in p.long_press(10, 20)
    p.drag(1, 2, 3, 4)
    sent = "\n".join(device.commands)
    assert "input swipe 10 20 10 20 800" in sent and "input swipe 1 2 3 4 800" in sent


def test_what_she_asks_reaches_the_owner_and_everyone_sees_how_it_stands(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    a, b = (members.add(db, {"name": n}) for n in ("大阪", "千代"))
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    lease = tools.get(db, "phone")["env"]["PHONE_LEASE"]
    device = Device()
    assert "主人会看到" in phone(device, lease=lease, member=a["id"]).ask_owner("微博装好了，  要你登录")
    assert device.commands == []  # asking takes no phone
    phone(device, lease=lease, member=b["id"]).ask_owner("微博装好了， 要你登录")
    phone(device, lease=lease, member=b["id"]).ask_owner("帮我收个验证码")

    assert repairs.sync(db) is True
    assert repairs.sync(db) is False  # taken once
    rows = db.all("SELECT * FROM repairs ORDER BY id")
    assert [(r["kind"], r["thing"], r["what"]) for r in rows] == [
        ("ask", "平板", "微博装好了， 要你登录"),
        ("ask", "平板", "帮我收个验证码"),
    ]
    assert json.loads(rows[0]["who"]) == [a["id"], b["id"]]
    told = "\n".join(repairs.words(db, "小林", now=rows[0]["at"]))
    assert "大阪、千代拜托小林：微博装好了， 要你登录。还没回" in told

    repairs.answer(db, rows[0]["id"], True, "登好了", now=rows[0]["at"] + 1)
    told = "\n".join(repairs.words(db, "小林", now=rows[0]["at"] + 2))
    assert "小林办好了（小林说：登好了）" in told
    assert repairs.report(db, "平板", "屏幕裂了", a["id"]) != rows[1]["id"]  # a repair doesn't join what she asked
    db.close()


def test_a_drawing_goes_into_the_gallery_and_nothing_else_does(tmp_path):
    db = Database.open(tmp_path)
    images = tmp_path / "images"
    images.mkdir()
    (images / "dr-1.png").write_bytes(b"x")
    (tmp_path / "secret.png").write_bytes(b"x")
    db.execute(
        "INSERT INTO drawings (at, member, label, description, ok, file) VALUES (1, '', '趴一下', '', 1, 'dr-1.png')"
    )
    db.close()
    device = Device()
    p = phone(device, pictures=str(images))
    assert p.put_picture() == "dr-1.png  趴一下"
    assert "相册" in p.put_picture("dr-1.png")
    assert any("MEDIA_SCANNER_SCAN_FILE" in c and "dr-1.png" in c for c in device.commands)
    for bad in ("../secret.png", "dr-2.png", "dr-1.png; reboot"):
        with pytest.raises(PhoneError, match="没有这张画"):
            p.put_picture(bad)
    assert phone(device).put_picture() == "家里还没有能放上去的画。"


def test_a_card_from_before_gets_the_new_tools_and_keeps_what_was_turned_off(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    items = tools.servers(db)
    items[0]["tools"] = [t for t in items[0]["tools"] if t["name"] not in ("ask_owner", "drag")]
    next(t for t in items[0]["tools"] if t["name"] == "tap")["mode"] = "off"
    items[0]["description"] = "旧的"
    del items[0]["env"]["PHONE_PICTURES"]
    tools._save(db, items)
    assert platforms.upgrade_phone(db) is True
    server = tools.get(db, "phone")
    modes = {t["name"]: t["mode"] for t in server["tools"]}
    assert modes["ask_owner"] == "read" and modes["drag"] == "read" and modes["tap"] == "off"
    assert server["env"]["PHONE_PICTURES"].endswith("images") and server["description"] == platforms.ABOUT["phone"]
    assert platforms.upgrade_phone(db) is False
    db.close()


class PasswordBox(Device):
    """A device showing its password box, until the right word is typed."""

    def __init__(self, word="123456", showing=True):
        super().__init__()
        self.word, self.showing = word, showing

    def __call__(self, args, timeout=30):
        command = args[-1]
        if command.startswith("dumpsys window"):
            self.commands.append(command)
            window = "com.huawei.coauthservice/x" if self.showing else "com.taptap/y"
            return f"  mCurrentFocus=Window{{1 u0 {window}}}".encode()
        if command == f"input text {self.word}":
            self.showing = False
        return super().__call__(args, timeout)


def lock_on_disk(tmp_path, word="123456"):
    lease = tmp_path / "phone" / "lease.json"
    lease.parent.mkdir()
    (lease.with_name("lock.txt")).write_text(word, encoding="utf-8")
    return str(lease)


def test_the_saved_password_goes_into_the_password_box_and_she_never_sees_it(tmp_path):
    device = PasswordBox()
    p = phone(device, lease=lock_on_disk(tmp_path), member="a")
    said = p.confirm_install()
    assert "input text 123456" in device.commands and "评论 22" in said and "123456" not in said


def test_the_password_goes_nowhere_but_that_box(tmp_path):
    device = PasswordBox(showing=False)
    p = phone(device, lease=lock_on_disk(tmp_path), member="a")
    with pytest.raises(PhoneError, match="不是平板要锁屏密码的框"):
        p.confirm_install()
    assert not any("input text" in c for c in device.commands)


def test_a_wrong_password_is_tried_once_and_told_without_saying_it(tmp_path):
    device = PasswordBox(word="654321")
    p = phone(device, lease=lock_on_disk(tmp_path), member="a")
    with pytest.raises(PhoneError, match="可能存的密码不对") as told:
        p.confirm_install()
    assert "123456" not in str(told.value)
    assert sum("input text" in c for c in device.commands) == 1


def test_without_a_saved_password_she_is_told_to_ask(tmp_path):
    device = PasswordBox()
    with pytest.raises(PhoneError, match="ask_owner"):
        phone(device, lease=str(tmp_path / "lease.json"), member="a").confirm_install()
    assert not any("input text" in c for c in device.commands)


def test_the_owner_saves_it_on_the_card_and_it_is_not_in_settings_or_views(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.put("/api/tools/phone/lock", json={"password": "12"}).status_code == 400
    assert c.put("/api/tools/phone/lock", json={"password": "12 34; reboot"}).status_code == 400
    view = c.put("/api/tools/phone/lock", json={"password": "410000"})
    assert view.status_code == 200 and "410000" not in view.text
    server = tools.get(db, "phone")
    assert platforms.lock_file(server).read_text(encoding="utf-8") == "410000"
    assert "410000" not in json.dumps(tools.servers(db), ensure_ascii=False)
    assert tools.view(db)["servers"][0]["account"]["lock"] is True
    assert "410000" not in c.get("/api/memories/export").text
    c.put("/api/tools/phone/lock", json={"password": ""})
    assert not platforms.lock_file(server).exists()
    db.close()


def test_a_card_from_before_gets_the_longer_time(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    items = tools.servers(db)
    items[0]["timeout"] = 60
    tools._save(db, items)
    assert platforms.upgrade_phone(db) is True and tools.get(db, "phone")["timeout"] == platforms.PHONE_TIMEOUT
    db.close()


def test_what_she_does_is_kept_for_the_owner(tmp_path):
    lease = tmp_path / "phone" / "lease.json"
    device = Device()
    p = phone(device, lease=str(lease), member="m-a", clock=lambda: 1000.0)
    p.look()  # looking isn't doing
    p.tap(800, 323)
    p.type_text("这帖不错 —— Grok")
    p.run_command("getprop ro.product.model")
    p.open_app("com.max.xiaoheihe")
    p.put_down("都来看")
    server = {"env": {"PHONE_LEASE": str(lease)}}
    log = platforms.phone_log(server)
    assert [e["did"] for e in log] == ["put_down", "open_app", "run_command", "type_text", "tap"]
    assert log[3]["what"] == "这帖不错 —— Grok" and log[3]["who"] == "m-a"
    assert log[2]["got"] == "MRR-W29"
    assert log[4]["on"] == "像素画 初体验"  # what was on the screen she was shown


def test_a_press_with_nothing_near_says_nothing_and_a_refused_one_leaves_no_entry(tmp_path):
    lease = tmp_path / "phone" / "lease.json"
    device = Device()
    p = phone(device, lease=str(lease), member="m-a")
    p.look()
    p.tap(5, 2500)
    assert platforms.phone_log({"env": {"PHONE_LEASE": str(lease)}})[0]["on"] == ""
    with pytest.raises(PhoneError):
        p.press_key("power")
    assert len(platforms.phone_log({"env": {"PHONE_LEASE": str(lease)}})) == 1


def test_the_lock_password_is_never_in_the_log(tmp_path):
    device = PasswordBox()
    lease = lock_on_disk(tmp_path)
    phone(device, lease=lease, member="a").confirm_install()
    log = platforms.phone_log({"env": {"PHONE_LEASE": lease}})
    assert log[0]["what"] == "填了锁屏密码" and "123456" not in json.dumps(log)


def test_a_log_that_cannot_be_written_does_not_stop_her(tmp_path):
    lease = tmp_path / "phone" / "lease.json"
    lease.parent.mkdir()
    lease.with_name("log.jsonl").mkdir()  # not a file
    assert "评论 22" in phone(Device(), lease=str(lease), member="a").tap(1, 1)


def test_the_owner_reads_it_on_the_card(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    a = members.add(db, {"name": "大阪"})
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    lease = tools.get(db, "phone")["env"]["PHONE_LEASE"]
    phone(Device(), lease=lease, member=a["id"], clock=lambda: 1000.0).type_text("你好")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    assert c.get("/api/tools/phone/log").status_code == 401
    c.post("/api/login", json={"password": "a long password"})
    entry = c.get("/api/tools/phone/log").json()["log"][0]
    assert (entry["name"], entry["did"], entry["what"]) == ("大阪", "type_text", "你好") and entry["when"]
    assert c.get("/api/tools/nothing/log").status_code == 404
    db.close()


def test_an_unreadable_screen_leaves_nothing_to_guess_from(tmp_path):
    class Busy(Device):
        reading = True

        def __call__(self, args, timeout=30):
            if args[-1].startswith("uiautomator") and not self.reading:
                return b"ERROR: could not get idle state." + bytes([10])
            return super().__call__(args)

    lease = tmp_path / "phone" / "lease.json"
    device = Busy()
    p = phone(device, lease=str(lease), member="a")
    p.look()
    device.reading = False
    p.look()
    p.tap(800, 323)
    assert platforms.phone_log({"env": {"PHONE_LEASE": str(lease)}})[0]["on"] == ""


def test_a_long_post_is_read_whole_up_to_its_limit():
    body = "长" * 2500
    xml = (
        "<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation=\"0\">"
        f'<node text="{body}" package="com.max.xiaoheihe" class="a.Text" bounds="[0,0][1600,2560]"/></hierarchy>'
    )
    text = screen_text(xml)
    assert "长" * 2000 in text and "长" * 2001 not in text and "后面截掉了" in text

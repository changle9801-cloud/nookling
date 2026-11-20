"""The Telegram bridge (n4-takeover.md, 4) against a fake Telegram. Tokens and ids are made up."""

import asyncio
import json
import re

import httpx2
import pytest
from fastapi.testclient import TestClient

from nookling import connections, gateway, members, memory, owner, plugins, transcript
from nookling.app import create_app
from nookling.db import Database
from nookling.house import House
from nookling.plugins.telegram import api, settings
from nookling.plugins.telegram.bridge import TelegramBridge, bubbles, split_text

CONTROLLER = "1000001:" + "c" * 35
OSAKA_BOT = "1000002:" + "o" * 35
OWNER_ID, STRANGER, GROUP = 777, 888, -100123


class FakeTelegram:
    """Answers the Bot API: who each bot is, and writes down what was sent."""

    def __init__(self):
        self.sent: list[tuple[str, str, dict]] = []  # (which bot, method, fields)
        self.updates: list[dict] = []
        self.next_id = 500
        self.bots = {
            CONTROLLER: {"id": 1, "username": "home_bot", "first_name": "家", "can_read_all_group_messages": True},
            OSAKA_BOT: {"id": 2, "username": "osaka_bot", "first_name": "旧名字"},
        }

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path.startswith("/file/"):
            return httpx2.Response(200, content=b"\xff\xd8 a picture")
        token, method = re.fullmatch(r"/bot([^/]+)/(\w+)", path).groups()
        multipart = request.headers.get("content-type", "").startswith("multipart/")
        fields = {"upload": True} if multipart else json.loads(request.content or b"{}")
        if token not in self.bots:
            return httpx2.Response(401, json={"ok": False, "error_code": 401, "description": "Unauthorized"})
        who = "controller" if token == CONTROLLER else "osaka"
        if method not in ("getMe", "getUpdates", "getMyShortDescription", "getChatMember", "getFile"):
            self.sent.append((who, method, fields))
        result = {
            "getMe": self.bots[token],
            "getUpdates": self.updates,
            "getMyShortDescription": {"short_description": ""},
            "getChatMember": {"status": "member"},
            "getFile": {"file_path": "photos/p.jpg"},
        }.get(method, True)
        if method == "getUpdates":
            self.updates = []
        if method.startswith("send") and method != "sendChatAction":
            self.next_id += 1
            result = {"message_id": self.next_id}
            if method in ("sendSticker", "sendAnimation"):
                result[method[4:].lower()] = {"file_id": f"F{self.next_id}", "file_unique_id": f"U{self.next_id}"}
        return httpx2.Response(200, json={"ok": True, "result": result})

    def said(self, method="sendMessage"):
        return [(who, f.get("text"), f.get("reply_parameters")) for who, m, f in self.sent if m == method]


class Chat:
    """The family chat, as far as the bridge sees it."""

    def __init__(self, db):
        self.db, self.said, self.busy = db, [], False

    def say(self, text, *, via="", image="", addressed=()):
        m = transcript.save(self.db, "owner", "小林", text, list(addressed), 1.0, via=via, image=image)
        self.said.append(m)
        return m

    async def stop(self):
        self.busy = False


@pytest.fixture
def tg(monkeypatch):
    fake = FakeTelegram()
    monkeypatch.setattr(api, "transport", httpx2.MockTransport(fake))
    return fake


@pytest.fixture
def home(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    conn = connections.add(d, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    osaka = members.add(d, {"name": "大阪", "connection_id": conn["id"], "tagline": "爱看星星"})
    aya = members.add(d, {"name": "阿紫", "connection_id": conn["id"]})
    house = House(d)
    house.ensure(members.all_(d))
    told = []
    yield plugins.Home(db=d, chat=Chat(d), house=house, data_dir=tmp_path, tell=told.append), osaka, aya
    d.close()


def bridge_for(home_, osaka, chat=GROUP):
    settings.change(home_.db, {"controller": CONTROLLER, "bots": {osaka["id"]: OSAKA_BOT}, "owners": str(OWNER_ID)})
    if chat:
        settings.set_chat(home_.db, chat)
    b = TelegramBridge(home_)
    b.pacing = False
    b.chat = chat
    asyncio.run(b._connect(settings.load(home_.db)))
    return b


def group_msg(text="", user=OWNER_ID, mid=10, **more):
    return {
        "message_id": mid,
        "chat": {"id": GROUP, "type": "supergroup"},
        "from": {"id": user, "is_bot": False},
        "text": text,
        **more,
    }


def test_settings_never_show_a_token_whole(home):
    h, osaka, aya = home
    with pytest.raises(ValueError, match="样子不对"):
        settings.change(h.db, {"controller": "not a token"})
    view = settings.change(h.db, {"controller": CONTROLLER, "bots": {osaka["id"]: OSAKA_BOT}, "owners": "777, 778"})
    assert CONTROLLER not in json.dumps(view) and view["controller"] == "…cccc"
    assert {b["name"]: b["token"] for b in view["bots"]} == {"大阪": "…oooo", "阿紫": ""}
    assert view["owners"] == [777, 778] and view["problems"] == []
    settings.change(h.db, {"controller": ""})  # empty: kept
    assert settings.load(h.db)["controller"] == CONTROLLER
    settings.change(h.db, {"clear": [osaka["id"]], "chat": "-100555", "look": "off"})
    s = settings.load(h.db)
    assert (s["bots"], s["chat"], s["look"]) == ({}, -100555, "off")
    with pytest.raises(ValueError):
        settings.change(h.db, {"owners": "abc"})


def test_connecting_learns_the_bots_and_says_what_is_missing(home, tg):
    h, osaka, aya = home
    b = bridge_for(h, osaka)
    assert b.bot_users == {2: osaka["id"]} and b.usernames == {osaka["id"]: "osaka_bot"}
    assert any("阿紫还没有自己的 bot" in w for w in b.warnings)
    assert any("不是群管理员" in w for w in b.warnings)
    names = [f for who, m, f in tg.sent if m == "setMyName"]
    assert names == [{"name": "大阪"}]  # her bot shows her name
    assert ("osaka", "setMyShortDescription", {"short_description": "爱看星星"}) in tg.sent


def test_the_owner_in_the_group_speaks_in_the_family_chat(home, tg):
    h, osaka, _ = home
    b = bridge_for(h, osaka)
    asyncio.run(b._message(group_msg("@osaka_bot 晚上好", mid=11)))
    asyncio.run(b._message(group_msg("你说的对", mid=12, reply_to_message={"from": {"id": 2}})))
    asyncio.run(b._message(group_msg("我是路人", user=STRANGER, mid=13)))
    said = h.chat.said
    assert [m.text for m in said] == ["@大阪 晚上好", "你说的对"] and all(m.via == "telegram" for m in said)
    assert said[1].mentions == (osaka["id"],)  # a reply to her bot addresses her
    assert h.db.one("SELECT message FROM bridged WHERE outside_id = 12")["message"] == said[1].id
    assert b.last_owner == 12


def test_the_first_group_the_owner_speaks_in_becomes_the_home_group(home, tg):
    h, osaka, _ = home
    b = bridge_for(h, osaka, chat=None)
    asyncio.run(b._message({**group_msg("在吗"), "chat": {"id": -100999, "type": "group"}}))
    assert settings.load(h.db)["chat"] == -100999 and "接在这个群" in tg.said()[0][1]
    asyncio.run(b._message({"message_id": 1, "chat": {"id": 5, "type": "private"}, "from": {"id": 4242}, "text": "hi"}))
    assert "4242" in tg.said()[-1][1]  # it tells anyone their id in private, nothing else
    asyncio.run(b._message({"message_id": 2, "chat": {"id": -100999}, "migrate_to_chat_id": -100777}))
    assert settings.load(h.db)["chat"] == -100777


def test_a_picture_is_kept_and_looked_at(home, tg, monkeypatch):
    h, osaka, _ = home
    b = bridge_for(h, osaka)
    looked = []

    async def look(db, conn, image, prompt, *, by_owner=True, member=None):
        looked.append((image.read_bytes(), member, prompt))
        return gateway.Answer("一只橘猫趴在窗台上", "m")

    monkeypatch.setattr(gateway, "look", look)
    photo = [{"file_id": "big", "file_unique_id": "u-big", "width": 2560, "height": 1440},
             {"file_id": "mid", "file_unique_id": "u-mid", "width": 1280, "height": 720}]  # fmt: skip
    asyncio.run(b._message(group_msg(mid=20, photo=photo, caption="看我家猫")))
    (m,) = h.chat.said
    assert m.text == "[发了一张图片：一只橘猫趴在窗台上] 看我家猫" and m.image == "u-mid.jpg"
    assert (h.data_dir / "images" / "u-mid.jpg").read_bytes() == b"\xff\xd8 a picture"
    assert looked[0][1] == osaka["id"] and "看我家猫" in looked[0][2]


def test_commands_answer_in_the_group(home, tg):
    h, osaka, _ = home
    b = bridge_for(h, osaka)
    asyncio.run(b._message(group_msg("/status@home_bot")))
    asyncio.run(b._message(group_msg("/home")))
    texts = [t for _, t, _ in tg.said()]
    assert "群 id：-100123" in texts[0] and "阿紫（没有 bot）" in texts[0]
    assert "大阪：大阪的卧室" in texts[1]
    assert h.chat.said == []  # commands are not chat


def test_the_family_chat_goes_to_the_group(home, tg):
    h, osaka, aya = home
    b = bridge_for(h, osaka)
    asyncio.run(b._message(group_msg("晚上吃什么", mid=30)))
    h.chat.said.clear()
    tg.sent.clear()
    m = lambda **kw: {"id": 99, "via": "", "image": "", "mentions": [], "at": 1, **kw}  # noqa: E731
    asyncio.run(b._post(m(speaker=aya["id"], name="阿紫", text="火锅！")))
    asyncio.run(b._post(m(id=100, speaker=osaka["id"], name="大阪", text="我也想吃\n\n要辣的")))
    asyncio.run(b._post(m(id=101, speaker="owner", name="小林", text="那就火锅")))
    asyncio.run(b._post(m(id=102, speaker="owner", name="小林", text="从那边来的", via="telegram")))
    said = tg.said()
    assert said[0] == ("controller", "阿紫：火锅！", None)  # right after the owner: no need to quote
    assert [s[:2] for s in said[1:]] == [
        ("osaka", "我也想吃"),
        ("osaka", "要辣的"),
        ("controller", "（在家里说）那就火锅"),
    ]
    assert said[1][2]["message_id"] == 30 and said[2][2] is None  # only her first bubble quotes
    assert ("osaka", "sendChatAction", {"chat_id": GROUP, "action": "typing"}) in tg.sent
    parts = h.db.all("SELECT outside_id FROM bridged WHERE message = 100")
    assert len(parts) == 2


def test_the_owners_reactions_are_likes_and_dislikes(home, tg):
    h, osaka, _ = home
    b = bridge_for(h, osaka)
    hers = transcript.save(h.db, osaka["id"], "大阪", "今晚的木星特别亮", [], 1.0)
    b._keep(hers.id, 55)

    def reaction(emoji, user=OWNER_ID):
        return {"chat": {"id": GROUP}, "user": {"id": user}, "message_id": 55,
                "new_reaction": [{"type": "emoji", "emoji": e} for e in emoji]}  # fmt: skip

    b._reaction(reaction(["👍"]))
    assert memory.rated(h.db, [hers.id]) == {hers.id: 1}
    b._reaction(reaction(["👎"]))
    assert memory.rated(h.db, [hers.id]) == {hers.id: -1}
    b._reaction(reaction([]))
    assert memory.rated(h.db, [hers.id]) == {}
    b._reaction(reaction(["👍"], user=STRANGER))
    assert memory.rated(h.db, [hers.id]) == {}


def test_without_settings_it_waits_and_says_why(home, tg):
    h, *_ = home
    b = TelegramBridge(h)

    async def go():
        task = asyncio.create_task(b.run())
        await asyncio.sleep(0.05)
        state = b.status()["state"]
        task.cancel()
        return state

    assert "还没填总控 bot 的 token" in asyncio.run(go())


def test_a_reply_is_split_like_people_send_it():
    assert bubbles("一\n\n二\n\n\n三") == ["一", "二", "三"]
    assert bubbles("a\n\nb\n\nc\n\nd\n\ne") == ["a", "b", "c", "d\n\ne"]
    assert split_text("x" * 9000) == ["x" * 4000, "x" * 4000, "x" * 1000]


def test_a_token_never_shows_in_an_error(monkeypatch):
    def boom(request):
        raise httpx2.ConnectError(f"cannot reach {request.url}")

    monkeypatch.setattr(api, "transport", httpx2.MockTransport(boom))
    with pytest.raises(api.TelegramError) as e:
        asyncio.run(api.Bot(CONTROLLER).call("getMe"))
    assert CONTROLLER not in str(e.value) and "<token>" in str(e.value)


def test_the_page_turns_it_on_and_sees_pictures(home, tg):
    h, osaka, _ = home
    app = create_app(h.db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.get("/api/plugins/telegram/settings").json()["status"] == {"state": "插件没开"}
    with c:  # the app running, so the bridge can start
        c.put("/api/plugins/telegram", json={"on": True})
        assert "telegram" in app.state.bridges
        view = c.put("/api/plugins/telegram/settings", json={"controller": CONTROLLER}).json()
        assert view["controller"] == "…cccc" and CONTROLLER not in json.dumps(view)
        assert c.put("/api/plugins/telegram/settings", json={"controller": "x"}).status_code == 400
        c.put("/api/plugins/telegram", json={"on": False})
        assert "telegram" not in app.state.bridges
    (h.data_dir / "images").mkdir(exist_ok=True)
    (h.data_dir / "images" / "u-1.jpg").write_bytes(b"jpg")
    assert c.get("/api/images/u-1.jpg").content == b"jpg"
    assert c.get("/api/images/..%2Fnookling.db").status_code == 404
    assert c.get("/api/plugins/cli/settings").status_code == 404

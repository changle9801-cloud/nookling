"""Going up to a picture on the wall: she is shown the picture itself (lively.md, 58)."""

import asyncio
import json
import random
import time
from pathlib import Path

import pytest
from PIL import Image

from nookling import chat_prompts, connections, gateway, homeclock, members, memory, owner, plugins, things
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import Life
from nookling.plugins import frames


class Home:
    def __init__(self, db):
        self.db = db
        conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
        self.a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
        self.b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
        plugins.switch(db, "frames", True)
        self.house = House(db, rng=random.Random(1))
        self.house.ensure(members.all_(db))
        self.house.put("base/frame-small", bedroom(self.a["id"]))
        self.house.save()
        things.sync(db, self.house)
        self.next, self.prompts, self.shown, self.blind = {}, [], [], False
        self.sees = {"noticed": "两个人都在沙发那头，我在左边", "share": "", "felt": "挺好"}
        self.life = Life(
            db,
            self.house,
            Conversation(db, ask=self.ask),
            ask=self.ask,
            capture=self.capture,
            ask_image=self.ask_image,
            tell=lambda event: None,
        )

    async def ask_image(self, member, system, prompt, picture):
        if "现在想做什么" in prompt:
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        if self.blind:
            raise gateway.ModelError("this model has no vision")
        assert Path(picture).is_file()
        self.shown.append((member["name"], Path(picture), prompt))
        return json.dumps(self.sees, ensure_ascii=False)

    async def ask(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        if "今天刚开始" in prompt:
            return json.dumps({"plan": []})
        if "现在想做什么" in prompt:
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        if "走到墙边看了看" in prompt or "凑近看了看" in prompt:
            return json.dumps(self.sees, ensure_ascii=False)
        return "{}"

    async def capture(self, data_dir, member_id, room, who=""):
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-shot-{time.monotonic_ns()}.png"
        Image.new("RGB", (32, 24), (200, 120, 60)).save(shot, "PNG")
        return shot

    def run(self, member, **decision):
        self.next[member["name"]] = decision
        return asyncio.run(self.life.run(members.get(self.db, member["id"])))

    def frame(self, room, n=0):
        return [t for t in things.all_(self.db) if t["kind"] == "picture" and t["room"] == room][n]

    def hang(self, member, room, title, shoot="", n=0, why=""):
        spot = self.frame(room, n)["id"]
        done = self.run(member, action="hang", thing=spot, picture="photo", shoot=shoot, title=title, reason=why)
        assert done["status"] == "done", done
        return things.get(self.db, self.frame(room, n)["id"])

    def remembered(self, member):
        return [m["text"] for m in memory.visible(self.db, member["id"]) if m["layer"] == "experience"]


@pytest.fixture
def h(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    yield Home(db)
    db.close()


def test_she_walks_up_to_it_and_is_shown_the_picture_itself(h):
    a, b, db = h.a, h.b, h.db
    for m in (a, b):
        h.house.wander(m["id"], "stand", "living")
    hung = h.hang(a, "living", "今天的客厅", why="难得两个人都在")
    h.house.where[b["id"]] = h.house.standing_spot(bedroom(b["id"]), b["id"])
    h.house.save()
    h.shown.clear()
    done = h.run(b, action="look", reason="想看看那张照片", who="《今天的客厅》")
    assert (done["status"], done["action"]) == ("done", "look")
    assert done["summary"] == "去客厅看了看墙上的《今天的客厅》：两个人都在沙发那头，我在左边"
    assert done["ref"] == f"thing:{hung['id']}"
    # What she was shown is the hung file, whole, and it still hangs there afterwards.
    kept = db.path.parent / "images" / hung["state"]["file"]
    (who, picture, seen), = h.shown
    assert who == "阿紫" and picture == kept and kept.is_file()
    assert seen.startswith("你走到客厅，走到墙边看了看挂着的《今天的客厅》。")
    assert "这张叫《今天的客厅》，是大阪 " in seen and "挂上的。是一张照片：从斜上方拍的整间屋" in seen
    assert "拍的时候在那间屋里的有大阪、你。" in seen and "挂的时候她说：难得两个人都在" in seen
    assert "、你自己在哪儿" in seen and "[框里的画]" in seen and "不是现在" in seen
    assert not any(word in seen for word in ("别猜", "对不上", "为准"))
    # She stands in that room now; she remembers it, and so does the one whose picture it is.
    assert h.house.where[b["id"]]["room"] == "living"
    assert "去客厅看了看墙上的《今天的客厅》，看到：两个人都在沙发那头，我在左边" in h.remembered(b)
    assert "阿紫走到墙边看了看你挂的《今天的客厅》" in h.remembered(a)
    assert h.life.looks_today(b["id"]) == 1  # one of the day's looks


def test_a_word_for_a_picture_is_the_newest_one_and_a_name_is_still_a_person(h):
    a, b, db = h.a, h.b, h.db
    h.house.wander(a["id"], "stand", "living")
    alone = h.hang(a, "living", "大阪的客厅", n=0)
    h.house.wander(b["id"], "stand", "living")
    both = h.hang(a, "living", "两个人", n=1)
    rooms = h.life._rooms_to_see(b["id"])
    assert frames.meant(db, rooms, "照片", "living")["id"] == both["id"]  # the newest
    assert frames.meant(db, rooms, "墙上那张全家福", "living")["id"] == both["id"]  # the one with several in it
    assert frames.meant(db, rooms, "《大阪的客厅》")["id"] == alone["id"]
    assert frames.meant(db, rooms, "大阪的客厅那张", "living")["id"] == alone["id"]  # its name among other words
    assert frames.meant(db, rooms, "的客厅", "living")["id"] == alone["id"]  # part of its name
    assert frames.meant(db, rooms, "大阪", loose=False) is None and frames.meant(db, rooms, "小樱") is None
    # Her name is hers, though a picture has it in its name.
    h.shown.clear()
    done = h.run(b, action="look", reason="看看她", who="大阪")
    assert "看了看大阪" in done["summary"] and "墙上" not in done["summary"]
    # Said in the chat, as a word: she goes up to the newest.
    assert chat_prompts.take_looks("我去看看 [去看:《两个人》]") == ("我去看看", ["《两个人》"])
    her = members.get(db, b["id"])
    done = asyncio.run(h.life.do(her, "look", trigger="在群里说要去看看照片", details={"who": "照片"}))
    assert done["summary"].startswith("在客厅看了看墙上的《两个人》")
    assert h.shown[-1][1].name == both["state"]["file"]


def test_what_is_not_on_the_wall_is_said_so(h):
    a, b = h.a, h.b
    assert h.run(b, action="look", reason="?", who="《全家福》")["reason"] == "想去看看《全家福》，但墙上没有挂着这一张"
    assert h.run(b, action="look", reason="?", who="照片")["reason"] == "想去看看照片，但墙上没有挂着这一张"
    assert h.run(b, action="look", reason="?", who="小樱")["reason"] == "想去看看小樱，可家里没有叫这个的人、猫或东西"
    # What hangs in another's bedroom is seen while she is in it.
    h.hang(a, bedroom(a["id"]), "床头那张")
    h.house.wander(a["id"], "stand", "living")
    away = h.run(b, action="look", reason="?", who="《床头那张》")
    assert away["reason"] == "想去看看《床头那张》，但墙上没有挂着这一张"
    h.house.where[a["id"]] = h.house.standing_spot(bedroom(a["id"]), a["id"])
    h.house.save()
    done = h.run(b, action="look", reason="?", who="《床头那张》")
    assert done["summary"].startswith("去大阪的卧室看了看墙上的《床头那张》")


def test_without_eyes_she_is_told_only_the_words(h):
    a, b = h.a, h.b
    h.house.wander(a["id"], "stand", "living")
    h.hang(a, "living", "今天的客厅")
    h.blind = True
    h.sees = {"noticed": "", "share": "", "felt": ""}
    done = h.run(b, action="look", reason="?", who="《今天的客厅》")
    assert done["status"] == "done" and done["summary"] == "去客厅看了看墙上的《今天的客厅》"
    told = next(p for who, p in reversed(h.prompts) if "走到墙边看了看" in p)
    assert "[画面暂不可用] 这次没看到那张图" in told and "这张叫《今天的客厅》" in told
    assert not any("看到：" in text for text in h.remembered(b))  # nothing seen, nothing kept as seen


def test_going_round_a_room_the_frames_are_said_in_words(h):
    a, b, db = h.a, h.b, h.db
    count = len([t for t in things.all_(db) if t["kind"] == "picture" and t["room"] == "living"])
    assert frames.on_walls(db, "living") == f"墙上有 {count} 个画框，都空着。\n"
    h.house.wander(a["id"], "stand", "living")
    h.hang(a, "living", "今天的客厅")
    said = frames.on_walls(db, "living")
    rest = f"；其余 {count - 1} 个空着" if count > 1 else ""
    assert said.startswith(f"墙上有 {count} 个画框，挂着的：《今天的客厅》（大阪挂的，照片里是大阪）{rest}。")
    assert "画框上没有标题牌" in said and "look 的 who 写它的名字（比如《今天的客厅》）" in said
    assert not any(word in said for word in ("为准", "对不上", "别猜"))
    h.house.wander(b["id"], "stand", "living")
    h.run(b, action="look", reason="转转", where="living", minutes=5)
    assert said in next(p for _, _, p in reversed(h.shown) if "转了转" in p)
    # And she is offered it by name where she decides, and told how in the chat.
    asked = asyncio.run(h.life._context(members.get(db, b["id"]), members.all_(db), []))
    assert "想看清墙上挂的哪一张，who 写它的名字（现在挂着《今天的客厅》）" in asked
    assert "[去看:《它的名字》]" in chat_prompts.CHAT_RULES
    plugins.switch(db, "frames", False)
    assert frames.on_walls(db, "living") == "" and frames.hung(db, {"living"}) == []


def test_a_drawing_and_a_row_are_said_as_what_they_are(h):
    a, b, db = h.a, h.b, h.db
    db.execute(
        "INSERT INTO drawings (at, member, label, description, ok, file) VALUES (?, ?, '四人合照', 'x', 1, 'dr-1.png')",
        (time.time(), b["id"]),
    )
    did = db.one("SELECT id FROM drawings WHERE file = 'dr-1.png'")["id"]
    now = time.time()
    drawn = {"state": {"title": "画的", "by": a["id"], "by_name": "大阪", "from": f"drawing:{did}", "at": now - 7200}}
    said, kind = frames.about(db, drawn, members.get(db, b["id"]), now)
    assert kind == "drawing" and said == "这张叫《画的》，是大阪 2 小时前挂上的。是一张画，你画的，画的是「四人合照」。"
    row = {"state": {"title": "全家福", "by": b["id"], "by_name": "阿紫", "who": ["阿紫", "大阪"],
                     "from": "family:living", "at": now - 300, "why": "都在"}}  # fmt: skip
    said, kind = frames.about(db, row, members.get(db, b["id"]), now)
    assert kind == "family"
    assert said == (
        "这张叫《全家福》，是你自己 5 分钟前挂上的。是大家站成一排拍的合照，镜头在正前面。里面有你、大阪。"
        "挂的时候你说：都在"
    )

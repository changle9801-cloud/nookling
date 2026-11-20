"""A frame on the wall holds a picture, and a member hangs one (lively.md, 30)."""

import asyncio
import json
import random
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import nookling
from nookling import connections, homeclock, members, memory, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.house_now import see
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
        self.mine = self.house.put("base/frame-small", bedroom(self.a["id"]))  # one in her own room
        self.theirs = self.house.put("base/frame-small", bedroom(self.b["id"]))
        self.house.save()
        things.sync(db, self.house)
        self.next, self.prompts, self.shots, self.told = {}, [], [], []
        self.life = Life(
            db,
            self.house,
            Conversation(db, ask=self.ask),
            ask=self.ask,
            capture=self.capture,
            ask_image=self.ask_image,
            tell=self.told.append,
        )

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)

    async def ask(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        if "今天刚开始" in prompt:
            return json.dumps({"plan": []})
        if "现在想做什么" in prompt:
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        return "{}"

    async def capture(self, data_dir, member_id, room):
        """The hidden browser's part: a picture of the room, handed back as a file the caller removes."""
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-shot-{len(self.shots)}.png"
        Image.new("RGB", (32, 24), (200, 120, 60)).save(shot, "PNG")
        self.shots.append((member_id, room, shot))
        return shot

    def run(self, member, **decision):
        self.next[member["name"]] = decision
        return asyncio.run(self.life.run(members.get(self.db, member["id"])))

    def frame(self, room, n=0):
        """The n-th frame's thing in a room."""
        return [t for t in things.all_(self.db) if t["kind"] == "picture" and t["room"] == room][n]

    def line(self, member):
        return frames._line(self.db, members.get(self.db, member["id"]))


@pytest.fixture
def h(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    yield Home(db)
    db.close()


def test_every_frame_is_a_thing_that_can_hold_a_picture(h):
    hung = [t for t in things.all_(h.db) if t["kind"] == "picture"]
    assert len(hung) >= 4 and {t["room"] for t in hung} >= {"living", bedroom(h.a["id"])}
    assert all(t["state"] == {} for t in hung)
    assert frames.say({}, 0) == "空着" and frames.look({}, 0) == {}
    assert things.view(h.db, h.house) == {}  # an empty frame is only itself on the page
    full = {"file": "dr-1.png", "title": "全家福", "by_name": "大阪", "who": ["大阪", "阿紫"], "why": "想留个纪念"}
    assert frames.say(full, 0) == "挂着《全家福》，大阪挂的，照片里是大阪、阿紫（想留个纪念）"
    assert frames.look(full, 0) == {"icon": "🖼️", "scale": 1.0, "picture": "/api/images/dr-1.png", "title": "全家福"}
    # A wall shelf or a clock is still only something on the wall.
    kinds = h.house.all_kinds()
    assert kinds["base/frame"]["category"] == "frame" and kinds["base/wall-shelf"]["category"] == "wall"


def test_she_is_offered_the_frames_she_may_hang_in(h):
    a, b = h.a, h.b
    line = h.line(a)
    mine, theirs, shared = h.frame(bedroom(a["id"])), h.frame(bedroom(b["id"])), h.frame("living")
    assert f"[{mine['id']}] 你卧室的画框（空着）" in line and f"[{shared['id']}] 客厅的画框（空着）" in line
    assert f"[{theirs['id']}]" not in line  # another's room is hers
    assert 'picture 写 "photo" 是给家里拍一张现在的样子' in line and "living=客厅" in line and "你的卧室" in line
    assert "画好的画" not in line and "drawing:" not in line  # nothing drawn yet
    assert "别人挂的不能直接换，想换先和她商量" in line
    assert h.life.plugin_menu(members.get(h.db, a["id"]))["hang"] == line
    plugins.switch(h.db, "frames", False)
    assert h.line(a) is None and "hang" not in h.life.plugin_menu(members.get(h.db, a["id"]))


def test_she_takes_a_photo_of_the_home_and_hangs_it(h):
    a, b, db = h.a, h.b, h.db
    for m in (a, b):
        h.house.wander(m["id"], "stand", "living")
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="photo", title="今天的客厅", reason="难得两个人都在")
    assert (done["status"], done["action"], done["summary"]) == ("done", "hang", "在客厅的画框里挂了《今天的客厅》")
    assert done["ref"] == f"thing:{spot['id']}"
    # The photo is of the room she is in, kept with the family's pictures; what the camera handed over is gone.
    # (She also looks at her room when she decides: the last picture taken is the photo.)
    assert h.shots[-1][:2] == (a["id"], "living") and not any(shot.exists() for _, _, shot in h.shots)
    state = things.get(db, spot["id"])["state"]
    kept = db.path.parent / "images" / state["file"]
    assert state["file"].startswith("ph-wall-") and kept.is_file()
    assert (state["title"], state["by"], state["by_name"], state["why"]) == (
        "今天的客厅",
        a["id"],
        "大阪",
        "难得两个人都在",
    )
    assert state["who"] == ["大阪", "阿紫"] and state["from"] == "photo:living"
    # The page draws it in the frame, and is told at once.
    shown = things.view(db, h.house)[spot["piece"]]
    assert shown["picture"] == f"/api/images/{state['file']}" and shown["acts"] == {"down": "取下"}
    assert shown["say"] == "挂着《今天的客厅》，大阪挂的，照片里是大阪、阿紫（难得两个人都在）"
    assert {"type": "things"} in h.told
    # She remembers having hung it; she stands by it.
    mine = [m["text"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"]
    assert "在客厅的画框里挂了《今天的客厅》（难得两个人都在）" in mine
    assert h.house.where[a["id"]]["room"] == "living"


def test_the_others_are_told_and_see_it_when_they_look_round(h):
    a, b, db = h.a, h.b, h.db
    h.house.wander(a["id"], "stand", "living")
    h.run(a, action="hang", thing=h.frame("living")["id"], picture="photo", title="今天的客厅", reason="想留个纪念")
    h.run(a, action="hang", thing=h.frame(bedroom(a["id"]))["id"], picture="photo", shoot="living", title="床头那张")
    fam = members.all_(db)
    theirs = see(db, h.house, members.get(db, b["id"]), fam, set(), now=time.time() + 600)
    assert "[墙上新挂的]（知道就行；去那间屋转转能看到，想聊就聊，不用特意夸）" in theirs
    assert "- 大阪 10 分钟前在客厅的画框里挂了《今天的客厅》，照片里是大阪。她说：想留个纪念" in theirs
    # What hangs in her own room is not news for the others (that she hung something is seen like anything she does).
    news = frames.told(db, h.house, b["id"], time.time() + 600)
    assert len(news) == 2 and "床头那张" not in news[1]
    assert "[墙上新挂的]" not in see(db, h.house, members.get(db, a["id"]), fam, set(), now=time.time() + 600)
    assert frames.told(db, h.house, b["id"], time.time() + frames.NEWS + 60) == []  # news for a day
    # Going round the living room she is shown it among what is there, not among what grows.
    assert frames.hanging(db, "living") == ["《今天的客厅》（大阪挂的，照片里是大阪（想留个纪念））"]
    h.house.wander(b["id"], "stand", "living")
    h.run(b, action="look", reason="转转", where="living", minutes=5)
    looked = next(p for who, p in reversed(h.prompts) if "转了转" in p)
    assert "挂着的：《今天的客厅》（大阪挂的" in looked and "这儿养着的：《今天的客厅》" not in looked


def test_what_someone_else_hung_stays_and_her_own_she_changes(h):
    a, b, db = h.a, h.b, h.db
    h.house.wander(a["id"], "stand", "living")
    spot = h.frame("living")
    h.run(a, action="hang", thing=spot["id"], picture="photo", title="第一张")
    first = things.get(db, spot["id"])["state"]["file"]
    # Another member: not offered that frame, and refused if she names it; nor one in a room that is not hers.
    assert f"[{spot['id']}]" not in h.line(b)
    no = h.run(b, action="hang", thing=spot["id"], picture="photo", title="换一张")
    assert no["status"] == "failed" and "挂着别人挂的：想换先和她商量" in no["reason"]
    no = h.run(b, action="hang", thing=h.frame(bedroom(a["id"]))["id"], picture="photo")
    assert no["status"] == "failed" and "别人的卧室" in no["reason"]
    assert things.get(db, spot["id"])["state"]["file"] == first
    # She herself changes it: it is listed as hers, and the photo that hangs nowhere any more is not kept.
    assert f"[{spot['id']}] 客厅的画框（挂着你挂的《第一张》，可以换）" in h.line(a)
    again = h.run(a, action="hang", thing=spot["id"], picture="photo", title="第二张")
    assert again["status"] == "done" and things.get(db, spot["id"])["state"]["title"] == "第二张"
    assert not (db.path.parent / "images" / first).exists()
    # Twice a day, then it is off her menu.
    assert h.line(a) is None
    no = h.run(a, action="hang", thing=spot["id"], picture="photo")
    assert no["status"] == "failed"


def test_a_picture_the_family_drew_can_be_hung_and_stays_the_familys(h):
    a, b, db = h.a, h.b, h.db
    folder = db.path.parent / "images"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), (10, 20, 30)).save(folder / "dr-abc.png", "PNG")
    for label, file in (("记反了", "dr-abc.png"), ("丢了的", "dr-gone.png")):  # the second one's file is gone
        db.execute(
            "INSERT INTO drawings (at, member, label, description, ok, file) VALUES (?, ?, ?, 'x', 1, ?)",
            (time.time(), b["id"], label, file),
        )
    did = db.one("SELECT id FROM drawings WHERE file = 'dr-abc.png'")["id"]
    line = h.line(a)
    assert f"或者写一张画好的画的编号：drawing:{did}《记反了》（阿紫画的）" in line and "丢了的" not in line
    spot = h.frame(bedroom(a["id"]))
    done = h.run(a, action="hang", thing=spot["id"], picture=f"drawing:{did}", reason="看着就想笑")
    assert done["summary"] == "在自己卧室的画框里挂了《记反了》"  # named after the drawing when she gives no name
    state = things.get(db, spot["id"])["state"]
    assert (state["file"], state["from"], state["who"]) == ("dr-abc.png", f"drawing:{did}", [])
    # Changed for a photo, the drawing is still there to hang elsewhere.
    h.house.wander(a["id"], "stand", bedroom(a["id"]))
    h.run(a, action="hang", thing=spot["id"], picture="photo")
    assert (folder / "dr-abc.png").is_file() and things.get(db, spot["id"])["state"]["title"] == "大阪的卧室"
    for wrong in ({"picture": "drawing:999"}, {"picture": "一张好看的"}, {}):
        plugins.switch(db, "frames", True)
        db.execute("DELETE FROM activities WHERE action = 'hang'")
        assert h.run(a, action="hang", thing=spot["id"], **wrong)["status"] == "failed"


def test_the_owner_takes_one_down_from_the_page_and_the_frame_is_free_again(h):
    a, b, db = h.a, h.b, h.db
    h.house.wander(a["id"], "stand", "living")
    spot = h.frame("living")
    h.run(a, action="hang", thing=spot["id"], picture="photo", title="第一张")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    shown = c.get("/api/things").json()["things"][spot["piece"]]
    assert shown["title"] == "第一张" and shown["picture"].startswith("/api/images/ph-wall-")
    assert c.get(shown["picture"]).status_code == 200
    after = c.post(f"/api/things/{spot['id']}/down").json()["things"]
    assert spot["piece"] not in after and things.get(db, spot["id"])["state"] == {}
    assert c.post(f"/api/things/{spot['id']}/down").status_code == 400  # nothing in it
    assert f"[{spot['id']}] 客厅的画框（空着）" in h.line(b)  # anyone's again


def test_a_home_that_has_chosen_plugins_gets_frames_switched_on(h):
    db = h.db
    sql = (Path(nookling.__file__).parent / "migrations" / "0043_frames_on.sql").read_text(encoding="utf-8")
    turn_on = sql[sql.index("UPDATE home") :].strip().rstrip(";")
    db.execute("UPDATE home SET value = '{\"plants\": true, \"drawing\": true}' WHERE key = 'plugins'")
    assert "frames" not in plugins.enabled(db)
    db.execute(turn_on)
    assert plugins.enabled(db) >= {"plants", "drawing", "frames"}
    plugins.switch(db, "frames", False)  # the owner turns it off like any other (the migration runs only once)
    assert "frames" not in plugins.enabled(db)
    db.execute("DELETE FROM home WHERE key = 'plugins'")  # and a home that has chosen none is left alone
    db.execute(turn_on)
    assert db.one("SELECT 1 FROM home WHERE key = 'plugins'") is None

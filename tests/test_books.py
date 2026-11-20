"""A bookshelf holds what the family wrote and chose to put there, and they read each other's (lively.md, 34)."""

import asyncio
import json
import random
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import connections, homeclock, members, memory, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.house_now import see
from nookling.life import FELT, Life
from nookling.plugins import books


class Home:
    def __init__(self, db):
        self.db = db
        conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
        self.a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
        self.b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
        plugins.switch(db, "books", True)
        self.house = House(db, rng=random.Random(1))
        self.house.ensure(members.all_(db))
        things.sync(db, self.house)
        self.next, self.prompts, self.told = {}, [], []
        self.reads = {"text": "「那间上锁的屋子」这句我停了一下", "to_her": "门后面到底有什么", "felt": "有点堵"}
        self.life = Life(
            db,
            self.house,
            Conversation(db, ask=self.ask),
            ask=self.ask,
            capture=self.capture,
            ask_image=self.ask_image,
            tell=self.told.append,
        )

    async def ask(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        if "今天刚开始" in prompt:
            return json.dumps({"plan": []})
        if "现在想做什么" in prompt:
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        if "的书架前，拿下" in prompt:
            return json.dumps(self.reads, ensure_ascii=False)
        return "{}"

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)

    async def capture(self, data_dir, member_id, room):
        shot = Path(data_dir) / "shot.png"
        shot.write_bytes(b"")
        return shot

    def run(self, member, **decision):
        self.next[member["name"]] = decision
        return asyncio.run(self.life.run(members.get(self.db, member["id"])))

    def wrote(self, member, title, text, kind="note"):
        return self.db.execute(
            "INSERT INTO notes (at, member, kind, title, text) VALUES (?, ?, ?, ?, ?)",
            (time.time(), member["id"], kind, title, text),
        ).lastrowid

    def shelf(self):
        return next(t for t in things.all_(self.db) if t["kind"] == "books" and t["room"] == "study")

    def menu(self, member):
        return self.life.plugin_menu(members.get(self.db, member["id"]))


@pytest.fixture
def h(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    yield Home(db)
    db.close()


def test_a_bookshelf_is_a_thing_that_holds_what_was_put_on_it(h):
    shelf = h.shelf()
    assert shelf["state"] == {"books": []} and books.say(shelf["state"], 0) == "空着"
    assert things.view(h.db, h.house) == {}  # an empty shelf is only itself on the page
    two = {"books": [{"title": "窗户", "by_name": "大阪"}, {"title": "那杯水", "by_name": "阿紫"}]}
    assert books.say(two, 0) == "放着 2 篇：《窗户》（大阪写的）、《那杯水》（阿紫写的）"
    assert books.look(two, 0) == {"icon": "📚", "scale": 1.0}
    # Nothing to put up, nothing to read: neither is on her menu.
    assert "shelve" not in h.menu(h.a) and "browse" not in h.menu(h.a)


def test_she_puts_one_of_her_own_on_the_shelf_and_nobody_elses(h):
    a, b, db = h.a, h.b, h.db
    mine = h.wrote(a, "窗户", "那间上锁的屋子，你进去过？没有。")
    read = h.wrote(a, "烘干机", "读了一篇讲冰块的。", kind="reading")
    hers = h.wrote(b, "那杯水", "停电以后，你没再进厨房？")
    shelf = h.shelf()
    line = h.menu(a)["shelve"]
    assert f"[{shelf['id']}] 书房的书架（空着）" in line and "你不放，谁也读不到" in line
    assert f"{read}《烘干机》（读后感）" in line and f"{mine}《窗户》（笔记）" in line and "那杯水" not in line
    done = h.run(a, action="shelve", thing=shelf["id"], book=mine, reason="想听听你们怎么看那扇门")
    assert (done["status"], done["action"], done["summary"]) == (
        "done",
        "shelve",
        "把自己写的《窗户》放到了书房的书架上",
    )
    [book] = h.shelf()["state"]["books"]
    assert (book["note"], book["title"], book["kind"], book["by"], book["by_name"], book["readers"]) == (
        mine,
        "窗户",
        "note",
        a["id"],
        "大阪",
        {},
    )
    assert book["why"] == "想听听你们怎么看那扇门" and h.house.where[a["id"]]["room"] == "study"
    assert {"type": "things"} in h.told and things.view(db, h.house)[shelf["piece"]]["icon"] == "📚"
    assert "把自己写的《窗户》放到了书房的书架上" in [m["text"] for m in memory.visible(db, a["id"])]
    assert "shelve" not in h.menu(a)  # one a day
    db.execute("DELETE FROM activities WHERE action = 'shelve'")
    assert f"{mine}《窗户》" not in h.menu(a)["shelve"]  # what is up already is not offered again
    for wrong, why in (
        ({"book": mine}, "已经在书架上了"),
        ({"book": hers}, "不是你写的"),
        ({"book": 999}, "不是你写的"),
        ({}, "没说是哪一篇"),
    ):
        db.execute("DELETE FROM activities WHERE action = 'shelve'")
        no = h.run(a, action="shelve", thing=shelf["id"], **wrong)
        assert no["status"] == "failed" and why in no["reason"], no
    assert len(h.shelf()["state"]["books"]) == 1


def test_someone_else_takes_it_down_reads_it_and_the_writer_is_told(h):
    a, b, db = h.a, h.b, h.db
    mine = h.wrote(a, "窗户", "那间上锁的屋子，你进去过？\n没有。\n我想进去看看。")
    shelf = h.shelf()
    h.run(a, action="shelve", thing=shelf["id"], book=mine, reason="想听听你们怎么看那扇门")
    assert "browse" not in h.menu(a)  # her own is not something to read
    line = h.menu(b)["browse"]
    assert f"[{shelf['id']}] 书房的书架上 {mine}《窗户》（大阪写的笔记，她说：想听听你们怎么看那扇门）" in line
    done = h.run(b, action="browse", thing=shelf["id"], book=mine)
    assert (done["status"], done["action"]) == ("done", "browse")
    assert done["summary"].startswith("读了大阪放在书房书架上的《窗户》")
    # She was handed all of it, with who wrote it and why it is there, and asked the usual word of how it felt.
    asked = next(p for who, p in h.prompts if "的书架前，拿下" in p)
    assert "你走到书房的书架前，拿下大阪放在这儿的《窗户》" in asked and "她当时说：想听听你们怎么看那扇门" in asked
    assert "那间上锁的屋子，你进去过？\n没有。\n我想进去看看。" in asked and FELT in asked
    # What it left her with is hers to remember, with the feeling; the shelf keeps who read it and her word.
    kept = next(m for m in memory.visible(db, b["id"]) if m["text"].startswith("读了大阪放在书房书架上的《窗户》"))
    assert kept["text"].endswith("：「那间上锁的屋子」这句我停了一下") and kept["felt"] == "有点堵"
    reader = h.shelf()["state"]["books"][0]["readers"][b["id"]]
    assert (reader["name"], reader["said"]) == ("阿紫", "门后面到底有什么")
    # The writer knows: in what she remembers, and in what she is told for a day.
    assert "阿紫读了你放在书架上的《窗户》，对你说：门后面到底有什么" in [
        m["text"] for m in memory.visible(db, a["id"])
    ]
    fam = members.all_(db)
    hers = see(db, h.house, members.get(db, a["id"]), fam, set(), now=time.time() + 600)
    assert "[书架上]（知道就行；别人放的想读可以去拿，选 browse）" in hers
    assert "- 阿紫 10 分钟前读了你放在书架上的《窗户》，对你说：门后面到底有什么" in hers
    assert books.told(db, h.house, a["id"], time.time() + books.NEWS + 600) == []
    # Read once: it is off her menu, and she cannot read her own or what is not there.
    assert "browse" not in h.menu(b)
    for who, wrong, why in ((a, {"book": mine}, "你自己写的"), (b, {"book": 999}, "书架上没有这一篇")):
        no = h.run(who, action="browse", thing=shelf["id"], **wrong)
        assert no["status"] == "failed" and why in no["reason"], no


def test_the_others_hear_what_went_up_and_see_it_when_they_look_round(h):
    a, b, db = h.a, h.b, h.db
    mine = h.wrote(a, "窗户", "那间上锁的屋子。")
    h.run(a, action="shelve", thing=h.shelf()["id"], book=mine, reason="想听听你们怎么看")
    fam = members.all_(db)
    theirs = see(db, h.house, members.get(db, b["id"]), fam, set(), now=time.time() + 600)
    assert "- 大阪 10 分钟前把自己写的《窗户》放到了书房的书架上（她说：想听听你们怎么看）" in theirs
    assert books.told(db, h.house, a["id"], time.time() + 600) == []  # nothing to tell her of her own, unread
    assert books.shelved(db, "study") == ["《窗户》（大阪写的）"] and books.shelved(db, "living") == []
    h.house.wander(b["id"], "stand", "study")
    h.run(b, action="look", reason="转转", where="study", minutes=5)
    looked = next(p for who, p in reversed(h.prompts) if "转了转" in p)
    assert "书架上放着家里人写的：《窗户》（大阪写的）" in looked and "这儿养着的：《书架》" not in looked
    # Once she has read it, it is no longer news to her.
    h.run(b, action="browse", thing=h.shelf()["id"], book=mine)
    assert books.told(db, h.house, b["id"], time.time() + 600) == []


def test_a_fourth_takes_her_oldest_down_and_a_note_that_is_gone_comes_off(h):
    a, b, db = h.a, h.b, h.db
    ids = [h.wrote(a, f"第{i}篇", "x") for i in range(1, 5)]
    theirs = h.wrote(b, "那杯水", "y")
    shelf = h.shelf()
    h.run(b, action="shelve", thing=shelf["id"], book=theirs)
    for nid in ids:
        db.execute("DELETE FROM activities WHERE action = 'shelve'")
        assert h.run(a, action="shelve", thing=shelf["id"], book=nid)["status"] == "done"
    assert [x["title"] for x in h.shelf()["state"]["books"]] == ["那杯水", "第2篇", "第3篇", "第4篇"]
    db.execute("DELETE FROM notes WHERE id = ?", (ids[3],))
    no = h.run(b, action="browse", thing=shelf["id"], book=ids[3])
    assert no["status"] == "failed" and "已经不在了" in no["reason"]
    assert [x["title"] for x in h.shelf()["state"]["books"]] == ["那杯水", "第2篇", "第3篇"]
    db.execute("DELETE FROM activities WHERE action = 'browse'")
    assert h.run(b, action="browse", thing=shelf["id"], book=ids[1])["status"] == "done"
    db.execute("DELETE FROM activities WHERE action = 'browse'")
    h.run(b, action="browse", thing=shelf["id"], book=ids[2])
    assert "browse" not in h.menu(b)  # two a day, and nothing left unread anyway


def test_the_owner_clears_a_shelf_and_the_plugin_comes_switched_on(h):
    a, db = h.a, h.db
    mine = h.wrote(a, "窗户", "那间上锁的屋子。")
    shelf = h.shelf()
    h.run(a, action="shelve", thing=shelf["id"], book=mine)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    shown = c.get("/api/things").json()["things"][shelf["piece"]]
    assert shown["say"] == "放着 1 篇：《窗户》（大阪写的）" and shown["acts"] == {"clear": "全部收走"}
    assert shelf["piece"] not in c.post(f"/api/things/{shelf['id']}/clear").json()["things"]
    assert h.shelf()["state"] == {"books": []} and db.one("SELECT 1 FROM notes WHERE id = ?", (mine,))  # the note stays
    assert c.post(f"/api/things/{shelf['id']}/clear").status_code == 400
    sql = (Path(nookling.__file__).parent / "migrations" / "0044_books_on.sql").read_text(encoding="utf-8")
    turn_on = sql[sql.index("UPDATE home") :].strip().rstrip(";")
    db.execute("UPDATE home SET value = '{\"plants\": true, \"frames\": true}' WHERE key = 'plugins'")
    db.execute(turn_on)
    assert plugins.enabled(db) >= {"plants", "frames", "books"}
    plugins.switch(db, "books", False)  # the owner turns it off like any other (the migration runs only once)
    assert "books" not in plugins.enabled(db) and "shelve" not in h.menu(a)

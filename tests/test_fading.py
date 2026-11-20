"""What was nothing much fades with time: still hers, no longer coming to mind by itself (lively.md, 28)."""

import asyncio
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import nookling
from nookling import connections, homeclock, members, memory, owner, tidy
from nookling.app import create_app
from nookling.db import Database

NOW = 1_800_000_000.0
DAY = 86400


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def family(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    return a, b


def kept(db, who, text, days, *, layer="experience", used=None, at=NOW, **more):
    """A memory from ``days`` before ``at``; ``used``: days since it last came to mind."""
    m = memory.add(db, who, layer, text, **{"scope": "private", **more}, now=at - days * DAY)
    if used is not None:
        db.execute("UPDATE memories SET used = ?, uses = 1 WHERE id = ?", (at - used * DAY, m["id"]))
    return m["id"]


def faded(db, *ids):
    return [bool(memory.get(db, i)["faded"]) for i in ids]


def test_what_was_nothing_much_fades_after_a_week_and_only_that(db):
    a, _ = family(db)
    me = a["id"]
    gone = kept(db, me, "读了《烘干机里放冰块》，衣服拖着没收", 8)
    idle = kept(db, me, "在客厅的沙发用Bilibili：随便刷了一页", 9, used=4)
    young = kept(db, me, "读了《旧枕套擦吊扇》，少干一件家务", 6)
    lately = kept(db, me, "读了《时间分块太细》，先忙着改日程", 8, used=1)  # still coming to mind
    assert memory.fade(db, NOW) == 2
    assert faded(db, gone, idle, young, lately) == [True, True, False, False]
    # Marked, nothing else: the words, whose it is and that it is current are as they were.
    row = memory.get(db, gone)
    assert (row["text"], row["status"], row["faded"]) == ("读了《烘干机里放冰块》，衣服拖着没收", "active", NOW)
    assert memory.fade(db, NOW + 60) == 0  # once


def test_what_she_felt_or_the_owner_is_in_stays_a_month_and_some_things_never_fade(db):
    a, _ = family(db)
    me = a["id"]
    felt = kept(db, me, "和阿紫私下聊了「伞又丢了」", 8, felt="好笑")
    felt_old = kept(db, me, "和阿紫私下聊了「下雨」", 31, felt="闷")
    with_owner = kept(db, me, "我跟小林说了周末想去海边", 8)
    called_owner = kept(db, me, "主人夸我的画好看", 8)
    familys = kept(db, "", "全家一起审计大肥鱼吃白饭", 8, scope="family")
    never = [
        kept(db, me, "弄明白了「星眼是哪一颗」：钧天一号06A", 40, importance=3),
        kept(db, me, "在客厅的沙发用YouTube：看了机械指尖夹豆腐", 40, pinned=True),
        kept(db, me, "学会了搜论文：用 read_feed 打开", 40, source="skill:1"),
        kept(db, "", "那天一起看了流星雨", 40, source="owner"),  # the owner wrote it down
        kept(db, "", "小林喜欢下雨天", 40, layer="knowledge", scope="family", about="owner"),
        kept(db, me, "问问小林面试怎么样", 40, layer="thread", scope="family"),
    ]
    assert memory.fade(db, NOW) == 1
    assert faded(db, felt, felt_old, with_owner, called_owner, familys) == [False, True, False, False, False]
    assert faded(db, *never) == [False] * len(never)


def test_a_faded_one_comes_back_only_when_the_talk_touches_it_squarely(db):
    a, _ = family(db)
    me = a["id"]
    dim = kept(db, me, "读了《烘干机里放冰块除皱》，衣服拖着没收", 8)
    clear = kept(db, me, "读了《冰块为什么浮在水上》", 2)
    memory.fade(db, NOW)
    passing, squarely = "家里还有冰块吗", "烘干机里放冰块真的能除皱吗"
    text = memory.get(db, dim)["text"]
    assert len(memory.terms(passing) & memory.terms(text)) == 1
    assert len(memory.terms(squarely) & memory.terms(text)) >= memory.SQUARELY
    # A passing word brings up what is clear, as before, and leaves the faded one where it is.
    assert [m["id"] for m in memory.recall(db, me, passing, now=NOW)] == [clear]
    assert faded(db, dim) == [True]
    # Looking at what she had then (a replay) changes nothing.
    again = memory.recall(db, me, squarely, now=NOW, touch=False)
    assert dim in [m["id"] for m in again] and faded(db, dim) == [True]
    # Touched squarely, it comes back, said to be dim this once...
    back = memory.recall(db, me, squarely, now=NOW)
    said = memory.block(db, back, "小林")
    line = next(x for x in said.splitlines() if "烘干机" in x)
    assert line.endswith("，印象淡了）")
    assert "标着「印象淡了」的隔了些日子，细节记不清了，说到它可以照实说记不太清）" in said.splitlines()[0]
    assert "印象淡了" not in next(x for x in said.splitlines() if "浮在水上" in x)
    # ...and having come to mind it is clear again, and stays so while it keeps coming to mind.
    assert faded(db, dim) == [False] and memory.fade(db, NOW + DAY) == 0
    after = memory.block(db, memory.recall(db, me, squarely, now=NOW + DAY), "小林")
    assert "印象淡了" not in after
    assert memory.fade(db, NOW + 6 * DAY) == 2  # left alone again (as is the other, over a week old by then)


def test_a_recall_engines_pick_stands_and_nothing_is_said_when_nothing_is_dim(db):
    a, _ = family(db)
    me = a["id"]
    dim = kept(db, me, "读了《烘干机里放冰块除皱》，衣服拖着没收", 8)
    memory.fade(db, NOW)
    picked = memory.recall(db, me, "家务", now=NOW, theirs=[memory.get(db, dim)])  # near in meaning, no word shared
    assert [m["id"] for m in picked] == [dim] and "印象淡了" in memory.block(db, picked, "小林")
    assert faded(db, dim) == [False]
    assert "印象淡了" not in memory.block(db, [memory.get(db, dim)], "小林")


def test_tidying_up_lets_them_fade_and_the_page_hears(db):
    a, _ = family(db)
    gone = kept(db, a["id"], "读了《烘干机里放冰块》，衣服拖着没收", 8)
    heard = []
    t = tidy.Tidier(db, ask=None, tell=heard.append, now=lambda: NOW)
    asyncio.run(t.step())
    assert faded(db, gone) == [True] and {"type": "memories"} in heard
    heard.clear()
    asyncio.run(t.step())
    assert heard == []  # nothing new faded: nothing to tell


def test_the_owner_sees_it_on_the_page_and_can_make_it_clear_again(db):
    a, _ = family(db)
    me, today = a["id"], time.time()  # the page's changes are made by the wall clock
    gone = kept(db, me, "读了《烘干机里放冰块》，衣服拖着没收", 8, at=today)
    kept(db, me, "读了《旧枕套擦吊扇》，少干一件家务", 2, at=today)
    memory.fade(db, today)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    rows = {m["id"]: m["faded"] for m in c.get(f"/api/memories?member={me}").json()["memories"]}
    assert rows[gone] == today and sum(1 for v in rows.values() if v) == 1
    clear = c.put(f"/api/memories/{gone}", json={"faded": False}).json()
    assert clear["faded"] is None and clear["used"] >= today  # as if it had just come to mind
    assert memory.fade(db, clear["used"] + 60) == 0  # so the next tidy does not take it straight back
    assert c.put(f"/api/memories/{gone}", json={"faded": True}).json()["faded"]  # and she can be let to forget
    page = (Path(nookling.__file__).parent / "web" / "memory.js").read_text(encoding="utf-8")
    assert "m.faded" in page and "memory.make_clear" in page and "memory.faded_ones" in page


def test_the_page_is_handed_the_marked_ones_however_old_and_how_many_there_are(db):
    a, b = family(db)
    me = a["id"]
    old_felt = kept(db, me, "和阿紫私下聊了「伞又丢了」", 9, felt="好笑")
    old_dim = kept(db, me, "读了《烘干机里放冰块》，衣服拖着没收", 8)
    theirs = kept(db, b["id"], "在客厅的沙发用Bilibili：随便刷了一页", 9)
    for i in range(4):  # newer ones, with neither mark: all the page would be handed
        kept(db, me, f"读了《第{i}篇》", 1)
    memory.fade(db, NOW)
    newest = memory.listing(db, status="active", limit=3)
    assert not any(m["felt"] or m["faded"] for m in newest)
    assert [m["id"] for m in memory.listing(db, status="active", felt=True, limit=3)] == [old_felt]
    assert [m["id"] for m in memory.listing(db, status="active", faded=True, limit=3)] == [theirs, old_dim]
    assert [m["id"] for m in memory.listing(db, member=me, status="active", faded=True, limit=3)] == [old_dim]
    assert memory.marked(db, status="active") == {"felt": 1, "faded": 2, "all": 7}
    assert memory.marked(db, member=b["id"], status="active") == {"felt": 0, "faded": 1, "all": 1}
    assert memory.marked(db, status="stale") == {"felt": 0, "faded": 0, "all": 0}
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    got = c.get("/api/memories?faded=true").json()
    assert [m["id"] for m in got["memories"]] == [theirs, old_dim] and got["marked"] == {
        "felt": 1,
        "faded": 2,
        "all": 7,
    }
    assert [m["id"] for m in c.get(f"/api/memories?member={me}&felt=true").json()["memories"]] == [old_felt]


def test_a_feeling_left_on_a_merged_memory_goes_to_what_says_it_now(db):
    a, b = family(db)
    me = a["id"]
    sql = (Path(nookling.__file__).parent / "migrations" / "0042_felt_follows_merge.sql").read_text(encoding="utf-8")
    statements = [s.strip() for s in sql.split(";") if "UPDATE" in s]
    old = kept(db, me, "写了一篇日记《便利店》：半夜很亮", 12)
    now = kept(db, me, "10月30日写了日记并读了《便利店》", 12)
    own = kept(db, me, "10月31日写了日记《手柄》", 12, felt="满足")
    other = kept(db, b["id"], "她也去了便利店", 12)
    lone = kept(db, me, "读了《烘干机里放冰块》，衣服拖着没收", 12, felt="朴素")
    for gone, into in ((old, now), (old, own), (old, other)):
        db.execute("UPDATE memories SET status = 'merged', replaced_by = ? WHERE id = ?", (into, gone))
        db.execute("UPDATE memories SET felt = '好笑、无语' WHERE id = ?", (gone,))  # as 0040 left it
        db.execute("UPDATE memories SET faded = ? WHERE id IN (?, ?)", (NOW, into, lone))
        for s in statements:
            db.execute(s[s.index("UPDATE") :])
    got = {i: (memory.get(db, i)["felt"], bool(memory.get(db, i)["faded"])) for i in (now, own, other, lone)}
    # Carried once to her own line that said nothing, never onto one that says its own or onto someone else's;
    # and whatever carries a feeling is clear again, to fade by the month.
    assert got == {now: ("好笑、无语", False), own: ("满足", False), other: ("", True), lone: ("朴素", False)}
    assert memory.fade(db, NOW) == 0

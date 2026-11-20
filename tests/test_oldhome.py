"""Bringing the old home over (n4-takeover.md, 3), from a made-up old data folder."""

import hashlib
import json

import pytest

from nookling import connections, members, memory, oldhome, owner, plugins
from nookling.__main__ import main
from nookling.db import Database
from nookling.house import House, bedroom

T = 1_790_000_000.0


def write(folder, name, value):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, str):
        path.write_text(value, encoding="utf-8")
    else:
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def old(tmp_path):
    """An old home: 大阪 on Claude Code, 阿紫 on DeepSeek's API, 小蓝 switched off."""
    f = tmp_path / "old"
    card = {"tagline": "爱看星星", "persona": "安静", "style": "慢悠悠", "relationships": "", "appearance": "灰卫衣"}
    write(f, "settings.json", {
        "prompts": {"owner_name": "小林"},
        "participants": [
            {"id": "osaka", "name": "大阪", "kind": "claude_cli", "enabled": True, "model": "sonnet", "effort": "low",
             "aliases": ["阪阪"], "examples": "今晚能看到木星哦", "activity": "low", "sleep": "23:30-07:30",
             "browse_topics": "天文、咖啡", "proactive_topics": "", **card},
            {"id": "murasaki", "name": "阿紫", "kind": "api", "enabled": True, "model": "deepseek-chat", "effort": "",
             "provider": "deepseek", "base_url": "", "aliases": [], "examples": ["好呀", "嗯嗯"], "activity": "high",
             "sleep": "1:00-8:30", "browse_topics": "", "proactive_topics": "老电影", **card},
            {"id": "blue", "name": "小蓝", "kind": "api", "enabled": False, "provider": "gemini", "model": "g"},
        ],
    })  # fmt: skip
    write(f, "chats/-100.jsonl", "\n".join(json.dumps(m, ensure_ascii=False) for m in [
        {"speaker_id": "user", "speaker_name": "小林", "text": "@大阪 晚上好", "mentions": ["osaka"], "ts": T},
        {"speaker_id": "osaka", "speaker_name": "大阪", "text": "晚上好～", "mentions": [], "ts": T + 5},
        {"speaker_id": "blue", "speaker_name": "小蓝", "text": "我被停用了", "mentions": [], "ts": T + 9},
    ]))  # fmt: skip
    write(f, "memory.json", {"items": [
        {"text": "小林在做后端开发", "scope": "all", "enabled": True, "status": "active", "about": "小林",
         "quote": "我是写后端的", "core": True, "created": T},
        {"text": "家里的猫叫豆豆", "scope": "all", "enabled": True, "status": "active", "about": "", "created": T},
        {"text": "早就不对了", "enabled": True, "status": "stale", "created": T},
    ]})  # fmt: skip
    write(
        f,
        "chronicle.json",
        {"moments": [{"title": "第一次合唱", "what": "大家一起唱了生日歌", "people": ["大阪", "阿紫"], "created": T}]},
    )
    write(f, "followups.json", {"followups": [
        {"text": "问小林面试怎么样", "due": T + 86400, "noted_by": "osaka", "status": "pending", "created": T},
        {"text": "问过了", "due": T, "noted_by": "osaka", "status": "done", "created": T},
    ]})  # fmt: skip
    write(f, "diary.json", {"entries": [
        {"member": "osaka", "title": "雨夜", "event": "下了一夜雨", "thoughts": "很安静", "at": T,
         "feelings": {"平静": 1}, "sources": [{"url": "https://x.test/rain", "title": "雨", "excerpt": "…"}]},
    ]})  # fmt: skip
    write(f, "journal.json", {"entries": [
        {"member": "murasaki", "title": "罗马假日", "summary": "一部老电影", "take": "公主很可爱", "url": "https://x.test/m",
         "read_level": "全文", "ts": T},
    ]})  # fmt: skip
    write(f, "life.json", {
        "interests": [{"owner": "osaka", "title": "木星的卫星", "goal": "认全四颗", "progress": "认得两颗", "status": "active", "created_at": T}],
        "discoveries": [{"owner": "murasaki", "title": "黑白片", "take": "光影好看", "summary": "", "created_at": T}],
        "artifacts": [
            {"owner": "osaka", "kind": "note", "title": "观星笔记", "file": "a1.md", "created_at": T},
            {"owner": "osaka", "kind": "reading", "title": "网页原文", "file": "a2.txt", "created_at": T},
        ],
        "threads": [{"members": ["osaka", "murasaki"], "subject": "看电影", "created_at": T,
                     "messages": [{"sender": "osaka", "text": "看电影吗", "ts": T}, {"sender": "murasaki", "text": "好", "ts": T}]}],
        "events": [{"member": "osaka", "action": "browse", "note": "读了点东西", "ts": T},
                   {"member": "murasaki", "action": "blocked", "note": "没做成", "ts": T}],
    })  # fmt: skip
    write(f, "life_artifacts/a1.md", "今晚看到了木卫一和木卫二。")
    write(f, "home.json", {
        "rooms": [
            {"id": "living", "name": "客厅", "icon": "🛋️", "shared": True, "size": [18, 12], "at": [12, 13], "level": 0, "kind": "room"},
            {"id": "bed-osaka", "name": "大阪的小窝", "icon": "🛏️", "shared": False, "size": [10, 10], "at": [0, 0], "level": 0, "kind": "room"},
            {"id": "hall-1", "name": "走廊", "icon": "", "shared": True, "size": [30, 3], "at": [0, 10], "level": 0, "kind": "hall"},
        ],
        "doors": [{"id": "d-1", "level": 0, "line": "z", "at": [3, 10], "width": 3}],
        "floors": [{"level": 0, "name": "一楼"}],
        "pieces": [
            {"id": "p-sofa", "type": "base/sofa-3", "room": "living", "at": [6, 1], "turn": 0, "color": "#8d6e63", "owner": ""},
            {"id": "p-desk", "type": "base/writing-desk", "room": "bed-osaka", "at": [6, 0], "turn": 0, "owner": "osaka"},
            {"id": "p-frame", "type": "base/frame", "room": "living", "wall": "back", "along": 4, "y": 1.2, "owner": ""},
            {"id": "p-loose", "type": "base/frame", "room": "living", "at": [1, 1], "turn": 0, "owner": ""},
            {"id": "p-what", "type": "base/hot-tub", "room": "living", "at": [1, 8], "turn": 0, "owner": ""},
        ],
        "looks": {"osaka": {"color": "#3366cc"}},
        "pictures": [],
    })  # fmt: skip
    return f


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    yield d
    d.close()


def fingerprint(folder):
    return {
        str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()
    }


def test_a_look_shows_what_would_come_and_writes_nothing(db, old):
    report = oldhome.run(db, old, write=False)
    assert report.counts["家人"] == 2 and report.counts["群聊消息"] == 2 and report.counts["模型连接"] == 2
    assert members.all_(db) == [] and connections.all_(db) == [] and plugins.enabled(db) == set()
    assert db.one("SELECT count(*) AS n FROM messages")["n"] == 0
    assert any("小蓝" in s for s in report.skipped)


def test_the_old_home_comes_over_and_the_old_folder_is_untouched(db, old):
    before = fingerprint(old)
    report = oldhome.run(db, old, write=True)
    assert fingerprint(old) == before
    assert list((db.path.parent / "backups").glob("before-import-*.db"))
    fam = {m["name"]: m for m in members.all_(db)}
    osaka, murasaki = fam["大阪"], fam["阿紫"]
    assert (osaka["tagline"], osaka["activity"], osaka["sleep"], osaka["color"]) == (
        "爱看星星",
        "low",
        "23:30-07:30",
        "#3366cc",
    )
    assert json.loads(osaka["aliases"]) == ["阪阪"] and osaka["interests"] == "天文、咖啡"
    assert (
        murasaki["examples"] == "好呀\n嗯嗯"
        and murasaki["interests"] == "老电影"
        and murasaki["sleep"] == "01:00-08:30"
    )
    cc = connections.get(db, osaka["connection_id"])
    ds = connections.get(db, murasaki["connection_id"])
    assert (cc["kind"], cc["model"], cc["effort"]) == ("claude_cli", "sonnet", "low") and "cli" in plugins.enabled(db)
    assert (ds["kind"], ds["base_url"], ds["api_key"], ds["model"]) == (
        "openai",
        "https://api.deepseek.com/v1",
        "",
        "deepseek-chat",
    )
    assert any("DeepSeek" in t and "key" in t for t in report.todo)
    said = db.all("SELECT * FROM messages ORDER BY id")
    assert [(m["speaker"], m["text"]) for m in said] == [("owner", "@大阪 晚上好"), (osaka["id"], "晚上好～")]
    assert json.loads(said[0]["mentions"]) == [osaka["id"]]
    assert any("1 条群聊消息" in s for s in report.skipped)


def test_memories_and_notes_say_where_they_came_from(db, old):
    oldhome.run(db, old, write=True)
    fam = {m["name"]: m["id"] for m in members.all_(db)}
    rows = db.all("SELECT * FROM memories ORDER BY id")
    by_text = {m["text"]: m for m in rows}
    fact = by_text["小林在做后端开发"]
    assert (fact["scope"], fact["about"], fact["importance"], fact["quote"]) == ("family", "owner", 3, "我是写后端的")
    assert fact["pinned"] == 1  # core there, 常驻 here
    assert memory.source_words(fact) == "从旧家搬来（记住的事）" and "早就不对了" not in by_text
    assert by_text["第一次合唱：大家一起唱了生日歌（大阪、阿紫）"]["scope"] == "family"
    (thread,) = [m for m in rows if m["layer"] == "thread"]
    assert (thread["member"], thread["due"], thread["text"]) == (fam["大阪"], T + 86400, "问小林面试怎么样")
    assert by_text["我在研究：木星的卫星（想做到：认全四颗），进展：认得两颗"]["member"] == fam["大阪"]
    assert by_text["发现：黑白片——光影好看"]["member"] == fam["阿紫"]
    assert by_text["和阿紫私下聊了「看电影」"]["source"].startswith("talk:")
    notes = {n["title"]: n for n in db.all("SELECT * FROM notes")}
    assert set(notes) == {"雨夜", "罗马假日", "观星笔记"}  # the copied web page stays behind
    assert notes["雨夜"]["text"] == "下了一夜雨\n\n很安静\n\n（平静）" and notes["罗马假日"]["kind"] == "reading"
    assert notes["观星笔记"]["text"] == "今晚看到了木卫一和木卫二。"
    (talk,) = db.all("SELECT * FROM talks")
    assert json.loads(talk["members"]) == [fam["大阪"], fam["阿紫"]]
    acts = db.all("SELECT member, action, status, summary FROM activities ORDER BY id")
    assert [(a["action"], a["status"]) for a in acts] == [("read", "done"), ("rest", "failed")]


def test_the_house_keeps_its_plan_and_what_furniture_still_fits(db, old):
    report = oldhome.run(db, old, write=True)
    house = House(db)
    osaka = next(m for m in members.all_(db) if m["name"] == "大阪")
    room = house.room(bedroom(osaka["id"]))
    assert (room["name"], room["owner"], room["shared"]) == ("大阪的小窝", osaka["id"], False)
    kinds = {p["id"]: p for p in house.pieces}
    assert kinds["p-sofa"]["type"] == "base/sofa" and kinds["p-desk"]["type"] == "base/desk"
    assert kinds["p-desk"]["room"] == bedroom(osaka["id"]) and kinds["p-desk"]["owner"] == osaka["id"]
    assert kinds["p-frame"]["wall"] == "back" and "p-loose" not in kinds and "p-what" not in kinds
    assert any("挂的东西没挂在墙上" in s for s in report.skipped) and any("没有这种家具" in s for s in report.skipped)
    assert osaka["id"] in house.where  # everyone has a place


def test_only_once_and_only_from_an_old_home(db, old, tmp_path):
    with pytest.raises(oldhome.CannotImport, match="不像旧家"):
        oldhome.run(db, tmp_path, write=False)
    oldhome.run(db, old, write=True)
    with pytest.raises(oldhome.CannotImport, match="已经有家人"):
        oldhome.run(db, old, write=False)


def test_the_command_looks_first_and_moves_with_yes(tmp_path, old, capsys):
    home = tmp_path / "cmd-home"
    home.mkdir()
    main(["--data-dir", str(home), "--import-old", str(old)])
    out = capsys.readouterr().out
    assert "只是看一遍" in out and "家人：2" in out and "--yes" in out
    main(["--data-dir", str(home), "--import-old", str(old), "--yes"])
    assert "搬好了" in capsys.readouterr().out
    d = Database.open(home)
    assert len(members.all_(d)) == 2 and not owner.is_set_up(d)
    d.close()


def test_the_old_tools_come_over_running_from_here(db, tmp_path):
    from nookling import tools

    f = tmp_path / "old-tools"
    write(f, "settings.json", {
        "participants": [{"id": "osaka", "name": "大阪", "kind": "none"}],
        "functions": {"web.read": ["tool:reader"]},
        "tools": [
            {"id": "reader", "name": "读帖子", "enabled": True, "transport": "stdio", "command": "uv",
             "args": ["run", "--script", "D:/old/src/nookling/mcp_servers/reader.py"], "allowed": ["read_post"], "members": ["osaka", "gone"], "timeout": 120},
            {"id": "old-sse", "name": "旧的", "transport": "sse", "url": "https://x.test/sse", "allowed": []},
        ],
    })  # fmt: skip
    report = oldhome.run(db, f, write=True)
    (reader,) = tools.servers(db)
    osaka = members.all_(db)[0]
    assert reader["args"][-1] == str(tools.BUILT_IN / "reader.py") and "members" not in reader
    computer = House(db).all_kinds()["base/computer"]  # it sat on no furniture: it goes on the computers
    assert "function" not in reader and computer["tools"] == ["reader"]
    house = House(db)
    house.ensure(members.all_(db))  # the old home had no house: a new one, with a computer in the living room
    tools.move_to_pieces(db, house)  # as when the home starts
    assert {s["id"] for s, _ in tools.usable(db, osaka["id"], house)} == {"reader"}
    assert reader["tools"][0] == {
        "name": "read_post",
        "description": "",
        "schema": {"type": "object", "properties": {}},
        "mode": "read",
    }
    assert any("sse" in s for s in report.skipped) and any("看看有哪些工具" in t for t in report.todo)


def test_catching_up_brings_only_what_happened_since(db, old, tmp_path):
    import time as clock

    with pytest.raises(oldhome.CannotImport, match="不是从旧家导进来的"):
        oldhome.catch_up(db, old, write=False)
    oldhome.run(db, old, write=True)
    later = clock.time() + 100
    with open(old / "chats" / "-100.jsonl", "a", encoding="utf-8") as f:
        f.write(
            "\n"
            + json.dumps(
                {"speaker_id": "osaka", "speaker_name": "大阪", "text": "我回来啦", "mentions": [], "ts": later},
                ensure_ascii=False,
            )
        )
    diary = json.loads((old / "diary.json").read_text(encoding="utf-8"))
    diary["entries"].append(
        {
            "member": "osaka",
            "title": "新的一天",
            "event": "晴",
            "thoughts": "",
            "at": later,
            "feelings": {},
            "sources": [],
        }
    )
    write(old, "diary.json", diary)
    look = oldhome.catch_up(db, old, write=False)
    assert dict(look.counts) == {"群聊消息": 1, "笔记": 1, "记忆": 1}
    assert db.one("SELECT count(*) AS n FROM messages")["n"] == 2  # a look writes nothing
    oldhome.catch_up(db, old, write=True)
    osaka = next(m for m in members.all_(db) if m["name"] == "大阪")
    last = db.one("SELECT * FROM messages ORDER BY id DESC LIMIT 1")
    assert (last["speaker"], last["text"]) == (osaka["id"], "我回来啦")
    assert oldhome.catch_up(db, old, write=True).counts == {}  # nothing new the second time
    other = tmp_path / "elsewhere"
    other.mkdir()
    write(other, "settings.json", {"participants": []})
    with pytest.raises(oldhome.CannotImport, match="接着搬也要从那里"):
        oldhome.catch_up(db, other, write=False)

"""画画 (n4h-drawing.md): a member is asked for a picture in the family chat, draws it with the brush, and posts it."""

import asyncio
import json
import random

import pytest

from nookling import connections, homeclock, members, oldhome, owner, plugins
from nookling import life as life_mod
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.gateway import ModelError
from nookling.house import House
from nookling.life import Life
from nookling.plugins import drawing
from nookling.plugins.drawing import codex
from nookling.plugins.stickers import library

PNG = b"\x89PNG\r\n\x1a\n" + b"picture"


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def household(db):
    plugins.switch(db, "cli", True)
    api = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    cx = connections.add(db, {"name": "cx", "kind": "codex_cli", "model": ""})
    a = members.add(db, {"name": "大阪", "connection_id": api["id"], "appearance": "短发，红色围巾"})
    b = members.add(db, {"name": "阿紫", "connection_id": api["id"]})
    plugins.switch(db, "drawing", True)
    return a, b, cx


@pytest.fixture
def brush(monkeypatch, tmp_path):
    """The brush, without Codex: each picture a file, or the trouble it is told to have."""
    drawn = []

    async def draw(db, conn, prompt, *, member, by_owner):
        drawn.append({"conn": conn["id"], "prompt": prompt, "member": member, "by_owner": by_owner})
        if brush.trouble:
            raise ModelError(brush.trouble)
        picture = tmp_path / f"drawn-{len(drawn)}.png"
        picture.write_bytes(PNG)
        return picture

    brush.trouble = ""
    brush.drawn = drawn
    monkeypatch.setattr(codex, "draw", draw)
    return brush


def at_home(db, answer):
    """The chat and the life layer, wired the way the app does: what she takes on is done in the background."""
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        ask.prompts.append((member["name"], prompt))
        return answer(member)

    ask.prompts = []
    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=ask)
    jobs = []
    chat.wants = lambda m, word, details: jobs.append(
        asyncio.get_running_loop().create_task(life.do(m, word, trigger="群里有人请她", details=details))
    )
    return chat, life, jobs, ask


async def settle(chat, jobs):
    await chat.wait_idle()
    done = [await j for j in jobs]
    await chat.wait_idle()
    return done


def test_settings_pick_the_brush_and_check_what_is_given(db):
    a, b, cx = household(db)
    view = drawing.Settings.change(db, {"members": [b["id"]], "per_day": 3})
    assert (view["members"], view["per_day"], view["brush"]) == ([b["id"]], 3, cx["id"])  # the only Codex one
    assert view["brushes"] == [{"id": cx["id"], "name": "cx"}] and view["today"] == {b["id"]: 0}
    for bad in ({"members": ["m-nobody"]}, {"per_day": 50}, {"per_day": "lots"}, {"brush": 99}):
        with pytest.raises(ValueError):
            drawing.Settings.change(db, bad)
    assert drawing.Settings.change(db, {"style": "  "})["style"] == drawing.STYLE  # empty: the default
    db.execute("INSERT INTO drawings (at, member, label, description) VALUES (?, ?, '猫', '一只猫')", (1.0, b["id"]))
    (cut,) = drawing.Settings.view(db)["recent"]
    assert cut["error"] == "没画完（家里中途停了）"  # the home stopped while she drew


def test_who_draws_is_told_how_the_others_whom_to_ask(db):
    a, b, cx = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    hers, theirs = drawing.Chat.prompt(db, members.get(db, b["id"])), drawing.Chat.prompt(db, members.get(db, a["id"]))
    assert "[画:名字|画面描述]" in hers and "[画:表情:名字|画面描述]" in hers and "今天你还能画 5 张" in hers
    assert "大阪：短发，红色围巾" in hers  # how the family look, for drawing them
    assert "阿紫会画画" in theirs and "[画:" not in theirs
    connections.remove(db, cx["id"])
    assert drawing.Chat.prompt(db, members.get(db, b["id"])) == ""  # no brush, no drawing


def test_the_tag_is_taken_out_and_becomes_the_drawing_she_took_on(db):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    text, after = drawing.Chat.reply(db, b, "行，等我一会儿 [画:表情:偷看|阿紫从门后探出半个头，写着「我看见了」]")
    assert text == "行，等我一会儿"
    assert after == [
        {
            "do": "draw",
            "notice": "🖌 阿紫在画：偷看",
            "details": {
                "label": "偷看",
                "description": "阿紫从门后探出半个头，写着「我看见了」",
                "sticker": True,
                "in_chat": True,
            },
        }
    ]
    assert drawing.Chat.reply(db, a, "好 [画:猫|一只猫]") == ("好", [])  # not hers to draw: only the tag goes


def test_asked_in_the_chat_she_draws_it_and_posts_it(db, brush):
    a, b, cx = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    chat, life, jobs, ask = at_home(db, lambda m: "行，等我一会儿 [画:晒太阳|大阪在窗边晒太阳，眯着眼]"
                                    if m["name"] == "阿紫" else "[PASS]")  # fmt: skip

    async def go():
        chat.say("@阿紫 给大阪画张晒太阳的图吧")
        return await settle(chat, jobs)

    (done,) = asyncio.run(go())
    said = [(m.text, m.image) for m in chat.messages if m.speaker_id == b["id"]]
    assert said[0] == ("行，等我一会儿", "")
    text, image = said[1]
    assert text == "画好了 @小林，「晒太阳」。" and image.startswith("dr-") and image.endswith(".png")
    assert (db.path.parent / "images" / image).read_bytes() == PNG
    assert any(n["text"] == "🖌 阿紫在画：晒太阳" for n in chat.notices)
    (row,) = db.all("SELECT * FROM drawings")
    assert (row["member"], row["asked_by"], row["label"], row["ok"], row["file"]) == (
        b["id"],
        "owner",
        "晒太阳",
        1,
        image,
    )
    assert row["message"] == next(m.id for m in chat.messages if m.image == image)
    (call,) = brush.drawn
    assert call["conn"] == cx["id"] and call["by_owner"] and "大阪在窗边晒太阳" in call["prompt"]
    assert "大阪：短发，红色围巾" in call["prompt"] and drawing.STYLE in call["prompt"]
    assert (done["status"], done["action"], done["summary"]) == ("done", "draw", "画了一张「晒太阳」（小林要的）")
    # the others can't see it, so they are told what it shows
    posted = next(m for m in chat.messages if m.image == image)
    assert (
        chat._seen(posted).text
        == "画好了 @小林，「晒太阳」。（附图：阿紫画的「晒太阳」，画的是大阪在窗边晒太阳，眯着眼）"
    )
    assert not library.load(db)["stickers"]  # not asked as a sticker: only when the owner keeps it
    sticker = drawing.make_sticker(db, row["id"])
    assert sticker["label"] == "晒太阳" and drawing.make_sticker(db, row["id"])["id"] == sticker["id"]  # once
    assert len(library.load(db)["stickers"]) == 1


def test_a_sticker_goes_into_the_library_under_a_name_of_its_own(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    library.add_sticker(db, "old.png", PNG, "偷看")
    chat, life, jobs, _ = at_home(db, lambda m: "好 [画:表情:偷看|探头]" if m["name"] == "阿紫" else "[PASS]")

    async def go():
        chat.say("@阿紫 画个偷看的表情")
        return await settle(chat, jobs)

    (done,) = asyncio.run(go())
    assert [s["label"] for s in library.load(db)["stickers"]] == ["偷看", "偷看2"]
    assert done["summary"] == "画了一张「偷看」（小林要的），存成了表情包"
    assert chat.messages[-1].text == "画好了 @小林，「偷看」，存进表情包了，拿去用。"


def test_a_drawing_that_does_not_come_out_is_said_so(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    brush.trouble = "Codex 出错了"
    chat, life, jobs, _ = at_home(db, lambda m: "好 [画:猫|一只猫]" if m["name"] == "阿紫" else "[PASS]")

    async def go():
        chat.say("@阿紫 画只猫")
        return await settle(chat, jobs)

    (done,) = asyncio.run(go())
    assert chat.messages[-1].text == "「猫」这张翻车了，没画出来" and not chat.messages[-1].image
    assert any("Codex 出错了" in n["text"] for n in chat.notices)
    assert done["status"] == "failed" and "Codex 出错了" in done["reason"]
    assert db.one("SELECT ok, error FROM drawings") == {"ok": 0, "error": "Codex 出错了"}


def test_a_day_has_only_so_many(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]], "per_day": 1})
    chat, life, jobs, _ = at_home(db, lambda m: "好 [画:猫|一只猫]" if m["name"] == "阿紫" else "[PASS]")

    async def go():
        chat.say("@阿紫 画只猫")
        return await settle(chat, jobs)

    asyncio.run(go())
    assert "画不动了" in drawing.Chat.prompt(db, members.get(db, b["id"]))
    assert drawing.Chat.reply(db, b, "好 [画:狗|一只狗]") == ("好", [])
    with pytest.raises(ValueError, match="画满了"):
        asyncio.run(drawing._draw(life, members.get(db, b["id"]), {"label": "狗", "description": "一只狗"}))


def test_the_brush_runs_codex_with_only_its_image_tool(db, monkeypatch, tmp_path):
    a, b, cx = household(db)
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    seen = {}

    async def run(cmd, stdin_text, cwd, env=None, timeout=0):
        seen.update(cmd=cmd, stdin=stdin_text, cwd=cwd)
        folder = home / "generated_images" / "t-1"
        folder.mkdir(parents=True)
        (folder / "exec-1.png").write_bytes(PNG)
        return "\n".join(
            json.dumps(e)
            for e in [
                {"type": "thread.started", "thread_id": "t-1"},
                {
                    "type": "turn.completed",
                    "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 7},
                },
            ]
        )

    monkeypatch.setattr(codex.run, "run", run)
    monkeypatch.setattr(codex.run, "command", lambda name, given="": ["codex"])
    picture = asyncio.run(codex.draw(db, cx, "画一只猫", member=b["id"], by_owner=True))
    assert picture == home / "generated_images" / "t-1" / "exec-1.png" and seen["stdin"] == "画一只猫"
    cmd = seen["cmd"]
    disabled = {cmd[i + 1] for i, x in enumerate(cmd) if x == "--disable"}
    assert "image_generation" not in disabled and "code_mode_host" not in disabled
    assert {"shell_tool", "unified_exec", "view_image", "browser_use", "computer_use"} <= disabled
    assert {
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        'sandbox_mode="read-only"',
        'web_search="disabled"',
    } <= set(cmd)
    assert seen["cwd"] == db.path.parent / "plugins" / "drawing"
    call = db.one("SELECT * FROM calls")
    assert (call["purpose"], call["member"], call["input_tokens"], call["cache_read_tokens"], call["ok"]) == (
        "draw",
        b["id"],
        60,
        40,
        1,
    )


def test_no_picture_is_an_error_in_the_ledger(db, monkeypatch, tmp_path):
    a, b, cx = household(db)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))

    async def run(cmd, stdin_text, cwd, env=None, timeout=0):
        return json.dumps({"type": "thread.started", "thread_id": "t-2"})

    monkeypatch.setattr(codex.run, "run", run)
    monkeypatch.setattr(codex.run, "command", lambda name, given="": ["codex"])
    with pytest.raises(ModelError, match="没有画出图片"):
        asyncio.run(codex.draw(db, cx, "画一只猫", member=b["id"], by_owner=False))
    assert db.one("SELECT ok, error FROM calls") == {"ok": 0, "error": "没有画出图片"}
    assert codex.drawn("../escape", 0) is None


def test_the_old_drawings_come_over(tmp_path):
    old = tmp_path / "old"
    (old / "stickers").mkdir(parents=True)
    (old / "stickers" / "a1.png").write_bytes(PNG)
    (old / "settings.json").write_text(json.dumps({"participants": [
        {"id": "codex", "name": "阿紫", "kind": "none", "can_draw": True, "draws_per_day": 3},
        {"id": "deepseek", "name": "大阪", "kind": "none"}], "prompts": {"owner_name": "小林"}}), encoding="utf-8")  # fmt: skip
    (old / "stickers.json").write_text(json.dumps({"stickers": [
        {"id": "a1", "file": "a1.png", "label": "偶尔趴一下", "enabled": True, "members": [], "tg_ids": []}]}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
    (old / "drawings.json").write_text(json.dumps({"items": [
        {"ts": 100.0, "drawer": "codex", "requester": "大阪", "label": "偶尔趴一下", "description": "趴着", "ok": True},
        {"ts": 200.0, "drawer": "codex", "requester": "小林", "label": "尾巴", "description": "藏尾巴", "ok": True},
    ]}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
    (tmp_path / "new").mkdir()
    db = Database.open(tmp_path / "new")
    report = oldhome.run(db, old, write=True)
    zi, osaka = (next(m for m in members.all_(db) if m["name"] == n) for n in ("阿紫", "大阪"))
    rows = db.all("SELECT member, asked_by, label, ok, file, sticker FROM drawings ORDER BY at")
    assert rows == [
        {
            "member": zi["id"],
            "asked_by": osaka["id"],
            "label": "偶尔趴一下",
            "ok": 1,
            "file": "st-a1.png",
            "sticker": "a1",
        },
        {"member": zi["id"], "asked_by": "owner", "label": "尾巴", "ok": 1, "file": "", "sticker": ""},  # gone since
    ]
    s = drawing.settings(db)
    assert (s["members"], s["per_day"]) == ([zi["id"]], 3) and "drawing" in plugins.enabled(db)
    assert report.counts["画过的画"] == 2
    oldhome.catch_up(db, old, write=True)
    assert len(db.all("SELECT id FROM drawings")) == 2  # not twice
    # A home imported before drawing came: the first catch-up brings them all, old as they are.
    db.execute("DELETE FROM drawings")
    assert oldhome.catch_up(db, old, write=True).counts["画过的画"] == 2
    db.close()


# ---- H2: drawing on her own ----


def on_her_own(db, idea: dict, decision: dict | None = None):
    """The life layer with a member who, asked what she'd like to do, draws; and what she thinks up for it."""
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        ask.prompts.append(prompt)
        if "现在想做什么" in prompt:
            return json.dumps(decision or {"action": "draw", "reason": "想画画", "topic": "窗外的雨"})
        if "你决定画一张画" in prompt:
            return json.dumps(idea, ensure_ascii=False)
        return "[PASS]"

    ask.prompts = []
    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    return Life(db, house, chat, ask=ask), chat, ask


RAIN = {
    "label": "窗外的雨",
    "description": "雨滴打在窗户上，屋里一盏暖黄的灯",
    "text": "今天一直下雨，想把这种安静画下来。",
}


def test_she_chooses_to_draw_and_it_becomes_her_note(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, chat, ask = on_her_own(db, {**RAIN, "share": False})
    assert "- draw：画一张画" in asyncio.run(life._context(members.get(db, b["id"]), members.all_(db), []))
    done = asyncio.run(life.run(members.get(db, b["id"])))
    assert (done["status"], done["action"], done["summary"]) == ("done", "draw", "画了一张画「窗外的雨」")
    assert "你决定画一张画：窗外的雨" in ask.prompts[1] and "说够了" not in ask.prompts[1]
    note = db.one("SELECT * FROM notes")
    assert (note["kind"], note["title"], note["text"]) == ("drawing", "窗外的雨", "今天一直下雨，想把这种安静画下来。")
    assert note["image"].startswith("dr-") and done["ref"] == f"note:{note['id']}"
    row = db.one("SELECT * FROM drawings")
    assert (row["asked_by"], row["note"], row["message"], row["file"]) == ("", note["id"], None, note["image"])
    assert not brush.drawn[0]["by_owner"] and "雨滴打在窗户上" in brush.drawn[0]["prompt"]
    assert drawing.picture_of(db, done["ref"]) == note["image"]  # the 动态 shows it
    assert any("画了一张画「窗外的雨」" in m["text"] for m in db.all("SELECT text FROM memories"))
    assert not chat.messages  # kept to herself


def test_she_may_show_it_in_the_chat_as_one_of_her_shares(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, chat, _ = on_her_own(db, {**RAIN, "share": True, "message": "下雨天画的，你们看"})

    async def go():
        done = await life.run(members.get(db, b["id"]))
        await chat.wait_idle()
        return done

    done = asyncio.run(go())
    assert done["summary"] == "画了一张画「窗外的雨」，发到了群里"
    posted = chat.messages[0]
    assert (posted.speaker_id, posted.text) == (b["id"], "下雨天画的，你们看") and posted.image.startswith("dr-")
    assert drawing.shared_today(db, b["id"]) == 1 and drawing._shares_left(life, b["id"]) == life_mod.SHARES_PER_DAY - 1
    assert "附图：阿紫画的「窗外的雨」" in chat._seen(posted).text


def test_no_shares_left_she_keeps_it(db, brush, monkeypatch):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, chat, ask = on_her_own(db, {**RAIN, "share": True, "message": "看"})
    monkeypatch.setattr(life, "shares_today", lambda mid: life_mod.SHARES_PER_DAY)
    done = asyncio.run(life.run(members.get(db, b["id"])))
    assert done["summary"] == "画了一张画「窗外的雨」" and not chat.messages
    assert "share 只能写 false" in ask.prompts[1]


def test_drawing_is_on_her_menu_only_while_she_can(db, brush):
    a, b, cx = household(db)
    life, _, _ = on_her_own(db, RAIN)
    menu = lambda m: life.plugin_menu(members.get(db, m["id"]))  # noqa: E731
    assert "draw" not in menu(b)  # not allowed
    drawing.Settings.change(db, {"members": [b["id"]], "per_day": 1})
    assert "今天还能画 1 张" in menu(b)["draw"] and "draw" not in menu(a)
    asyncio.run(life.run(members.get(db, b["id"])))
    assert "draw" not in menu(b)  # drawn her one for today
    drawing.Settings.change(db, {"per_day": 5})
    connections.remove(db, cx["id"])
    assert "draw" not in menu(b)  # no brush


def test_the_owner_has_her_draw_one_now(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, chat, ask = on_her_own(db, RAIN)
    done = asyncio.run(life.do(members.get(db, b["id"]), "draw", trigger="主人让她画一张", details={"topic": "一只猫"}))
    assert done["status"] == "done" and done["reason"] == "主人让她画一张"
    assert "你决定画一张画：一只猫" in ask.prompts[0] and brush.drawn[0]["by_owner"]
    assert db.one("SELECT kind FROM notes")["kind"] == "drawing"


def test_nothing_thought_up_or_drawn_is_said_so(db, brush):
    a, b, _ = household(db)
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, _, _ = on_her_own(db, {"label": "", "description": ""})
    done = asyncio.run(life.run(members.get(db, b["id"])))
    assert (done["status"], done["reason"]) == ("failed", "想画画，但没想好画什么")
    life, _, _ = on_her_own(db, RAIN)
    brush.trouble = "Codex 出错了"
    done = asyncio.run(life.run(members.get(db, b["id"])))
    assert done["status"] == "failed" and "没画出「窗外的雨」：Codex 出错了" in done["reason"]
    assert not db.all("SELECT id FROM notes")


def test_the_page_starts_one_shows_them_and_keeps_one_as_a_sticker(db, brush):
    from fastapi.testclient import TestClient

    from nookling.app import create_app

    a, b, _ = household(db)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    said = c.post("/api/drawings/start", json={"member": b["id"]})
    assert said.status_code == 400 and "允许阿紫画画" in said.json()["detail"]
    assert c.post("/api/drawings/start", json={"member": "m-nobody"}).status_code == 404
    assert c.post("/api/drawings/sticker", json={"file": "st-x.png"}).status_code == 404
    drawing.Settings.change(db, {"members": [b["id"]]})
    life, _, _ = on_her_own(db, {**RAIN, "share": False})
    done = asyncio.run(life.run(members.get(db, b["id"])))
    (item,) = c.get("/api/feed").json()["items"]
    assert item["ref"] == done["ref"] and item["image"].startswith("dr-") and item["label"] == "画画"
    kept = c.post("/api/drawings/sticker", json={"file": item["image"]}).json()
    assert kept["label"] == "窗外的雨" and library.load(db)["stickers"][0]["id"] == kept["sticker"]

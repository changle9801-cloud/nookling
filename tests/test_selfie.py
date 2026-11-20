"""随手自拍 (lively.md, 88): she takes a close photo of herself, or of one awake in her room, whenever she likes;
looks at it; sends it to the family chat with a line, or keeps it. The others read it there in words."""

import json
from pathlib import Path

from PIL import Image
from test_frames import h  # noqa: F401  (the fixture)

from nookling import looks, members, memory, plugins
from nookling.plugins import frames


def camera(home, says):
    """The hidden browser's part, with who the camera is on; and her model, looking at what it took."""

    async def capture(data_dir, member_id, room, who="", held=False):
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-shot-{len(home.shots)}.png"
        Image.new("RGB", (32, 24), (200, 150, 120)).save(shot, "PNG")
        home.shots.append((member_id, room, who))
        home.held = held
        return shot

    async def ask_image(member, system, prompt, picture):
        if "现在想做什么" in prompt:  # deciding, with a look round the room
            return json.dumps(home.next[member["name"]], ensure_ascii=False)
        home.prompts.append((member["name"], prompt))
        assert Path(picture).is_file()
        return json.dumps(says, ensure_ascii=False)

    home.life.capture, home.life.ask_image = capture, ask_image


def sent(db):
    return [dict(r) for r in db.all("SELECT speaker, text, image FROM messages WHERE image != '' ORDER BY id")]


def test_she_takes_one_of_herself_looks_at_it_and_sends_it_to_the_chat(h):  # noqa: F811
    a, db = h.a, h.db
    camera(h, {"noticed": "头发翘起来一撮", "message": "随手一张，别笑", "felt": "还行"})
    looks.saw(db, a["id"], "橘色长卷发，向日葵发饰", looks.wearing(db, a), 1.0)
    h.house.wander(a["id"], "stand", "living")
    assert "随手自拍" in (frames._selfie_line(db, members.get(db, a["id"])) or "")
    done = h.run(a, action="selfie", reason="想拍一张")
    assert done["status"] == "done", done
    assert done["summary"] == "自拍了一张，发到群里：随手一张，别笑"
    assert h.shots[-1] == (a["id"], "living", a["id"]) and h.held  # she holds it herself, where she is
    (prompt,) = [p for n, p in h.prompts if "附图就是刚拍的这张" in p]
    assert prompt.startswith(
        "你举着手机给自己拍了一张，镜头离你一臂远。（你现在的打扮，照镜子时写下的：橘色长卷发，向日葵发饰）"
    )
    (message,) = sent(db)
    assert message["speaker"] == a["id"] and message["text"] == "随手一张，别笑"
    assert message["image"].startswith("ph-self-") and (db.path.parent / "images" / message["image"]).is_file()
    # The others read it in words.
    said = plugins.chat_picture(db, message["image"])
    assert said.startswith("附图：大阪的自拍，她自己举着拍的，离得近")
    assert "照片里的人是这身打扮：橘色长卷发，向日葵发饰" in said and "大阪自己说拍出来：头发翘起来一撮" in said
    mine = [m["text"] for m in memory.visible(db, a["id"]) if m["layer"] == "experience"]
    assert "自拍了一张，发到群里：随手一张，别笑（拍出来：头发翘起来一撮）" in mine


def test_not_liking_it_she_keeps_it_and_nothing_is_sent(h):  # noqa: F811
    a, db = h.a, h.db
    camera(h, {"noticed": "糊了", "message": "", "felt": ""})
    h.house.wander(a["id"], "stand", "living")
    done = h.run(a, action="selfie")
    assert done["summary"] == "自拍了一张，自己留着" and sent(db) == []


def test_of_another_in_her_room_and_so_many_a_day(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    camera(h, {"noticed": "她在笑", "message": "抓拍阿紫", "felt": ""})
    h.house.wander(a["id"], "stand", "living")
    h.house.wander(b["id"], "stand", "kitchen")
    done = h.run(a, action="selfie", of="阿紫")
    assert done["status"] == "failed" and "阿紫这会儿不在你这间屋" in done["reason"]
    h.house.wander(b["id"], "stand", "living")
    done = h.run(a, action="selfie", of="阿紫")
    assert done["summary"] == "给阿紫拍了一张照片，发到群里：抓拍阿紫"
    assert h.shots[-1] == (a["id"], "living", b["id"])
    assert plugins.chat_picture(db, sent(db)[-1]["image"]).startswith("附图：大阪给阿紫拍的照片")
    assert any(m["text"] == "大阪给你拍了一张照片" for m in memory.visible(db, b["id"]))
    for _ in range(frames.SELFIES_PER_DAY - 1):
        assert h.run(a, action="selfie")["status"] == "done"
    assert frames._selfie_line(db, members.get(db, a["id"])) is None
    done = h.run(a, action="selfie")
    assert done["status"] == "failed" and f"今天已经拍过 {frames.SELFIES_PER_DAY} 张了" in done["reason"]


def test_she_holds_it_herself_and_gets_up_first_if_she_says(h, monkeypatch):  # noqa: F811
    a = h.a
    monkeypatch.setattr(frames, "POSE_SECONDS", 0.0)
    camera(h, {"noticed": "这回全身都拍到了", "message": "", "felt": ""})
    seat = h.house.free_seats("living", a["id"])[0]
    h.house.wander(a["id"], "seat", *seat)
    done = h.run(a, action="selfie", stand=True)
    assert done["status"] == "done" and h.held
    assert h.house.where[a["id"]]["pose"] == "stand" and h.house.where[a["id"]]["room"] == "living"
    (prompt,) = [p for n, p in h.prompts if "附图就是刚拍的这张" in p]
    assert prompt.startswith("你先站了起来，举着手机给自己拍了一张")

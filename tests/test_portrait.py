"""A photo of one of them to hang (lively.md, 87): of herself, or of one awake in the room she is in; the picture of
her model alone, standing, from in front (lively.md, 99); hung in a frame, and told as what it is when they go up
to it."""

import asyncio
from pathlib import Path

from PIL import Image
from test_frames import h  # noqa: F401  (the fixture)

from nookling import members, memory, things
from nookling.house import bedroom
from nookling.plugins import frames


def camera(home):
    """The hidden browser's part, with who the camera is on."""

    async def capture(data_dir, member_id, room, who=""):
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-shot-{len(home.shots)}.png"
        Image.new("RGB", (32, 24), (90, 120, 200)).save(shot, "PNG")
        home.shots.append((member_id, room, who))
        return shot

    async def portrait(data_dir, member_id, version):
        folder = Path(data_dir) / "images"
        folder.mkdir(parents=True, exist_ok=True)
        shot = folder / f"ph-figure-{member_id}.png"
        Image.new("RGB", (24, 32), (230, 220, 200)).save(shot, "PNG")
        home.drawn = [*getattr(home, "drawn", []), (member_id, version)]
        return shot

    home.life.capture, home.life.portrait = capture, portrait


def test_she_takes_a_close_photo_of_herself_and_hangs_it(h):  # noqa: F811
    a, db = h.a, h.db
    camera(h)
    h.house.wander(a["id"], "stand", bedroom(a["id"]))
    spot = h.frame("living")
    done = h.run(a, action="hang", thing=spot["id"], picture="portrait", title="", reason="一人一张")
    assert done["status"] == "done", done
    assert done["summary"] == "在客厅的画框里挂了《大阪》，是自己的单人照"
    assert h.drawn[-1][0] == a["id"] and not any(who for *_, who in h.shots)  # her model, no camera round her
    assert (db.path.parent / "images" / f"ph-figure-{a['id']}.png").is_file()  # kept: it is the model's own
    state = things.get(db, spot["id"])["state"]
    assert state["who"] == ["大阪"] and state["from"] == f"portrait:{a['id']}" and state["file"].startswith("ph-wall-")
    said, kind = frames.about(db, things.get(db, spot["id"]), h.b, state["at"])
    assert kind == "portrait" and "是大阪的单人照：只有一个人，站着，正面全身，素色的底。" in said
    said, _ = frames.about(db, things.get(db, spot["id"]), a, state["at"])
    assert "是你的单人照" in said
    assert '"portrait"' in h.line(a) and '"of"' in h.line(a)  # offered


def test_of_another_she_must_be_in_the_room_and_awake(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    camera(h)
    spot = h.frame("living")
    h.house.wander(a["id"], "stand", "living")
    h.house.wander(b["id"], "stand", "kitchen")
    done = h.run(a, action="hang", thing=spot["id"], picture="portrait", of="阿紫", title="阿紫")
    assert done["status"] == "failed" and "阿紫这会儿不在你这间屋" in done["reason"]
    h.house.wander(b["id"], "stand", "living")
    done = h.run(a, action="hang", thing=spot["id"], picture="portrait", of="阿紫", title="阿紫")
    assert done["status"] == "done" and done["summary"] == "在客厅的画框里挂了《阿紫》，是给阿紫拍的单人照"
    assert h.drawn[-1][0] == b["id"]
    assert any(m["text"] == "大阪给你拍了一张单人照" for m in memory.visible(db, b["id"]))
    done = h.run(a, action="hang", thing=spot["id"], picture="portrait", of="小明", title="")
    assert done["status"] == "failed" and "不知道要拍谁" in done["reason"]
    assert members.get(db, b["id"])


def test_looking_at_her_own_portrait_she_is_not_asked_where_she_is_in_it(h):  # noqa: F811
    a, db = h.a, h.db
    camera(h)
    h.house.wander(a["id"], "stand", "living")
    spot = h.frame("living")
    h.run(a, action="hang", thing=spot["id"], picture="portrait", title="我")
    h.prompts.clear()
    asyncio.run(h.life._look_picture(members.get(db, a["id"]), members.all_(db), things.get(db, spot["id"])))
    (prompt,) = [p for _, p in h.prompts if "走到墙边看了看" in p]
    assert "、你自己在哪儿" not in prompt and "单人照" in prompt

"""Who is who in a picture on the wall (lively.md, 81): going up to one, she is told how each one in it looks, as
each wrote it down in front of the mirror; a photo of a room keeps where each one was when it was taken."""

from test_frames import h  # noqa: F401  (the fixture)

from nookling import looks, things
from nookling.plugins import frames

HEAD = "里面的人现在的样子（各人自己照镜子写下的，认人就靠这个）："


def test_a_room_photo_keeps_where_each_one_was(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    h.house.wander(a["id"], "stand", "living")
    seat, use = h.house.free_seats("living")[0]
    h.house.wander(b["id"], "seat", seat, use)
    sat = h.house.describe(b["id"]).partition("，")[2]
    assert sat.startswith("坐在")
    spot = h.frame("living")
    h.run(a, action="hang", thing=spot["id"], picture="photo", title="今天的客厅", reason="")
    state = things.get(db, spot["id"])["state"]
    assert state["seats"] == {"大阪": "站着", "阿紫": sat}
    # Going up to it, each is told where each one was, herself as 你.
    said, kind = frames.about(db, things.get(db, spot["id"]), a, state["at"])
    assert kind == "photo" and f"拍的时候：你站着；阿紫{sat}。" in said


def test_she_is_told_how_each_one_in_it_looks_as_each_saw_herself(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    for m in (a, b):
        h.house.wander(m["id"], "stand", "living")
    spot = h.frame("living")
    h.run(a, action="hang", thing=spot["id"], picture="photo", title="今天的客厅", reason="")
    t = things.get(db, spot["id"])
    said, _ = frames.about(db, t, b, t["state"]["at"])
    assert "里面的人现在的样子" not in said  # nobody has looked in the mirror yet: nothing to go by
    looks.saw(db, a["id"], "橘色长卷发，向日葵发饰。", looks.wearing(db, a), t["state"]["at"])
    looks.saw(db, b["id"], "浅灰米色卷毛，低双马尾", looks.wearing(db, b), t["state"]["at"])
    said, _ = frames.about(db, t, b, t["state"]["at"])
    assert f"{HEAD}大阪：橘色长卷发，向日葵发饰；你：浅灰米色卷毛，低双马尾。" in said
    # A look of a model she no longer wears is not said: it would mislead.
    looks.saw(db, a["id"], "橘色长卷发", "an-older-model", t["state"]["at"])
    said, _ = frames.about(db, t, b, t["state"]["at"])
    assert "大阪：" not in said and "你：浅灰米色卷毛，低双马尾。" in said


def test_an_old_photo_without_seats_still_tells_the_looks(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    spot = h.frame("living")
    t = things.put(
        db,
        spot,
        {
            "file": "x.png",
            "title": "四个齐了",
            "by": a["id"],
            "by_name": "大阪",
            "who": ["大阪", "阿紫"],
            "from": "photo:living",
            "at": 1.0,
        },
        1.0,
    )
    looks.saw(db, a["id"], "橘色长卷发", looks.wearing(db, a), 1.0)
    said, _ = frames.about(db, things.get(db, t["id"]), b, 2.0)
    assert "拍的时候：" not in said and f"{HEAD}大阪：橘色长卷发。" in said

"""A picture she has looked at before (lively.md, 82): she is not asked again where she is in it; what she saw now
takes the place of what she noted of it before; what she has been
wondering about it is put to her, and she says whether she has found out."""

from test_look_picture import h  # noqa: F401  (the fixture)

from nookling import cares, memory


def notes(db, member, words):
    rows = db.all(
        "SELECT text, status, replaced_by FROM memories WHERE member = ? AND instr(text, ?) > 0 ORDER BY id",
        (member["id"], words),
    )
    return [dict(r) for r in rows]


def test_looked_at_again_she_is_not_asked_where_she_is_and_keeps_one_note_of_it(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    for m in (a, b):
        h.house.wander(m["id"], "stand", "living")
    h.hang(a, "living", "今天的客厅")
    h.shown.clear()
    h.run(b, action="look", reason="想看看", who="《今天的客厅》")
    assert "、你自己在哪儿" in h.shown[-1][2]  # the first time
    h.sees = {"noticed": "这回看清了，左边那个是我", "share": "", "felt": ""}
    h.run(b, action="look", reason="再看看", who="《今天的客厅》")
    assert "、你自己在哪儿" not in h.shown[-1][2] and "谁在哪儿" in h.shown[-1][2]
    mine = notes(db, b, "看了看墙上的《今天的客厅》")
    assert [n["status"] for n in mine] == ["merged", "active"]
    assert mine[-1]["text"].endswith("看到：这回看清了，左边那个是我")
    newest = db.one(
        "SELECT id FROM memories WHERE member = ? AND status = 'active' AND instr(text, ?) > 0",
        (b["id"], "看了看墙上的《今天的客厅》"),
    )["id"]
    assert mine[0]["replaced_by"] == newest
    assert [t for t in h.remembered(b) if "《今天的客厅》" in t] == [mine[-1]["text"]]
    # The one who hung it has one note of her going up to it: the same line again is one (memory.add).
    assert sum("阿紫走到墙边看了看你挂的" in t for t in h.remembered(a)) == 1
    assert memory.visible(db, b["id"])  # nothing else of hers is touched


def test_what_she_wondered_about_it_is_put_to_her_and_she_says_she_found_out(h):  # noqa: F811
    a, b, db = h.a, h.b, h.db
    for m in (a, b):
        h.house.wander(m["id"], "stand", "living")
    h.hang(a, "living", "今天的客厅")
    cid = cares.add(db, b["id"], "《今天的客厅》里两张脸我还是分不开", "look")
    other = cares.add(db, b["id"], "书房那只空框以后挂什么", "look")
    h.shown.clear()
    h.sees = {"noticed": "两个人在沙发上", "share": "", "felt": ""}
    h.run(b, action="look", reason="想看看", who="《今天的客厅》")
    seen = h.shown[-1][2]
    assert "[你心里挂着的，和这张有关]" in seen and f"- [{cid}] 《今天的客厅》里两张脸我还是分不开" in seen
    assert f"[{other}]" not in seen  # only what is about this one
    assert cares.hers(db, b["id"], cid)  # she did not say she found out: still open
    h.sees = {"noticed": "两个人在沙发上", "share": "", "felt": "", "settled": {str(cid): "左边那个是我"}}
    h.run(b, action="look", reason="再看看", who="《今天的客厅》")
    assert cares.hers(db, b["id"], cid) is None
    row = db.one("SELECT status, answer FROM cares WHERE id = ?", (cid,))
    assert (row["status"], row["answer"]) == ("settled", "左边那个是我")
    assert cares.hers(db, b["id"], other)  # the rest stays as it was

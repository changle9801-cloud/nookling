"""Seeing the cat (lively.md, 103): its own picture when she looks at how it looks, where it is in a picture of the
room, and how it looks as one of them saw it rather than as the owner wrote it."""

import asyncio
import json
from pathlib import Path

from PIL import Image
from test_cat_kept import go, home  # noqa: F401 - home is a fixture

from nookling import looks, members
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, store


def png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (230, 140, 60)).save(path, "PNG")
    return path


def test_she_looks_at_how_the_cat_looks_writes_it_down_and_sends_it(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    st = store.state(db, "cat")
    st["name"] = "缺月"
    store.keep(db, "cat", st)
    drawn = []

    async def portrait(data_dir, who, version, cat=False):
        drawn.append((who, version, cat))
        return png(Path(data_dir) / "images" / f"ph-figure-{who}.png")

    asked = []

    async def ask_image(member, system, prompt, picture):
        asked.append(prompt)
        return json.dumps({"noticed": "橙色的虎斑，尾巴一圈圈的", "looks": "橙色虎斑猫，深色条纹，尾巴一圈圈",
                           "share": "缺月原来是这样的", "post": True}, ensure_ascii=False)  # fmt: skip

    life.portrait, life.ask_image = portrait, ask_image
    done = asyncio.run(life.do(members.get(db, a["id"]), "album", trigger="想看看", details={"who": "缺月"}))
    assert done["status"] == "done", done
    assert done["summary"] == "看了看缺月的样子：橙色的虎斑，尾巴一圈圈的，把图发到了群里：缺月原来是这样的"
    assert drawn == [("cat", st["model"], True)]
    (prompt,) = asked
    assert "[样子] 附图是缺月的样子：家里用它的模型单独拍的，坐着" in prompt and "还没人写下过它在图里的样子" in prompt
    assert '"looks": ""' in prompt
    st = store.state(db, "cat")
    assert cat.look_of(st) == "橙色虎斑猫，深色条纹，尾巴一圈圈" and not cat.needs_look(st)
    (message,) = db.all("SELECT image FROM messages WHERE image != ''")
    assert looks.picture_words(db, message["image"]).startswith("附图：大阪发的缺月的样子，家里单独给它拍的，素色的底")
    # what is said of it from now on is what she saw; the owner's own words are not said at all (lively.md, 107)
    assert "橙色虎斑猫，深色条纹" in "".join(happenings.told(db, house, b["id"], clock()))
    facts = cat.facts(db, {**st, "visits": 1}, clock())
    assert facts[0] == "来过 1 回" and st["look"] not in "".join(facts)
    assert facts[1] == "她们看到的样子：橙色虎斑猫，深色条纹，尾巴一圈圈（大阪写的）"


def test_a_new_model_needs_a_new_look(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    st = store.state(db, "cat")
    assert cat.saw_look(st, a["id"], "橙色虎斑猫", clock()) == "橙色虎斑猫"
    assert cat.saw_look(st, b["id"], "别的说法", clock()) == ""  # one look per model
    st["model"] = "another"
    assert cat.needs_look(st) and cat.look_of(st) == ""  # the old words were of another model, and none is the owner's


def test_on_her_visit_she_is_asked_for_its_look_once(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    eyes.does = {"do": "watch", "text": "看着它", "looks": "橙色虎斑", "name": "", "share": "", "felt": ""}
    asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去看看猫"))
    assert "还没人写下过它在图里的样子" in eyes.prompts[-1] and cat.look_of(store.state(db, "cat")) == "橙色虎斑"
    asyncio.run(life.do(members.get(db, b["id"]), "cat", trigger="去看看猫"))
    assert "还没人写下过" not in eyes.prompts[-1] and "（橙色虎斑）" in eyes.prompts[-1]


def test_a_picture_of_the_room_says_where_the_cat_is_in_it(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    there = store.state(db, "cat")["there"]
    said = happenings.in_picture(db, there["room"])
    assert said.startswith("这间屋里还有猫：那只猫在") and "整间屋的图里只有一点点" in said
    assert happenings.in_picture(db, "nowhere") == ""
    house.wander(a["id"], "stand", there["room"])
    assert said in life._in_picture(members.get(db, a["id"]), there["room"])


def test_they_are_told_they_may_look_at_how_it_looks_until_someone_has(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    from nookling import chat_prompts, house_now

    assert "写猫的名字（比如 [看样子:缺月]）就是看那只猫" in chat_prompts.CHAT_RULES
    (hint,) = happenings.look_hint(db, a["id"])
    assert hint.startswith("[猫长什么样] 那只猫长什么样，还没人看清写下来：想看清，可以看样子")
    assert hint in house_now.see(db, house, members.get(db, a["id"]), members.all_(db), set(), now=clock())
    assert "想看清它，可以看样子（写它的名字）" in happenings.in_picture(db, store.state(db, "cat")["there"]["room"])
    st = store.state(db, "cat")
    cat.saw_look(st, b["id"], "橙色虎斑猫", clock())
    store.keep(db, "cat", st)
    assert happenings.look_hint(db, a["id"]) == []  # someone has: what she wrote is what is said of it now


def test_how_it_looks_is_theirs_to_say_and_not_the_owners(home):  # noqa: F811
    """(lively.md, 107) The owner wrote 橘团 down; Grok, who could not see its picture, wrote down those very words as
    how she saw it. What the owner writes is never said to them, and a copy of it is no look of theirs."""
    db, house, life, a, b, clock, eyes = home
    st = store.state(db, "cat")
    owner_words = st["look"]
    assert cat.look_of(st) == "" and cat.needs_look(st)
    assert owner_words not in "".join(happenings.told(db, house, a["id"], clock()))
    assert cat.UNSEEN in "".join(happenings.told(db, house, a["id"], clock()))
    st["seen_look"] = {"text": owner_words, "by": b["id"], "model": st["model"], "at": clock()}
    assert cat.look_of(st) == "" and cat.needs_look(st)  # only the owner's words again: nobody has seen it
    assert cat.facts(db, {**st, "visits": 1}, clock())[1] == f"她们看到的样子：{cat.UNSEEN}"


def test_looking_at_its_picture_again_she_may_say_it_better(home):  # noqa: F811
    db, house, life, a, b, clock, eyes = home
    st = store.state(db, "cat")
    st["name"] = "缺月"
    assert cat.saw_look(st, b["id"], "橙色虎斑猫", clock()) == "橙色虎斑猫"
    assert cat.saw_look(st, a["id"], "别的说法", clock()) == ""  # not looking at it again: the first one stands
    store.keep(db, "cat", st)

    async def portrait(data_dir, who, version, cat=False):
        return png(Path(data_dir) / "images" / f"ph-figure-{who}.png")

    asked = []

    async def ask_image(member, system, prompt, picture):
        asked.append(prompt)
        said = {"noticed": "其实是浅橘的底", "looks": "浅橘底色的虎斑猫，尾巴一圈圈", "share": "", "post": False}
        return json.dumps(said, ensure_ascii=False)

    life.portrait, life.ask_image = portrait, ask_image
    done = asyncio.run(life.do(members.get(db, a["id"]), "album", trigger="再看看", details={"who": "缺月"}))
    assert done["status"] == "done", done
    (prompt,) = asked
    assert f"现在写下的它的样子是「橙色虎斑猫」（{b['name']}写的）" in prompt and '"looks": ""' in prompt
    st = store.state(db, "cat")
    assert cat.look_of(st) == "浅橘底色的虎斑猫，尾巴一圈圈" and st["seen_look"]["by"] == a["id"]
    assert cat.facts(db, {**st, "visits": 1}, clock())[1] == (
        f"她们看到的样子：浅橘底色的虎斑猫，尾巴一圈圈（{a['name']}写的，改了{b['name']}写的「橙色虎斑猫」）"
    )
    assert cat.saw_look(st, b["id"], "浅橘底色的虎斑猫，尾巴一圈圈", clock(), again=True) == ""  # the same: kept as is

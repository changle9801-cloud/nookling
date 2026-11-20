"""The cat as it is this minute, and a picture of it (lively.md, 71): what it is doing is the home's to say, the
same to the page, to the camera and to her; with a model of it she is handed a close picture when she goes out."""

import asyncio
import json
import random

import pytest
from PIL import Image
from test_avatars import glb

from nookling import budget, connections, gateway, homeclock, ledger, members, owner, photos, plugins, things
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catmodels, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
CAMERA = "家里的相机拍不到它"


def give_model(db, data_dir, clips, name="cat.glb"):
    """One of the cats' models into the library, and the cat takes it."""
    made = catmodels.add(db, data_dir, glb(clips=clips), name)
    cat.take_model(db, made["id"])
    return made


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Eyes:
    """The camera and the model: what was photographed, what was asked, and what she answers out by the cat."""

    def __init__(self, folder):
        self.folder, self.shots, self.prompts, self.seen, self.broken = folder, [], [], [], False
        self.does = {"text": "蹲下看了它一会儿", "feed": False, "name": "", "share": "", "felt": ""}

    async def capture(self, folder, member, room, who=""):
        self.shots.append((member, room, who))
        if self.broken:
            raise photos.BadPhoto("这台电脑上没有能拍照的浏览器")
        path = self.folder / f"shot-{len(self.shots)}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.does if prompt.startswith("你走到花园。") else {}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        assert picture.is_file()
        self.seen.append(picture)
        return await self.ask(member, system, prompt)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    for each in happenings.ALL:  # as a home where each of them has been added: the cat let come, the weather by itself
        happenings.switch(db, each, True)
    for weather in ("rain", "snow"):
        happenings.switch(db, weather, False)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    house.wander(a["id"], "stand", "living")
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    yield db, house, life, a, clock, house.room(new["id"]), eyes, tmp_path
    db.close()


def when(st, what, since, until):
    """A minute of this visit at which it is doing ``what``."""
    return next(t for t in range(int(since), int(until), 60) if cat.doing(st, t)["what"] == what)


def test_what_it_is_doing_is_worked_out_from_when_it_came_the_same_whoever_asks(home):
    db, house, _, _, clock, _, _, _ = home
    assert cat.doing(store.state(db, "cat"), clock()) is None  # it is not there
    happenings.start(db, house, "cat", clock())
    st = store.state(db, "cat")
    since, until = st["there"]["since"], st["there"]["until"]
    first = cat.doing(st, since)
    assert first["what"] == "sit" and since + 180 <= first["until"] <= since + 600  # it comes, and sits down
    course = [cat.doing(st, t) for t in range(int(since), int(until), 60)]
    assert course == [cat.doing(st, t) for t in range(int(since), int(until), 60)]  # asked again: the same
    assert {d["what"] for d in course} <= set(cat.AFTER) and len({d["what"] for d in course}) >= 3  # (lively.md, 83)
    assert all(d["until"] <= until for d in course)
    ends = sorted({d["until"] for d in course})
    assert all(cat.doing(st, end)["until"] > end for end in ends[:-1])  # at the minute one ends the next has begun
    assert store.state(db, "cat") == st  # nothing was stored or moved to work it out
    # Fed, it eats for a while, whatever it was at; then it is back to what the visit had for it.
    asleep = when(st, "sleep", since, until)
    st["there"]["fed"], st["fed_last"] = ["someone"], float(asleep)
    assert cat.doing(st, asleep + 30) == {"what": "eat", "until": asleep + cat.EATS_FOR}
    assert cat.doing(st, asleep + cat.EATS_FOR + 1)["what"] == "sleep"


def test_with_a_model_what_she_is_told_is_what_it_is_doing_and_asleep_it_does_not_look_at_her(home):
    db, house, _, a, clock, garden, _, data_dir = home
    happenings.start(db, house, "cat", clock())
    house.wander(a["id"], "stand", garden["id"])
    _, line = happenings.told(db, house, a["id"], clock())
    assert "蹲着一只猫，你没见过" in line and "身子压低了" in line  # no model: the words it always had
    give_model(db, data_dir, ("sit_idle", "sleep"), "cat.glb")
    st = store.state(db, "cat")
    look, spot = cat.UNSEEN, st["there"]["spot"]  # nobody has seen it yet (lively.md, 107)
    st["known"] = {}
    store.keep(db, "cat", st)
    _, line = happenings.told(db, house, a["id"], clock())
    assert line.startswith(f"- {spot}有一只猫，你没见过：{look}。它坐着。它眼睛一直跟着你，尾巴压低：伸手它多半会躲。")
    asleep = when(st, "sleep", st["there"]["since"], st["there"]["until"])
    _, line = happenings.told(db, house, a["id"], asleep)
    wary = "它睡得不沉，耳朵朝你这边转着：动静一大多半会惊醒。"
    assert line.startswith(f"- 那只猫在{spot}（{look}），蜷成一团睡着了。{wary}")
    seen = happenings.in_room(db, house, garden["id"], a["id"], asleep)
    assert seen == [f"{spot}有一只猫（{look}），蜷成一团睡着了。"]
    assert "蜷成一团睡着了，大约还待" in happenings.view(db, house, asleep)["happenings"][0]["now"]
    assert happenings.drawn(db, asleep)["doing"]["what"] == "sleep"  # and that is what the page draws


def test_going_out_to_it_she_is_handed_a_close_picture_of_it_as_it_is(home):
    db, house, life, a, clock, garden, eyes, data_dir = home
    give_model(db, data_dir, ("sit_idle", "eat"), "cat.glb")
    happenings.start(db, house, "cat", clock())
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["status"] == "done" and done["summary"] == "去花园看了一只没见过的猫"
    assert eyes.shots == [(a["id"], garden["id"], "cat")]  # the camera on the cat, from where she stands
    asked = eyes.prompts[-1]
    assert asked.startswith("你走到花园。") and "它坐着。它眼睛一直跟着你，尾巴压低" in asked
    assert "这是真的在你眼前的事。附图是它此刻的样子。" in asked and "图里和上面都没有的别添" in asked
    assert "[猫的近景] 附图是此刻的真实画面，镜头对着那只猫，从它正面、偏你站的这一侧看过去" in asked
    assert CAMERA not in asked
    assert len(eyes.seen) == 1 and not eyes.seen[0].exists()  # the picture was for her eyes, and is not kept
    # A home that cannot take the picture just now says so, and she has the words.
    eyes.broken = True
    again = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert again["status"] == "done" and len(eyes.seen) == 1
    assert "[画面暂不可用] 这次只有准确的文字状态，没有看到图片" in eyes.prompts[-1]


def test_without_a_model_no_picture_is_taken_and_the_words_are_as_they_were(home):
    db, house, life, a, clock, garden, eyes, _ = home
    happenings.start(db, house, "cat", clock())
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["status"] == "done" and eyes.shots == [] and eyes.seen == []
    asked = eyes.prompts[-1]
    said = f"这是真的在你眼前的事。{CAMERA}，照片和图里没有它很正常，不用去核对。\n它的样子和这回的举动就是上面写的这些"
    assert said in asked
    assert "它看见你，身子压低了，没跑，也不过来。" in asked and "附图" not in asked


def test_one_who_cannot_see_pictures_has_the_cat_described_to_her_as_a_cat(home, monkeypatch):
    db, _, life, a, _, _, eyes, tmp_path = home
    b = members.add(db, {"name": "阿紫", "connection_id": members.get(db, a["id"])["connection_id"]})
    own = {"id": "own", "kind": "grok_cli", "model": "text"}
    helper = {"id": "helper", "kind": "anthropic", "model": "vision"}
    monkeypatch.setattr(members, "runs_on", lambda d, m: own if m["id"] == a["id"] else helper)
    monkeypatch.setattr(budget, "connection_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(budget, "background_ok", lambda *args, **kwargs: None)
    calls = []

    async def describe(d, connection, system, messages, **options):
        calls.append((connection, messages))
        return gateway.Answer("一只橘色条纹的猫坐在长椅旁，右边站着一个人形。", "vision")

    monkeypatch.setattr(gateway, "ask", describe)
    picture = tmp_path / "cat.png"
    Image.new("RGB", (4, 4), "white").save(picture)
    asyncio.run(life._ask_image(a, "她自己的角色", "你走到花园。\n[猫的近景] 附图是此刻的真实画面", picture))
    assert calls[0][0] == helper and b["id"] != a["id"]
    asked = calls[0][1][0]["content"][-1]["text"]
    assert asked.startswith("客观描述镜头正中这只猫：毛的颜色和花纹") and "头发" not in asked
    assert "没有直接看到图片" in eyes.prompts[-1] and "一只橘色条纹的猫坐在长椅旁" in eyes.prompts[-1]


def test_the_hidden_browser_that_takes_the_picture_may_fetch_the_cats_model(tmp_path):
    photos.start(tmp_path, 8790)
    key = photos.key(tmp_path)
    assert photos.may(tmp_path, key, "GET", "/api/happenings/cats/0123456789/file")
    assert not photos.may(tmp_path, key, "POST", "/api/happenings/cats/0123456789/file")
    assert not photos.may(tmp_path, key, "DELETE", "/api/happenings/cats/0123456789/file")
    assert not photos.may(tmp_path, key, "GET", "/api/happenings")  # the record of what happened is not its to read
    assert not photos.may(tmp_path, "wrong", "GET", "/api/happenings/cats/0123456789/file")


# ---- where it is, said by the home, and she by it (lively.md, 72) ----


def test_the_home_says_where_it_sits_and_she_goes_and_stands_by_it_facing_it(home):
    import math

    from nookling import furniture

    db, house, life, a, clock, garden, eyes, data_dir = home
    bench = next(k for k in house.all_kinds() if "bench" in k)
    piece = house.place({"type": bench, "room": garden["id"], "at": [6, 1]})
    give_model(db, data_dir, ("sit_idle",), "cat.glb")
    happenings.start(db, house, "cat", clock())
    there = store.state(db, "cat")["there"]
    assert there["piece"] == piece["id"]
    cx, cz = there["at"]
    x0, z0 = garden["at"][0] * 0.5, garden["at"][1] * 0.5
    assert x0 < cx < x0 + garden["size"][0] * 0.5 and z0 < cz < z0 + garden["size"][1] * 0.5  # in the garden
    cell = (int((cx - x0) / 0.5), int((cz - z0) / 0.5))
    assert cell not in furniture.footprint(piece, house.all_kinds()[bench])  # beside the bench, not in it
    px, pz = house._centre(piece)
    assert math.hypot(cx - px, cz - pz) < 1.6
    assert happenings.drawn(db, clock())["there"]["at"] == [cx, cz]  # the page draws it there
    assert house.where[a["id"]]["room"] == "living"
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["status"] == "done"
    hers = house.where[a["id"]]
    x, z = hers["at"]
    assert hers["room"] == garden["id"] and hers["pose"] == "stand"
    assert hers["does"] == "crouch"  # she only watched it: down on her heels by it
    assert 0.5 <= math.hypot(x - cx, z - cz) <= 1.2  # by it, not on it, and not at the far end of the bench
    assert hers["face"] == round(math.degrees(math.atan2(x - cx, cz - z))) % 360  # and looking at it
    # Out there already, on its other side: she comes round to it from where she is.
    house.wander(a["id"], "stand", garden["id"], (cx - 2.0, cz))
    asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    x, z = house.where[a["id"]]["at"]
    assert 0.5 <= math.hypot(x - cx, z - cz) <= 1.2 and x < cx


def test_a_visit_from_before_the_home_said_where_is_given_its_place_when_someone_goes_out_to_it(home):
    import math

    db, house, life, a, clock, garden, _, data_dir = home
    give_model(db, data_dir, ("sit_idle",))
    happenings.start(db, house, "cat", clock())
    st = store.state(db, "cat")
    del st["there"]["at"]  # as a visit that began before the home said where it sits
    store.keep(db, "cat", st)
    assert happenings.drawn(db, clock())["there"]["at"] is None  # the page puts it where it thinks best
    done = asyncio.run(life.do(members.get(db, a["id"]), "cat", trigger="去花园看看"))
    assert done["status"] == "done"
    cx, cz = store.state(db, "cat")["there"]["at"]  # said now, and kept: the page and she go by the same spot
    assert happenings.drawn(db, clock())["there"]["at"] == [cx, cz]
    hers = house.where[a["id"]]
    assert hers["room"] == garden["id"] and 0.5 <= math.hypot(hers["at"][0] - cx, hers["at"][1] - cz) <= 1.2
    assert hers["does"] == "crouch"  # and her figure is down on her heels by it, as in any later visit

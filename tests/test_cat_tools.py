"""The cat with the home's own tools (lively.md, 83): she goes over to it, looks, does one thing at a time to it and
sees how it took that, names it; a CLI reaches the same tools through the home's address with the key of that one
go. And the cat as a cat: it goes to the one there is, moves about the garden, does more than sit."""

import asyncio
import json
import math
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_avatars import glb

from nookling import budget, connections, homeclock, hometools, ledger, members, owner, plugins, things
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import happenings
from nookling.plugins.happenings import cat, catbond, catmodels, cattools, store

NOW = 1_800_000_000.0  # 16:00 on January 15 in Shanghai
HOUR = 3600.0


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


class Eyes:
    def __init__(self, folder):
        self.folder, self.prompts, self.shots = folder, [], []
        self.does = {"do": "watch", "text": "看了它一会儿", "name": "", "share": "", "felt": ""}

    async def capture(self, folder, member, room, who=""):
        self.shots.append((room, who))
        path = self.folder / f"shot-{len(self.shots)}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        return json.dumps(self.does if prompt.startswith("你走到") else {}, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        return await self.ask(member, system, prompt)


class Hands:
    """Her model, with tools: it calls what the test has it call, in order, and ends with these words."""

    def __init__(self, life, kind="anthropic"):
        self.life, self.kind, self.calls, self.got, self.prompts = life, kind, [], [], []
        self.closing = {"text": "去看了它", "share": "", "felt": "开心"}

    async def __call__(self, member, system, prompt, tools, state=None):
        self.prompts.append(prompt)
        session = hometools.open_(self.life, member, {"kind": self.kind}, tools, state)
        try:
            for name, args in self.calls:
                self.got.append(await hometools.call(session, name, args))
            return json.dumps(self.closing, ensure_ascii=False), session
        finally:
            hometools.close(session)


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = Clock()
    for module in (budget, ledger, things):
        monkeypatch.setattr(module, "clock", clock)
    monkeypatch.setattr(happenings, "rng", random.Random(3))
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "anthropic", "base_url": "https://llm.test", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    plugins.switch(db, "happenings", True)
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    last = max((r for r in house.rooms if r.get("level", 0) == 0), key=lambda r: r["at"][0] + r["size"][0])
    new = house.add_room("", [10, min(8, last["size"][1])], [last["at"][0] + last["size"][0], last["at"][1]])
    house.dress_room(new["id"], {"purpose": "garden"})
    for kind in ("bench", "flower-bed"):
        found = next((k for k in house.all_kinds() if kind in k), None)
        if found:
            house.place({"type": found, "room": new["id"], "at": [2 if kind == "bench" else 7, 2]})
    for m in (a, b):
        house.wander(m["id"], "stand", "living")
    made = catmodels.add(db, tmp_path, glb(clips=("sit_idle", "walk")), "cat.glb", "橘色的虎斑猫")
    happenings.add(db, house, "cat", clock(), model=made["id"])
    eyes = Eyes(tmp_path)
    chat = Conversation(db, ask=eyes.ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(
        db, house, chat, ask=eyes.ask, capture=eyes.capture, ask_image=eyes.ask_image, tell=lambda e: None, now=clock
    )
    hands = Hands(life)
    life.ask_tools = hands
    yield db, house, life, a, b, clock, eyes, hands
    db.close()


def cid_of(db):
    return store.cats(db)[0]


def go(life, member):
    return asyncio.run(life.do(members.get(life.db, member["id"]), "cat", trigger="去看看猫"))


def said(db, cid):
    return [row["what"] for row in store.read(db, store.LOG, []) if row["id"] == cid]


def test_she_goes_over_looks_feeds_it_sees_how_it_took_that_and_names_it(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    hands.calls = [
        ("cat_do", {"do": "feed"}),  # not by it yet
        ("go_to_cat", {}),
        ("cat_do", {"do": "feed"}),
        ("name_cat", {"name": "小橘"}),
        ("look_at_cat", {}),
    ]
    done = go(life, a)
    assert done["status"] == "done", done
    # She was told how to go about it, and with what.
    (prompt,) = hands.prompts
    assert prompt.startswith("你想去") and "go_to_cat" in prompt and "cat_do" in prompt and "name_cat" in prompt
    first, there, fed, named, again = hands.got
    assert first.text == "做不了：你还没走到它旁边，先用 go_to_cat 走过去" and not first.images
    # Over there: what it is doing, how hungry it looks, how close they are, and a picture of it, close.
    assert there.text.startswith("你在") and "饥饿" in there.text and "跟你：生" in there.text
    assert "好感 0/60" in there.text and there.images and eyes.shots[-3][1] == cid
    st = store.state(db, cid)
    hers = house.where[a["id"]]
    assert hers["room"] == st["there"]["room"] and math.dist(hers["at"], st["there"]["at"]) <= cattools.NEAR
    # Fed: how it took that, and how it is now, its hunger gone; in a picture too.
    assert "饥饿 0/100" in fed.text and "现在：" in fed.text and fed.images
    assert named.text == "好，它现在叫「小橘」了。"
    assert "饥饿 0/100" in again.text
    st = store.state(db, cid)
    assert st["there"]["fed"] == [a["id"]] and st["name"] == "小橘" and st["named_by"] == a["id"]
    assert st["liking"] > 0  # it likes the home the more (lively.md, 79)
    # The record has each thing; her day and her memory, the visit.
    log = said(db, cid)
    assert any(w.startswith("大阪在") and "从厨房拿了点吃的喂它" in w for w in log)
    assert "大阪给它起名叫「小橘」" in log
    assert (
        done["summary"].startswith("去")
        and "看了一只没见过的猫，从厨房拿了点吃的喂它，给它起名叫「小橘」" in done["summary"]
    )
    assert not hometools.SESSIONS  # the key of that go is gone


def test_one_whose_model_cannot_look_is_told_in_words_only(home):
    db, house, life, a, b, clock, eyes, hands = home
    hands.kind = "openai"
    hands.calls = [("go_to_cat", {})]
    go(life, a)
    (there,) = hands.got
    assert "饥饿" in there.text and not there.images and not eyes.shots


def test_she_does_at_most_so_many_things_in_one_go(home):
    db, house, life, a, b, clock, eyes, hands = home
    hands.calls = [("go_to_cat", {})] + [("cat_do", {"do": "watch"})] * (cattools.MOST_DOES + 1)
    go(life, a)
    assert hands.got[-1].text.startswith(f"做不了：这回已经对它做了 {cattools.MOST_DOES} 件事了")
    assert all("做不了" not in g.text for g in hands.got[:-1])


def test_with_no_tool_called_the_visit_goes_as_before(home):
    db, house, life, a, b, clock, eyes, hands = home
    hands.calls = []
    eyes.does = {"do": "feed", "text": "喂了它", "name": "", "share": "", "felt": ""}
    done = go(life, a)
    assert done["status"] == "done" and "从厨房拿了点吃的喂它" in done["summary"]
    assert any(p.startswith("你走到") for p in eyes.prompts)  # the one choice, as it was asked before


def test_a_cli_reaches_the_same_tools_through_the_home_with_the_key_of_that_go(home):
    db, house, life, a, b, clock, eyes, hands = home
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    assert client.get("/api/hometools/tools").status_code == 401  # no key: like anything else without signing in
    session = hometools.open_(life, members.get(db, a["id"]), {"kind": "openai"}, cattools.tools(), {"cid": cid_of(db)})
    key = {hometools.HEADER: session.key}
    listed = client.get("/api/hometools/tools", headers=key).json()["tools"]
    assert [t["name"] for t in listed] == ["go_to_cat", "look_at_cat", "cat_do", "name_cat"]
    assert listed[2]["input_schema"]["required"] == ["do"]
    got = client.post("/api/hometools/call", headers=key, json={"name": "look_at_cat", "arguments": {}}).json()
    assert got["text"].startswith("你不在") and got["images"] == []
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/house", headers=key).status_code == 401  # the key is for these tools, nothing else
    server = hometools.server(session)
    assert server["args"] == ["-m", "nookling.mcp_servers.home"] and server["env"]["NOOKLING_HOME_KEY"] == session.key
    assert server["allowed"] == ["go_to_cat", "look_at_cat", "cat_do", "name_cat"]
    hometools.close(session)
    assert client.get("/api/hometools/tools", headers=key).status_code == 401  # that go is over


def test_she_goes_to_the_cat_that_is_there_not_one_she_knows_that_is_not(home):
    db, house, life, a, b, clock, eyes, hands = home
    here = cid_of(db)
    gone = store.new_cat(db)
    store.switch(db, gone, True)
    store.keep(db, gone, {"known": {a["id"]: clock()}, "look": "黑猫"})  # she knows that one; it is not here
    assert store.cats(db) == [here, gone]
    assert cat._which(db, house, members.get(db, a["id"]), {}) == here


def run_for(db, house, clock, cid, minutes):
    """The home's clock, a minute at a time: where it was and what it was doing each minute."""
    seen = []
    for _ in range(minutes):
        clock.t += 60
        happenings.step(db, house, clock())
        st = store.state(db, cid)
        if not st.get("there"):
            break
        seen.append((tuple(st["there"]["at"]), cat.doing(st, clock())["what"], cat.energy(st)))
    return seen


def test_through_a_visit_it_goes_about_the_garden_by_what_it_needs(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    st["there"]["until"] = NOW + 24 * HOUR  # a long stay
    st["ate_at"] = clock()  # not hungry
    store.keep(db, cid, st)
    seen = run_for(db, house, clock, cid, 180)  # three hours
    places, whats = {s[0] for s in seen}, [s[1] for s in seen]
    assert len(places) >= 8  # it goes about (lively.md, 89): not one spot for half an hour
    assert {"walk"} <= set(whats) and len(set(whats)) >= 6
    assert sum(w in ("sit", "lie", "sleep", "groom") for w in whats) < 0.8 * len(whats)
    assert not any(w.startswith("~") for w in said(db, cid))  # none of it for the record
    # It tires, and sleeps; sleep gives it back.
    st = store.state(db, cid)
    st["energy"] = cat.TIRED - 1
    st["there"].pop("act", None)
    store.keep(db, cid, st)
    (first, *_) = run_for(db, house, clock, cid, 1)
    assert first[1] == "sleep"
    slept = run_for(db, house, clock, cid, 60)
    assert slept[-1][2] > cat.TIRED


def test_hungry_it_noses_about_and_goes_to_one_it_knows(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    st["there"]["until"] = NOW + 24 * HOUR
    st["ate_at"] = clock() - 2 * cat.HUNGRY_AFTER  # very hungry
    st.setdefault("bond", {})[a["id"]] = {"v": 60.0, "at": clock()}  # it knows her well
    store.keep(db, cid, st)
    garden = st["there"]["room"]
    house.wander(a["id"], "stand", garden)
    seen = run_for(db, house, clock, cid, 120)
    whats = [s[1] for s in seen]
    nosing = whats.count("sniff") + whats.count("mew") + whats.count("wants")
    assert nosing > whats.count("pounce") + whats.count("zoom")
    assert "wants" in whats  # to her, for something (lively.md, 91)
    assert store.state(db, cid)["there"]["room"] == garden  # a stray: about the garden


def test_just_after_one_of_them_was_with_it_it_stays_by_her(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    st["there"]["until"] = NOW + 24 * HOUR
    st["ate_at"] = clock()
    garden = st["there"]["room"]
    house.wander(b["id"], "stand", garden)
    cat._stand_by(house, b["id"], st["there"])  # she has come up to it
    store.keep(db, cid, st)
    at = store.state(db, cid)["there"]["at"]
    seen = run_for(db, house, clock, cid, int(cat.STILL_AFTER // 60) - 1)
    assert all(w not in ("walk", "zoom", "sniff", "sun") for _, w, _ in seen)
    assert all(math.dist(p, at) < 1.0 for p, _, _ in seen)


def test_staying_to_watch_it_she_stands_by_it_facing_it(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    garden = st["there"]["room"]
    house.wander(a["id"], "stand", garden)
    assert not happenings.toward_cat(db, house, a["id"], "站在花坛边看花")  # not about the cat
    assert happenings.toward_cat(db, house, a["id"], "站在花坛边看那只猫")
    hers, there = house.where[a["id"]], store.state(db, cid)["there"]
    assert math.dist(hers["at"], there["at"]) <= cattools.NEAR
    toward = round(math.degrees(math.atan2(hers["at"][0] - there["at"][0], there["at"][1] - hers["at"][1]))) % 360
    assert hers["face"] == toward  # looking at it
    st = store.state(db, cid)
    st["name"] = "缺月"
    store.keep(db, cid, st)
    house.wander(b["id"], "stand", garden)
    assert happenings.toward_cat(db, house, b["id"], "站着看缺月")
    house.wander(b["id"], "stand", "living")
    assert not happenings.toward_cat(db, house, b["id"], "想着缺月")  # not where it is


def test_it_does_more_than_sit_and_the_page_knows_each(home):
    db = home[0]
    st = store.state(db, cid_of(db))
    since, until = st["there"]["since"], st["there"]["until"]
    seen = {cat.doing(st, t)["what"] for t in range(int(since), int(until), 30)}
    assert seen <= set(cat.AFTER) and len(seen & {"stand", "stalk", "pounce", "mew"}) >= 2
    page = (Path(cat.__file__).parents[2] / "web" / "cat.js").read_text(encoding="utf-8")
    assert all(f"{what}: " in page for what in ("stalk", "pounce", "mew"))  # each drawn as something


def test_a_stray_that_likes_the_home_slips_indoors_now_and_then_and_goes_back_out(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    garden = st["there"]["room"]
    st["there"]["until"] = NOW + 24 * HOUR
    st["ate_at"] = clock()
    st["liking"] = cat.INDOORS_LIKING - 1  # not yet
    store.keep(db, cid, st)
    assert [r["id"] for r in cat.doorways(house, house.room(garden))] == ["living"]  # a shared room, not a bedroom
    run_for(db, house, clock, cid, 240)
    assert store.state(db, cid)["there"]["room"] == garden
    st = store.state(db, cid)
    st["liking"] = cat.INDOORS_LIKING + 10  # it has come to like the home (lively.md, 90)
    store.keep(db, cid, st)
    for _ in range(600):
        run_for(db, house, clock, cid, 1)
        there = store.state(db, cid)["there"]
        if there["room"] == "living":
            break
    assert there["room"] == "living" and there["spot"] == "屋子中间"
    assert there["back_at"] - clock() <= cat.INDOORS_FOR[1]
    # Everyone knows where it is now; to go and see it is to go to that room.
    house.wander(b["id"], "stand", "kitchen")
    (*met, news) = happenings.told(db, house, b["id"], clock())
    assert all(m.startswith("[刚才] 刚才你在客厅") for m in met)  # she was in there when it came in (lively.md, 92)
    assert news.startswith("[客厅] 花园来的那只猫（")  # she has come across it: one she knows
    assert "从门口溜进了客厅，这会儿在屋子中间" in news
    assert cat._line_one(db, house, store.state(db, cid), b["id"], clock()).startswith(
        "去客厅看看那只猫：它从花园溜进了客厅"
    )
    # Its while indoors up, it goes back out to the garden.
    clock.t = there["back_at"] + 1
    for _ in range(5):
        run_for(db, house, clock, cid, 1)
        if store.state(db, cid)["there"]["room"] == garden:
            break
    assert store.state(db, cid)["there"]["room"] == garden
    assert not any("溜" in w for w in said(db, cid))  # none of it for the record


def did(db, member, action, at):
    sql = "INSERT INTO activities (at, member, action, status) VALUES (?, ?, ?, 'done')"
    db.execute(sql, (at, member["id"], action))


def asking(db, house, clock, cid, member, energy=50.0):
    """It has gone to her and asks (lively.md, 91): to be stroked, at this much go."""
    st = store.state(db, cid)
    st["there"]["until"] = NOW + 24 * HOUR
    st["ate_at"], st["energy"] = clock(), energy
    out = cat._go_ask(db, house, st, clock(), random.Random(5), member["id"])
    store.keep(db, cid, st)
    return out


def test_it_goes_to_the_one_it_is_closest_with_and_asks_and_only_she_is_told(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    garden = st["there"]["room"]
    st["there"]["until"] = NOW + 24 * HOUR
    st["ate_at"] = clock()  # not hungry: it wants to be made a fuss of
    st["bond"] = {a["id"]: {"v": 60.0, "at": clock()}, b["id"]: {"v": 25.0, "at": clock()}}
    store.keep(db, cid, st)
    for m in (a, b):
        house.wander(m["id"], "stand", garden)
    for _ in range(300):
        (seen,) = run_for(db, house, clock, cid, 1) or [None]
        if seen and seen[1] == "wants":
            break
    st = store.state(db, cid)
    now = cat.doing(st, clock())
    assert now["what"] == "wants" and now["who"] == a["id"]  # the one it is closer with
    assert now["for"] in ("pet", "play") and st["there"]["spot"] == "大阪脚边"
    assert math.dist(st["there"]["at"], house.where[a["id"]]["at"]) < 1.0
    # She is told, and it is hers to do something about it; the other one sees it at her feet.
    why = happenings.turn(db, house, a["id"], clock() - 61, clock())
    assert why.startswith("那只猫走到你脚边，") and "你" in why[8:]
    assert happenings.turn(db, house, b["id"], clock() - 61, clock()) == ""
    hers = " / ".join(happenings.told(db, house, a["id"], clock()))
    assert "你脚边" in hers and "它是冲你来的" in hers and f"do 写 {cat.WANTS_DOES[now['for']]}" in hers
    theirs = " / ".join(happenings.told(db, house, b["id"], clock()))
    assert "它是冲你来的" not in theirs and "大阪脚边" in theirs
    assert cat._line_one(db, house, store.state(db, cid), a["id"], clock()).startswith("理理那只猫：它在")
    assert not any("脚边" in w for w in said(db, cid))  # none of it for the record
    page = (Path(cat.__file__).parents[2] / "web" / "cat.js").read_text(encoding="utf-8")
    assert "wants: " in page
    # Nobody it knows, or it asked not long ago: it does not go.
    assert cat._wanted(db, house, store.state(db, cid), house.room(garden), clock()) is None
    st = store.state(db, cid)
    st["want_next"], st["bond"] = 0, {}
    assert cat._wanted(db, house, st, house.room(garden), clock()) is None


def test_she_does_what_it_asked_and_it_takes_it_as_from_one_it_is_close_with(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    st["bond"] = {a["id"]: {"v": 25.0, "at": clock()}}  # it knows her, no more
    store.keep(db, cid, st)
    house.wander(a["id"], "stand", st["there"]["room"])
    asking(db, house, clock, cid, a)
    assert cat.wants(store.state(db, cid), a["id"], clock()) == "pet"
    for _ in range(cat.EACH_A_DAY):  # she has been out to it as often as she goes in a day...
        did(db, a, "cat", clock())
    assert cat.line(db, members.get(db, a["id"])).startswith("理理那只猫")  # ...and still may answer it
    hands.calls = [("go_to_cat", {}), ("cat_do", {"do": "pet"})]
    go(life, a)
    assert "你脚边" in hands.prompts[-1]
    st = store.state(db, cid)
    assert "wants" not in st["there"] and st["wanted"][a["id"]]["no"] is False
    assert "呼噜" in hands.got[-1].text  # stroked as it asked: it purrs, not backs off
    assert catbond.close(st, a["id"], clock()) == 25.0 + 5.0 + cat.ASKED_BONUS


def test_let_be_it_goes_off_and_leaves_her_be_a_while(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    garden = st["there"]["room"]
    st["bond"] = {a["id"]: {"v": 30.0, "at": clock()}, b["id"]: {"v": 30.0, "at": clock()}}
    store.keep(db, cid, st)
    for m in (a, b):
        house.wander(m["id"], "stand", garden)
    asking(db, house, clock, cid, a)
    until = store.state(db, cid)["there"]["wants"]["until"]
    did(db, a, "note", clock() + 60)  # she went and did something else
    clock.t = until + 1
    happenings.step(db, house, clock())
    st = store.state(db, cid)
    assert "wants" not in st["there"] and "脚边" not in st["there"]["spot"]
    assert catbond.close(st, a["id"], clock()) == 30.0 + cat.IGNORED  # she had the chance
    st["want_next"] = 0
    assert cat._wanted(db, house, st, house.room(garden), clock())[0] == b["id"]  # not her again for a while
    # One who was busy all along (no turn of hers since it came): nothing held against her.
    st["there"].pop("act", None)
    out = cat._go_ask(db, house, st, clock(), random.Random(5), b["id"])
    assert out[0].startswith("~")
    clock.t = st["there"]["wants"]["until"] + 1
    store.keep(db, cid, st)
    happenings.step(db, house, clock())
    st = store.state(db, cid)
    assert catbond.close(st, b["id"], clock()) == 30.0 and b["id"] not in st.get("wanted", {})


def test_coming_across_it_she_is_told_once_next_time_she_thinks_and_not_woken(home):
    db, house, life, a, b, clock, eyes, hands = home
    cid = cid_of(db)
    st = store.state(db, cid)
    garden = st["there"]["room"]
    st["there"]["until"] = NOW + 24 * HOUR
    st["there"]["act"] = {"what": "sit", "since": clock(), "until": clock() + 2 * HOUR}  # it stays put
    store.keep(db, cid, st)
    house.wander(a["id"], "stand", "kitchen")
    happenings.step(db, house, clock())  # the home sees who is where
    assert not store.state(db, cid).get("passed")
    # She goes out to the garden on some errand of hers, and there it is.
    clock.t += 60
    house.wander(a["id"], "stand", garden)
    happenings.step(db, house, clock())
    met = store.state(db, cid)["passed"][a["id"]]
    assert met["came"] is False and met["new"] is True and not met["told"]
    assert happenings.turn(db, house, a["id"], clock() - 61, clock()) == ""  # nobody woken for it
    assert not any("碰见" in w for w in said(db, cid))  # nothing for the record
    # Still out there when she next thinks: she sees it in front of her, as ever, and no more.
    lines = happenings.told(db, house, a["id"], clock())
    assert not any(line.startswith("[刚才]") for line in lines)
    # It walks into the room she has gone back to.
    clock.t += 60
    house.wander(b["id"], "stand", "kitchen")
    happenings.step(db, house, clock())
    st = store.state(db, cid)
    st["there"].update(room="kitchen", spot="屋子中间")
    store.keep(db, cid, st)
    clock.t += 60
    happenings.step(db, house, clock())
    met = store.state(db, cid)["passed"][b["id"]]
    assert met["came"] is True and met["from"] == garden
    house.wander(b["id"], "stand", "living")
    (first, *_) = happenings.told(db, house, b["id"], clock())
    assert first.startswith("[刚才] 刚才你在厨房，一只猫从花园那边过来了，到了屋子中间")
    assert not any(line.startswith("[刚才]") for line in happenings.told(db, house, b["id"], clock()))  # once
    # Long ago is not told.
    clock.t += cat.MET_FOR + 1
    st = store.state(db, cid)
    st["passed"][b["id"]]["told"] = False
    store.keep(db, cid, st)
    assert not any(line.startswith("[刚才]") for line in happenings.told(db, house, b["id"], clock()))

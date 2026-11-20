"""A shared room is changed after the others have had their say; what the owner puts in the storage room everyone
hears of; and a thing can be put by one end of another (lively.md, 17)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, ledger, members, memory, owner, proposals, redecorate, storage
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.house_now import see
from nookling.life import Life
from nookling.scheduler import Scheduler

NOON = 1_800_000_000.0  # noon in the home: nobody is asleep


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


class Home:
    """Three who live together, each answering with the next thing queued for her when she stops to think."""

    def __init__(self, db, names=("大阪", "阿紫", "小夏")):
        self.db, self.clock = db, [NOON]
        conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
        self.who = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in names]
        self.house = House(db, now=self.now, rng=random.Random(1))
        self.house.ensure(members.all_(db))
        self.said = {m["name"]: [] for m in self.who}  # what each decides next
        self.plan = {}  # what she answers when she is asked how to change the room
        self.prompts, self.told = [], []
        self.chat = Conversation(db, ask=self.talk, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        self.life = Life(db, self.house, self.chat, ask=self.ask, tell=self.told.append, now=self.now)

    def now(self):
        return self.clock[0]

    async def talk(self, member, system, prompt):
        return "嗯"

    async def ask(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        if "现在想做什么" in prompt:
            return json.dumps(self.said[member["name"]].pop(0), ensure_ascii=False)
        return json.dumps({} if "刚才实际做成了" in prompt else self.plan, ensure_ascii=False)

    def run(self, member, **decision):
        self.said[member["name"]].append(decision)

        async def go():
            done = await self.life.run(members.get(self.db, member["id"]))
            await self.chat.wait_idle()
            return done

        self.clock[0] += 60
        return asyncio.run(go())

    def lines(self, member):
        return see(
            self.db, self.house, members.get(self.db, member["id"]), members.all_(self.db), set(), now=self.now()
        )

    def spoken(self, member):
        return [m.text for m in self.chat.messages if m.speaker_id == member["id"]]


def one(house, kind, room):
    return next(p for p in house.pieces if p["type"] == f"base/{kind}" and p["room"] == room)


WANT = {"action": "home", "room": "living", "topic": "把茶几挪到前墙那边", "reason": "沙发前面太挤"}


def test_she_puts_it_to_the_others_and_moves_it_once_nobody_minds(db):
    h = Home(db)
    a, b, c = h.who
    table = one(h.house, "coffee-table", "living")
    was = list(table["at"])
    asked = h.run(a, **WANT, message="我想把茶几挪到前墙那边，沙发前面太挤了，你们觉得呢？")
    # Nothing moved: she asked. In her own words in the family chat, and it is in the feed as talking it over.
    assert asked["status"] == "done" and asked["action"] == "propose"
    assert asked["summary"] == "跟大家商量：想动客厅，把茶几挪到前墙那边" and table["at"] == was
    assert h.spoken(a) == ["我想把茶几挪到前墙那边，沙发前面太挤了，你们觉得呢？"]
    home_line = next(line for line in h.prompts[0][1].splitlines() if line.startswith("- home："))
    assert (
        "自己的卧室随你，直接动" in home_line and "共用的房间是大家的（小林放在那儿的东西也算），要先商量" in home_line
    )
    assert "- opinion：" not in h.prompts[0][1]  # nothing to give an opinion on yet
    [put] = proposals.waiting(db, h.house, h.now())
    assert (put["member"], put["room"], put["what"], put["why"], put["status"]) == (
        a["id"], "living", "把茶几挪到前墙那边", "沙发前面太挤", "open",
    )  # fmt: skip
    # Each of the others is told, need not wait her hour out, and can say yes or no whatever else she does.
    last = {
        m["id"]: db.one("SELECT max(at) AS at FROM activities WHERE member = ?", (m["id"],))["at"] or 0 for m in h.who
    }
    assert (
        proposals.turn(db, h.house, b["id"], last[b["id"]], h.now())
        == "大阪想动客厅，想听听你的意见：把茶几挪到前墙那边"
    )
    assert proposals.turn(db, h.house, a["id"], last[a["id"]], h.now()) == ""
    assert f"- [{put['id']}] 大阪想动客厅：把茶几挪到前墙那边（沙发前面太挤），1 分钟前提的。你还没说" in h.lines(b)
    assert "- 你提的：想动客厅，把茶几挪到前墙那边。阿紫还没说；小夏还没说。" in h.lines(a)
    said = {"about": put["id"], "say": "ok", "words": "行啊，挪吧，我也老磕到腿"}
    done = h.run(b, action="stay", doing="窝着", opinion=said)
    assert done["summary"] == "窝着，对大阪想动客厅的事说了行" and "行啊，挪吧，我也老磕到腿" in h.spoken(b)
    theirs = h.prompts[-1][1]
    assert "[在商量的事]" in theirs and "- opinion：对「在商量的事」说你的看法" in theirs
    assert '"opinion": {"about": 0, "say": "", "words": ""}' in theirs
    assert proposals.turn(db, h.house, b["id"], h.now(), h.now()) == ""  # she has said
    assert "你说了行" in h.lines(b) and "阿紫：行（行啊，挪吧，我也老磕到腿）；小夏还没说" in h.lines(a)
    assert proposals.agreed(db, h.house, a["id"], "living", h.now()) is None  # one of them has not said yet
    # A second try before it is settled is not another round of asking.
    again = h.run(a, **WANT)
    assert again["status"] == "failed" and again["reason"] == "你上一件商量的事还没定下来，等它有了结果再提新的"
    assert (
        h.run(c, action="stay", opinion={"about": put["id"], "say": "行"})["summary"]
        == "待着，对大阪想动客厅的事说了行"
    )
    assert set(h.spoken(c)) <= {"嗯"}  # a bare yes is not a line in the chat (嗯: the chat going on by itself)
    # Nobody against: it is her turn, she is told she can, and the same choice now really moves it.
    assert (
        proposals.turn(db, h.house, a["id"], last[a["id"]], h.now())
        == "你想动客厅的事（把茶几挪到前墙那边）大家没意见，可以动了"
    )
    assert "- 你想动客厅的事「把茶几挪到前墙那边」大家没意见，可以动了：选 home，room 写 living" in h.lines(a)
    assert "- 大阪要动客厅：把茶几挪到前墙那边（大家没意见，她还没动手）" in h.lines(b)
    h.plan = {"changes": [{"do": "move", "piece": table["id"], "where": {"against": "front"}}], "why": "腾出沙发前面"}
    moved = h.run(a, **WANT)
    assert moved["action"] == "home" and moved["summary"].startswith("动了客厅：把客厅的茶几从") and table["at"] != was
    menu = next(p for name, p in h.prompts if "这是共用的房间" in p)
    assert "你和大家商量过，没人反对的是：把茶几挪到前墙那边。就按说好的来" in menu
    kept = db.one("SELECT status, result FROM proposals WHERE id = ?", (put["id"],))
    assert kept["status"] == "done" and kept["result"] == moved["summary"]
    assert "[在商量的事]" not in h.lines(a) and {"type": "wishes"} in h.told
    # What was agreed was that once: the next change to the room is asked again.
    assert h.run(a, **{**WANT, "topic": "再把沙发转个向"})["action"] == "propose"


def test_someone_against_and_it_comes_back_to_her_with_the_reason(db):
    h = Home(db)
    a, b, c = h.who
    h.run(a, **WANT)
    assert h.spoken(a) == ["我想动一下客厅：把茶几挪到前墙那边。你们觉得行吗？"]  # she gave no line of her own
    [put] = proposals.waiting(db, h.house, h.now())
    said = h.run(b, action="stay", opinion={"about": put["id"], "say": "no", "words": "挪到那边挡着门了"})
    assert said["summary"] == "待着，对大阪想动客厅的事说了不行"
    assert db.one("SELECT status FROM proposals WHERE id = ?", (put["id"],))["status"] == "objected"
    assert proposals.agreed(db, h.house, a["id"], "living", h.now()) is None
    assert proposals.turn(db, h.house, a["id"], NOON, h.now()) == "你想动客厅的事没成，阿紫：不行（挪到那边挡着门了）"
    assert "- 你想动客厅的事「把茶几挪到前墙那边」没成：阿紫：不行（挪到那边挡着门了）。可以换个办法再提" in h.lines(a)
    assert proposals.answer(db, h.house, c["id"], put["id"], "ok") is None  # settled: nothing left to say to
    # She may think again and ask again; a day later the no is no longer in front of her.
    assert h.run(a, **{**WANT, "topic": "那就把茶几往沙发这边靠一点"})["action"] == "propose"
    h.clock[0] += proposals.NEWS + 60
    assert "没成" not in h.lines(a)


def test_her_own_room_needs_nobodys_say(db):
    h = Home(db)
    a = h.who[0]
    desk = one(h.house, "desk", bedroom(a["id"]))
    h.plan = {"changes": [{"do": "move", "piece": desk["id"], "where": {"against": "left"}}], "why": "靠窗"}
    done = h.run(a, action="home", reason="想让书桌换个地方")
    assert done["action"] == "home" and done["summary"].startswith("动了自己的卧室：")
    assert proposals.waiting(db, h.house, h.now()) == [] and h.spoken(a) == []


def test_who_is_waited_for_and_for_how_long(db):
    h = Home(db)
    a, b, c = h.who
    # One whose plan has run out cannot say, and one who is out is not here to: neither is waited for.
    conn = connections.add(db, {"name": "套餐", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.change(db, c["id"], {**members.get(db, c["id"]), "aliases": [], "connection_id": conn["id"]})
    error = "API error (status 402 Payment Required): usage balance exhausted"
    ledger.record(db, conn, "m", ledger.Usage(), purpose="chat", by_owner=False, ms=1, member=c["id"], error=error)
    put = proposals.propose(db, h.house, a["id"], "living", "换一套配色", now=NOON)
    assert proposals.voters(db, h.house, put) == [b["id"]]
    assert proposals.answer(db, h.house, c["id"], put["id"], "no", "不喜欢") is None
    assert proposals.answer(db, h.house, a["id"], put["id"], "ok") is None  # nor is her own word
    assert proposals.answer(db, h.house, b["id"], put["id"], "嗯……再想想") is None  # neither yes nor no
    assert proposals.answer(db, h.house, b["id"], put["id"], "ok", now=NOON + 60)["status"] == "agreed"
    # Agreed and never done: let go after three days. The room is free to be talked over again.
    with pytest.raises(proposals.Refused, match="你上一件商量的事还没定下来"):
        proposals.propose(db, h.house, a["id"], "kitchen", "挪冰箱", now=NOON + 120)
    with pytest.raises(proposals.Refused, match="大阪正在商量客厅的事"):
        proposals.propose(db, h.house, b["id"], "living", "挪沙发", now=NOON + 120)
    assert proposals.waiting(db, h.house, NOON + 60 + proposals.KEEP + 1) == []
    assert db.one("SELECT status FROM proposals WHERE id = ?", (put["id"],))["status"] == "lapsed"
    # A day with nobody against is nobody against.
    slow = proposals.propose(db, h.house, b["id"], "living", "挪沙发", now=NOON + 400_000)
    assert slow["status"] == "open" and proposals.agreed(db, h.house, b["id"], "living", NOON + 400_000 + 3600) is None
    assert proposals.agreed(db, h.house, b["id"], "living", NOON + 400_000 + proposals.WAIT + 1)["id"] == slow["id"]
    # Nobody at home to ask: she need not wait for anyone. Not for a bedroom, a hall, or nothing in particular.
    h.house.where[a["id"]] = {"room": None, "pose": "out", "since": 0}
    alone = proposals.propose(db, h.house, a["id"], "kitchen", "挪冰箱", now=NOON + 900_000)
    assert alone["status"] == "open"  # 阿紫 is still at home
    for room, why in ((bedroom(b["id"]), "不是共用的"), ("nowhere", "不是共用的")):
        with pytest.raises(proposals.Refused, match=why):
            proposals.propose(db, h.house, c["id"], room, "换配色")
    with pytest.raises(proposals.Refused, match="没说想怎么改"):
        proposals.propose(db, h.house, c["id"], "fun", "  ")


def test_with_nobody_to_ask_she_goes_ahead(db):
    h = Home(db, names=("大阪",))
    a = h.who[0]
    done = h.run(a, **WANT)
    assert done["action"] == "propose" and "家里这会儿没有别人能商量，可以直接动" in done["summary"]
    assert proposals.agreed(db, h.house, a["id"], "living", h.now())["what"] == "把茶几挪到前墙那边"


def test_the_owner_can_see_what_is_being_talked_over(db):
    h = Home(db)
    a, b, _ = h.who
    app = create_app(db, "123456", chat=Conversation(db))
    put = proposals.propose(db, app.state.house, a["id"], "living", "把茶几挪到前墙那边", "沙发前面太挤")
    proposals.answer(db, app.state.house, b["id"], put["id"], "no", "挡着门")
    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.get("/api/proposals").status_code == 401
    c.post("/api/login", json={"password": "a long password"})
    [seen] = c.get("/api/proposals").json()["proposals"]
    assert (seen["name"], seen["room"], seen["what"], seen["status"]) == (
        "大阪",
        "客厅",
        "把茶几挪到前墙那边",
        "objected",
    )
    assert seen["said"] == "阿紫：不行（挡着门）"


def test_everyone_hears_of_what_the_owner_puts_in_the_storage_room_for_anyone(db):
    h = Home(db, names=("大阪", "阿紫"))
    a, b = h.who
    sched = Scheduler(db, h.life, present=lambda: True, now=h.now, rng=random.Random(1))
    sched.next_at.update({a["id"]: NOON + 9000, b["id"]: NOON + 9000})  # both settled in for a long while
    assert sched.due() == []
    assert storage.put_out(h.house, 0) == []  # the boxes the room came with are not news
    lamp = storage.by_owner(h.house, h.house.put, "base/floor-lamp", "storage")
    storage.by_owner(h.house, h.house.put, "base/chair", "storage")
    storage.stock(h.house, "base/stool", a["id"], now=h.now())  # for her alone: the others do not hear of it this way
    h.clock[0] += 60
    # Something waiting in her head does not come before what has just come into the home.
    memory.add(db, b["id"], "thread", "答应过要查洞里的鱼有没有眼睛", due=h.now() - 10, now=h.now() - 100)
    why = dict((m["name"], w) for m, w in sched.due())
    assert why == {
        "大阪": "小林把凳子放进了储物间，是给你的",
        "阿紫": "小林往储物间放了落地灯、椅子，没说给谁，谁想要都可以去搬",
    }
    # Once she has had her turn she knows; and what someone has carried off is no longer news to anyone.
    h.run(b, action="stay", minutes=60)
    sched.next_at[b["id"]] = h.now() + 9000
    assert all(not w.startswith("小林往储物间放了") for m, w in sched.due() if m["id"] == b["id"])
    h.run(a, action="stay", minutes=60)
    sched.next_at[a["id"]] = h.now() + 9000
    storage.carry(h.house, lamp["id"], b["id"], bedroom(b["id"]), {"against": "left"})
    assert storage.put_out(h.house, 0) == ["椅子"]


def test_a_thing_can_be_put_by_one_end_of_another(db):
    h = Home(db, names=("大阪",))
    a, house = h.who[0], h.house
    rid = bedroom(a["id"])
    bed, lamp = one(house, "bed", rid), one(house, "floor-lamp", rid)
    house.remove(one(house, "nightstand", rid)["id"])  # as in the home this came from: nothing beside the bed
    assert (bed["at"], bed["turn"]) == ([2, 0], 0)  # its head against the back wall

    def put(**where):
        redecorate.apply(house, [{"do": "move", "piece": lamp["id"], "where": where}], {rid}, rid, owner=a["id"])
        return lamp["at"]

    assert put(near=bed["id"]) == [0, 1]  # next to it, somewhere along its side: what she kept getting
    assert put(near=bed["id"], side="head") == [0, 0]  # by the pillow: the wall is behind the head, so beside it
    assert put(near=bed["id"], side="foot") == [2, 5]  # past the foot of it
    assert put(near=bed["id"], side="left") == [0, 1] and put(near=bed["id"], side="back") == [0, 0]
    put(against="front")  # out of the way
    house.move(bed["id"], at=[3, 5], turn=90)  # turned to face left: its head is now on the right
    assert redecorate._side(bed, "head") == "right" and redecorate._side(bed, "foot") == "left"
    assert put(near=bed["id"], side="head")[0] == 8 and put(near=bed["id"], side="foot")[0] == 1  # past each end
    assert redecorate._side(bed, "不知道") == "" and redecorate._side(one(house, "frame-medium", rid), "head") == ""
    menu = redecorate.bedroom_menu(house, a["id"])
    assert "side（挨着它的哪一头，可空：head 床头那头 / foot 床尾那头" in menu and '"near": "", "side": ""' in menu

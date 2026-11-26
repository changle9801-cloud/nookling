"""The owner at the computer, and one of them coming to find them there (lively.md, 127; desk.py)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import budget, connections, desk, desktop_pet, homeclock, ledger, members, owner, transcript
from nookling.app import create_app
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life

NOON = 1_800_000_000.0  # noon in the home: nobody is asleep
MIN = 60.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def owner_says(db, at, text="嗯？"):
    transcript.save(db, transcript.OWNER, "小林", text, [], at)


def test_at_the_computer_is_a_key_or_the_mouse_touched_lately_and_the_shell_still_there(db):
    assert not desk.here(db, NOON)
    desk.report(db, 20, NOON)
    assert desk.here(db, NOON) and desk.here(db, NOON + 2 * MIN)
    assert not desk.here(db, NOON + 3 * MIN)  # the shell stopped telling: closed, or the computer asleep
    desk.report(db, desk.ACTIVE + 1, NOON)
    assert not desk.here(db, NOON)  # left alone too long
    desk.report(db, desk.ACTIVE - 30, NOON)
    assert not desk.here(db, NOON + MIN)  # and longer still by now


def test_each_comes_so_many_times_a_day_one_at_a_time_and_later_after_one_not_answered(db):
    a, b = members.add(db, {"name": "大阪"}), members.add(db, {"name": "小八"})
    t = NOON
    desk.report(db, 0, t)
    assert desk.may_come(db, a["id"], t) == desk.CALLS_PER_DAY
    desk.came(db, a["id"], "小林，你看这个", 1, t)
    owner_says(db, t + 2 * MIN)  # answered
    t += desk.BETWEEN - MIN
    desk.report(db, 0, t)
    assert desk.may_come(db, b["id"], t) == 0  # someone came a moment ago
    t += 2 * MIN
    desk.report(db, 0, t)
    assert desk.may_come(db, b["id"], t) == desk.CALLS_PER_DAY
    assert desk.may_come(db, a["id"], t) == desk.CALLS_PER_DAY - 1
    desk.came(db, b["id"], "小林，问你个事", 2, t)  # not answered
    t += desk.BETWEEN + MIN
    desk.report(db, 0, t)
    assert desk.may_come(db, a["id"], t) == 0
    t += desk.UNANSWERED - desk.BETWEEN
    desk.report(db, 0, t)
    assert desk.may_come(db, a["id"], t) == desk.CALLS_PER_DAY - 1
    for i in range(2):  # her day's worth
        desk.came(db, a["id"], "又是我", 3 + i, t + i * desk.UNANSWERED)
    t += 2 * desk.UNANSWERED
    desk.report(db, 0, t)
    assert desk.may_come(db, a["id"], t) == 0 and desk.may_come(db, b["id"], t) == desk.CALLS_PER_DAY - 1


def test_not_now_keeps_them_away_until_told_otherwise(db):
    a = members.add(db, {"name": "大阪"})
    desk.report(db, 0, NOON)
    desk.quiet(db, 60, NOON)
    assert desk.may_come(db, a["id"], NOON + 30 * MIN) == 0
    assert desk.view(db, NOON)["quiet_until"] == NOON + 3600
    desk.quiet(db, 0, NOON)
    assert desk.may_come(db, a["id"], NOON) == desk.CALLS_PER_DAY
    until = desk.quiet(db, "day", NOON)
    assert homeclock.at(db, until).hour == 6 and until > NOON
    assert desk.may_come(db, a["id"], NOON + 3 * 3600) == 0


def test_she_knows_the_owner_is_at_the_computer_and_once_that_they_did_not_answer(db):
    a = members.add(db, {"name": "大阪"})
    assert desk.words(db, a["id"], "小林", "你", NOON) == []
    desk.report(db, 0, NOON)
    assert desk.words(db, a["id"], "小林", "你", NOON) == [
        "[小林在电脑前]（小林这会儿在电脑前忙着，桌面右下角有个小小的你，跟着你在家里的样子动。）"
    ]
    assert "小小的小八，跟着她" in desk.words(db, a["id"], "小林", "小八", NOON)[0]
    desk.came(db, a["id"], "小林，你看窗外下雪了", 7, NOON)
    later = NOON + 20 * MIN
    (line,) = desk.words(db, a["id"], "小林", "你", later)  # not at the computer by now
    assert line == "- 你20 分钟前去桌面上找小林，说「小林，你看窗外下雪了」，小林没回，大概那会儿在忙。不用放在心上。"
    assert desk.words(db, a["id"], "小林", "你", later + MIN) == []  # once
    desk.came(db, a["id"], "小林，再看一眼", 8, later)
    owner_says(db, later + 3 * MIN)
    assert desk.words(db, a["id"], "小林", "你", later + 30 * MIN) == []  # answered: nothing to tell


def test_a_line_to_the_owner_sets_nobody_else_talking(db):
    a = members.add(db, {"name": "大阪"})
    members.add(db, {"name": "小八"})
    chat = Conversation(db)

    async def go():
        said = chat.to_owner(a["id"], "小林，你看这个")
        assert not chat.busy
        return said

    said = asyncio.run(go())
    assert (said.speaker_id, said.text, said.via) == (a["id"], "小林，你看这个", transcript.DESK)
    assert [m.text for m in transcript.load(db, 10)] == ["小林，你看这个"]


class Model:
    def __init__(self, db, conn, decided):
        self.db, self.conn, self.decided = db, conn, decided
        self.prompts = []

    async def __call__(self, member, system, prompt):
        self.prompts.append(prompt)
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        return json.dumps(self.decided if "现在想做什么" in prompt else {}, ensure_ascii=False)


def living(db, monkeypatch, decided):
    clock = lambda: NOON  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    made = {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1}
    conn = connections.add(db, {**made, "price_out": 1})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    members.add(db, {"name": "小八", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn, decided)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    told = []
    life = Life(db, house, chat, ask=model, tell=told.append, now=clock)
    return life, chat, model, a, told


def test_at_the_computer_she_may_go_and_find_the_owner_and_the_corner_turns_to_her(db, monkeypatch):
    decided = {"action": "desk", "reason": "想让小林看看", "message": "你看窗外下雪了！", "minutes": 10}
    life, chat, model, a, told = living(db, monkeypatch, decided)
    desktop_pet.keep(db, member=a["id"])
    desk.report(db, 10, NOON)

    async def go():
        done = await life.run(members.get(db, a["id"]))
        await chat.wait_idle()
        return done

    done = asyncio.run(go())
    (asked,) = [p for p in model.prompts if "现在想做什么" in p]
    assert "[小林在电脑前]（小林这会儿在电脑前忙着，桌面右下角有个小小的你" in asked
    assert "- desk：小林这会儿在电脑前。" in asked and f"今天还能找 {desk.CALLS_PER_DAY} 回" in asked
    assert "|desk|" in asked
    assert done["status"] == "done" and done["summary"] == "去桌面上找小林：小林，你看窗外下雪了！"
    (said,) = transcript.load(db, 10)  # nobody else was set talking
    assert (said.speaker_id, said.text, said.via) == (a["id"], "小林，你看窗外下雪了！", transcript.DESK)
    assert {"type": "pet", "calling": a["id"], "text": said.text, "message": said.id} in told
    assert desk.may_come(db, a["id"], NOON) == 0  # one at a time


def test_away_from_the_computer_there_is_no_going_to_find_them(db, monkeypatch):
    decided = {"action": "desk", "reason": "想", "message": "在吗", "minutes": 10}
    life, chat, model, a, told = living(db, monkeypatch, decided)

    async def go():
        done = await life.run(members.get(db, a["id"]))
        await chat.wait_idle()
        return done

    done = asyncio.run(go())
    (asked,) = [p for p in model.prompts if "现在想做什么" in p]
    assert "在电脑前" not in asked and "- desk：" not in asked and "|desk|" not in asked
    assert done["status"] == "failed" and "不在电脑前" in done["reason"]
    assert transcript.load(db, 10) == [] and not [e for e in told if e.get("type") == "pet"]


def test_the_shell_says_how_long_the_computer_was_left_and_the_owner_answers_from_the_desktop(db):
    a = members.add(db, {"name": "大阪"})
    app = create_app(db, "123456", chat=Conversation(db))
    with TestClient(app, client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        assert c.post("/api/pet/desk", json={"idle": "soon"}).status_code == 400
        assert c.post("/api/pet/desk", json={"idle": 12}).json()["here"] is True
        assert c.get("/api/pet").json()["desk"]["here"] is True
        assert c.post("/api/pet/desk", json={"quiet": 60}).json()["quiet_until"] > 0
        assert c.post("/api/pet/desk", json={"quiet": 0}).json()["quiet_until"] == 0
        assert c.post("/api/pet/reply", json={"member": "m-nobody", "text": "嗯"}).status_code == 404
        assert c.post("/api/pet/reply", json={"member": a["id"], "text": " "}).status_code == 400
        with c.websocket_connect("/api/ws?pet=1") as pet, c.websocket_connect("/api/ws") as page:
            pet.receive_json(), page.receive_json()
            app.state.doing.tell({"type": "pet", "calling": a["id"], "text": "小林，你看", "message": 1})
            assert pet.receive_json() == {"type": "pet", "calling": a["id"], "text": "小林，你看", "message": 1}
            got = c.post("/api/pet/reply", json={"member": a["id"], "text": "看到了，真好看"}).json()
            assert (got["speaker"], got["via"]) == (transcript.OWNER, transcript.DESK)
            assert got["mentions"] == [a["id"]]  # she answers first
            page_got = page.receive_json()
            assert page_got["type"] == "message" and page_got["message"]["text"] == "看到了，真好看"

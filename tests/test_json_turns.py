"""A turn that must end in JSON (lively.md, 124): DeepSeek browsed through all her tool steps while deciding and then
answered in something else, one turn in seven, losing everything she had looked up. Now she is told when the tools
are taken away, gets fewer steps to decide in, and one more go if the answer is not JSON."""

import asyncio
import json
import random

import pytest

from nookling import budget, connections, gateway, homeclock, ledger, members, owner, tools
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.gateway import Answer
from nookling.gateway import ledger as gateway_ledger
from nookling.house import House
from nookling.life import DECIDE_STEPS, TOOLS_DONE, Life

NOW = 1_800_000_000.0


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = lambda: NOW  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    made = {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"}
    conn = connections.add(db, {**made, "price_in": 1, "price_out": 1})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    asked = []
    answers = []

    async def ask(db_, conn_, system, messages, **kw):
        asked.append({"prompt": messages[-1]["content"], **kw})
        gateway_ledger.record(db_, conn_, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                              member=kw.get("member"), ms=1)  # fmt: skip
        return Answer(answers.pop(0) if answers else "{}", "m", ledger.Usage())

    monkeypatch.setattr(gateway, "ask", ask)
    chat = Conversation(db, ask=lambda *a_, **k: None, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, tell=lambda event: None, now=clock)
    yield db, life, a, asked, answers
    db.close()


def run(life, member):
    return asyncio.run(life.run(members.get(life.db, member["id"])))


STAY = json.dumps({"action": "stay", "reason": "想", "doing": "发呆", "minutes": 20}, ensure_ascii=False)


def test_deciding_she_has_fewer_tool_steps_and_is_told_when_they_are_taken_away(home):
    db, life, a, asked, answers = home
    answers.append(STAY)
    assert run(life, a)["status"] == "done"
    [decide] = asked
    assert decide["with_tools"] and decide["most_steps"] == DECIDE_STEPS and decide["last_word"] == TOOLS_DONE


def test_an_answer_that_is_not_json_gets_one_more_go_without_tools(home):
    db, life, a, asked, answers = home
    answers += ['<｜tool▁calls▁begin｜>browse<｜tool▁sep｜>{"source": "steam"}', STAY]
    done = run(life, a)
    assert done["status"] == "done" and done["summary"] == "发呆"
    first, again = asked
    assert not again["with_tools"]
    assert "你刚才的回答不是要的那种 JSON：「<｜tool▁calls▁begin｜>browse" in again["prompt"]
    assert again["prompt"].startswith(first["prompt"])  # the same question, and what was wrong with the answer


def test_twice_not_json_the_turn_is_lost_and_what_she_said_is_kept(home):
    db, life, a, asked, answers = home
    answers += ["我想先看看 Steam 上那款游戏", "还是想先看看"]
    done = run(life, a)
    assert done["status"] == "failed" and len(asked) == 2
    reason = db.one("SELECT reason FROM activities WHERE member = ? ORDER BY id DESC LIMIT 1", (a["id"],))["reason"]
    assert reason == "回答不是合法的 JSON，这次没做（她回的是：「我想先看看 Steam 上那款游戏」）"


# ---- the gateway's side -----------------------------------------------------------------------------------------


def test_as_the_tools_are_taken_away_she_is_told_and_most_steps_holds(tmp_path, monkeypatch):
    import httpx2

    db = Database.open(tmp_path)
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    monkeypatch.setattr(tools, "specs", lambda *_, **__: [{"name": "echo", "description": "", "input_schema": {}}])
    monkeypatch.setattr(tools, "steps_for", lambda *_, **__: 8)

    async def call(*_, **__):
        return "又一次"

    monkeypatch.setattr(tools, "call", call)
    seen = []

    def reply(request):
        body = json.loads(request.content)
        seen.append(body)
        use = {"id": f"c{len(seen)}", "type": "function", "function": {"name": "echo", "arguments": "{}"}}
        message = {"content": "{}"} if "tools" not in body else {"content": "", "tool_calls": [use]}
        return httpx2.Response(200, json={"model": "m", "choices": [{"message": message}], "usage": {}})

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(reply))
    answer = asyncio.run(gateway.ask(db, conn, "s", [{"role": "user", "content": "x"}], purpose="life",
                                     by_owner=False, member=a["id"], with_tools=True, most_steps=2,
                                     last_word="只写 JSON"))  # fmt: skip
    assert answer.text == "{}" and len(seen) == 3  # two steps with tools, and the answer
    assert "tools" not in seen[-1] and seen[-1]["messages"][-1] == {"role": "user", "content": "只写 JSON"}
    assert all(m.get("content") != "只写 JSON" for m in seen[1]["messages"])  # only as they are taken away
    db.close()


def test_after_claudes_tool_results_the_word_goes_in_the_same_turn():
    turns = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "又一次"}]}]
    gateway._say_last(turns, "只写 JSON")
    assert len(turns) == 1 and turns[0]["content"][-1] == {"type": "text", "text": "只写 JSON"}

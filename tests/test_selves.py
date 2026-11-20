"""She changes her own card, and the owner can put it back (lively.md, 13)."""

import asyncio
import json
import random

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, members, owner, selves
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.life import Life


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def her(db, **fields):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    card = {"persona": "爱看书", "interests": "神话", **fields}
    return members.add(db, {"name": "大阪", "connection_id": conn["id"], **card})


def test_what_she_changes_is_kept_with_what_it_said_before(db):
    a = her(db)
    wanted = {"persona": "爱看书，也爱看修东西", "interests": "", "name": "别的名字"}
    done = selves.change(db, a, wanted, "这阵子变了", 5.0)
    assert done == ["身份和性格", "兴趣"]
    now = members.get(db, a["id"])
    assert now["persona"] == "爱看书，也爱看修东西" and now["interests"] == "" and now["name"] == "大阪"
    rows = {r["field"]: r for r in selves.changes(db, a["id"])}
    assert rows["persona"]["before"] == "爱看书" and rows["persona"]["why"] == "这阵子变了"
    assert rows["interests"]["label"] == "兴趣"


def test_nothing_to_change_and_too_long_are_said(db):
    a = her(db)
    with pytest.raises(selves.NoChange, match="没什么要改"):
        selves.change(db, a, {"persona": "爱看书"}, "")
    with pytest.raises(selves.NoChange, match="没说要改"):
        selves.change(db, a, "全改", "")
    with pytest.raises(selves.NoChange, match="太长"):
        selves.change(db, a, {"tagline": "长" * 200}, "")


def test_the_owner_puts_back_the_latest_word_only(db):
    a = her(db)
    selves.change(db, a, {"persona": "第二版"}, "")
    selves.change(db, members.get(db, a["id"]), {"persona": "第三版"}, "")
    latest, older = selves.changes(db, a["id"])
    with pytest.raises(ValueError, match="又改过"):
        selves.put_back(db, older["id"])
    selves.put_back(db, latest["id"])
    assert members.get(db, a["id"])["persona"] == "第二版"
    with pytest.raises(ValueError, match="已经改回去"):
        selves.put_back(db, latest["id"])
    selves.put_back(db, older["id"])
    assert members.get(db, a["id"])["persona"] == "爱看书"


def test_she_decides_to_in_her_own_time(db):
    a = her(db)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        if "现在想做什么" in prompt:
            return json.dumps({"action": "self", "reason": "想了想"})
        return json.dumps({"changes": {"interests": "修东西"}, "why": "最近老看拆解"})

    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=lambda _: None)
    done = asyncio.run(doing.run(members.get(db, a["id"])))
    assert done["status"] == "done" and "兴趣" in done["summary"] and "最近老看拆解" in done["summary"]
    assert "- self：" in prompts[0] and "小林替你写的，只是个起点" in prompts[1]
    assert "[interests] 兴趣（小林写的，你没改过）：神话" in prompts[1]
    assert "（这阵子家里还没记下你的什么事）" in prompts[1] and not prompts[1].startswith("隔了一阵")
    assert members.get(db, a["id"])["interests"] == "修东西"
    assert db.one("SELECT 1 FROM memories WHERE text LIKE '改了关于自己的描述%'")


def test_she_may_think_about_it_and_leave_it(db):
    a = her(db)
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))

    async def ask(member, system, prompt):
        if "现在想做什么" in prompt:
            return json.dumps({"action": "self", "reason": "想了想"})
        return json.dumps({"changes": {}, "why": ""})

    doing = Life(db, house, Conversation(db, ask=ask), ask=ask, tell=lambda _: None)
    done = asyncio.run(doing.run(members.get(db, a["id"])))
    assert done["status"] == "failed" and "没什么要改" in done["reason"]
    assert members.get(db, a["id"])["interests"] == "神话"


def test_the_family_page_shows_it_and_puts_it_back(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    a = her(db)
    selves.change(db, a, {"persona": "变了"}, "就是变了")
    shown = next(m for m in client.get("/api/members").json()["members"] if m["id"] == a["id"])
    change = shown["card_changes"][0]
    assert (change["label"], change["before"], change["after"]) == ("身份和性格", "爱看书", "变了")
    back = client.post(f"/api/members/{a['id']}/card-changes/{change['id']}/undo").json()
    assert back["persona"] == "爱看书" and back["card_changes"][0]["undone"]
    assert client.post(f"/api/members/{a['id']}/card-changes/{change['id']}/undo").status_code == 400
    db.close()

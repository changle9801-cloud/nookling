"""Once a week (n3-memory.md, 6): repeats merged, outdated ones set aside, the page shows what became of them."""

import asyncio

from fastapi.testclient import TestClient
from test_memory import db, family  # noqa: F401 - db is the fixture
from test_tidy import Model

from nookling import memory, tidy
from nookling.app import create_app

T0 = 1_800_000_000.0


def fill(store, member, n, **kw):
    return [memory.add(store, member, "experience", f"第{i}件小事", now=T0 - 86400 + i, **kw) for i in range(n)]


def weekly(store, model, at=T0):
    t = tidy.Tidier(store, ask=model, present=lambda: True, now=lambda: at)
    asyncio.run(t.step())
    return t


def test_only_someone_remembering_more_than_forty_things_and_once_a_week(db):  # noqa: F811
    _, a, b = family(db)
    fill(db, a["id"], tidy.WEEKLY_MIN)
    model = Model()
    weekly(db, model)
    assert model.prompts == []  # forty is not more than forty
    fill(db, b["id"], tidy.WEEKLY_MIN + 1)
    model = Model({"merge": [], "stale": []}, {"merge": [], "stale": []})
    weekly(db, model)
    assert len(model.prompts) == 1 and "阿紫记得的事" in model.prompts[0] and "#" in model.prompts[0]
    assert tidy.state(db)["last"]["what"] == "阿紫的每周整理"
    weekly(db, model, at=T0 + tidy.WEEK - 60)
    assert len(model.prompts) == 1  # not again this week
    weekly(db, model, at=T0 + tidy.WEEK)
    assert len(model.prompts) == 2


def test_repeats_are_merged_and_outdated_ones_set_aside(db):  # noqa: F811
    _, a, _ = family(db)
    rows = fill(db, a["id"], tidy.WEEKLY_MIN - 3)
    one = memory.add(db, a["id"], "experience", "和主人聊了周末去爬山", now=T0 - 50)
    two = memory.add(db, a["id"], "experience", "主人说周末想去爬香山", scope="family", now=T0 - 40)
    known = memory.add(db, a["id"], "knowledge", "主人周末要去爬山", now=T0 - 30)
    pinned = memory.add(db, a["id"], "knowledge", "主人怕冷", pinned=True, now=T0 - 20)
    weighty = memory.add(db, a["id"], "experience", "弄明白了一件早就过去的事", importance=3, now=T0 - 10)
    model = Model(
        {
            "merge": [
                {"ids": [one["id"], two["id"]], "text": "和主人聊了周末去爬香山"},
                {"ids": [rows[0]["id"], known["id"]], "text": "层不一样，不能合并"},
                {"ids": [rows[1]["id"], 99999], "text": "只有一条认得"},
            ],
            "stale": [
                {"id": rows[2]["id"], "why": "过去了"},
                {"id": pinned["id"], "why": "常驻的不动"},
                {"id": weighty["id"], "why": "重要但不是常驻，也会过去"},
            ],
        }
    )
    weekly(db, model)
    new = memory.get(db, memory.get(db, one["id"])["replaced_by"])
    assert (new["text"], new["scope"], new["source"], new["layer"]) == (
        "和主人聊了周末去爬香山",
        "family",
        "merge",
        "experience",
    )
    assert memory.get(db, two["id"])["replaced_by"] == new["id"]
    assert [memory.get(db, r["id"])["status"] for r in (rows[0], known, rows[1])] == ["active"] * 3
    assert memory.get(db, rows[2]["id"])["status"] == "stale"
    assert memory.get(db, pinned["id"])["status"] == "active"
    assert memory.get(db, weighty["id"])["status"] == "stale"
    last = tidy.state(db)["last"]
    assert (last["merged"], last["stale"]) == (2, 2)


def test_what_the_family_knows_of_the_owner_is_tidied_too_and_a_bad_answer_waits_a_week(db):  # noqa: F811
    family(db)
    for i in range(tidy.WEEKLY_MIN + 1):
        memory.add(db, "", "knowledge", f"主人的第{i}个习惯", scope="family", about="owner", now=T0 - i)
    model = Model("not json")
    weekly(db, model)
    assert "全家关于主人记得的事" in model.prompts[0]
    assert "JSON" in tidy.state(db)["last"]["error"] and "" in tidy.state(db)["weekly"]
    weekly(db, model, at=T0 + 60)
    assert len(model.prompts) == 1


def test_the_page_shows_what_became_of_them(db):  # noqa: F811
    _, a, _ = family(db)
    one = memory.add(db, a["id"], "experience", "和主人聊了爬山")
    two = memory.add(db, a["id"], "experience", "主人想去爬香山")
    new = memory.add(db, a["id"], "experience", "和主人聊了周末去爬香山", source="merge")
    memory.merge(db, one["id"], new["id"])
    memory.merge(db, two["id"], new["id"])
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    shown = {m["text"]: m for m in c.get("/api/memories?status=").json()["memories"]}
    assert shown["和主人聊了爬山"]["merged_into"] == "和主人聊了周末去爬香山"
    assert (shown["和主人聊了周末去爬香山"]["took_in"], shown["和主人聊了周末去爬香山"]["source_words"]) == (
        2,
        "每周整理时合并的",
    )

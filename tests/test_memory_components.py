"""Stateful memory components synchronize only an authorized snapshot and remain swappable."""

import asyncio

import pytest

from nookling import engines, members, memory, owner, plugins
from nookling.db import Database
from nookling.plugins import Engine, Plugin


@pytest.fixture
def fixture(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    a, b = [members.add(db, {"name": name}) for name in ("甲", "乙")]
    mine = memory.add(db, a["id"], "experience", "书桌旁边养薄荷", importance=1)
    secret = memory.add(db, b["id"], "experience", "不公开的种花经历", importance=1)
    calls = []

    async def sync(db, mid, rows, *, namespace):
        calls.append(("sync", mid, namespace, [r["id"] for r in rows]))

    async def recall(db, mid, about, rows, *, namespace):
        calls.append(("recall", mid, namespace, about))
        return [r["id"] for r in rows]

    plugin = Plugin(
        name="memory_test",
        title="Test memory",
        about="test",
        engines={
            "component": Engine("recall", "component", "test", recall, sync=sync),
        },
    )
    plugins._outside[plugin.name] = plugin
    plugins.switch(db, plugin.name, True)
    engines.choose(db, "recall", "component")
    yield db, a, b, mine, secret, calls
    plugins._outside.pop(plugin.name, None)
    db.close()


def test_switching_and_disabling_never_moves_the_memory_store(fixture):
    db, a, _, mine, secret, calls = fixture
    assert [m["id"] for m in asyncio.run(memory.remember(db, a["id"], "薄荷"))] == [mine["id"]]
    assert calls[0] == ("sync", a["id"], "live", [mine["id"]])
    assert secret["id"] not in calls[0][3]
    engines.choose(db, "recall", "home")
    before = len(calls)
    assert asyncio.run(memory.remember(db, a["id"], "薄荷"))
    assert len(calls) == before
    engines.choose(db, "recall", "component")
    plugins.switch(db, "memory_test", False)
    assert asyncio.run(memory.remember(db, a["id"], "薄荷"))
    assert len(calls) == before and memory.get(db, mine["id"])


def test_replay_has_a_separate_namespace(fixture):
    db, a, _, _, _, calls = fixture
    asyncio.run(
        engines.recall(
            db, a["id"], "从前", memory.candidates(db, a["id"]), eid="component", strict=True, namespace="replay"
        )
    )
    assert [c[2] for c in calls] == ["replay", "replay"]


def test_synchronize_and_query_are_serial_for_the_same_member(fixture):
    db, a, _, mine, _, calls = fixture
    entered = asyncio.Event()
    release = asyncio.Event()

    async def sync(db, mid, rows, *, namespace):
        calls.append("sync-start")
        entered.set()
        await release.wait()
        calls.append("sync-end")

    async def query(db, mid, about, rows, *, namespace):
        calls.append("query")
        return [mine["id"]]

    plugins._outside["memory_test"] = Plugin(
        name="memory_test", title="T", about="", engines={"component": Engine("recall", "T", "", query, sync=sync)}
    )

    async def work():
        first = asyncio.create_task(memory.remember(db, a["id"], "薄荷"))
        await entered.wait()
        second = asyncio.create_task(memory.remember(db, a["id"], "种花"))
        await asyncio.sleep(0)
        assert calls == ["sync-start"]
        release.set()
        await asyncio.gather(first, second)

    asyncio.run(work())
    assert calls == ["sync-start", "sync-end", "query"] * 2


def test_sync_failure_falls_back_before_query(fixture, monkeypatch):
    db, a, _, mine, _, calls = fixture

    async def sync(*args, **kwargs):
        raise ValueError("索引还在建立")

    def query(*args, **kwargs):
        pytest.fail("incomplete index must not be searched")

    plugins._outside["memory_test"] = Plugin(
        name="memory_test", title="T", about="", engines={"component": Engine("recall", "T", "", query, sync=sync)}
    )
    monkeypatch.setattr(engines, "tell", None)
    got = asyncio.run(memory.remember(db, a["id"], "薄荷"))
    assert [r["id"] for r in got] == [mine["id"]]
    assert engines.troubles(db)["recall"]["error"] == "索引还在建立"


def test_deleted_during_query_is_not_returned(fixture):
    db, a, _, mine, _, _ = fixture

    async def sync(*args, **kwargs):
        pass

    async def query(db, mid, about, rows, *, namespace):
        memory.remove(db, mine["id"])
        return [mine["id"]]

    plugins._outside["memory_test"] = Plugin(
        name="memory_test", title="T", about="", engines={"component": Engine("recall", "T", "", query, sync=sync)}
    )
    assert asyncio.run(memory.remember(db, a["id"], "薄荷")) == []

"""向量记忆 and the replay (plug-points.md, 5 and 6): memories found by meaning, and seeing that before using it."""

import asyncio
import json
import random

import httpx2
import pytest

from nookling import connections, engines, gateway, members, memory, owner, plugins, replay, transcript
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.plugins import vectors

# The stand-in embedding model: a few meanings, each said in more than one way.
MEANINGS = [("爬山", "登山", "徒步", "hiking"), ("猫", "喵"), ("面试", "求职"), ("下雨", "雨天")]


def meaning(text: str) -> list[float]:
    v = [1.0 if any(w in text for w in words) else 0.0 for words in MEANINGS]
    return v + [0.2]  # a little of everything, so nothing is all zeros


@pytest.fixture
def embedder(monkeypatch):
    seen = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append({"url": str(request.url), "auth": request.headers.get("authorization"), **body})
        if embedder.down:
            return httpx2.Response(500, text="model not loaded")
        return httpx2.Response(
            200, json={"data": [{"index": i, "embedding": meaning(t)} for i, t in enumerate(body["input"])]}
        )

    embedder.down, embedder.seen = False, seen
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(handle))
    vectors._cache.clear()
    return embedder


@pytest.fixture
def db(tmp_path):
    (tmp_path / "home").mkdir()
    d = Database.open(tmp_path / "home")
    owner.set_up(d, "小林", "a long password")
    plugins.switch(d, "vectors", True)
    engines._told.clear()
    yield d
    d.close()


def test_what_is_near_in_meaning_comes_to_mind(db, embedder):
    a = members.add(db, {"name": "大阪"})
    hike = memory.add(db, a["id"], "knowledge", "主人周末常去登山", now=1000)
    memory.add(db, a["id"], "experience", "和阿紫聊了她的橘猫", now=2000)
    about = "下周有空一起爬山吗"
    assert asyncio.run(memory.remember(db, a["id"], about)) == []  # the home's own way: no words in common
    engines.choose(db, "recall", "vectors")
    assert [m["id"] for m in asyncio.run(memory.remember(db, a["id"], about))] == [hike["id"]]
    first = len(embedder.seen)
    assert embedder.seen[0]["model"] == "bge-m3" and embedder.seen[0]["url"] == "http://127.0.0.1:11434/v1/embeddings"
    asyncio.run(memory.remember(db, a["id"], about))
    assert [len(s["input"]) for s in embedder.seen[first:]] == [1]  # the memories are kept: only what is said now
    vectors._cache.clear()  # even after a restart (the vectors are in the database)
    asyncio.run(memory.remember(db, a["id"], about))
    assert [len(s["input"]) for s in embedder.seen[first + 1 :]] == [1]
    memory.change(db, hike["id"], {"text": "主人周末常去徒步"})  # its words changed: worked out again
    asyncio.run(memory.remember(db, a["id"], about))
    assert embedder.seen[-2]["input"] == ["主人周末常去徒步"]


def test_it_says_where_her_memories_go(db, embedder):
    assert vectors.where(db) == "本机（127.0.0.1）" and vectors.Settings.view(db)["local"] is True
    view = vectors.Settings.change(
        db, {"base_url": "https://api.example.test/v1/", "api_key": "fake-key-1234567890", "model": "e1"}
    )
    assert view["where"] == "会上传到 api.example.test" and view["key_hint"] == "…7890" and "api_key" not in view
    assert view["local"] is False
    (k,) = [k for k in engines.view(db) if k["kind"] == "recall"]
    assert k["options"][1]["where"] == "会上传到 api.example.test"
    assert asyncio.run(vectors.try_out(db)) == {"dimensions": len(MEANINGS) + 1}
    assert embedder.seen[-1]["auth"] == "Bearer fake-key-1234567890"
    for bad in ({"base_url": "ftp://x"}, {"model": " "}, {"top": 50}, {"min_score": 2}):
        with pytest.raises(ValueError):
            vectors.Settings.change(db, bad)
    embedder.down = True
    with pytest.raises(ValueError, match="嵌入模型出错"):
        asyncio.run(vectors.try_out(db))


def test_the_model_being_down_means_the_homes_own_way(db, embedder):
    a = members.add(db, {"name": "大阪"})
    memory.add(db, a["id"], "experience", "主人说下周三面试", now=1000)
    engines.choose(db, "recall", "vectors")
    embedder.down = True
    assert [m["text"] for m in asyncio.run(memory.remember(db, a["id"], "我哪天面试来着"))] == ["主人说下周三面试"]
    assert "嵌入模型出错" in engines.troubles(db)["recall"]["error"]


def test_her_turn_in_the_chat_waits_for_it(db, embedder):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    memory.add(db, a["id"], "knowledge", "主人周末常去登山", now=1000)
    engines.choose(db, "recall", "vectors")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "好呀"

    async def go():
        chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        chat.say("@大阪 下周一起爬山吗")
        await chat.wait_idle()

    asyncio.run(go())
    assert "主人周末常去登山" in prompts[0]


def test_replay_shows_both_sides_and_keeps_the_owners_marks(db, embedder):
    a = members.add(db, {"name": "大阪"})
    hike = memory.add(db, a["id"], "knowledge", "主人很喜欢登山", now=1000)  # no words in common with what was said
    memory.add(db, a["id"], "experience", "下雨天和主人看了电影", now=1500)
    memory.add(db, a["id"], "experience", "后来才记下的事：主人养了猫", now=9000)  # after the turn: not hers then
    transcript.save(db, "owner", "小林", "这周末爬山去不去", [a["id"]], 2000)
    said = transcript.save(db, a["id"], "大阪", "去呀！", [], 2001)
    uses = db.one("SELECT sum(uses) AS n FROM memories")["n"]
    with pytest.raises(ValueError):
        asyncio.run(replay.recall(db, "home"))
    r = asyncio.run(replay.recall(db, "vectors", limit=10))
    (turn,) = r["turns"]
    assert (turn["message"], turn["name"], turn["said"]) == (said.id, "大阪", "去呀！")
    assert turn["before"] == ["小林：这周末爬山去不去"]
    assert turn["home"] == [] and turn["engine"] == [{"text": hike["text"], "only": True}] and not turn["same"]
    assert "主人养了猫" not in json.dumps(r, ensure_ascii=False)  # what she had then
    assert db.one("SELECT sum(uses) AS n FROM memories")["n"] == uses  # only looking: nothing counted as used
    assert replay.vote(db, "vectors", said.id, "engine") == {"home": 0, "engine": 1, "same": 0}
    assert asyncio.run(replay.recall(db, "vectors"))["turns"][0]["vote"] == "engine"
    with pytest.raises(ValueError):
        replay.vote(db, "vectors", said.id, "both")
    embedder.down = True  # the engine fails: shown on the turn, nothing kept or told
    (turn,) = asyncio.run(replay.recall(db, "vectors"))["turns"]
    assert "嵌入模型出错" in turn["error"] and "recall" not in engines.troubles(db)


def test_the_page_replays_and_marks(db, embedder):
    from fastapi.testclient import TestClient

    from nookling.app import create_app

    a = members.add(db, {"name": "大阪"})
    memory.add(db, a["id"], "knowledge", "主人周末常去登山", now=1000)
    said = transcript.save(db, a["id"], "大阪", "爬山去吗", [], 2000)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.post("/api/plugins/vectors/try").json()["dimensions"] == len(MEANINGS) + 1
    assert c.post("/api/engines/replay", json={"engine": "nothing"}).status_code == 400
    r = c.post("/api/engines/replay", json={"engine": "vectors", "limit": 5}).json()
    assert r["turns"][0]["message"] == said.id
    tally = c.put("/api/engines/replay/vote", json={"engine": "vectors", "message": said.id, "pick": "same"}).json()
    assert tally == {"home": 0, "engine": 0, "same": 1}

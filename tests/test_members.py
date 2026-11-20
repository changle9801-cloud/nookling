import json

import httpx2
import pytest
from fastapi.testclient import TestClient

from nookling import cards, gateway, members
from nookling.app import create_app
from nookling.db import Database

KEY = "sk-test-secret-key-5678"


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


@pytest.fixture
def client(db):
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    return c


class Provider:
    """A fake OpenAI-compatible provider that answers with `reply` and keeps what it was sent."""

    def __init__(self):
        self.sent = []
        self.reply = "回来啦～"

    def __call__(self, request):
        self.sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "model": self.sent[-1]["model"],
                "choices": [{"message": {"content": self.reply}}],
                "usage": {"prompt_tokens": 300, "completion_tokens": 20},
            },
        )


@pytest.fixture
def provider(monkeypatch):
    p = Provider()
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(p))
    return p


def connection(c, name="DeepSeek", model="chat-1"):
    return c.post(
        "/api/connections",
        json={"name": name, "kind": "openai", "base_url": "https://llm.test/v1", "api_key": KEY, "model": model},
    ).json()["id"]


def new(c, **fields):
    body = {
        "name": "大阪",
        "tagline": "家里最早起的那个",
        "persona": "爱操心，记性好",
        "style": "短句，偶尔用颜文字",
        "examples": "早～\n今天降温了，多穿点",
        "calls_owner": "林林",
        "aliases": "阪阪，小阪",
        **fields,
    }
    return c.post("/api/members", json=body)


def test_a_member_and_her_card(client):
    r = new(client)
    assert r.status_code == 200
    m = r.json()
    assert m["id"].startswith("m-") and m["aliases"] == ["阪阪", "小阪"]
    assert m["at_home"] is True and m["activity"] == "normal" and m["connection"] is None
    assert client.get("/api/members").json()["members"][0]["name"] == "大阪"


@pytest.mark.parametrize(
    "fields, problem",
    [
        ({"name": " "}, "名字"),
        ({"persona": "长" * 4001}, "身份和性格"),
        ({"color": "orange"}, "颜色"),
        ({"activity": "loud"}, "活跃程度"),
        ({"connection_id": 99}, "没有这个连接"),
        ({"aliases": [str(i) for i in range(9)]}, "别名"),
    ],
)
def test_what_a_member_needs(client, fields, problem):
    r = new(client, **fields)
    assert r.status_code == 400 and problem in r.json()["detail"]


def test_names_are_unique(client):
    new(client)
    assert "已经有" in new(client).json()["detail"]


def test_switching_her_connection_keeps_her_herself(client, db):
    first, second = connection(client), connection(client, "Claude", "chat-2")
    m = new(client, connection_id=first).json()
    assert m["connection"] == "DeepSeek" and m["runs_on"] == "chat-1"
    changed = client.put(f"/api/members/{m['id']}", json={**m, "connection_id": second, "model": "chat-3"}).json()
    assert changed["id"] == m["id"] and changed["persona"] == m["persona"] and changed["created_at"] == m["created_at"]
    assert changed["connection"] == "Claude" and changed["runs_on"] == "chat-3"


def test_a_deleted_connection_leaves_her_without_one(client):
    cid = connection(client)
    m = new(client, connection_id=cid).json()
    client.delete(f"/api/connections/{cid}")
    after = client.get("/api/members").json()["members"][0]
    assert after["id"] == m["id"] and after["connection"] is None


def test_she_says_hello_in_character_through_her_connection(client, provider):
    cid = connection(client)
    new(client, name="小林家的猫", calls_owner="铲屎官").json()
    m = new(client, connection_id=cid, model="chat-9").json()
    r = client.post(f"/api/members/{m['id']}/hello")
    assert r.status_code == 200 and r.json()["text"] == "回来啦～"
    sent = provider.sent[-1]
    assert sent["model"] == "chat-9"
    system, said = sent["messages"][0]["content"], sent["messages"][1]["content"]
    assert system.startswith("你是大阪。") and "爱操心" in system and "- 今天降温了，多穿点" in system
    assert "你叫小林「林林」" in system and "家人：小林家的猫、林林" in system
    assert said == "小林：我回来啦。"
    call = client.get("/api/ledger").json()["recent"][0]
    assert call["member"] == m["id"] and call["purpose"] == "chat" and call["by_owner"] == 1


def test_hello_without_a_connection_says_what_to_do(client):
    m = new(client).json()
    r = client.post(f"/api/members/{m['id']}/hello")
    assert r.status_code == 400 and "还没有模型连接" in r.json()["detail"]


def test_activity_setting_changes_frequency_without_rewriting_the_character_voice(client):
    m = new(client, persona="话少，熟了会直说自己的想法", style="语气平静").json()
    prompts = [cards.render_role({**m, "activity": activity}, "小林", [m["name"]]) for activity in members.ACTIVITY]
    assert prompts[0] == prompts[1] == prompts[2]
    assert "话少，熟了会直说自己的想法" in prompts[0]


def test_she_is_told_plainly_what_she_is(client):
    m = new(client).json()
    said = cards.render_role(m, "小林", [m["name"]])
    assert "你是 AI，是一个模型，不是人" in said and f"只有{cards.calls(m, '小林')}是人" in said
    assert "你是局内人" in said and "怎么想是你自己的" in said
    assert "不必主动强调" not in said


def test_away_and_back(client):
    m = new(client).json()
    away = client.put(f"/api/members/{m['id']}", json={**m, "at_home": False}).json()
    assert away["at_home"] is False
    assert client.put(f"/api/members/{m['id']}", json={**m, "at_home": True}).json()["at_home"] is True


def test_removing_her(client, provider):
    cid = connection(client)
    m = new(client, connection_id=cid).json()
    client.post(f"/api/members/{m['id']}/hello")
    assert client.delete(f"/api/members/{m['id']}").status_code == 200
    assert client.get("/api/members").json()["members"] == []
    assert client.get("/api/ledger").json()["recent"][0]["member"] == m["id"]  # the ledger remembers
    assert client.delete(f"/api/members/{m['id']}").status_code == 404


def test_a_card_drafted_from_a_few_answers(client, provider):
    cid = connection(client)
    new(client)
    provider.reply = (
        "好的，这是角色卡：\n```json\n"
        + json.dumps(
            {
                "tagline": "爱看星星的夜猫子",
                "persona": "安静，喜欢天文",
                "style": "慢悠悠",
                "relationships": "和大阪是饭搭子",
                "examples": ["今晚能看到木星", "再看一会儿就睡"],
                "interests": "天文、咖啡",
                "appearance": "总穿一件灰色卫衣",
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    r = client.post(
        "/api/members/draft",
        json={
            "connection_id": cid,
            "answers": {"name": "小满", "about": "安静的夜猫子，喜欢天文", "calls_owner": "林"},
        },
    )
    assert r.status_code == 200
    card = r.json()
    assert card["examples"] == "今晚能看到木星\n再看一会儿就睡" and card["interests"] == "天文、咖啡"
    asked = provider.sent[-1]["messages"][1]["content"]
    assert "主人叫「小林」" in asked and "家里已经有：大阪" in asked and "她叫什么：小满" in asked
    assert client.get("/api/members").json()["members"][0]["name"] == "大阪"  # nothing saved
    assert client.get("/api/ledger").json()["recent"][0]["purpose"] == "draft"


@pytest.mark.parametrize(
    "text, problem",
    [
        ("我觉得她应该是个温柔的人。", "没按格式"),
        ('{"tagline": "x"', "没按格式"),
        ('{"tagline": "x", "persona": ""}', "没写出性格"),
    ],
)
def test_a_draft_that_does_not_parse(text, problem):
    with pytest.raises(gateway.ModelError, match=problem):
        cards.parse_draft(text)


def test_a_draft_needs_a_name_and_a_description(client, provider):
    cid = connection(client)
    r = client.post("/api/members/draft", json={"connection_id": cid, "answers": {"name": "小满"}})
    assert r.status_code == 400 and provider.sent == []


def test_only_the_owner_sees_the_family(db, client):
    stranger = TestClient(create_app(db, "123456"), client=("192.168.1.20", 50000))
    for method, path in [
        ("GET", "/api/members"),
        ("POST", "/api/members"),
        ("POST", "/api/members/draft"),
        ("POST", "/api/members/m-000000/hello"),
    ]:
        assert stranger.request(method, path).status_code == 401

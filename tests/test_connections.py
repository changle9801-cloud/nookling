import httpx2
import pytest
from fastapi.testclient import TestClient

from nookling import gateway, owner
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


@pytest.fixture
def provider(monkeypatch):
    seen = []

    def answer(request):
        seen.append(request)
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"data": [{"id": "chat-1"}, {"id": "chat-2"}]})
        return httpx2.Response(
            200,
            json={
                "model": "chat-1",
                "choices": [{"message": {"content": "大家好"}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 8},
            },
        )

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(answer))
    return seen


def new(c, **fields):
    body = {
        "name": "DeepSeek",
        "kind": "openai",
        "base_url": "https://llm.test/v1/",
        "api_key": KEY,
        "model": "chat-1",
        "price_in": "2",
        "price_out": 8,
        "currency": "CNY",
        **fields,
    }
    return c.post("/api/connections", json=body)


def test_the_key_never_comes_back(client):
    r = new(client)
    assert r.status_code == 200
    made = r.json()
    assert "api_key" not in made and made["key_hint"] == "…5678"
    assert made["base_url"] == "https://llm.test/v1" and made["price_in"] == 2.0
    listed = client.get("/api/connections").json()
    assert KEY not in str(listed) and listed["connections"][0]["name"] == "DeepSeek"
    assert any(p["id"] == "anthropic" for p in listed["presets"])


@pytest.mark.parametrize(
    "fields, problem",
    [
        ({"name": ""}, "名字"),
        ({"kind": "gemini"}, "连接方式"),
        ({"base_url": "llm.test/v1"}, "http"),
        ({"base_url": ""}, "地址"),
        ({"model": " "}, "模型"),
        ({"price_in": "两块"}, "数字"),
        ({"price_out": -1}, "不太对"),
        ({"effort": "huge"}, "思考深度"),
        ({"currency": "EUR"}, "币种"),
    ],
)
def test_what_a_connection_needs(client, fields, problem):
    r = new(client, **fields)
    assert r.status_code == 400 and problem in r.json()["detail"]


def test_claude_needs_no_address(client):
    r = new(client, name="Claude", kind="anthropic", base_url="", model="claude-opus-5-5")
    assert r.status_code == 200 and r.json()["base_url"] == ""


def test_names_are_unique(client):
    new(client)
    assert "已经有" in new(client).json()["detail"]


def test_changing_keeps_the_key_unless_given_or_cleared(client, db):
    cid = new(client).json()["id"]
    r = client.put(
        f"/api/connections/{cid}",
        json={"name": "DeepSeek 便宜的", "kind": "openai", "base_url": "https://llm.test/v1", "model": "chat-2"},
    )
    assert r.status_code == 200 and r.json()["model"] == "chat-2" and r.json()["key_hint"] == "…5678"
    assert db.one("SELECT api_key FROM connections")["api_key"] == KEY
    client.put(
        f"/api/connections/{cid}",
        json={"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "chat-2", "clear_key": True},
    )
    assert db.one("SELECT api_key FROM connections")["api_key"] == ""
    assert client.put("/api/connections/99", json={}).status_code == 404


def test_trying_a_connection_makes_a_real_call_and_writes_it_down(client, provider):
    cid = new(client).json()["id"]
    r = client.post(f"/api/connections/{cid}/try")
    assert r.status_code == 200
    got = r.json()
    assert got["text"] == "大家好" and got["usage"]["input_tokens"] == 30
    assert got["cost"] == pytest.approx((30 * 2 + 8 * 8) / 1e6)
    assert provider[-1].headers["authorization"] == f"Bearer {KEY}"
    spent = client.get("/api/ledger").json()
    assert spent["today"]["calls"] == 1 and spent["recent"][0]["purpose"] == "test"
    assert spent["recent"][0]["by_owner"] == 1


def test_a_failed_try_says_why(client, monkeypatch):
    monkeypatch.setattr(
        gateway,
        "transport",
        httpx2.MockTransport(lambda r: httpx2.Response(401, json={"error": {"message": "bad key"}})),
    )
    cid = new(client).json()["id"]
    r = client.post(f"/api/connections/{cid}/try")
    assert r.status_code == 502 and "key 不对" in r.json()["detail"]
    assert client.get("/api/ledger").json()["recent"][0]["ok"] == 0


def test_listing_models_before_saving_and_with_the_saved_key(client, provider):
    r = client.post(
        "/api/connections/models",
        json={"kind": "openai", "base_url": "https://llm.test/v1", "api_key": "sk-test-new-key-0001"},
    )
    assert r.json() == {"models": ["chat-1", "chat-2"]}
    assert provider[-1].headers["authorization"] == "Bearer sk-test-new-key-0001"
    cid = new(client).json()["id"]
    client.post("/api/connections/models", json={"id": cid, "kind": "openai", "base_url": "https://llm.test/v1"})
    assert provider[-1].headers["authorization"] == f"Bearer {KEY}"


def test_removing_a_connection_keeps_its_calls(client, provider, db):
    cid = new(client).json()["id"]
    client.post(f"/api/connections/{cid}/try")
    assert client.delete(f"/api/connections/{cid}").status_code == 200
    assert client.get("/api/connections").json()["connections"] == []
    call = db.one("SELECT * FROM calls")
    assert call["connection_id"] is None and call["connection"] == "DeepSeek"


def test_only_the_owner_sees_connections(db, client):
    stranger = TestClient(create_app(db, "123456"), client=("192.168.1.20", 50000))
    for method, path in [
        ("GET", "/api/connections"),
        ("POST", "/api/connections"),
        ("GET", "/api/ledger"),
        ("POST", "/api/connections/1/try"),
        ("POST", "/api/connections/models"),
    ]:
        assert stranger.request(method, path).status_code == 401
    assert owner.is_set_up(db)

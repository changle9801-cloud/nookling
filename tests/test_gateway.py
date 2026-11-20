"""The gateway and its two adapters, against a fake provider: what is sent, what is read, what is written down."""

import asyncio
import json

import httpx2
import pytest

from nookling import connections, gateway, ledger
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


class Provider:
    """A fake model provider: answers with what the test sets, and keeps every request it saw."""

    def __init__(self):
        self.seen: list[httpx2.Request] = []
        self.reply = (200, {})

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.seen.append(request)
        status, body = self.reply(request) if callable(self.reply) else self.reply
        return httpx2.Response(status, json=body) if not isinstance(body, str) else httpx2.Response(status, text=body)

    @property
    def body(self) -> dict:
        return json.loads(self.seen[-1].content)


@pytest.fixture
def provider(monkeypatch):
    p = Provider()
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(p))
    return p


def add(db, **fields):
    body = {
        "name": "小林的模型",
        "kind": "openai",
        "base_url": "https://llm.test/v1",
        "api_key": "sk-test-0000-1234",
        "model": "chat-1",
        **fields,
    }
    return connections.add(db, body)


def chat_reply(text="大家好呀", **usage):
    return 200, {
        "model": "chat-1-0601",
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 12, **usage},
    }


def claude_reply(text="大家好", stop="end_turn", model="claude-opus-5-5", **extra):
    return 200, {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 20,
            "output_tokens": 10,
            "cache_read_input_tokens": 100,
            "cache_creation_input_tokens": 50,
            "cache_creation": {"ephemeral_5m_input_tokens": 20, "ephemeral_1h_input_tokens": 30},
        },
        **extra,
    }


# --- the OpenAI-compatible protocol -------------------------------------------------------------------------


def test_openai_sends_the_system_prompt_first_and_the_key(db, provider):
    conn = add(db, effort="low")
    provider.reply = chat_reply()
    answer = asyncio.run(
        gateway.ask(
            db,
            conn,
            "你是小林家的一员。",
            [{"role": "user", "content": "在吗"}],
            purpose="chat",
            by_owner=True,
            member="m1",
        )
    )
    sent = provider.seen[-1]
    assert str(sent.url) == "https://llm.test/v1/chat/completions"
    assert sent.headers["authorization"] == "Bearer sk-test-0000-1234"
    assert provider.body == {
        "model": "chat-1",
        "reasoning_effort": "low",
        "messages": [{"role": "system", "content": "你是小林家的一员。"}, {"role": "user", "content": "在吗"}],
    }
    assert answer.text == "大家好呀" and answer.model == "chat-1-0601"
    assert vars(answer.usage) == {
        "input_tokens": 40,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cache_write_hour_tokens": 0,
        "output_tokens": 12,
    }


def test_openai_without_a_key_sends_none(db, provider):
    conn = add(db, api_key="", base_url="http://localhost:11434/v1")
    provider.reply = chat_reply()
    asyncio.run(gateway.try_out(db, conn))
    assert "authorization" not in provider.seen[-1].headers


@pytest.mark.parametrize(
    "usage, cached",
    [
        ({"prompt_tokens_details": {"cached_tokens": 30}}, 30),  # OpenAI
        ({"prompt_cache_hit_tokens": 25}, 25),  # DeepSeek
    ],
)
def test_openai_cache_reads_are_counted_apart(db, provider, usage, cached):
    provider.reply = chat_reply(**usage)
    answer = asyncio.run(gateway.try_out(db, add(db)))
    assert answer.usage.cache_read_tokens == cached and answer.usage.input_tokens == 40 - cached


@pytest.mark.parametrize(
    "reply, problem",
    [
        ((401, {"error": {"message": "Incorrect API key"}}), "key 不对"),
        ((404, {"error": {"message": "model not found"}}), "HTTP 404：model not found"),
        ((500, "<html>oops</html>"), "HTTP 500"),
        ((200, "not json"), "不是 JSON"),
        ((200, {"choices": []}), "看不懂"),
        (chat_reply(text=""), "没有回话"),
    ],
)
def test_openai_problems_are_said_in_words_and_written_down(db, provider, reply, problem):
    provider.reply = reply
    with pytest.raises(gateway.ModelError, match=problem):
        asyncio.run(gateway.try_out(db, add(db)))
    [call] = db.all("SELECT * FROM calls")
    assert call["ok"] == 0 and problem in call["error"]


def test_openai_cannot_connect(db, monkeypatch):
    def refuse(request):
        raise httpx2.ConnectError("refused", request=request)

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(refuse))
    with pytest.raises(gateway.ModelError, match="连不上"):
        asyncio.run(gateway.try_out(db, add(db)))


def test_openai_lists_models(db, provider):
    provider.reply = (200, {"data": [{"id": "chat-2"}, {"id": "chat-1"}, {"object": "no id"}]})
    assert asyncio.run(gateway.list_models(add(db))) == ["chat-1", "chat-2"]
    assert str(provider.seen[-1].url) == "https://llm.test/v1/models"
    assert db.all("SELECT * FROM calls") == []  # listing is not a model call


# --- Claude ------------------------------------------------------------------------------------------------


def claude(db, **fields):
    return add(db, name="Claude", kind="anthropic", base_url="", model="claude-opus-5-5", **fields)


def test_claude_request(db, provider):
    provider.reply = claude_reply()
    answer = asyncio.run(
        gateway.ask(
            db,
            claude(db, effort="medium"),
            "你是小林家的一员。",
            [{"role": "user", "content": "在吗"}],
            purpose="chat",
            by_owner=False,
        )
    )
    sent = provider.seen[-1]
    assert sent.url.host == "api.anthropic.com" and sent.url.path == "/v1/messages"
    assert sent.headers["authorization"] == "Bearer sk-test-0000-1234"  # SDK 2.x sends the key this way
    body = provider.body
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == [  # what repeats call after call is cached on its own, for an hour
        {"type": "text", "text": "你是小林家的一员。", "cache_control": {"type": "ephemeral", "ttl": "1h"}}
    ]
    assert body["messages"] == [{"role": "user", "content": "在吗"}]
    # No tools, no next step: the end of the request is not written to the cache, nothing would read it.
    assert "cache_control" not in body and body["output_config"] == {"effort": "medium"}
    assert "temperature" not in body and "thinking" not in body
    assert answer.text == "大家好"
    assert vars(answer.usage) == {
        "input_tokens": 20,
        "cache_read_tokens": 100,
        "cache_write_tokens": 50,
        "cache_write_hour_tokens": 30,
        "output_tokens": 10,
    }


def test_claudes_last_step_keeps_her_tools_listed_but_not_usable_so_the_cache_holds(db, provider, monkeypatch):
    from nookling import members, tools

    conn = claude(db)
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    monkeypatch.setattr(tools, "specs", lambda *_, **__: [{"name": "echo", "description": "", "input_schema": {}}])
    monkeypatch.setattr(tools, "steps_for", lambda *_, **__: 1)

    async def call(*_, **__):
        return "又一次"

    monkeypatch.setattr(tools, "call", call)
    use = {"type": "tool_use", "id": "t1", "name": "echo", "input": {}}
    provider.reply = lambda request: (
        claude_reply(text="好了") if "tool_choice" in json.loads(request.content) else claude_reply(content=[use])
    )
    msgs = [{"role": "user", "content": "x"}]
    answer = asyncio.run(
        gateway.ask(db, conn, "s", msgs, purpose="chat", by_owner=False, member=a["id"], with_tools=True)
    )
    first, last = (json.loads(r.content) for r in provider.seen)
    assert first["tools"] == last["tools"] and "tool_choice" not in first
    # With tools there is a next step: the end is cached for it, and the last step reads what the first wrote.
    assert first["cache_control"] == last["cache_control"] == {"type": "ephemeral"}
    assert last["tool_choice"] == {"type": "none"} and answer.text == "好了"


def test_where_she_seldom_uses_a_tool_the_first_step_does_not_cache_its_end(db, provider, monkeypatch):
    from nookling import members, tools

    conn = claude(db)
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    monkeypatch.setattr(tools, "specs", lambda *_, **__: [{"name": "echo", "description": "", "input_schema": {}}])
    monkeypatch.setattr(tools, "steps_for", lambda *_, **__: 2)

    async def call(*_, **__):
        return "又一次"

    monkeypatch.setattr(tools, "call", call)
    use = {"type": "tool_use", "id": "t1", "name": "echo", "input": {}}
    replies = iter([claude_reply(content=[use]), claude_reply(content=[use]), claude_reply(text="好了")])
    provider.reply = lambda request: next(replies)
    msgs = [{"role": "user", "content": "x"}]

    def ask(**kw):
        return asyncio.run(gateway.ask(db, conn, "s", msgs, purpose="chat", by_owner=False, member=a["id"],
                                       with_tools=True, **kw))  # fmt: skip

    # Mostly she just answers: nothing is written for a second step that seldom comes. When one does come, it
    # caches its end, and each step after reads what the one before wrote, the last (tools off) too.
    ask(tools_likely=False)
    first, second, last = (json.loads(r.content) for r in provider.seen)
    assert "cache_control" not in first
    assert second["cache_control"] == last["cache_control"] == {"type": "ephemeral"}
    assert first["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}  # tools + system: always

    provider.seen.clear()
    replies = iter([claude_reply(text="在的")])
    ask(tools_likely=False)
    [only] = (json.loads(r.content) for r in provider.seen)
    assert "cache_control" not in only and only["tools"]


def test_claude_falls_back_on_anthropics_own_api_only(db, provider):
    provider.reply = claude_reply(model="claude-opus-4-8")  # the fallback answered
    answer = asyncio.run(gateway.try_out(db, claude(db)))
    assert provider.body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in provider.seen[-1].headers["anthropic-beta"]
    assert answer.model == "claude-opus-4-8"
    assert db.one("SELECT model FROM calls")["model"] == "claude-opus-4-8"

    proxied = add(db, name="代理", kind="anthropic", base_url="https://proxy.test", model="claude-opus-5-5")
    provider.reply = claude_reply()
    asyncio.run(gateway.try_out(db, proxied))
    assert "fallbacks" not in provider.body and "anthropic-beta" not in provider.seen[-1].headers
    assert provider.seen[-1].url.host == "proxy.test"


def test_claude_refusal_is_an_error_but_still_billed(db, provider):
    provider.reply = claude_reply(
        text="", stop="refusal", stop_details={"type": "refusal", "category": "cyber", "explanation": None}
    )
    with pytest.raises(gateway.ModelError, match="拒绝回答：cyber"):
        asyncio.run(gateway.try_out(db, claude(db, price_in=4, price_out=20)))
    call = db.one("SELECT * FROM calls")
    assert call["ok"] == 0 and call["output_tokens"] == 10 and call["cost"] > 0


@pytest.mark.parametrize(
    "status, kind, problem",
    [
        (401, "authentication_error", "API key 无效"),
        (404, "not_found_error", "找不到模型 claude-opus-5-5"),
        (400, "invalid_request_error", "请求被拒绝"),
    ],
)
def test_claude_problems_are_said_in_words(db, provider, status, kind, problem):
    provider.reply = (status, {"type": "error", "error": {"type": kind, "message": "nope"}})
    with pytest.raises(gateway.ModelError, match=problem):
        asyncio.run(gateway.try_out(db, claude(db)))
    assert db.one("SELECT ok FROM calls")["ok"] == 0


def test_claude_lists_models(db, provider):
    provider.reply = (
        200,
        {
            "data": [
                {"id": m, "type": "model", "display_name": m, "created_at": "2026-01-01T00:00:00Z"}
                for m in ("claude-sonnet-5-5", "claude-opus-5-5")
            ],
            "has_more": False,
            "first_id": "claude-sonnet-5-5",
            "last_id": "claude-opus-5-5",
        },
    )
    assert asyncio.run(gateway.list_models(claude(db))) == ["claude-opus-5-5", "claude-sonnet-5-5"]


# --- the ledger ----------------------------------------------------------------------------------------------


def test_cost_uses_the_connections_prices():
    usage = ledger.Usage(
        input_tokens=1_000_000, cache_read_tokens=1_000_000, cache_write_tokens=1_000_000, output_tokens=1_000_000
    )
    assert ledger.cost({"price_in": 4, "price_out": 20, "price_cached": 0.2}, usage) == pytest.approx(4 + 5 + 0.2 + 20)
    assert ledger.cost({"price_in": 2, "price_out": 8, "price_cached": None}, usage) == pytest.approx(2 + 2.5 + 2 + 8)
    assert ledger.cost({"price_in": None, "price_out": 8}, usage) is None


def test_what_is_cached_for_an_hour_costs_twice_the_input_to_write():
    usage = ledger.Usage(cache_write_tokens=1_000_000, cache_write_hour_tokens=400_000)
    assert ledger.cost({"price_in": 4, "price_out": 20, "price_cached": 0.2}, usage) == pytest.approx(
        0.6 * 4 * 1.25 + 0.4 * 4 * 2
    )


def test_the_summary_counts_today_and_the_week(db, monkeypatch, provider):
    now = [1_800_000_000.0]
    monkeypatch.setattr(ledger, "clock", lambda: now[0])
    conn = add(db, price_in=2, price_out=8, currency="CNY")
    free = add(db, name="本机", base_url="http://localhost:11434/v1", api_key="")
    provider.reply = chat_reply()
    asyncio.run(gateway.ask(db, conn, "s", [{"role": "user", "content": "hi"}], purpose="life", by_owner=False))
    now[0] -= 3 * 86400
    asyncio.run(gateway.try_out(db, conn))
    asyncio.run(gateway.try_out(db, free))
    now[0] -= 10 * 86400
    asyncio.run(gateway.try_out(db, conn))
    now[0] += 13 * 86400

    s = ledger.summary(db)
    assert s["today"]["calls"] == 1
    [cny] = s["today"]["by_currency"]
    assert cny["currency"] == "CNY" and cny["cost"] == pytest.approx((40 * 2 + 12 * 8) / 1e6)
    assert cny["background_cost"] == pytest.approx(cny["cost"])
    assert s["week"]["calls"] == 3
    usd = next(r for r in s["week"]["by_currency"] if r["currency"] == "USD")
    assert usd["unpriced"] == 1 and usd["cost"] is None
    assert len(s["recent"]) == 4 and s["recent"][0]["purpose"] == "life"


def test_a_picture_goes_to_the_model_in_its_own_shape(db, provider, tmp_path):
    picture = tmp_path / "cat.png"
    picture.write_bytes(b"\x89PNG fake")
    provider.reply = chat_reply("一只猫")
    answer = asyncio.run(gateway.look(db, add(db), picture, "这是什么？"))
    part = provider.body["messages"][1]["content"][0]
    assert answer.text == "一只猫" and part["type"] == "image_url"
    assert part["image_url"]["url"].startswith("data:image/png;base64,")
    assert db.one("SELECT purpose, by_owner FROM calls ORDER BY id DESC LIMIT 1") == {"purpose": "look", "by_owner": 1}

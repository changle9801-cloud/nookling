"""Claude through Anthropic's SDK."""

from __future__ import annotations

import anthropic

from .. import gateway
from ..ledger import Usage
from ..tool_output import ToolOutput, output
from . import Answer, ModelError

# Models whose safety checks may decline a request. With "default" fallbacks the API re-runs a declined request
# on Anthropic's recommended model instead of refusing; only on the first-party API, since a custom base_url may
# be a proxy without the beta.
FALLBACK_MODELS = {"claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _client(conn: dict) -> anthropic.AsyncAnthropic:
    options = {}
    if gateway.transport is not None:
        options["http_client"] = anthropic.DefaultAsyncHttpxClient(transport=gateway.transport)
    return anthropic.AsyncAnthropic(
        api_key=conn.get("api_key") or None,
        base_url=conn.get("base_url") or None,
        timeout=gateway.TIMEOUT,
        max_retries=2,
        **options,
    )


def uses_fallbacks(conn: dict) -> bool:
    return conn["model"] in FALLBACK_MODELS and not conn.get("base_url")


SYSTEM_TTL = "1h"  # she calls every few minutes, chat and life each with its own system: 5 minutes ran out between


async def complete(
    conn: dict,
    system: str,
    messages: list[dict],
    max_tokens: int,
    tools=None,
    tools_off: bool = False,
    cache_end: bool = False,
) -> Answer:
    """``tools``: [{name, description, input_schema}] she may call; the answer may then be calls, not words.
    ``tools_off``: they are listed but she may not call them (the last step of a few), so what is cached still holds.
    ``cache_end``: put the second cache point at the end of the request (the gateway says when, see below).

    Two cache points. Her tools and system prompt are the same call after call (2026-11-07: some 8k tokens of 13k):
    one point at the end of them, kept an hour. Only the end of the request was cached before, and every request
    ends differently, so each call paid to write a cache nothing ever read. The other point, automatic, at the end:
    it reads what the step before wrote, and writes this step's end for the next one. Writing costs a quarter more
    than reading plainly, so it is only put there when a step before wrote something, or a next step is likely."""
    request = {
        "model": conn["model"],
        "max_tokens": max_tokens,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral", "ttl": SYSTEM_TTL}}]
        if system
        else system,
        "messages": messages,
    }
    if cache_end:
        request["cache_control"] = {"type": "ephemeral"}
    if tools:
        request["tools"] = [
            {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]} for t in tools
        ]
        if tools_off:
            request["tool_choice"] = {"type": "none"}
    if conn.get("effort"):
        request["output_config"] = {"effort": conn["effort"]}
    try:
        async with _client(conn) as client:
            if uses_fallbacks(conn):
                response = await client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
            else:
                response = await client.messages.create(**request)
    except anthropic.AnthropicError as e:
        raise ModelError(_problem(e, conn)) from None
    usage = _usage(response.usage)
    if response.stop_reason == "refusal":
        details = response.stop_details
        reason = (details.explanation or details.category) if details else None
        raise ModelError(f"Claude 拒绝回答：{reason or '没说原因'}", usage, response.model)
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    calls = [{"id": b.id, "name": b.name, "input": b.input or {}} for b in response.content if b.type == "tool_use"]
    if calls:
        said = {"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in response.content]}
        return Answer(text, response.model, usage, tool_calls=calls, said=said)
    if not text:
        raise ModelError(f"没有回话（停在 {response.stop_reason}）", usage, response.model)
    return Answer(text, response.model, usage)


def tool_results(calls: list[dict], results: list[str | ToolOutput]) -> list[dict]:
    """What the tools gave back, as the next turn."""
    blocks = []
    for call, value in zip(calls, results, strict=True):
        result = output(value)
        content = result.text
        if result.images:
            content = [{"type": "text", "text": result.text}] + [
                {"type": "image", "source": {"type": "base64", "media_type": im["mime_type"], "data": im["data"]}}
                for im in result.images
            ]
        blocks.append({"type": "tool_result", "tool_use_id": call["id"], "content": content})
    return [{"role": "user", "content": blocks}]


async def list_models(conn: dict) -> list[str]:
    try:
        async with _client(conn) as client:
            return sorted([m.id async for m in client.models.list()])
    except anthropic.AnthropicError as e:
        raise ModelError(_problem(e, conn)) from None


def _usage(u) -> Usage:
    return Usage(
        input_tokens=u.input_tokens or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        cache_write_hour_tokens=getattr(getattr(u, "cache_creation", None), "ephemeral_1h_input_tokens", 0) or 0,
        output_tokens=u.output_tokens or 0,
    )


def _problem(e: anthropic.AnthropicError, conn: dict) -> str:
    """What went wrong, for the owner; the most specific kinds first."""
    if isinstance(e, anthropic.AuthenticationError):
        return "API key 无效"
    if isinstance(e, anthropic.PermissionDeniedError):
        return f"这个 key 没有权限：{e.message}"
    if isinstance(e, anthropic.NotFoundError):
        return f"找不到模型 {conn['model']}"
    if isinstance(e, anthropic.RateLimitError):
        return "请求太频繁或额度用完了，稍后再试"
    if isinstance(e, anthropic.BadRequestError):
        return f"请求被拒绝：{e.message}"
    if isinstance(e, anthropic.APIStatusError):
        return f"Claude API 出错（HTTP {e.status_code}）：{e.message}"
    if isinstance(e, anthropic.APITimeoutError):
        return f"超过 {gateway.TIMEOUT:.0f} 秒没有回应"
    if isinstance(e, anthropic.APIConnectionError):
        return f"连不上 Anthropic：{e}"
    return f"没办成：{e}"  # e.g. no key at all

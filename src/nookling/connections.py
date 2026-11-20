"""Model connections: how the home reaches a model. Members (N0d) choose one; the key never leaves the server.

Two kinds: "openai" (the OpenAI chat-completions protocol, which most providers and local runners speak) and
"anthropic" (Claude, through Anthropic's SDK). Plugins that are on add more (n4-takeover.md, 1): the CLI
subscriptions run a program on this computer instead of calling an address with a key.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

from .db import Database

KINDS = ("openai", "anthropic")
EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
CURRENCIES = ("USD", "CNY")
NAME_MAX, MODEL_MAX = 30, 100

# Starting points for the form. Prices are only filled where they are published and stable enough to quote;
# they are estimates the owner can change.
PRESETS = [
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "kind": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "currency": "CNY",
    },
    {"id": "openai", "label": "OpenAI", "kind": "openai", "base_url": "https://api.openai.com/v1"},
    {
        "id": "anthropic",
        "label": "Claude（Anthropic）",
        "kind": "anthropic",
        "base_url": "",
        "model": "claude-opus-5-5",
    },
    {"id": "xai", "label": "Grok（xAI）", "kind": "openai", "base_url": "https://api.x.ai/v1"},
    {
        "id": "gemini",
        "label": "Gemini",
        "kind": "openai",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    },
    {"id": "openrouter", "label": "OpenRouter", "kind": "openai", "base_url": "https://openrouter.ai/api/v1"},
    {
        "id": "ark",
        "label": "火山方舟（豆包）",
        "kind": "openai",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "currency": "CNY",
    },
    {"id": "ollama", "label": "Ollama（本机，不要 key）", "kind": "openai", "base_url": "http://localhost:11434/v1"},
    {
        "id": "lmstudio",
        "label": "LM Studio（本机，不要 key）",
        "kind": "openai",
        "base_url": "http://localhost:1234/v1",
    },
    {"id": "custom", "label": "其他（OpenAI 兼容）", "kind": "openai", "base_url": ""},
]

# Anthropic's list prices in USD per million tokens: input, output, cache reads (None: not published here).
CLAUDE_PRICES = {
    "claude-fable-5-1": (10.0, 50.0, 0.25),
    "claude-opus-5-5": (4.0, 20.0, 0.20),
    "claude-sonnet-5-5": (2.0, 10.0, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, None),
}


class BadConnection(Exception):
    """A connection that cannot be saved as given; the message is for the owner."""


def _text(value, limit: int, what: str, required: bool = False) -> str:
    value = str(value or "").strip()
    if required and not value:
        raise BadConnection(f"要填{what}")
    if len(value) > limit:
        raise BadConnection(f"{what}最多 {limit} 个字")
    return value


def _price(value, what: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        raise BadConnection(f"{what}要是数字") from None
    if not 0 <= price <= 10_000:
        raise BadConnection(f"{what}不太对：每百万 token 在 0 到 10000 之间")
    return price


def check(body: dict, keep_key: str = "", extra: dict | None = None) -> dict:
    """The fields of a connection as the owner gave them, checked. An empty key keeps `keep_key`.
    ``extra``: the kinds the plugins that are on add (kind -> plugins.Kind)."""
    kind = body.get("kind")
    plugin_kind = (extra or {}).get(kind)
    if kind not in KINDS and plugin_kind is None:
        raise BadConnection("选一种连接方式")
    if plugin_kind is not None and plugin_kind.command:
        # A program on this computer, on the owner's subscription: no address, no key, nothing per token.
        try:
            options = plugin_kind.options(body.get("options") or {}) if plugin_kind.options else {}
        except ValueError as e:
            raise BadConnection(str(e)) from None
        return {
            "name": _text(body.get("name"), NAME_MAX, "名字", required=True),
            "kind": kind,
            "base_url": "",
            "api_key": "",
            "model": _text(body.get("model"), MODEL_MAX, "模型"),
            "effort": _effort(body.get("effort")),
            "price_in": 0.0,
            "price_out": 0.0,
            "price_cached": 0.0,
            "currency": "USD",
            "command": _text(body.get("command"), 300, "程序的位置"),
            "options": json.dumps(options, ensure_ascii=False),
            "limit_month": None,  # nothing per token here: only calls can run out
            "limit_day": None,
            "limit_calls": _limit(body.get("limit_calls"), "每天最多调用", whole=True),
        }
    base_url = _text(body.get("base_url"), 300, "地址").rstrip("/")
    if base_url:
        url = urlparse(base_url)
        if url.scheme not in ("http", "https") or not url.netloc:
            raise BadConnection("地址要以 http:// 或 https:// 开头")
    elif kind == "openai":
        raise BadConnection("要填地址（API 的 base URL）")
    effort = _effort(body.get("effort"))
    currency = body.get("currency") or "USD"
    if currency not in CURRENCIES:
        raise BadConnection("币种只能是 USD 或 CNY")
    key = _text(body.get("api_key"), 500, "key")
    if body.get("clear_key"):
        key = ""
    elif not key:
        key = keep_key
    return {
        "name": _text(body.get("name"), NAME_MAX, "名字", required=True),
        "kind": kind,
        "base_url": base_url,
        "api_key": key,
        "model": _text(body.get("model"), MODEL_MAX, "模型", required=True),
        "effort": effort,
        "price_in": _price(body.get("price_in"), "输入价格"),
        "price_out": _price(body.get("price_out"), "输出价格"),
        "price_cached": _price(body.get("price_cached"), "缓存价格"),
        "currency": currency,
        "command": "",
        "options": "{}",
        "limit_month": _limit(body.get("limit_month"), "每月上限"),
        "limit_day": _day(body.get("limit_day")),
        "limit_calls": _limit(body.get("limit_calls"), "每天最多调用", whole=True),
    }


def _limit(value, what: str, whole: bool = False) -> float | int | None:
    """One of a connection's own limits; empty: none."""
    if value in (None, ""):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise BadConnection(f"{what}要写数字") from None
    if not 0 <= n <= 1_000_000:
        raise BadConnection(f"{what}在 0 到 1000000 之间")
    return int(n) if whole else n


def _day(value) -> int | None:
    """The day of the month its monthly limit starts again (when a plan renews); empty: the 1st."""
    if value in (None, ""):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise BadConnection("每月从几号算要写数字") from None
    if n != int(n) or not 1 <= n <= 31:
        raise BadConnection("每月从几号算要在 1 到 31 之间")
    return int(n)


def _effort(value) -> str:
    effort = value or ""
    if effort not in EFFORTS:
        raise BadConnection("思考深度只能是 low、medium、high、xhigh、max 之一，或不填")
    return effort


def view(row: dict) -> dict:
    """A connection as the page sees it: never the key, only whether there is one and how it ends."""
    key = row.get("api_key") or ""
    shown = {k: v for k, v in row.items() if k != "api_key"}
    shown["key_hint"] = f"…{key[-4:]}" if len(key) >= 12 else ("已填" if key else "")
    return shown


def all_(db: Database) -> list[dict]:
    return db.all("SELECT * FROM connections ORDER BY id")


def get(db: Database, cid: int) -> dict | None:
    return db.one("SELECT * FROM connections WHERE id = ?", (cid,))


def _unique_name(db: Database, name: str, cid: int | None = None) -> None:
    if db.one("SELECT 1 FROM connections WHERE name = ? AND id IS NOT ?", (name, cid)):
        raise BadConnection(f"已经有一个叫「{name}」的连接了")


def _plugin_kinds(db: Database) -> dict:
    from . import plugins

    return plugins.kinds(db)


def add(db: Database, body: dict) -> dict:
    extra = _plugin_kinds(db)
    fields = check(body, extra=extra)
    if getattr(extra.get(fields["kind"]), "risky", False) and not body.get("confirm_risk"):
        raise BadConnection("这种连接没法确认它自己的工具关了（可能会改文件、跑命令）：确认了才能加")
    _unique_name(db, fields["name"])
    fields["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    names = ", ".join(fields)
    marks = ", ".join(f":{k}" for k in fields)
    cid = db.execute(f"INSERT INTO connections ({names}) VALUES ({marks})", fields).lastrowid
    return get(db, cid)


def change(db: Database, cid: int, body: dict) -> dict:
    old = get(db, cid)
    if old is None:
        raise BadConnection("没有这个连接")
    fields = check(body, keep_key=old["api_key"], extra=_plugin_kinds(db))
    _unique_name(db, fields["name"], cid)
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    db.execute(f"UPDATE connections SET {sets} WHERE id = :id", {**fields, "id": cid})
    return get(db, cid)


def remove(db: Database, cid: int) -> None:
    """The calls it made stay in the ledger, under the name it had."""
    db.execute("DELETE FROM connections WHERE id = ?", (cid,))

"""谁来处理: Hindsight's own model calls (pulling facts out of a memory, 2026-11-10) done by a connection of the home.

Hindsight asks a model whenever it indexes a memory; which one was set when its service was started, outside the
home, and what it cost was in nobody's ledger (Opus, on 11-09, until the credit ran out). Pointed at this relay once
(an OpenAI-compatible address with its own key), it asks the home instead, and the owner picks on the plugin's card
which connection does the work: switched there at once, no restart of the service, every call in the ledger under
that connection, stopped by its limits like anything else that goes through it.

Only connections that speak an API can do it: Hindsight sends whole chat-completions requests (with the JSON shape
it wants back), and they are passed on as they are, with the connection's own model and key. A CLI subscription
answers in a run of its own, not in that shape.
"""

from __future__ import annotations

import json
import secrets
import time

import httpx2

from ... import budget, connections, door, gateway, ledger
from ...db import Database
from ...gateway.openai_compat import _usage

TOKEN = "hindsight_relay_token"
MODEL = "nookling"  # what Hindsight is told the model is called; the connection's own is put in its place
ANTHROPIC = "https://api.anthropic.com/v1"  # Claude's API also speaks chat completions here
KINDS = ("openai", "anthropic")
TIMEOUT = 180.0  # pulling facts out of a long memory takes a while


class RelayError(Exception):
    def __init__(self, text: str, status: int):
        super().__init__(text)
        self.status = status


def token(db: Database, *, new: bool = False) -> str:
    row = db.one("SELECT value FROM home WHERE key = ?", (TOKEN,))
    if row and not new:
        return json.loads(row["value"])
    value = "nk-" + secrets.token_urlsafe(24)
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (TOKEN, json.dumps(value)),
    )
    return value


def allowed(db: Database, header: str) -> bool:
    given = header.removeprefix("Bearer ").strip()
    row = db.one("SELECT value FROM home WHERE key = ?", (TOKEN,))
    return bool(row and given) and secrets.compare_digest(given, json.loads(row["value"]))


def why_not(conn: dict) -> str:
    """Why this connection can't do Hindsight's work; empty when it can."""
    if conn["kind"] not in KINDS:
        return "命令行订阅接不了：Hindsight 要的是接口"
    if not conn.get("api_key") and "localhost" not in (conn.get("base_url") or ""):
        return "没填 key"
    if not conn.get("model"):
        return "没填模型"
    return ""


def workers(db: Database) -> list[dict]:
    """Every connection, whether it can do the work, and who in the family runs on it."""
    runs = {}
    for m in db.all("SELECT name, connection_id FROM members WHERE connection_id IS NOT NULL ORDER BY rowid"):
        runs.setdefault(m["connection_id"], []).append(m["name"])
    return [
        {"id": c["id"], "name": c["name"], "model": c["model"], "kind": c["kind"], "why_not": why_not(c),
         "used_by": runs.get(c["id"], [])}
        for c in connections.all_(db)
    ]  # fmt: skip


def _worker(db: Database, cid) -> dict:
    conn = connections.get(db, int(cid)) if cid else None
    if conn is None:
        raise RelayError("还没选谁来处理（扩展 → 插件 → 记忆 → Hindsight）", 503)
    if why := why_not(conn):
        raise RelayError(f"「{conn['name']}」{why}", 503)
    if why := door.WHY if door.shut(db) else budget.connection_ok(db, conn):
        raise RelayError(f"「{conn['name']}」现在不能用：{why}", 429)
    return conn


async def complete(db: Database, cid, body: dict) -> dict:
    """One chat-completions request of Hindsight's, done by the chosen connection; in its ledger."""
    conn = _worker(db, cid)
    payload = {**body, "model": conn["model"], "stream": False}
    payload.pop("stream_options", None)
    base = (conn.get("base_url") or (ANTHROPIC if conn["kind"] == "anthropic" else "")).rstrip("/")
    headers = {"Authorization": f"Bearer {conn['api_key']}"} if conn.get("api_key") else {}
    start = time.monotonic()
    error, data, status = None, {}, 200
    try:
        async with httpx2.AsyncClient(timeout=TIMEOUT, trust_env=True, **gateway.http_options()) as client:
            resp = await client.post(base + "/chat/completions", json=payload, headers=headers)
        status = resp.status_code
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if status >= 400:
            error = f"HTTP {status}：{str((data.get('error') or {}).get('message') or resp.text)[:200]}"
    except httpx2.HTTPError as e:
        error, status = f"连不上 {base}：{e}", 502
    usage = _usage(data.get("usage") or {}) if isinstance(data, dict) else _usage({})
    ledger.record(
        db,
        conn,
        (data.get("model") if isinstance(data, dict) else None) or conn["model"],
        usage,
        purpose="hindsight",
        by_owner=False,
        ms=int((time.monotonic() - start) * 1000),
        error=error,
    )
    if error:
        raise RelayError(error, status if status >= 400 else 502)
    return data

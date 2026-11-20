"""The ledger: every model call the home makes, what it used and roughly what it cost.

Costs are estimates from the prices on the connection. Anthropic bills writing to its cache at 1.25x the input
price, or 2x for what is kept an hour; other providers report only cache reads.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from . import homeclock
from .db import Database

CACHE_WRITE = 1.25
CACHE_WRITE_HOUR = 2.0  # the system prompt is kept an hour (gateway/anthropic_api.py); counted 1.25x until 2026-11-10
RECENT = 30

clock = time.time  # tests move time by replacing this


@dataclass
class Usage:
    input_tokens: int = 0  # not from the cache
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_write_hour_tokens: int = 0  # of the cache writes, those kept an hour
    output_tokens: int = 0


def cost(conn: dict, usage: Usage) -> float | None:
    """What these tokens cost at the connection's prices, or None when the prices are not known."""
    price_in, price_out = conn.get("price_in"), conn.get("price_out")
    if price_in is None or price_out is None:
        return None
    cached = conn.get("price_cached")
    cached = price_in if cached is None else cached
    hour = min(usage.cache_write_hour_tokens, usage.cache_write_tokens)
    total = (
        usage.input_tokens * price_in
        + (usage.cache_write_tokens - hour) * price_in * CACHE_WRITE
        + hour * price_in * CACHE_WRITE_HOUR
        + usage.cache_read_tokens * cached
        + usage.output_tokens * price_out
    )
    return total / 1_000_000


def record(
    db: Database,
    conn: dict,
    model: str,
    usage: Usage,
    *,
    purpose: str,
    by_owner: bool,
    ms: int,
    member: str | None = None,
    error: str | None = None,
) -> dict:
    row = {
        "at": int(clock()),
        "connection_id": conn.get("id"),
        "connection": conn["name"],
        "model": model,
        "member": member,
        "purpose": purpose,
        "by_owner": int(by_owner),
        "input_tokens": usage.input_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "output_tokens": usage.output_tokens,
        "cost": cost(conn, usage),
        "currency": conn.get("currency") or "USD",
        "ok": int(error is None),
        "error": error,
        "ms": ms,
    }
    names = ", ".join(row)
    marks = ", ".join(f":{k}" for k in row)
    row["id"] = db.execute(f"INSERT INTO calls ({names}) VALUES ({marks})", row).lastrowid
    return row


def _totals(db: Database, since: int) -> dict:
    rows = db.all(
        """SELECT currency, count(*) AS calls, sum(1 - ok) AS failed,
                  sum(input_tokens + cache_read_tokens + cache_write_tokens) AS input_tokens,
                  sum(output_tokens) AS output_tokens, sum(cost) AS cost,
                  sum(cost IS NULL) AS unpriced,
                  sum(CASE WHEN by_owner = 0 THEN cost END) AS background_cost
           FROM calls WHERE at >= ? GROUP BY currency ORDER BY currency""",
        (since,),
    )
    return {"calls": sum(r["calls"] for r in rows), "by_currency": rows}


def summary(db: Database) -> dict:
    """Today, the last seven days, and the latest calls."""
    today = homeclock.start_of_day(db, clock())  # the owner's today, not the server's
    return {
        "today": _totals(db, today),
        "week": _totals(db, today - 6 * 86400),
        "recent": db.all("SELECT * FROM calls ORDER BY at DESC, id DESC LIMIT ?", (RECENT,)),
    }

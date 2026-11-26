"""Run modes and the background budget: how much the home may do on its own, and when it must stop.

Everything the home starts by itself (the scheduler's activities, and the chat a member's own message sets off)
is background; what the owner starts is not. Background stops for the day at the budget (money, in one
currency, the other converted at a set rate) or the call cap (which also stops free local models). The owner's
chat goes on, unless they set a cap for that too. See docs/n2-alive.md, 3.

The money caps only stop members on a connection that costs money: a subscription or a local model goes on. Each
connection also has its own limits, for how it is paid for (money per month, calls per day, everything that goes
through it): reaching them stops only the members on it.
"""

from __future__ import annotations

import json
import re
import time

from . import connections, homeclock
from .db import Database

KEY = "budget"
MODES = ("offline", "semi", "always")
CURRENCIES = ("USD", "CNY")
PRESENT_AFTER_WORD = 600  # seconds: the owner said something this recently, so they are home
DEFAULTS = {
    "mode": "semi",  # offline: nothing on its own while the owner is away; semi: a little; always: as budget allows
    "daily": 0.30,  # background money per day, in `currency`
    "currency": "USD",
    "rate": 7.2,  # CNY per USD, for connections priced in the other currency
    "calls": 80,  # background calls per day, priced or not
    "chat": None,  # money per day for chat the owner starts; None: no cap
    "shares": {},  # member id -> the most of the daily budget she may use (0-1); unset: the family shares it
    # Her energy (lively.md, 93): background calls each of them may make in a day, waking to waking; None: no
    # such limit. ``energy_of``: member id -> her own number instead.
    "energy": 150,
    "energy_of": {},
}
MONEY_OUT = "今天的后台预算用完了"
WORN_OUT = "她今天累坏了，回房歇着，睡一觉就缓过来"  # (lively.md, 93)
TIRED_AT, WEARY_AT = 35, 12  # energy left (of 100) below which she is tired; very tired
clock = time.time
# How a plan or a balance says it has run out, in the words models' services use.
PLAN_OUT = re.compile(
    r"status 402|Payment Required|balance exhausted|insufficient[ _](balance|quota)|credit balance is too low|额度用完",
    re.I,
)  # Anthropic says it with a 400: "Your credit balance is too low to access the Anthropic API."
PLAN_TRY_AGAIN = 1800  # seconds before she is tried again: asking is the only way to know it has filled up


class BadBudget(ValueError):
    pass


def settings(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    saved = json.loads(row["value"]) if row else {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def _number(value, name: str, low: float, high: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise BadBudget(f"{name}要写数字") from None
    if not low <= n <= high:
        raise BadBudget(f"{name}在 {low:g} 到 {high:g} 之间")
    return n


def change(db: Database, body: dict, members: set[str]) -> dict:
    """The owner changes some of the settings. ``members``: who may have a share."""
    new = settings(db)
    if "mode" in body:
        if body["mode"] not in MODES:
            raise BadBudget("运行模式只有离线、半离线、持续在线")
        new["mode"] = body["mode"]
    if "currency" in body:
        if body["currency"] not in CURRENCIES:
            raise BadBudget("预算用美元或人民币")
        new["currency"] = body["currency"]
    if "daily" in body:  # empty: no cap
        empty = body["daily"] in (None, "")
        new["daily"] = None if empty else round(_number(body["daily"], "每天的后台预算", 0, 1000), 4)
    if "rate" in body:
        new["rate"] = round(_number(body["rate"], "汇率", 0.01, 1000), 4)
    if "calls" in body:  # empty: no cap
        empty = body["calls"] in (None, "")
        new["calls"] = None if empty else int(_number(body["calls"], "每天的后台调用次数", 0, 100000))
    if "chat" in body:
        new["chat"] = None if body["chat"] in (None, "") else round(_number(body["chat"], "每天的聊天预算", 0, 1000), 4)
    if "shares" in body:
        shares = body["shares"] or {}
        if not isinstance(shares, dict) or any(m not in members for m in shares):
            raise BadBudget("比例要写给家里的家人")
        new["shares"] = {m: round(_number(v, "比例", 0, 1), 3) for m, v in shares.items() if v not in (None, "")}
    if "energy" in body:  # empty: no such limit
        empty = body["energy"] in (None, "")
        new["energy"] = None if empty else int(_number(body["energy"], "每人每天的精力", 0, 100000))
    if "energy_of" in body:
        each = body["energy_of"] or {}
        if not isinstance(each, dict) or any(m not in members for m in each):
            raise BadBudget("精力要写给家里的家人")
        new["energy_of"] = {m: int(_number(v, "精力", 0, 100000)) for m, v in each.items() if v not in (None, "")}
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(new)),
    )
    return new


def _in(cost: float, currency: str, s: dict) -> float:
    """A cost in the budget's currency."""
    if currency == s["currency"]:
        return cost
    return cost * s["rate"] if s["currency"] == "CNY" else cost / s["rate"]


def spent(db: Database, *, by_owner: bool, member: str | None = None, now: float | None = None) -> dict:
    """Today's (the owner's today) money and calls, background or the owner's, in the budget's currency."""
    s = settings(db)
    since = homeclock.start_of_day(db, clock() if now is None else now)
    sql = "SELECT currency, count(*) AS calls, coalesce(sum(cost), 0) AS cost FROM calls WHERE at >= ? AND by_owner = ?"
    args: list = [since, int(by_owner)]
    if member is not None:
        sql += " AND member = ?"
        args.append(member)
    rows = db.all(sql + " GROUP BY currency", tuple(args))
    return {
        "cost": round(sum(_in(r["cost"], r["currency"], s) for r in rows), 6),
        "calls": sum(r["calls"] for r in rows),
    }


def present(watched: bool, last_owner_word: float, now: float | None = None) -> bool:
    """The owner is home: a page of the house is open, or they said something in the last ten minutes."""
    return watched or (clock() if now is None else now) - last_owner_word < PRESENT_AFTER_WORD


def connection_of(db: Database, member: str | None) -> dict | None:
    """The connection a member thinks with."""
    if not member:
        return None
    return db.one(
        "SELECT c.* FROM connections c JOIN members m ON m.connection_id = c.id WHERE m.id = ?",
        (member,),
    )


def costs_nothing(conn: dict | None) -> bool:
    """A subscription or a local model: no prices, so money caps have nothing to say about it."""
    return conn is not None and not conn.get("price_in") and not conn.get("price_out")


def connection_use(db: Database, conn: dict, now: float | None = None) -> dict:
    """What has gone through a connection: this month's money (in its currency; the month starts on its
    ``limit_day``, the 1st if unset) and today's calls."""
    now = clock() if now is None else now
    money = {"currency": conn.get("currency") or "USD", "rate": settings(db)["rate"]}
    rows = db.all(
        "SELECT currency, coalesce(sum(cost), 0) AS cost FROM calls WHERE connection_id = ? AND at >= ? "
        "GROUP BY currency",
        (conn["id"], homeclock.start_of_month(db, now, conn.get("limit_day") or 1)),
    )
    today = db.one(
        "SELECT count(*) AS n FROM calls WHERE connection_id = ? AND at >= ?",
        (conn["id"], homeclock.start_of_day(db, now)),
    )
    return {"month": round(sum(_in(r["cost"], r["currency"], money) for r in rows), 6), "today_calls": today["n"]}


QUIETER = {"high": "normal", "normal": "low", "low": "low"}
PACE_WINDOW = 86400  # the last day's spending, against what is left for each day until the month renews
WELL_AHEAD = 1.5  # this many times the day's share: down to quiet at once


def month_bounds(db: Database, conn: dict, now: float) -> tuple[int, int]:
    """Start and end of the connection's month, from its ``limit_day``."""
    day = conn.get("limit_day") or 1
    start = homeclock.start_of_month(db, now, day)
    return start, homeclock.start_of_month(db, start + 40 * 86400, day)  # 40 days on is always the next month


def paced(db: Database, member: dict, now: float | None = None) -> dict:
    """She as she acts: while she spends faster than what her connection has left this month allows per day, a step
    quieter (all the way when well ahead), so the money lasts until it renews instead of running out early. Back to
    herself as soon as the last day's spending fits. The setting the owner chose is not changed."""
    conn = connections.get(db, member["connection_id"]) if member.get("connection_id") is not None else None
    limit = conn.get("limit_month") if conn else None
    if not limit or costs_nothing(conn):
        return member
    now = clock() if now is None else now
    _, end = month_bounds(db, conn, now)
    left = limit - connection_use(db, conn, now)["month"]
    per_day = max(left, 0) / max((end - now) / 86400, 1)
    rows = db.all(
        "SELECT currency, coalesce(sum(cost), 0) AS cost FROM calls WHERE connection_id = ? AND at >= ? "
        "GROUP BY currency",
        (conn["id"], now - PACE_WINDOW),
    )
    money = {"currency": conn.get("currency") or "USD", "rate": settings(db)["rate"]}
    lately = sum(_in(r["cost"], r["currency"], money) for r in rows)
    if lately <= per_day:
        return member
    level = member.get("activity") or "normal"
    quieter = "low" if lately > per_day * WELL_AHEAD else QUIETER.get(level, "low")
    return {**member, "activity": quieter, "paced": True}


def out_of_plan(db: Database, conn: dict | None) -> float:
    """When her plan was found to have run out, if that is still the latest word on it; else 0. A subscription says so
    only by refusing, and the home can't tell when it fills up again but by asking."""
    if not conn or conn.get("id") is None:
        return 0.0
    row = db.one("SELECT at, ok, error FROM calls WHERE connection_id = ? ORDER BY id DESC LIMIT 1", (conn["id"],))
    return row["at"] if row and not row["ok"] and PLAN_OUT.search(row["error"] or "") else 0.0


def back_on(db: Database, member_id: str) -> str:
    """When the owner said she will be able to talk again, in their words; "" if they haven't."""
    row = db.one("SELECT value FROM home WHERE key = 'back_on'")
    return json.loads(row["value"]).get(member_id, "") if row else ""


def set_back_on(db: Database, member_id: str, when: str) -> None:
    row = db.one("SELECT value FROM home WHERE key = 'back_on'")
    said = {**(json.loads(row["value"]) if row else {}), member_id: when}
    db.execute(
        "INSERT INTO home (key, value) VALUES ('back_on', ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (json.dumps(said, ensure_ascii=False),),
    )


def connection_ok(db: Database, conn: dict, now: float | None = None) -> str | None:
    """Whether a connection is within its own limits: None, or why not."""
    since = out_of_plan(db, conn)
    if since and (clock() if now is None else now) - since < PLAN_TRY_AGAIN:
        return f"「{conn['name']}」的额度用完了"
    month, calls = conn.get("limit_month"), conn.get("limit_calls")
    if conn.get("id") is None or (month is None and calls is None):
        return None
    use = connection_use(db, conn, now)
    if month is not None and use["month"] >= month:
        return f"「{conn['name']}」这个月的额度用完了"
    if calls is not None and use["today_calls"] >= calls:
        return f"「{conn['name']}」今天的次数用完了"
    return None


def woke(db: Database, member: dict, now: float) -> float:
    """When her day began (lively.md, 93): as she got up from her last sleep, by the hours on her card; the home's
    midnight for one who has none. By the clock she lives by (the home's own, when the owner set one: lively.md,
    113), as her sleep is, so a new day of the home is a new day of energy; given back as a real moment."""
    from .members import sleep_span  # members reads connections, which reads this

    day = homeclock.world_at(db, now)  # counted back from now: a clock near 1970 has no midnight before it on Windows
    midnight = now - (day.hour * 3600 + day.minute * 60 + day.second + day.microsecond / 1e6)
    span = sleep_span(member)
    if span is None or span[0] == span[1]:
        return midnight
    up = midnight + span[1] * 60
    return up if up <= now else up - 86400


def energy(db: Database, member: dict, now: float | None = None) -> dict | None:
    """How much go she has left today (lively.md, 93), 0 to 100: what is left of the background calls she may make
    since she got up, and, on a priced connection with a share of the day's money, of that share, whichever is
    less. What the owner starts (talking to her) does not tire her. None: no such limit for her. ``back``: when it
    is full again (as she gets up from her next sleep)."""
    now = clock() if now is None else now
    s, mid = settings(db), member["id"]
    since = woke(db, member, now)
    per_day = s["energy_of"].get(mid, s["energy"])
    used = db.one("SELECT count(*) AS n FROM calls WHERE member = ? AND by_owner = 0 AND at >= ?", (mid, since))["n"]
    left = []
    if per_day is not None:
        left.append(1 - used / per_day if per_day else 0.0)
    share = s["shares"].get(mid)
    conn = connection_of(db, mid)
    if share is not None and s["daily"] is not None and conn is not None and not costs_nothing(conn):
        most = s["daily"] * share
        left.append(1 - spent(db, by_owner=False, member=mid, now=now)["cost"] / most if most else 0.0)
    if not left:
        return None
    return {"left": max(0, min(100, round(min(left) * 100))), "used": used, "of": per_day, "since": since,
            "back": since + 86400}  # fmt: skip


PRICE_DAYS = 3  # her background calls this far back give what one costs her


def each(db: Database, now: float | None = None) -> dict:
    """Each member's energy as the settings page shows it (lively.md, 125): her number (``own``: set for her, not the
    family's), what she has used of it since she got up, and, on a connection that costs money, about what one of her
    calls has cost lately, in the connection's currency, so what a day of her energy costs can be read beside it.
    ``per_call`` None: no prices (a subscription, a local model) or nothing to go by yet."""
    now = clock() if now is None else now
    s = settings(db)
    out = {}
    for m in db.all("SELECT * FROM members ORDER BY position, created_at"):
        mid, conn = m["id"], connection_of(db, m["id"])
        used = db.one(
            "SELECT count(*) AS n FROM calls WHERE member = ? AND by_owner = 0 AND at >= ?", (mid, woke(db, m, now))
        )["n"]
        priced = conn is not None and not costs_nothing(conn)
        per_call = None
        if priced:
            row = db.one(
                "SELECT count(*) AS n, coalesce(sum(cost), 0) AS cost FROM calls WHERE member = ? AND by_owner = 0 "
                "AND connection_id = ? AND cost IS NOT NULL AND at >= ?",
                (mid, conn["id"], now - PRICE_DAYS * 86400),
            )
            per_call = round(row["cost"] / row["n"], 6) if row["n"] else None
        out[mid] = {
            "of": s["energy_of"].get(mid, s["energy"]),
            "own": mid in s["energy_of"],
            "used": used,
            "priced": priced,
            "per_call": per_call,
            "currency": (conn or {}).get("currency") or "USD",
        }
    return out


def worn_out(db: Database, member: dict, now: float | None = None) -> bool:
    e = energy(db, member, now)
    return e is not None and e["left"] <= 0


def energy_words(e: dict) -> str:
    """...as she feels it."""
    left, tenths = e["left"], "满的" if e["left"] >= 95 else f"还剩{max(1, round(e['left'] / 10))}成"
    if left <= 0:
        return "累坏了，今天做不动了，回房歇着，睡一觉就缓过来"
    if left < WEARY_AT:
        return f"很累了，快撑不住了（{tenths}）。想歇就回房歇着，睡一觉就缓过来"
    if left < TIRED_AT:
        return f"有点累了（{tenths}）。每想一回事、说一句话都要花一点精力，留着给想做的事"
    return f"精神不错（{tenths}）" if left >= 70 else f"还行（{tenths}）"


def background_ok(db: Database, member: str | None, *, present: bool, now: float | None = None) -> str | None:
    """Whether the home may do something on its own now (for this member): None, or why not. A reason that starts
    with 她 is hers alone; the others go on."""
    s = settings(db)
    if s["mode"] == "offline" and not present:
        return "离线模式：主人不在时不做事"
    used = spent(db, by_owner=False, now=now)
    if s["calls"] is not None and used["calls"] >= s["calls"]:
        return f"今天的后台调用已经用完了（{s['calls']} 次）"
    conn = connection_of(db, member)
    if conn is not None and (why := connection_ok(db, conn, now)):
        return f"她的连接{why}"
    row = db.one("SELECT * FROM members WHERE id = ?", (member,)) if member else None
    if row is not None and worn_out(db, dict(row), now):  # her day's energy is spent (lively.md, 93)
        return WORN_OUT
    if costs_nothing(conn) or s["daily"] is None:
        return None
    if used["cost"] >= s["daily"]:
        return MONEY_OUT
    share = s["shares"].get(member) if member else None
    if share is not None and spent(db, by_owner=False, member=member, now=now)["cost"] >= s["daily"] * share:
        return "她今天的那份后台预算用完了"
    return None


def chat_ok(db: Database, now: float | None = None, member: str | None = None) -> str | None:
    """Whether the family (or this member) may still answer the owner today: None, or why not."""
    s = settings(db)
    conn = connection_of(db, member)
    if conn is not None and (why := connection_ok(db, conn, now)):
        return why
    if costs_nothing(conn):
        return None
    if s["chat"] is not None and spent(db, by_owner=True, now=now)["cost"] >= s["chat"]:
        return "今天聊天的预算用完了"
    return None


def status(db: Database, *, present: bool, now: float | None = None) -> dict:
    """What the settings page and the top of the house show."""
    s = settings(db)
    return {
        **s,
        "present": present,
        "background": spent(db, by_owner=False, now=now),
        "owner": spent(db, by_owner=True, now=now),
        "stopped": background_ok(db, None, present=present, now=now),
        "chat_stopped": chat_ok(db, now),
        "each": each(db, now),
    }

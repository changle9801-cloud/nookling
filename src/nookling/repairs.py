"""Things in the home that don't work (lively.md, 13). She can say so, and a tool that is stopped by its site says so
itself, even when it runs inside a CLI where the home can't see it. The owner answers; everyone can see how it stands.

What she asks of the owner on the tablet goes the same way (phone.md): install this, log in here, a code came.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import tools
from .db import Database

TOLD_WITHIN = 3 * 86400  # how long an answer is still news
WHAT_LEN = 300
TABLET = "平板"


def trouble_file(server: dict) -> Path | None:
    """Where a tool writes what stopped it. Only the tools that have an account folder of their own can."""
    path = server.get("env", {}).get("XHH_CREDENTIALS")
    return Path(path).with_name("trouble.json") if server.get("builtin") == "xiaoheihe" and path else None


def _trouble(server: dict) -> dict | None:
    path = trouble_file(server)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None


def _take(server: dict, name: str) -> list[dict]:
    """What the phone tool wrote down since last time, once. It runs apart from the home, perhaps inside a CLI."""
    path = server.get("env", {}).get("PHONE_LEASE") if server.get("builtin") == "phone" else None
    if not path:
        return []
    waiting, taking = Path(path).with_name(f"{name}.jsonl"), Path(path).with_name(f"{name}.taking")
    try:
        waiting.replace(taking)
        lines = taking.read_text(encoding="utf-8").splitlines()
        taking.unlink()
    except OSError:
        return []
    asks = []
    for line in lines:
        try:
            asks.append(json.loads(line))
        except ValueError:
            continue
    return asks


def _remember_echo(db: Database, echo: dict) -> None:
    """What she sent out and what came back, as her own memory. The first of each is kept as the first."""
    from . import cares, memory, tastes

    who, at, kind = str(echo.get("who") or ""), echo.get("at"), echo.get("kind")
    if kind not in ("posted", "heard") or not who:
        return
    source = f"tablet:{kind}"
    first = not db.one("SELECT 1 FROM memories WHERE member = ? AND source = ? LIMIT 1", (who, source))
    if kind == "posted":
        text = f"{'第一次在外面说话：' if first else ''}在{echo.get('where')}说了「{echo.get('what')}」"
        cares.posted(db, who, str(echo.get("where") or "外面"), str(echo.get("what") or ""), at)
    else:
        felt = str(echo.get("felt") or "")
        said = f"{echo.get('from_who')}回我：「{echo.get('what')}」"
        text = f"{'第一次有人回应我。' if first else ''}{said}" + (f"，我当时觉得：{felt}" if felt else "")
        tastes.add(db, who, str(echo.get("from_who") or "外面的人"), felt, "phone", at)
        cares.heard(db, who, str(echo.get("from_who") or ""), str(echo.get("what") or ""), at)
    memory.add(db, who, "experience", text, source=source, importance=3 if first or kind == "heard" else 2, now=at)


def ask(db: Database, what: str, member_id: str = "", now: float | None = None) -> int:
    """She asks the owner for something on the tablet. The same words from someone else join the one already open."""
    what = what[:WHAT_LEN]
    row = db.one("SELECT * FROM repairs WHERE status = 'open' AND kind = 'ask' AND what = ?", (what,))
    if row:
        who = json.loads(row["who"])
        if member_id and member_id not in who:
            db.execute("UPDATE repairs SET who = ? WHERE id = ?", (json.dumps([*who, member_id]), row["id"]))
        return row["id"]
    return db.execute(
        "INSERT INTO repairs (at, thing, what, who, kind) VALUES (?, ?, ?, ?, 'ask')",
        (time.time() if now is None else now, TABLET, what, json.dumps([member_id] if member_id else [])),
    ).lastrowid


def report(db: Database, thing: str, what: str, member_id: str = "", server: str = "", now: float | None = None) -> int:
    """A new one, or her word added to the one already open about the same thing."""
    now = time.time() if now is None else now
    for row in db.all("SELECT * FROM repairs WHERE status = 'open' AND kind = 'repair'"):
        if (server and row["server"] == server) or thing in row["thing"] or row["thing"] in thing:
            who = json.loads(row["who"])
            if member_id and member_id not in who:
                who.append(member_id)
            said = row["what"] if what in row["what"] else f"{row['what']}；{what}"[:WHAT_LEN]
            db.execute(
                "UPDATE repairs SET who = ?, what = ?, server = ? WHERE id = ?",
                (json.dumps(who), said, row["server"] or server, row["id"]),
            )
            return row["id"]
    return db.execute(
        "INSERT INTO repairs (at, thing, what, who, server) VALUES (?, ?, ?, ?, ?)",
        (now, thing, what[:WHAT_LEN], json.dumps([member_id] if member_id else []), server),
    ).lastrowid


def sync(db: Database, now: float | None = None) -> bool:
    """Open one for each tool that wrote what stopped it, and for what she asked. True if one was opened."""
    opened = False
    for server in tools.servers(db):
        for echo in _take(server, "echoes"):
            _remember_echo(db, echo)
        for asked in _take(server, "asks"):
            ask(db, str(asked.get("what") or ""), str(asked.get("who") or ""), now=now)
            opened = True
        trouble = _trouble(server)
        if not trouble or db.one(
            "SELECT 1 FROM repairs WHERE server = ? AND (status = 'open' OR (status = 'wont' AND answered >= ?))",
            (server["id"], trouble.get("at", 0)),
        ):
            continue
        report(db, server["name"], str(trouble.get("what") or "用不了"), server=server["id"], now=now)
        opened = True
    return opened


def answer(db: Database, repair_id: int, fixed: bool, note: str = "", now: float | None = None) -> None:
    """Fixed lets the tool try again; if it is still stopped it will say so again. Won't leaves it stopped."""
    row = db.one("SELECT * FROM repairs WHERE id = ?", (repair_id,))
    if row is None or row["status"] != "open":
        raise ValueError("这条报修已经回过了")
    db.execute(
        "UPDATE repairs SET status = ?, note = ?, answered = ? WHERE id = ?",
        ("fixed" if fixed else "wont", note, time.time() if now is None else now, repair_id),
    )
    server = tools.get(db, row["server"]) if row["server"] else None
    path = trouble_file(server) if server and fixed else None
    if path:
        path.unlink(missing_ok=True)


def waiting(db: Database) -> int:
    return db.one("SELECT count(*) AS n FROM repairs WHERE status = 'open'")["n"]


def words(db: Database, owner_name: str, now: float | None = None) -> list[str]:
    """How things stand, for her to see."""
    now = time.time() if now is None else now
    lines = []
    names = {r["id"]: r["name"] for r in db.all("SELECT id, name FROM members")}
    for row in db.all("SELECT * FROM repairs WHERE status = 'open' OR answered > ? ORDER BY id", (now - TOLD_WITHIN,)):
        said = f"（{owner_name}说：{row['note']}）" if row["note"] else ""
        if row["kind"] == "ask":
            who = "、".join(names.get(m, "有人") for m in json.loads(row["who"])) or "有人"
            state = {
                "open": f"{who}拜托{owner_name}：{row['what']}。还没回",
                "fixed": f"{who}拜托的「{row['what']}」，{owner_name}办好了{said}",
                "wont": f"{who}拜托的「{row['what']}」，{owner_name}办不了{said}",
            }[row["status"]]
            lines.append(f"- {row['thing']}：{state}")
            continue
        state = {
            "open": f"{row['what']}。已经报修了，{owner_name}还没回，先别再试",
            "fixed": f"{row['what']}。{owner_name}说修好了，可以再试试{said}",
            "wont": f"{row['what']}。{owner_name}说修不了{said}",
        }[row["status"]]
        lines.append(f"- {row['thing']}：{state}")
    return ["[家里报修的东西]", *lines] if lines else []

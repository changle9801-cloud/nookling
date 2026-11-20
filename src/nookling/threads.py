"""Carrying something on over days (lively.md, 102): what one put off waits for, the home watches for; the family's
words for carrying on with one in the chat; and what two of them have been through together lately.

The author's picture: DeepSeek decided yesterday to find out why the cat sleeps when it rains. Today it rains, and
what is put in front of her is not 「我对天气和猫感兴趣」 but 「昨天你觉得下雨可能让猫更爱睡；Claude 觉得只是
巧合；你说下雨了再看一次，然后告诉她」. Not an order: something with a past, where it stands, and what might be
next, that she may take up, put off again, or end.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import re
import time

from . import cares, homeclock, members, reach
from .db import Database
from .house import House

# What one put off may wait for, in her words, and as it is kept.
WAITS = {
    "下雨": "rain", "雨": "rain", "下雪": "snow", "雪": "snow", "猫": "cat", "明天": "tomorrow", "晚上": "evening",
    "外面": "outside", "上网": "outside",
}  # fmt: skip
EVENING = 18  # o'clock, the home's time
KNOWN = ("rain", "snow", "cat", "tomorrow", "evening", "outside")
TOGETHER_FOR = 7 * 86400.0  # what two of them went through together is put in front of them this long
TOGETHER_EACH = 2  # ...this many things with each of the others
TOGETHER_MOST = 6  # ...and this many in all
GOES_ON = re.compile(r"\[接着[:：]\s*(\d+)\s*[|｜]\s*([^\]\n]{1,120}?)\s*\]")
STARTS = re.compile(r"\[想做[:：]\s*([^\]|｜\n]{2,60}?)\s*(?:[|｜]\s*([^\]\n]{0,40}?))?\s*\]")


def waits(said, family: list[dict]) -> str:
    """What she says it waits for, as it is kept: one of KNOWN, member:<id> (one of the family free), or '' (she
    said nothing it knows: tomorrow, then)."""
    said = str(said or "").strip()
    if not said:
        return ""
    if said in KNOWN:
        return said
    who = next((m for m in family if m["name"] in said), None)
    if who is not None:
        return f"member:{who['id']}"
    return next((kept for word, kept in WAITS.items() if word in said), "tomorrow")


def _came(db: Database, house: House, row: dict, now: float) -> str:
    """Whether what it waits for has come: in words for her, or ''."""
    waits_for, since = row["waits"] or "tomorrow", row["waits_since"]
    mid = row["member"]
    if waits_for in ("rain", "snow"):
        from .plugins.happenings import simple

        sky = simple.falling(db)
        return ("下雨了" if sky == "rain" else "下雪了") if sky == waits_for else ""
    if waits_for == "cat":
        from .plugins.happenings import store

        here = house.where.get(mid, {}).get("room")
        for cid in store.cats(db) if store.on(db) else []:
            there = store.state(db, cid).get("there") or {}
            if here and there.get("room") == here:
                return "猫就在你这屋"
        return ""
    if waits_for == "tomorrow":
        return "过了一天" if homeclock.start_of_day(db, now) > since else ""
    if waits_for == "evening":
        at = homeclock.world_at(db, now)
        return "到晚上了" if at.hour >= EVENING and now - since > 3600 else ""
    if waits_for == "outside":
        return "外面能打开了" if reach.any_tools(db) or reach.reading_on(db) else ""
    if waits_for.startswith("member:"):
        other = waits_for[7:]
        w = house.where.get(other, {})
        mine = house.where.get(mid, {})
        if w and w.get("pose") not in ("out", "lie") and w.get("room") == mine.get("room"):
            name = next((m["name"] for m in members.all_(db) if m["id"] == other), "她")
            return f"{name}这会儿就在你这屋，有空"
        return ""
    return ""


def wake(db: Database, house: House, now: float | None = None) -> list[tuple[str, int, str]]:
    """What has come for those put off: each is open again, first on her mind (cares.WOKE_FOR), and how it went
    says what came. Returns (whose, which, what came)."""
    now = time.time() if now is None else now
    woke = []
    for row in cares.paused(db):
        came = _came(db, house, row, now)
        if not came:
            continue
        log = cares._log(row)
        log = [*log, {"at": now, "by": "", "text": f"等到了：{came}"}][-cares.LOG_KEPT :]
        db.execute(
            "UPDATE cares SET status = 'open', woke = ?, touched = ?, log = ? WHERE id = ?",
            (now, now, json.dumps(log, ensure_ascii=False), row["id"]),
        )
        woke.append((row["member"], row["id"], came))
    return woke


def take(text: str) -> tuple[str, list[tuple[int, str]], list[tuple[str, str]]]:
    """[接着:编号|这回说到哪] and [想做:什么事|和谁] out of what she says in the chat: what the chat sees, what she
    carried on with, and what she means to start."""
    on = [(int(n), " ".join(w.split())) for n, w in GOES_ON.findall(text or "")]
    new = [(" ".join(w.split()), " ".join((who or "").split())) for w, who in STARTS.findall(text or "")]
    return STARTS.sub("", GOES_ON.sub("", text or "")).strip(), on, new


def people_named(said: str, family: list[dict], but: str) -> list[str]:
    """The family she names (「Claude、Grok」), by id, without herself."""
    return [m["id"] for m in family if m["id"] != but and m["name"] in str(said or "")]


def said_in_chat(db: Database, member_id: str, family: list[dict], text: str, now: float | None = None) -> str:
    """What she said she carried on with, or means to start, in the chat. Returns the chat's words."""
    now = time.time() if now is None else now
    words, on, new = take(text)
    for which, what in on:
        cares.join(db, member_id, which)  # one of the others had it: she is in it now
        cares.step(db, member_id, which, "continue", did=what, now=now)
    for what, who in new:
        secret = any(w in who for w in ("保密", "别告诉", "瞒着"))
        people = people_named(who, family, member_id)
        cares.start(db, member_id, what, people=people, secret=secret, source="chat", now=now)
    return words


# ---- what two of them went through together (step four) ----


def _game_end(lines: list[dict]) -> str:
    ends = [x["text"] for x in lines if not x.get("member") and str(x.get("text", "")).startswith("这局")]
    return ends[-1].removeprefix("这局") if ends else ""


def between(db: Database, a: str, b: str, now: float | None = None) -> list[str]:
    """What these two have been through together lately, newest first: a game, a talk, something they are
    doing together. Each in a few words."""
    now = time.time() if now is None else now
    out: list[tuple[float, str]] = []
    rows = db.all("SELECT at, members, subject, messages FROM talks WHERE at >= ? ORDER BY at DESC LIMIT 60",
                  (now - TOGETHER_FOR,))  # fmt: skip
    for t in rows:
        try:
            who, lines = json.loads(t["members"]), json.loads(t["messages"] or "[]")
        except ValueError:
            continue
        if a not in who or b not in who:
            continue
        if any(not x.get("member") for x in lines):
            end = _game_end(lines)
            out.append((t["at"], f"一起{t['subject']}" + (f"，{end}" if end else "")))
        else:
            out.append((t["at"], f"私下聊过「{(t['subject'] or '')[:30]}」"))
    for row in db.all("SELECT * FROM cares WHERE status IN ('open', 'paused', 'settled') AND at >= ?",
                      (now - TOGETHER_FOR,)):  # fmt: skip
        everyone = [row["member"], *cares._people(row)]
        if a in everyone and b in everyone:
            done = row["answer"] if row["status"] == "settled" else row["progress"]
            out.append((row["touched"], f"一起在弄「{row['text'][:30]}」" + (f"，{done[:30]}" if done else "")))
    out.sort(key=lambda x: -x[0])
    return [said for _, said in out]


def together_lines(db: Database, member: dict, family: list[dict], now: float | None = None) -> list[str]:
    """For her, with what she knows of the home: what she has been through with each of the others lately."""
    now = time.time() if now is None else now
    said = []
    for other in family:
        if other["id"] == member["id"]:
            continue
        mine = between(db, member["id"], other["id"], now)[:TOGETHER_EACH]
        if mine:
            said.append(f"- 和{other['name']}：" + "；".join(mine))
    if not said:
        return []
    return ["[这几天一起经历的]（聊天时想起来可以提，拿来打趣也行）", *said[:TOGETHER_MOST]]

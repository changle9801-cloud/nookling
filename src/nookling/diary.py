"""日记 (lively.md, 44): what she writes at her desk is the diary of her day, from the day as the home recorded it.

Their notes were not a diary and had nothing of a life in them: a dialogue made up, a fact that could not be
checked, a thought about whales. They were asked for exactly that (「写你在想的事」) and were given a topic and
nothing else. The author wanted what a person writes at night: 「今天还是连不上网，只能和大家一起玩猜谜游戏」.

So the day is put in front of her: what she did and when, whom she talked to and about what, what the others did
that had to do with her, what did not work, what she said it felt like. It is all the home's own record (the
activities, the talks, the chat, her memories of the day), nothing made up for her. She picks a thing or two and
writes it her way, and is asked to write nothing that is not there.

One entry a day, called after the date; writing again the same day adds to it. In the evening, a day she has not
written about gets one of her plain turns (it takes the turn's place, so it adds no call).
"""

from __future__ import annotations

import json

from . import homeclock
from .db import Database

KIND = "diary"
EVENING = 21  # o'clock, the home's time: from then a day not yet written about is written at her next plain turn
NEEDS = 3  # things done that day, at least: an evening after nothing has nothing to write
TRIGGER = "今天的日记还没写"
DONE_LINES = 22  # of what she did, at most
SAID_LINES = 5  # of her own lines in the chat
FELT_LINES = 5
LINE = 70  # characters of one thing done
# Not among what she did: the home's own bookkeeping, and what the chat and the talks below already say (on the
# real home her lines in the chat took half of the day's list, and pushed out the cooking and the planting).
SAID_ELSEWHERE = ("tool", "share", "chat")
TALKS = 6
PROMPT = """\
{lead}
你坐在{place}写今天（{date}）的日记。{already}
[今天的记录]（家里记下的真事，按时间）
{record}
[/今天的记录]
像人写日记那样写：挑今天的一两件事，做了什么、和谁、当时是什么心情。没做成的、闷的、无聊的一天也照实写。
日记是写给自己的：不是总结，不用面面俱到，不用讲道理，也不用收尾。用你平常说话的口气，一两百字。
只写记录里有的事和你自己真有的感受；记录里没有的，不要写成发生过。今天想明白了什么、随手编了几句什么，想记也可以记进来。
{owner}可能会翻你的日记，翻了你们都会知道。
写完想在家里的群聊顺口提一句，就写在 share 里，一句话；不想说就留空。
{felt}
只输出一个 JSON 对象：{{"text": "正文", "share": "", "felt": ""}}"""
# What she set out to do and could not, said in a few words.
FAILED = {
    "use": "想用家里的东西",
    "read": "想读点东西",
    "eat": "想去吃点东西",
    "fetch": "想去储物间搬东西",
    "look": "想转转",
}


def day_start(db: Database, now: float) -> float:
    """When her day began: midnight by the time the family lives by (which the owner may have set apart from the
    real clock), as a real moment. The diary is of the day she lived, not of the calendar's."""
    day = homeclock.world_at(db, now)
    return now - (day.hour * 3600 + day.minute * 60 + day.second + day.microsecond / 1e6)


def date_of(db: Database, now: float) -> str:
    day = homeclock.world_at(db, now)
    return f"{day.month}月{day.day}日"


def today(db: Database, member_id: str, now: float) -> dict | None:
    """Her entry for today, if she has written one."""
    return db.one(
        "SELECT id, title, text FROM notes WHERE member = ? AND kind = ? AND at >= ? ORDER BY id DESC LIMIT 1",
        (member_id, KIND, day_start(db, now)),
    )


def _clock(db: Database, at: float) -> str:
    return homeclock.world_at(db, at).strftime("%H:%M")


def record(db: Database, member: dict, family: list[dict], now: float) -> str:
    """The day as the home recorded it, for her to write from; '' when nothing was recorded."""
    mid = member["id"]
    start = day_start(db, now)
    names = {m["id"]: m["name"] for m in family}
    out = []
    plan = db.one(
        "SELECT text FROM plans WHERE member = ? AND day = ?", (mid, homeclock.world_at(db, now).strftime("%Y-%m-%d"))
    )
    if plan and plan["text"]:
        out.append(f"早上想着今天要：{plan['text']}")
    # What she did, in order; the same thing several times in a row is said once, with how often.
    rows = db.all(
        "SELECT at, action, status, summary, reason FROM activities WHERE member = ? AND at >= ? AND at <= ? "
        "AND status IN ('done', 'rest', 'failed') ORDER BY at",
        (mid, start, now),
    )
    done, failed = [], []
    for r in rows:
        if r["status"] == "failed":
            if r["action"] in FAILED and r["reason"]:
                failed.append(f"{_clock(db, r['at'])} {FAILED[r['action']]}，没成：{r['reason'][:40]}")
            continue
        text = " ".join((r["summary"] or "").split())[:LINE]
        if not text or r["action"] in SAID_ELSEWHERE:
            continue
        if done and done[-1][1] == text:
            done[-1][2] += 1
        else:
            done.append([_clock(db, r["at"]), text, 1])
    if len(done) > DONE_LINES:  # a long day: its start and its end, the middle said as one line
        left = len(done) - DONE_LINES + 1
        head = DONE_LINES // 3
        done = [*done[:head], ["", f"（中间还有 {left} 件类似的事）", 1], *done[head + left :]]
    if done:
        out.append("你做过的：")
        out += [f"  {at} {text}{f'（这样有 {n} 回）' if n > 1 else ''}".rstrip() for at, text, n in done]
    if failed:
        out.append("没做成的：")
        out += [f"  {line}" for line in failed[-3:]]
    # Whom she talked to in private, and about what.
    talks = []
    for t in db.all(
        "SELECT at, members, subject, messages FROM talks WHERE at >= ? AND at <= ? ORDER BY at", (start, now)
    ):
        try:
            who = json.loads(t["members"])
            lines = json.loads(t["messages"] or "[]")
        except ValueError:
            continue
        if mid in who:
            others = "、".join(names.get(x, "家里人") for x in who if x != mid)
            subject, at = (t["subject"] or "")[:50], _clock(db, t["at"])
            if any(not x.get("member") for x in lines):  # a game at the table, the home keeping score
                talks.append(f"  {at} 和{others}一起{subject}")
            elif who[0] != mid:  # she began it: the topic is in her words, 「我」 is her (lively.md, 100)
                talks.append(f"  {at} {names.get(who[0], '家里人')}找你私下聊了，她起的话头：{subject}")
            else:
                talks.append(f"  {at} 和{others}私下聊了：{subject}")
    if talks:
        out.append("和人私下聊的：")
        out += talks[-TALKS:]
    # The chat: how much she said, and the last few lines of hers.
    said = db.all(
        "SELECT at, text FROM messages WHERE speaker = ? AND at >= ? AND at <= ? ORDER BY at", (mid, start, now)
    )
    if said:
        out.append(f"今天你在家里的群聊说了 {len(said)} 句，后面几句是：")
        out += [f"  {_clock(db, m['at'])} {' '.join((m['text'] or '').split())[:50]}" for m in said[-SAID_LINES:]]
    # What the others did that had to do with her, and how things felt, both as she remembers them.
    memories = db.all(
        "SELECT text, felt FROM memories WHERE member = ? AND layer = 'experience' AND status = 'active' "
        "AND created >= ? AND created <= ? ORDER BY id",
        (mid, start, now),
    )
    theirs = [m["text"][:60] for m in memories if any(m["text"].startswith(n) for i, n in names.items() if i != mid)]
    if theirs:
        out.append("别人做的、和你有关的：")
        out += [f"  {line}" for line in theirs[-5:]]
    felt = [f"  {m['text'][:44]}（当时觉得：{m['felt']}）" for m in memories if m["felt"]]
    if felt:
        out.append("你当时记下的感受：")
        out += felt[-FELT_LINES:]
    return "\n".join(out)


def things_done(db: Database, member_id: str, now: float) -> int:
    row = db.one(
        "SELECT count(*) AS n FROM activities WHERE member = ? AND at >= ? AND status IN ('done', 'rest')",
        (member_id, day_start(db, now)),
    )
    return row["n"]


def due(db: Database, member: dict, now: float) -> dict | None:
    """In the evening, a day she has not written about, with enough in it to write: what her plain turn becomes.
    One try an evening: an evening she sat down and wrote nothing is not asked again."""
    if homeclock.world_at(db, now).hour < EVENING:
        return None
    mid = member["id"]
    if today(db, mid, now) or things_done(db, mid, now) < NEEDS:
        return None
    tried = db.one(
        "SELECT 1 FROM activities WHERE member = ? AND trigger = ? AND at >= ?",
        (mid, TRIGGER, day_start(db, now)),
    )
    return None if tried else {"word": KIND, "trigger": TRIGGER}

"""She changes her own card (lively.md, 13). What the owner wrote is where she started, not what she has to stay: what
she has seen and gone through may have made her someone a little different. Every change keeps what it said before, and
the owner can put any of them back.

Not her name and not how she looks: others call her by the one, and the other has to match the model in the house.

Looking back (lively.md, 62). 「改改关于你自己的描述」 stood among the things she could choose for seventeen days,
2,696 things done by four of them, and was not chosen once: every card still said, word for word, what the owner
had written. It asked 「觉得自己和写的不一样了」 of someone who is told at every turn that what is written is who she
is, and nothing ever put how she had really been beside it. So now and then, when she has lived enough since the
last time, one of her plain turns goes to it: her card, each part with whose words it is, and next to it what the
home has recorded of her lately: what she did and how often, lines she really said, how things felt, what she wrote.
She says what is no longer her, in her own words, or that it still is. Choosing it herself asks the same question.

What she is underneath changes slowly (lively.md, 63). The first evening of it, one of them wrote into how she
talks 「没看清就说没看清，猜的留着余地，发现自己说乱了就改口」: two days of everybody squinting at one photo on a
wall, taken for her temper. What she likes and how she sees the others may change there and then. Who she is, how
she talks and the lines that show it are written down and held: they land only if, at a later look and beside
another stretch of how she has really been, she still says so. What she no longer says is let go.
"""

from __future__ import annotations

import contextlib
import json
import time
from collections import Counter

from . import members, views
from .db import Database
from .house_now import ago

FIELDS = ("tagline", "persona", "style", "relationships", "interests", "examples")
SLOW = ("persona", "style", "examples")  # what she is underneath: a change is held before it lands
HELD = "selves_held"  # in the home table: what each of them wants to change and is holding
WHY_LEN = 200
SHOWN = 12
DAY = 86400
WORD = "lookback"  # the scheduler's word for the turn (life.do); recorded as a 'self'
TRIGGER = "隔了一阵，回头看看自己"  # what made it her turn, as the page shows it
LEAD = "隔了一阵了，停下来回头看看自己。"
EVERY = 3 * DAY  # between two looks back, at least
HOLD = 2 * DAY  # a change to what she is underneath is held this long at least before she can settle it
LIVED = 40  # ...and this many things done since: days the home stood still are not days she lived
AGAIN = 6 * 3600  # seconds before a look back that came to nothing (no answer) is tried again
OVER = 14 * DAY  # how far back the record goes, at most
KINDS = 6  # kinds of thing done said one a line; the rest in one line after
SAID_LINES = 8  # of her own lines in the chat, picked evenly over the stretch: its last days are one thread
FELT_LINES = 6  # likewise
LOOKED_AT = 3000  # rows of either read to pick from, at most
DIARY_LINES = 3
LINE = 60  # characters of one line of hers
NOT_DOING = ("", "tool", "self", "stopped")  # the home's bookkeeping, and this itself
# What she did, in a few words; a plugin's own are called what the plugin calls them.
DID = {
    "stay": "待着",
    "rest": "歇着",
    "use": "用平板和工具看外面的东西",
    "read": "读阅读清单上的文章",
    "share": "在群里起话头",
    "chat": "找人私下聊",
    "desk": "去桌面上找主人说话",
    "note": "坐下来写东西",
    "look": "在家里转转、看看",
    "home": "动自己屋里的布置",
    "propose": "商量着动共用的地方",
    "fetch": "去储物间搬东西",
    "wish": "跟家里要东西",
    "report": "报修",
}

ASK = """\
{lead}下面先是写着的你，再是这阵子家里记下的你，摆在一起看看。
[写着的你]（一开始是{owner}替你写的，只是个起点，不是定死的；标了「你自己改的」的是你后来写的）
{card}
[/写着的你]
[这阵子的你]（{span}家里记下的真事，不是谁对你的评价）
{lately}
[/这阵子的你]
{held}{views}写着的哪一句已经不像你了？这阵子的你，有哪一点是上面没写的？
只改你真觉得变了的那几项；都还像你，就让 changes 为空，不用为了改而改。
改的时候用你自己的话，写你现在是什么样，可以写长写短，也可以写空，不用照着原来的句式。
一两回的事不算变了；只是这阵子碰上的情况（比如外面连不上、家里新添了东西），也不是你变了，不用写进去。
写的是你自己，别人怎么样不归你写。名字和外形不在这儿改。
每一项写改完的完整内容。能改的：tagline 一句话介绍，persona 身份和性格，style 说话风格，relationships 你怎么看家里的人，
interests 你感兴趣的东西，examples 你平时说话的样子（一行一句）。
persona、style、examples 是你的底色，变得慢：这回写的先放着，不马上改；过几天再回头看，你还这么觉得，才真的改。
其余几项当场就改。
{keep}只输出一个 JSON 对象：
{{"changes": {{"interests": "改完的完整内容"}}, "keep": [], "views_off": [], "why": "为什么这样改（一句话）"}}"""
KEEP = (
    "上面放着的那几项，对着这阵子的你再看一眼：还这么觉得，把它的名字写进 keep（比如 [\"style\"]），就照放着的那样改；"
    "想法变了，在 changes 里重新写（重新放着）；不提它，就当算了。\n"
)


# Her views beside it (views.py, lively.md 69): what she has said she thinks, to keep or let go.
VIEWS = (
    "[你说过的看法]（你自己在群里、私聊里、读完东西时说的；说过不止一回的是你的看法）\n{lines}\n[/你说过的看法]\n"
    "哪条已经不是你的看法了，把编号写进 views_off（比如 [3]）；还这么想就不用管。\n"
)


class NoChange(ValueError):
    """Why nothing was changed; the message goes in the record."""


class Same(NoChange):
    """She looked and left it as it is."""


# ---- when she looks back ----


def last(db: Database, member_id: str) -> float:
    """When she last looked at her card, by herself or because it came to her; 0: never."""
    row = db.one(
        "SELECT max(at) AS at FROM activities WHERE member = ? AND action = 'self' AND status = 'done'", (member_id,)
    )
    return float(row["at"] or 0)


def lived(db: Database, member_id: str, since: float) -> int:
    """How many things she has done since then."""
    marks = ",".join("?" * len(NOT_DOING))
    row = db.one(
        f"SELECT count(*) AS n FROM activities WHERE member = ? AND at > ? AND status IN ('done', 'rest') "
        f"AND action NOT IN ({marks})",
        (member_id, since, *NOT_DOING),
    )
    return row["n"]


def due(db: Database, member: dict, now: float) -> dict | None:
    """What her plain turn becomes when it has been a while and she has lived enough since, or None."""
    mid = member["id"]
    since = last(db, mid)
    if now - since < EVERY:
        return None
    tried = db.one("SELECT max(at) AS at FROM activities WHERE member = ? AND trigger = ?", (mid, TRIGGER))
    if tried["at"] and now - tried["at"] < AGAIN:
        return None  # one that got no answer: not asked again at once
    return {"word": WORD, "trigger": TRIGGER} if lived(db, mid, since) >= LIVED else None


# ---- what is put in front of her ----


def whose(db: Database, member: dict) -> dict[str, dict]:
    """The parts of her card that are in her own words now: by field, the change that made them so."""
    out = {}
    for field in FIELDS:
        row = db.one(
            "SELECT at, why FROM card_changes WHERE member = ? AND field = ? AND undone = 0 AND after = ? "
            "ORDER BY id DESC LIMIT 1",
            (member["id"], field, member[field] or ""),
        )
        if row:
            out[field] = row
    return out


def _line(text, most: int = LINE) -> str:
    return " ".join(str(text or "").split())[:most]


def _spread(rows: list, most: int) -> list:
    """At most this many of them, evenly from the first to the last."""
    if len(rows) <= most:
        return rows
    return [rows[round(i * (len(rows) - 1) / (most - 1))] for i in range(most)]


def record(db: Database, member: dict, since: float, now: float, labels: dict[str, str] | None = None) -> list[str]:
    """How she has been since then, as the home recorded it: what she did and how often, lines of hers from the
    chat, how things felt, what she wrote in her diary. Nothing made up for her; [] when nothing was recorded."""
    mid = member["id"]
    called = {**DID, **(labels or {})}
    out = []
    rows = db.all(
        "SELECT action, summary FROM activities WHERE member = ? AND at > ? AND at <= ? AND status IN ('done', 'rest')",
        (mid, since, now),
    )
    did = Counter(r["action"] for r in rows if r["action"] not in NOT_DOING)
    if did:
        out.append("你做过的（多的在前）：")
        ordered = did.most_common()
        for action, n in ordered[:KINDS]:
            often = ""
            if action == "stay":  # what she stays at says more than that she stayed
                how = Counter(_line(r["summary"], 18) for r in rows if r["action"] == "stay" and r["summary"])
                often = "、".join(text for text, _ in how.most_common(3))
            out.append(f"  {called.get(action, action)} {n} 回" + (f"（常是：{often}）" if often else ""))
        if ordered[KINDS:]:
            out.append("  还有：" + "、".join(f"{called.get(a, a)} {n} 回" for a, n in ordered[KINDS:]))
    said = db.all(
        "SELECT text FROM messages WHERE speaker = ? AND at > ? AND at <= ? ORDER BY id DESC LIMIT ?",
        (mid, since, now, LOOKED_AT),
    )
    said = [m for m in reversed(said) if len(_line(m["text"])) >= 4 and not m["text"].lstrip().startswith("[")]
    if said:
        out.append(f"你在家里的群聊说了 {len(said)} 句，隔着挑几句原话：")
        out += [f"  {_line(m['text'])}" for m in _spread(said, SAID_LINES)]
    felt = db.all(
        "SELECT text, felt FROM memories WHERE member = ? AND layer = 'experience' AND status = 'active' "
        "AND felt != '' AND created > ? AND created <= ? ORDER BY id DESC LIMIT ?",
        (mid, since, now, LOOKED_AT),
    )
    if felt:
        out.append("你当时记下的感受（也是隔着挑的）：")
        out += [
            f"  {_line(m['text'], 44)}（当时觉得：{_line(m['felt'], 30)}）"
            for m in _spread(list(reversed(felt)), FELT_LINES)
        ]
    wrote = db.all(
        "SELECT title, text FROM notes WHERE member = ? AND kind = 'diary' AND at > ? AND at <= ? "
        "ORDER BY id DESC LIMIT ?",
        (mid, since, now, DIARY_LINES),
    )
    if wrote:
        out.append("你日记里写过：")
        out += [f"  {n['title']}：{_line(n['text'], 80)}" for n in reversed(wrote)]
    return out


def question(
    db: Database,
    member: dict,
    now: float,
    *,
    owner_name: str,
    into: list[str] | None = None,
    labels: dict[str, str] | None = None,
    lead: str = "",
) -> str:
    """What she is asked: her card, each part with whose words it is, beside how she has really been lately.
    ``into``: what she has come to like, as she is told it (tastes.words). ``labels``: what plugins call their
    activities. ``lead``: said first when the look back came to her."""
    hers = whose(db, member)
    card = []
    for field in FIELDS:
        change = hers.get(field)
        by = f"你自己改的，{ago(now - change['at'])}" if change else f"{owner_name}写的，你没改过"
        card.append(f"[{field}] {members.LABELS[field]}（{by}）：{member[field] or '（空的）'}")
    waiting, lines = held(db, member["id"]), []
    for field in SLOW:
        if field in waiting:
            h = waiting[field]
            ripe = now - h["at"] >= HOLD
            when = f"{ago(now - h['at'])}想改成这样" + ("" if ripe else "，才放了不久，这回先不定")
            said = f"，当时说：{h['why']}" if h.get("why") else ""
            lines.append(f"[{field}] {members.LABELS[field]}（{when}{said}）：{h['text'] or '（空的）'}")
    can_keep = any(now - h["at"] >= HOLD for h in waiting.values())
    since = max(last(db, member["id"]), now - OVER)
    days = max(1, round((now - since) / DAY))
    lately = [*record(db, member, since, now, labels), *(into or [])]
    return ASK.format(
        lead=f"{lead}\n" if lead else "",
        owner=owner_name,
        card="\n".join(card),
        span=f"最近 {days} 天" if days > 1 else "最近这一天",
        lately="\n".join(lately) or "（这阵子家里还没记下你的什么事）",
        held="[你之前想改、还放着的]\n" + "\n".join(lines) + "\n[/你之前想改、还放着的]\n" if lines else "",
        keep=KEEP if can_keep else "",
        views=VIEWS.format(lines="\n".join(mine)) if (mine := views.looking_back(db, member["id"])) else "",
    )


# ---- what she changes ----


def change(db: Database, member: dict, changes, why: str, now: float | None = None) -> list[str]:
    """Her changes, each kept with what it said before. Returns what changed, in words."""
    if not isinstance(changes, dict):
        raise NoChange("没说要改什么")
    now = time.time() if now is None else now
    done = []
    for field in FIELDS:
        if field not in changes:
            continue
        after = str(changes[field] or "").strip()
        if after == member[field]:
            continue
        if len(after) > members.TEXT[field]:
            raise NoChange(f"「{members.LABELS[field]}」写得太长了（最多 {members.TEXT[field]} 个字）")
        db.execute(
            "INSERT INTO card_changes (at, member, field, before, after, why) VALUES (?, ?, ?, ?, ?, ?)",
            (now, member["id"], field, member[field], after, why[:WHY_LEN]),
        )
        db.execute(f"UPDATE members SET {field} = ? WHERE id = ?", (after, member["id"]))  # a name from FIELDS
        done.append(members.LABELS[field])
    if not done:
        raise Same("看了看，没什么要改的")
    return done


def held(db: Database, member_id: str) -> dict[str, dict]:
    """What she wants to change of what she is underneath and is holding: {field: {"text", "why", "at"}}."""
    row = db.one("SELECT value FROM home WHERE key = ?", (HELD,))
    try:
        found = json.loads(row["value"]) if row else {}
    except ValueError:
        return {}
    mine = found.get(member_id) if isinstance(found, dict) else None
    return {f: h for f, h in mine.items() if f in SLOW and isinstance(h, dict)} if isinstance(mine, dict) else {}


def _hold(db: Database, member_id: str, waiting: dict[str, dict]) -> None:
    row = db.one("SELECT value FROM home WHERE key = ?", (HELD,))
    try:
        found = json.loads(row["value"]) if row else {}
    except ValueError:
        found = {}
    found = found if isinstance(found, dict) else {}
    found[member_id] = waiting
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (HELD, json.dumps(found, ensure_ascii=False)),
    )


def settle(db: Database, member: dict, changes, keep, why: str, now: float | None = None) -> dict:
    """What comes of a look at her card. What may change there and then does (``change``). A change to what she
    is underneath is held; one held long enough lands when she keeps it (``keep``, or the same words written
    again), is replaced when she writes it anew, and is let go when she says nothing of it. Returns
    {"done": what changed, "held": what is newly held}, both in words; raises Same when neither."""
    now = time.time() if now is None else now
    keep = [str(f) for f in keep] if isinstance(keep, list) else []
    if not isinstance(changes, dict):
        if not keep:
            raise NoChange("没说要改什么")
        changes = {}
    waiting = held(db, member["id"])
    ripe = {f for f, h in waiting.items() if now - h["at"] >= HOLD}
    fresh, land = {}, {f for f in keep if f in ripe}
    for field in SLOW:
        if field not in changes:
            continue
        after = str(changes[field] or "").strip()
        if len(after) > members.TEXT[field]:
            raise NoChange(f"「{members.LABELS[field]}」写得太长了（最多 {members.TEXT[field]} 个字）")
        if field in ripe and after == waiting[field]["text"]:
            land.add(field)  # written out again word for word: the same as keeping it
        elif after != member[field]:
            land.discard(field)
            fresh[field] = {"text": after, "why": why[:WHY_LEN], "at": now}
    done = []
    quick = {f: v for f, v in changes.items() if f in FIELDS and f not in SLOW}
    if quick:
        with contextlib.suppress(Same):
            done += change(db, member, quick, why, now)
    for field in SLOW:
        if field in land:
            h = waiting[field]
            days = max(1, round((now - h["at"]) / DAY))
            then = f"放了 {days} 天，回头看还这么觉得。" + (f"当时说：{h['why']}" if h.get("why") else "")
            with contextlib.suppress(Same):
                done += change(db, member, {field: h["text"]}, then, now)
    # What is too new to settle stays; what could have been kept and was not is let go.
    _hold(db, member["id"], {**{f: h for f, h in waiting.items() if f not in ripe}, **fresh})
    if not done and not fresh:
        raise Same("看了看，没什么要改的")
    return {"done": done, "held": [members.LABELS[f] for f in SLOW if f in fresh]}


def changes(db: Database, member_id: str) -> list[dict]:
    """For the family page, latest first."""
    rows = db.all("SELECT * FROM card_changes WHERE member = ? ORDER BY id DESC LIMIT ?", (member_id, SHOWN))
    return [{**row, "label": members.LABELS[row["field"]]} for row in rows]


def put_back(db: Database, change_id: int, now: float | None = None) -> None:
    """The owner puts one back. Only the latest word on that field: an older one would undo what she wrote since."""
    row = db.one("SELECT * FROM card_changes WHERE id = ?", (change_id,))
    if row is None or row["undone"]:
        raise ValueError("这一条已经改回去了")
    current = members.get(db, row["member"])
    if current is None or current[row["field"]] != row["after"]:
        raise ValueError("她后来又改过这一项，要先改回后面那条")
    db.execute(f"UPDATE members SET {row['field']} = ? WHERE id = ?", (row["before"], row["member"]))
    db.execute("UPDATE card_changes SET undone = ? WHERE id = ?", (time.time() if now is None else now, change_id))

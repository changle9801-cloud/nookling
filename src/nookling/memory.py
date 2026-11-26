"""What the family remembers (n3-memory.md): one store, in layers and scopes, each memory with its source.

    experience  something that happened ("talked with the owner about where to go this weekend")
    knowledge   something lasting ("the owner works on back-end services")
    thread      something not finished yet ("ask how the owner's interview went, on Thursday")

A memory is hers (scope private) or the whole family's (heard in the family chat). It is kept by member id,
not by model: change her model and she remembers all the same. When she speaks or decides what to do, the
memories that touch on what is going on are picked (words in common, how recent, how important; what the
owner pinned always), up to a length, and put in front of her with when and where each came from.
"""

from __future__ import annotations

import json
import math
import re
import time
from datetime import timedelta

from . import engines, homeclock, reach
from .db import Database

LAYERS = ("experience", "knowledge", "thread")
SCOPES = ("private", "family", "public")
STATUSES = ("active", "stale", "merged", "closed")
LAYER_WORDS = {"experience": "经历", "knowledge": "认知", "thread": "没聊完的"}
TEXT_MAX = 300
RECALL_CHARS = 1200
FILL = 3  # with little that matches, the most recent lasting things about the owner come along anyway
# (lively.md, 126) What she is answering counts more than the rest of what is going on: so much more for each of its
# words. And of memories that are much the same thing (feeding the cat, every day), only so many come to mind, so
# that one thing she does every day does not take the room of everything else.
FOCUS = 2
ALIKE = 0.25  # this share of their topic words in common: the same kind of thing
ALIKE_MOST = 2  # of one kind, this many at most
TAG = re.compile(r"[\[【]\s*记住\s*[:：]\s*([^\]】\n]{1,300})[\]】]")
FOLLOW = re.compile(r"[\[【]\s*跟进\s*[:：]\s*([^\]】\n|｜]{1,40})[|｜]\s*([^\]】\n]{1,300})[\]】]")
THREAD_DAYS = 14  # an open thread nobody took up this long after it was due is closed
SNOOZE = 86400  # reminded of a thread and put it off: it comes back to her this much later
# Two-character pieces that say nothing about what a memory is about.
STOP_WORDS = """
主人 我们 你们 他们 她们 什么 怎么 一个 这个 那个 今天 现在 还是 就是 没有 可以 知道 觉得 因为 所以 然后 不是
一下 自己 时候 这样 那样 已经 还有 应该 真的 有点 一点 东西 事情 感觉 好像 可能 一起 大家 而且 但是 不过 如果
或者 虽然 这么 那么 怎样 哪里 为什么 的话 一直 记得 想想 一些 来着 吗吗 了吗 的了 了的 是的 好的 啊啊
有没有 是不是 会不会 能不能 要不要
"""
STOP = set(STOP_WORDS.split())
# Remove these spans before forming Chinese bigrams, so e.g. "在首页" doesn't match on "在首" either.
BROWSING_WORDS = {"首页", "点开", "打开", "刷到", "翻到", "随便"}
clock = time.time


class BadMemory(ValueError):
    pass


# ---- keeping ----


FELT_MAX = 12  # characters of how it felt: a word or half a sentence of her own
# Said when there is nothing to say: no feeling is kept for these. A fixed list of feelings ends up as one of them
# every time (还行 in three of four where she picks from four; 好奇 in eleven of the old home's thirteen diaries).
NO_FEELING = (
    "无", "没", "没有", "没什么", "没感觉", "没啥", "一般", "还行", "还好", "正常", "说不上", "不知道", "普通",
)  # fmt: skip
_FELT_END = re.compile(r"[，。；！？!?,.;、\n]")


def feeling(said) -> str:
    """How it felt, as she put it, cut to a few characters: the first clause of what she wrote. '' when she wrote
    nothing, or only that there was nothing."""
    said = " ".join(str(said or "").split()).strip("「」“”\"'（）() ")
    first = _FELT_END.split(said, 1)[0].strip()[:FELT_MAX]
    return "" if first in NO_FEELING or first.startswith(("没什么", "没有感觉", "没感觉")) else first


def add(
    db: Database,
    member: str,
    layer: str,
    text: str,
    *,
    felt: str = "",
    scope: str = "private",
    source: str = "",
    quote: str = "",
    about: str = "",
    importance: int = 2,
    pinned: bool = False,
    topic: str = "",
    stance: int = 0,
    due: float | None = None,
    now: float | None = None,
) -> dict:
    """Keep a memory. The same words, already remembered the same way, are not kept twice. ``importance``: how much
    it weighs when it touches on what is going on. ``pinned``: comes to mind every time; only ever the owner's word.
    ``felt``: how it felt, in her own word, when she said so herself (never guessed for her)."""
    felt = feeling(felt)
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if not text:
        raise BadMemory("记忆不能是空的")
    if layer not in LAYERS or scope not in SCOPES:
        raise BadMemory("记忆的层或范围不对")
    same = db.one(
        "SELECT * FROM memories WHERE member = ? AND layer = ? AND scope = ? AND text = ? AND status = 'active'",
        (member, layer, scope, text),
    )
    if same:
        if felt and not same.get("felt"):
            db.execute("UPDATE memories SET felt = ? WHERE id = ?", (felt, same["id"]))
            return get(db, same["id"])
        return same
    now = clock() if now is None else now
    # Seeing something out there she can't have seen: set aside, where the owner can still find it (reach.py).
    status = "stale" if layer == "experience" and reach.unfounded(db, member, text, source, now) else "active"
    mid = db.execute(
        "INSERT INTO memories (member, layer, scope, text, about, topic, stance, source, quote, importance, pinned, "
        "due, created, updated, status, felt) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            member,
            layer,
            scope,
            text,
            about,
            topic[:60],
            stance,
            source,
            quote[:300],
            max(1, min(3, int(importance))),
            int(bool(pinned)),
            due,
            now,
            now,
            status,
            felt,
        ),
    ).lastrowid
    return get(db, mid)


def get(db: Database, mid: int) -> dict | None:
    return db.one("SELECT * FROM memories WHERE id = ?", (mid,))


def change(db: Database, mid: int, body: dict) -> dict:
    """The owner corrects a memory: its words, scope, importance, whether it is pinned, status."""
    row = get(db, mid)
    if row is None:
        raise BadMemory("没有这条记忆")
    fields = {}
    if "text" in body:
        text = " ".join(str(body["text"] or "").split())[:TEXT_MAX]
        if not text:
            raise BadMemory("记忆不能是空的")
        fields["text"] = text
    if "scope" in body:
        if body["scope"] not in SCOPES:
            raise BadMemory("范围只有她自己的、全家的")
        fields["scope"] = body["scope"]
    if "importance" in body:
        fields["importance"] = max(1, min(3, int(body["importance"])))
    if "pinned" in body:
        fields["pinned"] = int(bool(body["pinned"]))
    if "status" in body:
        if body["status"] not in STATUSES:
            raise BadMemory("状态不对")
        fields["status"] = body["status"]
    if "layer" in body:
        if body["layer"] not in LAYERS:
            raise BadMemory("层不对")
        fields["layer"] = body["layer"]
    if "faded" in body:  # the owner makes it clear again (as if it had just come to mind), or lets it fade
        fields["faded"] = clock() if body["faded"] else None
        if not body["faded"]:
            fields["used"] = clock()
    if fields:
        fields["updated"] = clock()
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        db.execute(f"UPDATE memories SET {sets} WHERE id = :id", {**fields, "id": mid})
    return get(db, mid)


def merge(db: Database, old: int, new: int) -> None:
    """``old`` is said again (or said differently) by ``new``: set aside, pointing to it. How it felt goes with it,
    when the new one says nothing of that: the bare line of a talk is said better later by someone tidying up, who
    was not there to feel anything."""
    db.execute(
        "UPDATE memories SET felt = (SELECT felt FROM memories WHERE id = ?) WHERE id = ? AND felt = '' "
        "AND member = (SELECT member FROM memories WHERE id = ?)",
        (old, new, old),
    )
    db.execute(
        "UPDATE memories SET status = 'merged', replaced_by = ?, updated = ? WHERE id = ? AND status = 'active'",
        (new, clock(), old),
    )


def remove(db: Database, mid: int) -> None:
    db.execute("DELETE FROM memories WHERE id = ?", (mid,))


def _chosen(member: str | None, layer: str, scope: str, status: str) -> tuple[str, list]:
    """The 记忆 page's choices as a WHERE: one member's (her own and the family's), or the family's."""
    sql, args = "1", []
    if member == "family":
        sql += " AND scope = 'family'"
    elif member:
        sql += " AND (member = ? OR scope = 'family')"
        args.append(member)
    for col, value in (("layer", layer), ("scope", scope), ("status", status)):
        if value:
            sql += f" AND {col} = ?"
            args.append(value)
    return sql, args


def listing(
    db: Database,
    *,
    member: str | None = None,
    layer: str = "",
    scope: str = "",
    status: str = "",
    felt: bool = False,
    faded: bool = False,
    limit: int = 300,
) -> list[dict]:
    """For the 记忆 page: one member's (her own and the family's), or the family's, newest first. ``felt``: only
    those she said a feeling about; ``faded``: only those that have faded. Chosen here and not on the page: what
    carries either is mostly old, and the page is only handed the newest ``limit``."""
    sql, args = _chosen(member, layer, scope, status)
    sql += " AND felt != ''" if felt else ""
    sql += " AND faded IS NOT NULL" if faded else ""
    return db.all(f"SELECT * FROM memories WHERE {sql} ORDER BY id DESC LIMIT ?", (*args, limit))


def marked(db: Database, *, member: str | None = None, layer: str = "", scope: str = "", status: str = "") -> dict:
    """How many of what the page chose carry a feeling, and how many have faded: of all of them, not of the
    newest few it is handed."""
    sql, args = _chosen(member, layer, scope, status)
    row = db.one(
        f"SELECT coalesce(sum(felt != ''), 0) AS felt, coalesce(sum(faded IS NOT NULL), 0) AS faded, count(*) AS n "
        f"FROM memories WHERE {sql}",
        tuple(args),
    )
    return {"felt": row["felt"], "faded": row["faded"], "all": row["n"]}


# ---- the [记住:…] a member writes in a reply ----


def take_tags(text: str) -> tuple[str, list[str]]:
    """A reply without its [记住:…] parts, and what they said to remember."""
    found = [" ".join(m.split()) for m in TAG.findall(text or "")]
    return TAG.sub("", text or "").strip(), [f for f in found if f]


def take_follow_ups(text: str) -> tuple[str, list[tuple[str, str]]]:
    """A reply without its [跟进:什么时候|要问的事] parts, and those (when, what) pairs."""
    found = [(w.strip(), " ".join(t.split())) for w, t in FOLLOW.findall(text or "")]
    return FOLLOW.sub("", text or "").strip(), [f for f in found if f[1]]


# ---- open threads: when to take them up, and closing them ----

WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
NUMBERS = "一二三四五六七八九十"


def _count(word: str) -> int:
    return int(word) if word.isdigit() else 2 if word == "两" else NUMBERS.index(word) + 1


def when(db: Database, words: str, now: float | None = None) -> float:
    """When ``words`` ("后天", "下周三 15:00", "2026-11-03", "11月3日晚上", "3天后"…) means, in the home's
    time. Without an hour: ten in the morning (eight for 晚上). Anything unclear: tomorrow."""
    now = clock() if now is None else now
    here = homeclock.world_at(db, now)
    start = here.replace(hour=0, minute=0, second=0, microsecond=0)
    w = (words or "").strip()
    date = None
    if m := re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", w):
        ymd = int(m[1]), int(m[2]), int(m[3])
    elif m := re.search(r"(\d{1,2})[-/月.](\d{1,2})日?", w):
        ymd = here.year, int(m[1]), int(m[2])
    else:
        ymd = None
    if ymd:
        try:
            date = start.replace(year=ymd[0], month=ymd[1], day=ymd[2])
        except ValueError:
            date = None
        if date is not None and date < start and not re.search(r"\d{4}", w):
            date = date.replace(year=here.year + 1)  # "1月3日" said in December
    if date is None:
        if m := re.search(r"(\d+|[一二两三四五六七八九十])\s*(天|周|个?星期|个月)[以之]?后", w):
            offset = _count(m[1]) * (1 if m[2] == "天" else 30 if m[2] == "个月" else 7)
        elif m := re.search(r"(下下|下|这|本)?个?(?:周|星期|礼拜)([一二三四五六日天])", w):
            target = WEEKDAY[m[2]]
            if m[1] == "下下":
                offset = 14 - here.weekday() + target
            elif m[1] == "下":
                offset = 7 - here.weekday() + target
            else:
                offset = (target - here.weekday()) % 7
        elif "大后天" in w:
            offset = 3
        elif "后天" in w:
            offset = 2
        elif "今" in w:
            offset = 0
        elif "下周" in w or "下星期" in w:
            offset = 7 - here.weekday()
        elif "下个月" in w or "下月" in w:
            offset = 30
        else:  # 明天, or anything unclear
            offset = 1
        date = start + timedelta(days=offset)
    hour, minute = (20, 0) if re.search(r"晚上|今晚|明晚|夜里", w) else (10, 0)
    rest = re.sub(r"\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}|\d{1,2}[-/月.]\d{1,2}日?|\d+\s*(?:天|周|个?星期|个月)", "", w)
    if m := re.search(r"(\d{1,2})[:：点](\d{2})?", rest):
        hour, minute = min(23, int(m[1])), min(59, int(m[2] or 0))
        if hour < 12 and re.search(r"下午|晚上|今晚|明晚", w):
            hour += 12
    due = date.replace(hour=hour, minute=minute).timestamp() - homeclock.offset(db)
    return due if due > now else now + 3600


def due_threads(db: Database, member_id: str, now: float | None = None) -> list[dict]:
    """Her open threads whose time has come, the earliest first; not those she thought of in the last day."""
    now = clock() if now is None else now
    return db.all(
        "SELECT * FROM memories WHERE member = ? AND layer = 'thread' AND status = 'active' AND due IS NOT NULL "
        "AND due <= ? AND (used IS NULL OR used <= ?) ORDER BY due",
        (member_id, now, now - SNOOZE),
    )


def due_thread(db: Database, member_id: str, now: float | None = None) -> dict | None:
    """The earliest of them."""
    return next(iter(due_threads(db, member_id, now)), None)


def open_threads(db: Database, limit: int = 20) -> list[dict]:
    return db.all(
        "SELECT * FROM memories WHERE layer = 'thread' AND status = 'active' ORDER BY id DESC LIMIT ?", (limit,)
    )


def reminded(db: Database, mid: int, now: float) -> None:
    """She was reminded of it: if she puts it off, it comes back a day later (its due day stays, for expiring)."""
    db.execute("UPDATE memories SET used = ?, uses = uses + 1 WHERE id = ?", (now, mid))


def close(db: Database, mid: int) -> None:
    db.execute(
        "UPDATE memories SET status = 'closed', updated = ? WHERE id = ? AND layer = 'thread' AND status = 'active'",
        (clock(), mid),
    )


# ---- fading (lively.md, 28) ----

KEEP = 7 * 86400  # an experience that was nothing much stays clear this long
KEEP_LONG = 30 * 86400  # ...this long when she said how it felt, the owner is in it, or it is the family's
IDLE = 3 * 86400  # and it only fades once it has not come to mind for this long
SQUARELY = 3  # topic words a faded one must share with what is going on to come back (anything else: one)


def fade(db: Database, now: float | None = None) -> int:
    """Experiences that were nothing much, old enough and not come to mind lately, fade: marked, not deleted and
    not reworded. Never what she knows, what is still open, what the owner pinned or wrote, what she found out or
    learned (importance 3, skills). No model: nobody chooses what she forgets. Returns how many."""
    now = clock() if now is None else now
    return db.execute(
        "UPDATE memories SET faded = :now WHERE status = 'active' AND layer = 'experience' AND faded IS NULL "
        "AND pinned = 0 AND importance < 3 AND stance = 0 AND source != 'owner' AND source NOT LIKE 'skill:%' "
        "AND coalesce(used, 0) < :idle "
        "AND created < CASE WHEN felt != '' OR scope = 'family' OR instr(text, '主人') > 0 "
        "OR coalesce(instr(text, (SELECT name FROM owner LIMIT 1)), 0) > 0 THEN :long ELSE :short END",
        {"now": now, "idle": now - IDLE, "long": now - KEEP_LONG, "short": now - KEEP},
    ).rowcount


def expire(db: Database, now: float | None = None) -> int:
    """Open threads nobody took up for two weeks after they were due are closed. Returns how many."""
    now = clock() if now is None else now
    return db.execute(
        "UPDATE memories SET status = 'closed', updated = ? WHERE layer = 'thread' AND status = 'active' "
        "AND coalesce(due, created) < ?",
        (now, now - THREAD_DAYS * 86400),
    ).rowcount


# ---- what the owner likes to talk about (n3-memory.md, 5) ----


def _interest_text(stance: int, topic: str, quote: str) -> str:
    verb = "爱聊" if stance > 0 else "不想多聊"
    return f"主人{verb}：{topic}" if topic else f"主人{verb}这类话：「{quote[:60]}」"


def interest(db: Database, *, stance: int, topic: str, quote: str, source: str, now: float | None = None) -> dict:
    """多聊这个 / 少聊这个 on a message (or found while tidying): the topic, and the words it was about.
    The same message marked again changes the mark instead of adding another."""
    stance = 1 if stance > 0 else -1
    topic = " ".join(str(topic or "").split())[:40]
    quote = " ".join(str(quote or "").split())[:300]
    text = _interest_text(stance, topic, quote)
    same = db.one("SELECT * FROM memories WHERE source = ? AND stance != 0 AND status = 'active'", (source,))
    if same:
        db.execute(
            "UPDATE memories SET text = ?, topic = ?, stance = ?, updated = ? WHERE id = ?",
            (text, topic, stance, clock() if now is None else now, same["id"]),
        )
        return get(db, same["id"])
    return add(
        db,
        "",
        "knowledge",
        text,
        scope="family",
        source=source,
        quote=quote,
        about="owner",
        topic=topic,
        stance=stance,
        now=now,
    )


def unmark(db: Database, source: str) -> None:
    """The owner took a mark on a message back (a reaction removed over there)."""
    db.execute("DELETE FROM memories WHERE source = ? AND stance != 0", (source,))


def rated(db: Database, message_ids: list[int]) -> dict[int, int]:
    """The marks on these chat messages: message id -> 1 (多聊) or -1 (少聊)."""
    if not message_ids:
        return {}
    sources = [f"message:{i}" for i in message_ids]
    rows = db.all(
        f"SELECT source, stance FROM memories WHERE stance != 0 AND status = 'active' "
        f"AND source IN ({','.join('?' * len(sources))})",
        tuple(sources),
    )
    return {int(r["source"].split(":", 1)[1]): r["stance"] for r in rows}


def interests(db: Database, limit: int = 12) -> dict[str, list[dict]]:
    """The owner's marks still in force, newest first: {"more": [...], "less": [...]}."""
    rows = db.all(
        "SELECT * FROM memories WHERE stance != 0 AND status = 'active' ORDER BY id DESC LIMIT ?", (limit * 2,)
    )
    return {"more": [m for m in rows if m["stance"] > 0][:limit], "less": [m for m in rows if m["stance"] < 0][:limit]}


def interest_words(db: Database) -> tuple[list[str], list[str]]:
    """The topics the owner named, as words: what they like, what they'd rather not."""

    def words(rows: list[dict]) -> list[str]:
        return [w for m in rows for w in re.split(r"[、，,；;。\s/]+", m["topic"]) if len(w) >= 2]

    marks = interests(db)
    return words(marks["more"]), words(marks["less"])


def interest_block(db: Database, owner_name: str) -> str:
    """What she knows of the owner's likes, for deciding what to bring up."""
    marks = interests(db)
    if not marks["more"] and not marks["less"]:
        return ""

    def line(m: dict) -> str:
        angle = f"（那次说的是：「{m['quote'][:60]}」）" if m["topic"] and m["quote"] else ""
        return f"- {m['topic'] or '「' + m['quote'][:60] + '」这类'}{angle}"

    lines = [
        f"[{owner_name}的喜好]（{owner_name}点过的「多聊这个 / 少聊这个」；"
        f"只关乎跟{owner_name}聊什么，不改你自己的兴趣）"
    ]
    if marks["more"]:
        lines += [f"{owner_name}爱聊的："] + [line(m) for m in marks["more"]]
    if marks["less"]:
        lines += [
            f"{owner_name}不想多聊的（你自己想可以，但别主动提起，也别拿来跟{owner_name}分享；避开就好，不用说出来你在避开）："
        ]
        lines += [line(m) for m in marks["less"]]
    lines.append(f"[/{owner_name}的喜好]")
    return "\n".join(lines)


# ---- bringing to mind ----


def terms(text: str, names=()) -> set[str]:
    """Topic words: Chinese bigrams and other words, excluding names, filler spans and particle fragments."""
    text = (text or "").casefold()
    # Strip complete filler phrases before taking bigrams: otherwise "有没有" leaves the spurious "有没".
    for name in sorted((n for n in (*names, *BROWSING_WORDS, *STOP) if n), key=lambda n: (-len(n), n)):
        text = text.replace(name.casefold(), " ")
    out = set(re.findall(r"[a-z0-9_]{3,}", text))
    for run in re.findall(r"[一-鿿]{2,}", text):
        # Particles are not topic words: "看了半天" and "慢了半拍" mustn't match on "了半".
        out.update(run[i : i + 2] for i in range(len(run) - 1) if not {"的", "了"} & set(run[i : i + 2]))
    return out - STOP


def _alike(a: set[str], b: set[str]) -> bool:
    """Much the same thing, by the topic words two memories share."""
    return bool(a and b) and len(a & b) / len(a | b) >= ALIKE


def visible(db: Database, member_id: str) -> list[dict]:
    """What she can remember: her own and the family's, still current."""
    return db.all(
        "SELECT * FROM memories WHERE status = 'active' AND (member = ? OR scope = 'family') ORDER BY id DESC",
        (member_id,),
    )


def candidates(db: Database, member_id: str) -> list[dict]:
    """What may come to her mind: what she can remember, but likes (they have their own place)."""
    return [m for m in visible(db, member_id) if not m["stance"]]


async def remember(
    db: Database,
    member_id: str,
    about: str,
    *,
    names=(),
    limit: int = RECALL_CHARS,
    now: float | None = None,
    focus: str = "",
) -> list[dict]:
    """What comes to her mind now: the recall engine the owner picked (plug-points.md, 5) is asked first, and
    may take its time (a model working out what is near in meaning); else the home's own way. ``focus``: what
    she is answering, part of ``about``, weighed more (lively.md, 126)."""
    theirs = await engines.recall(db, member_id, about, candidates(db, member_id))
    return recall(db, member_id, about, names=names, limit=limit, now=now, theirs=theirs, focus=focus)


def recall(
    db: Database,
    member_id: str,
    about: str,
    *,
    names=(),
    limit: int = RECALL_CHARS,
    now: float | None = None,
    theirs: list[dict] | None = None,
    touch: bool = True,
    rows: list[dict] | None = None,
    focus: str = "",
) -> list[dict]:
    """The memories that come to mind now: explicitly pinned memories, then relevant experiences and facts
    (``about``: the conversation, or what she is thinking of doing), newest and most important first; or
    ``theirs``, a recall engine's picks, in its order. ``touch``: count them as used (not when replaying);
    ``rows``: what she could remember (a replay: what she had then). A faded one (``fade``) does not come up on a
    passing word: only when this touches it squarely (or an engine picked it for its meaning), still carrying
    ``faded`` so it is shown as dim this once; having come to mind, it is clear again. ``focus``: what she is
    answering, whose words count ``FOCUS`` times more; and no more than ``ALIKE_MOST`` of one kind (lively.md, 126)."""
    now = clock() if now is None else now
    rows = candidates(db, member_id) if rows is None else rows
    sharp = terms(focus, names)
    want = terms(about, names) | sharp

    def score(m: dict) -> float:
        theirs_ = terms(f"{m['text']} {m['topic']}", names)
        hits = len(want & theirs_) + (FOCUS - 1) * len(sharp & theirs_)
        days = max(0.0, (now - m["created"]) / 86400)
        return hits * 2 + m["importance"] + (1.0 if days < 3 else 0.5 if days < 14 else 0.0) - math.log1p(days) * 0.1

    # "常驻" is the owner's switch, including on experiences: keep that explicit promise. Nothing else takes the room.
    always = [m for m in rows if m["pinned"]]
    always_ids = {m["id"] for m in always}
    matched = (
        [m for m in theirs if m["id"] not in always_ids]
        if theirs is not None
        else sorted(
            (
                m
                for m in rows
                if m["id"] not in always_ids
                and len(want & terms(f"{m['text']} {m['topic']}", names)) >= (SQUARELY if m.get("faded") else 1)
            ),
            key=score,
            reverse=True,
        )
    )
    picked, size, kinds = [], 0, []
    for m in always + matched:
        cost = len(m["text"]) + 20
        if size + cost > limit:
            continue
        if theirs is None and m["id"] not in always_ids:  # an engine's picks are its own; pinned ones are promised
            own = terms(f"{m['text']} {m['topic']}", names)
            if sum(_alike(own, k) for k in kinds) >= ALIKE_MOST:
                continue
            kinds.append(own)
        picked.append(m)
        size += cost
    # Only the home's own recall fills sparse matches; an engine's empty or short selection is intentional.
    if theirs is None and len(matched) < FILL:
        for m in rows:
            if len(picked) >= len(always) + len(matched) + FILL or size >= limit:
                break
            if m not in picked and m["layer"] == "knowledge" and m["about"] == "owner":
                cost = len(m["text"]) + 20
                if size + cost > limit:
                    continue
                picked.append(m)
                size += cost
    if picked and touch:
        ids = ",".join(str(m["id"]) for m in picked)
        db.execute(f"UPDATE memories SET used = ?, uses = uses + 1, faded = NULL WHERE id IN ({ids})", (now,))
    return picked


IMPORTED = {  # what of the old home a memory came from (n4-takeover.md, 3)
    "memory": "记住的事",
    "chronicle": "名场面",
    "followup": "追问",
    "diary": "日记",
    "journal": "见闻",
    "interest": "长期兴趣",
    "discovery": "发现",
}


def source_words(m: dict) -> str:
    kind, _, rest = (m["source"] or "").partition(":")
    if kind == "import":
        return f"从旧家搬来（{IMPORTED.get(rest, rest)}）"
    return {
        "message": "群聊里",
        "talk": "私聊里",
        "note": "笔记里",
        "activity": "自己做的事",
        "owner": "主人写下的",
        "tag": "你自己记下的",
        "merge": "每周整理时合并的",
    }.get(kind, "")


def block(db: Database, memories: list[dict], owner_name: str) -> str:
    """The memories as she reads them: what, when, from where."""
    if not memories:
        return ""
    lines = [
        f"[你记得的事]（括号里是什么时候、从哪知道的；和眼前的话有关才用，不用逐条提起。"
        "辨清是谁做的事，记录者的见闻不等于每位家人都亲历过。保持原来的事实，别为接上当前话题改成另一段经历。"
        "过去说过的规矩可以照着做，不用在聊天里反复宣告。"
        f"过去的一次情绪、困意或打算，不代表此刻仍然如此。「主人」就是{owner_name}）"
    ]
    if any(m.get("faded") for m in memories):
        lines[0] = lines[0][:-1] + "。标着「印象淡了」的隔了些日子，细节记不清了，说到它可以照实说记不太清）"
    names = {m["id"]: m["name"] for m in db.all("SELECT id, name FROM members")}
    for m in memories:
        day = homeclock.world_at(db, m["created"])
        where = source_words(m)
        tail = f"（{day.month}月{day.day}日{'，' + where if where else ''}"
        if who := names.get(m.get("member")):
            tail += f"，{who}记录"
        if m.get("felt"):  # in her own word at the time: it comes to mind with the thing itself
            tail += f"，当时的感觉：{m['felt']}"
        if m.get("faded"):
            tail += "，印象淡了"
        if m["layer"] == "thread" and m["due"]:
            due = homeclock.world_at(db, m["due"])
            tail += f"，说好{due.month}月{due.day}日接着说"
        tail += "）"
        lines.append(f"- {LAYER_WORDS[m['layer']]}：{m['text']}{tail}")
    lines.append("[/你记得的事]")
    return "\n".join(lines)


def export(db: Database) -> dict:
    """Everything the family has kept: memories, notes, private chats, what they did."""
    return {
        "memories": db.all("SELECT * FROM memories ORDER BY id"),
        "notes": db.all("SELECT * FROM notes ORDER BY id"),
        "talks": [
            {**t, "members": json.loads(t["members"]), "messages": json.loads(t["messages"])}
            for t in db.all("SELECT * FROM talks ORDER BY id")
        ],
        "activities": db.all("SELECT * FROM activities ORDER BY id"),
        "wishes": db.all("SELECT * FROM wishes ORDER BY id"),
        "repairs": db.all("SELECT * FROM repairs ORDER BY id"),
        "tastes": db.all("SELECT * FROM tastes ORDER BY id"),
        "skills": db.all("SELECT * FROM skills ORDER BY id"),
        "traces": db.all("SELECT * FROM traces ORDER BY id"),
        "moves": db.all("SELECT * FROM moves ORDER BY id"),
    }

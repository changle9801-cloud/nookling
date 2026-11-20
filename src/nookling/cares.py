"""What she cannot put down (lively.md, 13). A want that lasts only one answer drives nothing: here it stays. Something
she did not get to the bottom of is kept in her own words. It pulls harder the longer it is left; hard enough, and she
goes after it without waiting for her turn. Only she closes it, by finding out or by letting go.

Nothing here says how she feels. It keeps what she said she wanted to know, and how long that has been.

Two more kinds pull the same way. Something the family took up when she told them, or the room she has just
done up, she wants to show people outside: ``out``, kept until she posts it on the tablet. What she posted she
wants to go back to, to see whether anyone answered: ``back``, until someone does or it fades. Only those with
the tablet have them.

Set aside (lively.md, 64). With the outside switched off, what she wanted to look up out there could not be
gone after, and still it pulled: in four days 123 turns were begun by one of these, and 70 of them ended in
staying where she was, the same few questions eight times each. It never let up, since letting up comes of
trying, and it faded all the while: 34 went by themselves before the outside came back. So what cannot be
gone after now is set aside: it gets her no turn, the time it waits is not counted against it, and she is
told of it in one line, not as something on her mind. When the outside is back it is where it was.

Carried on with (lively.md, 102). In a week 62 came up, 48 were never gone after, and most were gone in hours:
each was a question and how hard it pulled, nothing of where she had got to, and each time it came up she chose
afresh among everything else. So one keeps where she got to, what is in the way, what next, and how it went so
far (``log``); a thing she does over days is a kind of its own (``doing``), with others in it if she likes
(``people``); and each time she takes one up she says whether she carries on, puts it off till something comes
(``paused``, with what it waits for: threads.py watches for it), or ends it with what she came to. Put off, it
does not fade while it waits, and when what it waits for comes it is the first thing on her mind.
"""

from __future__ import annotations

import json
import re
import time
from difflib import SequenceMatcher

from . import owner, reach
from .db import Database
from .house_now import ago

TEXT_LEN = 120
ANSWER_LEN = 200
MAX_OPEN = 5  # on her mind at once; a new one pushes out the weakest
KINDS = ("wonder", "out", "back", "tell", "doing")
# One thing at a time to show: the first is kept, not the latest.
MOST = {"wonder": MAX_OPEN, "out": 1, "back": 3, "tell": 3, "doing": 3}
SHOWN = 3
START = 0.3  # how much it pulls the moment it comes up, or right after she went after it...
RISE = 6 * 3600  # ...and how long it takes to pull all it can
HOLD = 86400  # at full strength for this long,
HALF = 4 * 86400  # then fading by half this often,
# (rise, hold, half) of the other kinds: an answer comes in hours, and nobody answering is no sorrow for long
TIMES = {"wonder": (RISE, HOLD, HALF), "out": (4 * 3600, 86400, 2 * 86400), "back": (3 * 3600, 43200, 86400)}
# Something to say to one of the family who was busy: she wants to say it soon, and it does not keep for days.
TIMES["tell"] = (20 * 60, 6 * 3600, 12 * 3600)
# Something she does over days: it holds longer before it fades (lively.md, 102).
TIMES["doing"] = (RISE, 2 * 86400, 4 * 86400)
WOKE_FOR = 3 * 3600  # what it waited for came: it is the first thing on her mind this long
PAUSED_FOR = 14 * 86400  # put off and never taken up again in this long: gone
LOG_KEPT = 12  # of how it went, kept
LOG_SHOWN = 2  # ...and shown her
PART_LEN = 80  # characters of where she got to, what is in the way, what next
SAID = "说上了"  # how one of those ends, when the two of them have talked
TRIED = 0.85  # and each time she went after it and did not find out
FADED = 0.15  # below this, it has gone by itself
URGE = 0.8  # this much, and she does not wait for her turn
SAME = 0.75  # how alike two of them are to be one
CLOSED_SHOWN = 5
ASIDE = "cares_aside"  # in the home table: {care id: since when} for what cannot be gone after now
# Where a wonder came up that she can go after without the outside: looking about the home, the family's talk,
# a book, her own writing. Any other source is a tool's name, or the reading list (read).
AT_HOME = ("", "look", "chat", "tell", "book", "note")
ASIDE_SHOWN = 3  # of those set aside, named to her
ASIDE_CHARS = 18  # ...by this much of each
TAG = re.compile(r"\[弄明白[:：]\s*(\d+)\s*[|｜]\s*([^\]\n]{1,300}?)\s*\]")
DULL = {"什么", "怎么", "还是", "这个", "那个", "一个", "没有", "不是", "就是", "可以", "知道", "到底", "为什", "是不"}


def _times(row: dict) -> tuple[float, float, float]:
    return TIMES.get(row.get("kind") or "wonder", TIMES["wonder"])


def _most(row: dict, now: float) -> float:
    """The most it can pull now: less for every try that came to nothing, and less as the days go by."""
    _, hold, half = _times(row)
    return TRIED ** row["tries"] * 0.5 ** (max(0.0, now - row["at"] - hold) / half)


def pull(row: dict, now: float) -> float:
    """How hard it pulls: it builds from when it came up or she last went after it. What it waited for has just
    come: all it can."""
    if row.get("woke") and now - row["woke"] < WOKE_FOR:
        return 1.0
    rise = _times(row)[0]
    return _most(row, now) * (START + (1 - START) * min(1.0, max(0.0, now - row["touched"]) / rise))


def needs(row: dict) -> str:
    """What going after it takes that the home may not have now: "tools" (the tablet: to post, to see who
    answered), "outside" (a tool or the reading list: something that came up out there), or ""."""
    kind = row.get("kind") or "wonder"
    if kind in ("out", "back"):
        return "tools"
    if kind in ("tell", "doing"):
        return ""
    return "" if (row.get("source") or "").split(":")[0] in AT_HOME else "outside"


def _aside(db: Database) -> dict[int, float]:
    row = db.one("SELECT value FROM home WHERE key = ?", (ASIDE,))
    try:
        found = json.loads(row["value"]) if row else {}
        return {int(k): float(v) for k, v in found.items()} if isinstance(found, dict) else {}
    except (ValueError, TypeError):
        return {}


def sweep(db: Database, now: float | None = None) -> None:
    """What nobody went after for long enough has gone by itself. What cannot be gone after now (the outside
    is off) is set aside and does not go; when it can be again, the time it waited is given back to it."""
    now = time.time() if now is None else now
    tools = reach.any_tools(db)
    outside = tools or reach.reading_on(db)
    before = _aside(db)
    aside = {}
    for row in db.all("SELECT * FROM cares WHERE status = 'open'"):
        need = needs(row)
        if (need == "tools" and not tools) or (need == "outside" and not outside):
            aside[row["id"]] = before.get(row["id"], now)
        elif row["id"] in before:  # she can go after it again: it is where it was
            waited = max(0.0, now - before[row["id"]])
            db.execute("UPDATE cares SET at = at + ?, touched = touched + ? WHERE id = ?", (waited, waited, row["id"]))
        elif _most(row, now) < FADED:
            db.execute("UPDATE cares SET status = 'faded', closed = ? WHERE id = ?", (now, row["id"]))
    if aside != before:
        db.execute(
            "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (ASIDE, json.dumps({str(k): v for k, v in aside.items()})),
        )
    db.execute(  # put off and never taken up again
        "UPDATE cares SET status = 'faded', closed = ? WHERE status = 'paused' AND waits_since < ?",
        (now, now - PAUSED_FOR),
    )


def open_(db: Database, member_id: str, now: float | None = None, kind: str = "") -> list[dict]:
    """What she has left open, what pulls hardest first, what is set aside (``aside``) after the rest, as it
    stood when it was set aside; ``kind``: only those."""
    now = time.time() if now is None else now
    aside = _aside(db)
    out = []
    for row in _rows(db, member_id, ("open",)):
        if kind and row["kind"] != kind:
            continue
        then = min(now, aside[row["id"]]) if row["id"] in aside else now
        if _most(row, then) >= FADED:
            out.append({**row, "pull": round(pull(row, then), 2), "aside": row["id"] in aside})
    return sorted(out, key=lambda r: (r["aside"], -r["pull"]))


def _rows(db: Database, member_id: str, statuses: tuple[str, ...]) -> list[dict]:
    """Hers, and those she is in with someone else (lively.md, 102)."""
    marks = ",".join("?" * len(statuses))
    return db.all(
        f"SELECT * FROM cares WHERE (member = ? OR people LIKE ?) AND status IN ({marks}) ORDER BY id",
        (member_id, f'%"{member_id}"%', *statuses),
    )


def paused(db: Database, member_id: str | None = None) -> list[dict]:
    """What waits to be taken up again: hers and those she is in, or everyone's."""
    if member_id is None:
        return db.all("SELECT * FROM cares WHERE status = 'paused' ORDER BY id")
    return _rows(db, member_id, ("paused",))


def on_mind(db: Database, member_id: str, now: float | None = None) -> list[dict]:
    """What she can go after now, what pulls hardest first: without what is set aside."""
    return [row for row in open_(db, member_id, now) if not row["aside"]]


def add(
    db: Database, member_id: str, text: str, source: str = "", now: float | None = None, kind: str = "wonder"
) -> int | None:
    """Something she is left wondering. The same thing again is not two; with too many, the weakest gives way.
    Something to show outside waits while there is one already."""
    now = time.time() if now is None else now
    text = " ".join(str(text or "").split())[:TEXT_LEN]
    if len(text) < 4 or kind not in KINDS:
        return None
    mine = open_(db, member_id, now, kind)
    for row in mine:
        if text in row["text"] or row["text"] in text or SequenceMatcher(None, text, row["text"]).ratio() >= SAME:
            return row["id"]
    if kind == "out" and mine:
        return None
    # What is set aside does not make room: it would be the first to go, for having waited.
    for row in [r for r in mine if not r["aside"]][MOST[kind] - 1 :]:
        db.execute("UPDATE cares SET status = 'faded', closed = ? WHERE id = ?", (now, row["id"]))
    return db.execute(
        "INSERT INTO cares (at, member, text, source, touched, kind) VALUES (?, ?, ?, ?, ?, ?)",
        (now, member_id, text, source, now, kind),
    ).lastrowid


def hers(db: Database, member_id: str, care_id) -> dict | None:
    try:
        care_id = int(care_id)
    except (TypeError, ValueError):
        return None
    return db.one("SELECT * FROM cares WHERE id = ? AND member = ? AND status = 'open'", (care_id, member_id))


def theirs(db: Database, member_id: str, care_id) -> dict | None:
    """One she may carry on with: hers or one she is in, open or put off (lively.md, 102)."""
    try:
        care_id = int(care_id)
    except (TypeError, ValueError):
        return None
    row = db.one("SELECT * FROM cares WHERE id = ? AND status IN ('open', 'paused')", (care_id,))
    if row and (row["member"] == member_id or member_id in _people(row)):
        return row
    return None


def _people(row: dict) -> list[str]:
    try:
        found = json.loads(row.get("people") or "[]")
    except ValueError:
        return []
    return [str(x) for x in found] if isinstance(found, list) else []


def _log(row: dict) -> list[dict]:
    try:
        found = json.loads(row.get("log") or "[]")
    except ValueError:
        return []
    return found if isinstance(found, list) else []


def _part(value) -> str:
    return " ".join(str(value or "").split())[:PART_LEN]


def start(
    db: Database,
    member_id: str,
    text: str,
    *,
    next_: str = "",
    people: list[str] | None = None,
    secret: bool = False,
    source: str = "",
    now: float | None = None,
) -> int | None:
    """Something she means to do over the next days, not a question to have answered (lively.md, 102): with
    what she would do first, who else is in it, and whether the owner is not to hear of it yet."""
    now = time.time() if now is None else now
    cid = add(db, member_id, text, source, now, kind="doing")
    if cid is None:
        return None
    others = [p for p in dict.fromkeys(people or []) if p and p != member_id]
    db.execute(
        "UPDATE cares SET next = ?, people = ?, secret = ? WHERE id = ?",
        (_part(next_), json.dumps(others), 1 if secret else 0, cid),
    )
    return cid


def step(
    db: Database,
    member_id: str,
    care_id,
    how: str,
    *,
    did: str = "",
    stuck: str | None = None,
    next_: str | None = None,
    waits: str = "",
    end: str = "",
    now: float | None = None,
) -> dict | None:
    """She took it up (lively.md, 102). ``how``: "continue" (where she got to, what is in the way, what next),
    "pause" (and what it waits for: threads.WAITS; nothing said, till tomorrow), or "end" (with what she came to;
    nothing said, she let it go). One of the others in it may do the same, and her doing it is in how it went.
    Returns it as it now stands; None if it is not one she may take up."""
    row = theirs(db, member_id, care_id)
    if row is None or how not in ("continue", "pause", "end"):
        return None
    now = time.time() if now is None else now
    log = _log(row)
    if did := _part(did):
        log = [*log, {"at": now, "by": member_id, "text": did}][-LOG_KEPT:]
    progress = did or row["progress"]
    stuck = row["stuck"] if stuck is None else _part(stuck)
    next_ = row["next"] if next_ is None else _part(next_)
    if how == "end":
        answer = " ".join(str(end or "").split())[:ANSWER_LEN]
        status = "settled" if answer else "dropped"
        db.execute(
            "UPDATE cares SET status = ?, answer = ?, closed = ?, progress = ?, log = ? WHERE id = ?",
            (status, answer, now, progress, json.dumps(log, ensure_ascii=False), row["id"]),
        )
        return {**row, "status": status, "answer": answer, "progress": progress}
    status = "paused" if how == "pause" else "open"
    waits = (waits or "tomorrow") if how == "pause" else ""
    db.execute(
        "UPDATE cares SET status = ?, progress = ?, stuck = ?, next = ?, waits = ?, waits_since = ?, woke = 0, "
        "touched = ?, log = ? WHERE id = ?",
        (status, progress, stuck, next_, waits, now if how == "pause" else 0.0, now,
         json.dumps(log, ensure_ascii=False), row["id"]),
    )  # fmt: skip
    return {**row, "status": status, "progress": progress, "stuck": stuck, "next": next_, "waits": waits}


def join(db: Database, member_id: str, care_id) -> dict | None:
    """She is in it now too: one of the others had it, and she took a hand (lively.md, 102)."""
    try:
        row = db.one("SELECT * FROM cares WHERE id = ? AND status IN ('open', 'paused')", (int(care_id),))
    except (TypeError, ValueError):
        return None
    if row is None or row["member"] == member_id or member_id in _people(row):
        return row
    db.execute("UPDATE cares SET people = ? WHERE id = ?", (json.dumps([*_people(row), member_id]), row["id"]))
    return row


def tried(db: Database, member_id: str, care_id, now: float | None = None) -> dict | None:
    """She went after it and did not find out. It lets up for a while, and never pulls quite as hard again."""
    row = hers(db, member_id, care_id)
    if row:
        now = time.time() if now is None else now
        db.execute("UPDATE cares SET tries = tries + 1, touched = ? WHERE id = ?", (now, row["id"]))
    return row


def got_her_going(db: Database, care_id: int, now: float | None = None) -> None:
    """It got her a turn. Whatever she does with it, it starts building again from here."""
    db.execute("UPDATE cares SET touched = ? WHERE id = ?", (time.time() if now is None else now, care_id))


def settle(db: Database, member_id: str, care_id, answer: str, now: float | None = None) -> dict | None:
    """She found out. Returns it as it now stands; None if it was not hers to close, or she said nothing. What she
    wants to show, or to hear back about, is closed by doing it (posted, heard), not by saying so."""
    row = hers(db, member_id, care_id)
    if row and row["kind"] != "wonder":
        return None
    return _close(db, row, answer, now)


def _close(db: Database, row: dict | None, answer: str, now: float | None) -> dict | None:
    answer = " ".join(str(answer or "").split())[:ANSWER_LEN]
    if not row or not answer:
        return None
    now = time.time() if now is None else now
    db.execute("UPDATE cares SET status = 'settled', answer = ?, closed = ? WHERE id = ?", (answer, now, row["id"]))
    return {**row, "status": "settled", "answer": answer}


def posted(db: Database, member_id: str, where: str, what: str, now: float | None = None) -> int | None:
    """She sent something out on the tablet: what she wanted to show is done, and now she wants to hear back.
    Returns what she waits on."""
    now = time.time() if now is None else now
    said = " ".join(str(what or "").split())[:60]
    for row in open_(db, member_id, now, "out"):
        _close(db, row, f"在{where}发了：{said}", now)
    return add(db, member_id, f"在{where}说的「{said}」", "phone", now, kind="back")


def heard(db: Database, member_id: str, who: str, what: str, now: float | None = None) -> dict | None:
    """Someone answered her. She does not say to which of hers, so it is the one she sent last."""
    now = time.time() if now is None else now
    waiting = sorted(open_(db, member_id, now, "back"), key=lambda r: r["at"], reverse=True)
    said = " ".join(str(what or "").split())[:80]
    return _close(db, waiting[0] if waiting else None, f"{who or '有人'}回了：{said}", now)


def to_tell(
    db: Database, member_id: str, peer_id: str, peer_name: str, what: str, now: float | None = None
) -> int | None:
    """She went to say something to one of the family, who was busy or asleep, and it matters to her: kept until
    the two of them have talked."""
    said = " ".join(str(what or "").split())[:60] or "一件事"
    return add(db, member_id, f"想跟{peer_name}说：{said}", f"tell:{peer_id}", now, kind="tell")


def talked(db: Database, a: str, b: str, now: float | None = None) -> None:
    """Two of them have talked: what either had been waiting to say to the other is said. What either put off till
    the other was about waits till tomorrow now (lively.md, 116): it woke each time they were in one room, sent her
    to talk about it again, and woke again after."""
    now = time.time() if now is None else now
    for member, peer in ((a, b), (b, a)):
        for row in open_(db, member, now, "tell"):
            if row["source"] == f"tell:{peer}":
                _close(db, row, SAID, now)
        db.execute(
            "UPDATE cares SET status = 'paused', waits = 'tomorrow', waits_since = ?, woke = 0 "
            "WHERE member = ? AND waits = ? AND status IN ('open', 'paused')",
            (now, member, f"member:{peer}"),
        )


def let_go(db: Database, member_id: str, care_id, now: float | None = None) -> dict | None:
    row = hers(db, member_id, care_id)
    if row:
        now = time.time() if now is None else now
        db.execute("UPDATE cares SET status = 'dropped', closed = ? WHERE id = ?", (now, row["id"]))
    return row


WAIT_WORDS = {
    "rain": "下雨", "snow": "下雪", "cat": "猫在你身边", "tomorrow": "明天", "evening": "晚上",
    "outside": "外面能打开",
}  # fmt: skip


def waits_words(waits: str, names: dict[str, str]) -> str:
    """What one put off waits for, in words."""
    if waits.startswith("member:"):
        return f"{names.get(waits[7:], '她')}有空"
    return WAIT_WORDS.get(waits, waits or "明天")


def _thread(row: dict, now: float, member_id: str, names: dict[str, str], owner_name: str) -> str:
    """One she carries on with (lively.md, 102): what it is, who is in it, where she got to, what is in the way,
    what next, and the last of how it went."""
    woke = row.get("woke") and now - row["woke"] < WOKE_FOR
    head = f"[{row['id']}] " + ("（等的时候到了）" if woke else "")
    head += f"在弄：{row['text']}" if row["kind"] == "doing" else f"{ago(now - row['at'])}：{row['text']}"
    others = [names.get(p, "家里人") for p in [row["member"], *_people(row)] if p != member_id]
    if others:
        head += f"（和{'、'.join(others)}一起）"
    if row.get("secret"):
        head += f"（说好先别告诉{owner_name}）"
    parts = [
        f"上回做到：{row['progress']}" if row.get("progress") else "",
        f"还卡在：{row['stuck']}" if row.get("stuck") else "",
        f"下一步：{row['next']}" if row.get("next") else "",
    ]
    log = _log(row)[-LOG_SHOWN:]
    if log:
        said = [f"{ago(now - x['at'])}{'你' if x['by'] == member_id else names.get(x['by'], '家里人')}：{x['text']}"
                for x in log]  # fmt: skip
        parts.append("经过：" + "；".join(said))
    if row["tries"] and row["kind"] == "wonder" and not row.get("progress"):
        head += f"（去找过 {row['tries']} 回，还没弄明白）"
    more = "；".join(p for p in parts if p)
    return head + (f"\n    {more}" if more else "")


def _line(row: dict, now: float) -> str:
    kind = row.get("kind") or "wonder"
    if kind == "out":
        return f"[{row['id']}] 想拿平板发出去给外面的人看看：{row['text']}"
    if kind == "back":
        went = f"（回去看过 {row['tries']} 回，还没人回）" if row["tries"] else ""
        return f"[{row['id']}] {ago(now - row['at'])}{row['text']}，想看看有没有人回{went}"
    if kind == "tell":
        went = f"（又去找过 {row['tries']} 回）" if row["tries"] else ""
        when = ago(now - row["at"])
        return f"[{row['id']}] {when}{row['text']}，她那会儿没空，还没说上{went}。想说就再去找她（chat）"
    went = f"（去找过 {row['tries']} 回，还没弄明白）" if row["tries"] else ""
    return f"[{row['id']}] {ago(now - row['at'])}：{row['text']}{went}"


def what_pulls(row: dict) -> str:
    """In a few words, for the reason she is thinking again now."""
    kind = row.get("kind") or "wonder"
    if kind == "out":
        return f"想把这个发出去给外面的人看看：{row['text']}"
    if kind == "back":
        return f"想看看{row['text']}有没有人回"
    if kind == "tell":
        return f"{row['text']}，还没说上"
    log = _log(row)
    if row.get("woke") and log and str(log[-1].get("text", "")).startswith("等到了"):  # (lively.md, 102)
        return f"{row['text']}——{log[-1]['text']}"
    return row["text"]


def purpose(row: dict | None) -> str:
    """For her as she picks up the tablet for one of these: what she came to do, and how it is done."""
    kind = (row or {}).get("kind")
    if kind == "out":
        return (
            f"你拿平板是想把这个发出去给外面的人看看：{row['text']}。发在哪、怎么说你自己定，可以配一张家里的照片；"
            "真发出去了用 i_posted 记一下。看了一圈觉得不合适，不发也行"
        )
    if kind == "back":
        return f"你拿平板是想回去看看{row['text']}有没有人回。有人回就用 heard 记下来，想接着回就回；没人理也正常"
    return ""


def words(db: Database, member_id: str, now: float | None = None) -> list[str]:
    """For her, whenever she thinks or talks: what she left open, as it stands."""
    now = time.time() if now is None else now
    every = open_(db, member_id, now)
    rows = [r for r in every if not r["aside"]]
    aside = [r for r in every if r["aside"]]
    # What she still has to say to someone is shown whatever else pulls harder: it is new, and it is about them.
    rows = ([r for r in rows if r["kind"] == "tell"] + [r for r in rows if r["kind"] != "tell"])[:SHOWN]
    waiting = paused(db, member_id)
    if not rows and not aside and not waiting:
        return []
    names = {m["id"]: m["name"] for m in db.all("SELECT id, name FROM members")}
    owner_name = owner.name(db) or "主人"
    head = "[放不下的事]（你心里挂着的，方括号里是编号。接着弄、先放一放、到此为止，都由你说）"
    lines = [head]
    for row in rows:
        threaded = row["kind"] in ("wonder", "doing")
        lines.append(f"- {_thread(row, now, member_id, names, owner_name) if threaded else _line(row, now)}")
    if waiting:  # put off till something comes: when it does, it is first on her mind again
        said = "；".join(f"[{r['id']}] {r['text'][:ASIDE_CHARS]}（等{waits_words(r['waits'], names)}）"
                        for r in waiting[:ASIDE_SHOWN])  # fmt: skip
        lines.append(f"- 先放一放、等着的（等到了会再想起来）：{said}")
    if aside:  # one line, and not as something to go after: there is nothing she can do about them now
        named = "；".join(
            f"[{r['id']}] {r['text'][:ASIDE_CHARS]}{'…' if len(r['text']) > ASIDE_CHARS else ''}"
            for r in aside[:ASIDE_SHOWN]
        )
        more = f"，一共 {len(aside)} 件" if len(aside) > ASIDE_SHOWN else ""
        lines.append(f"- 先放着的（要等外面能打开才查得了。没丢，到时候接着查；现在不用为它们做什么）：{named}{more}")
    return lines


def listed(db: Database, member_id: str, now: float | None = None) -> str:
    """What she wants to find out, on one line, for when she is in the middle of looking at something."""
    now = time.time() if now is None else now
    rows = [row for row in open_(db, member_id, now, "wonder") if not row["aside"]]
    return "；".join(f"[{row['id']}] {row['text']}" for row in rows[:SHOWN])


def strongest(db: Database, member_id: str, now: float | None = None) -> dict | None:
    rows = on_mind(db, member_id, now)  # what is set aside gets her no turn
    return rows[0] if rows else None


def _pairs(text: str) -> set[str]:
    """What is said, in pieces to match by: English words and numbers whole (three characters and up: in two-letter
    pieces, star and Starship were the same thing); Chinese, which has no spaces, in two-character pieces. Without
    those that say nothing."""
    said = text.casefold()
    pieces = set(re.findall(r"[a-z0-9]{3,}", said))
    for run in re.findall(r"[^\W\da-z_]+", said):
        pieces |= {run[i : i + 2] for i in range(len(run) - 1)}
    return pieces - DULL


def touches(db: Database, member_id: str, text: str, now: float | None = None) -> bool:
    """Is this about something she cannot put down? A guess from the words they share."""
    said = _pairs(text)
    return any(len(_pairs(row["text"]) & said) >= 2 for row in open_(db, member_id, now))


def take_tags(text: str) -> tuple[str, list[tuple[int, str]]]:
    """A reply without its [弄明白:编号|一句话] parts, and those (which, what she found out) pairs."""
    found = [(int(n), " ".join(a.split())) for n, a in TAG.findall(text or "")]
    return TAG.sub("", text or "").strip(), found


def view(db: Database, member_id: str, now: float | None = None) -> dict:
    """For the family page."""
    now = time.time() if now is None else now
    closed = db.all(
        "SELECT id, text, status, answer, closed, tries, kind FROM cares WHERE member = ? AND status != 'open' "
        "ORDER BY closed DESC LIMIT ?",
        (member_id, CLOSED_SHOWN),
    )
    keys = ("id", "text", "at", "tries", "kind", "progress", "stuck", "next", "waits", "secret")
    still = [
        {**{k: r[k] for k in keys}, "pull": r["pull"], "aside": r["aside"], "people": _people(r)}
        for r in open_(db, member_id, now)
    ]
    waiting = [{**{k: r[k] for k in keys}, "people": _people(r)} for r in paused(db, member_id)]
    return {"open": still, "paused": waiting, "closed": closed}

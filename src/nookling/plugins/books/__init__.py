"""书架 (lively.md, 34): a bookshelf holds what the family wrote and chose to put there, and they read each other's.

The home held near two hundred notes that only the owner could read, and a bookshelf that was decoration; with
everything outside switched off there was nothing to read at home (one of them kept trying to make out the spines
of the books on her desk, which have no words). Now a note of hers goes on a shelf when she puts it there, and
only then: it was written for herself, so nobody is handed it unasked. Someone else takes it down and reads the
whole of it, says what it left her with, and may say a word to its writer, who is told who read it.

Like a plant in its pot it is a thing on a piece of furniture (things.py): what is on the shelf is the thing's
state. Putting one up calls no model; reading one is one call of the reader's own.
"""

from __future__ import annotations

import time

from ... import homeclock, members, memory, plugins, things, views
from ...db import Database
from ...house import House, bedroom
from .. import Act, Activity, Plugin, Thing
from . import volumes

KIND = "books"
EACH = 3  # of hers on one shelf at once: a fourth takes her oldest down
PUT_PER_DAY = 1
READ_PER_DAY = 2
NEWS = 24 * 3600.0  # what went up, and who read hers, is told for this long
TEXT_READ = 2000  # characters of it the reader is given
LISTED = 6  # of her own writing, and of what is on the shelves, named on her menu at most
WRITTEN = {
    "note": "笔记",
    "diary": "日记",
    "reading": "读后感",
    "viewing": "看后记",
    "creative": "写的东西",
}  # what may go on a shelf
READ = """\
你走到{place}的书架前，拿下{author}放在这儿的《{title}》，从头读到尾。这是她自己写的{what}，{ago}放上来的{why}。
[她写的]
{text}
[/她写的]
读完你在想什么，写在 text 里，一两句你自己的话：哪一句让你停了一下、你同不同意、想起了什么。
没什么想法就照实写没什么，不用夸。
想对她说一句，写在 to_her 里：她会知道你读了，也会看到这句。不想说就留空。
想在家里的群聊顺口提一句，写在 share 里；不想说就留空。
{felt}
只输出一个 JSON 对象：{{"text": "", "to_her": "", "share": "", "felt": ""}}"""


# ---- the thing: what a shelf holds ----


def start() -> dict:
    return {"books": []}


def grow(state: dict, since: float, now: float) -> dict:
    return state  # nothing on a shelf changes by itself


def say(state: dict, now: float) -> str:
    books = state.get("books") or []
    if not books:
        return "空着"
    return f"放着 {len(books)} 篇：" + "、".join(f"《{b['title']}》（{b['by_name']}写的）" for b in books)


def look(state: dict, now: float) -> dict:
    return {"icon": "📚", "scale": 1.0} if state.get("books") else {}


SHELF = Thing(
    label="书架",
    on=("shelf",),
    start=start,
    grow=grow,
    say=say,
    look=look,
    acts={
        "clear": Act(
            label="全部收走", can=lambda s, now: None if s.get("books") else "上面是空的", do=lambda s, now: start()
        )
    },
)


# ---- which shelves, and what of hers ----


def _shelves(db: Database, house: House) -> list[dict]:
    things.sync(db, house)
    return [t for t in things.all_(db) if t["kind"] == KIND]


def _may(t: dict, mid: str, house: House) -> bool:
    """A shelf in her own room, or in a shared one she can get into."""
    room = next((r for r in house.rooms if r["id"] == t["room"]), None)
    if room is None or room.get("kind") == "hall" or room["id"] in house.shut_rooms():
        return False
    return room.get("owner") in (None, "", mid)


def _where(t: dict, mid: str) -> str:
    return "你卧室" if t["room"] == bedroom(mid) else t["place"]


def _done_today(db: Database, mid: str, action: str, now: float) -> int:
    row = db.one(
        "SELECT count(*) AS n FROM activities WHERE member = ? AND action = ? AND status = 'done' AND at >= ?",
        (mid, action, homeclock.start_of_day(db, now)),
    )
    return row["n"]


def _hers(db: Database, mid: str, shelved: set[int]) -> list[dict]:
    """What she has written that is not on a shelf yet, newest first."""
    rows = db.all(
        f"SELECT id, kind, title FROM notes WHERE member = ? AND kind IN ({', '.join('?' * len(WRITTEN))}) "
        "ORDER BY id DESC LIMIT 60",
        (mid, *WRITTEN),
    )
    return [r for r in rows if r["id"] not in shelved][:LISTED]


def _ago(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} 分钟前"
    return f"{round(minutes / 60)} 小时前" if minutes < 48 * 60 else f"{round(minutes / 1440)} 天前"


def _put_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if KIND not in plugins.things(db) or _done_today(db, mid, "shelve", now) >= PUT_PER_DAY:
        return None
    house = House(db)
    shelves = [t for t in _shelves(db, house) if _may(t, mid, house)]
    if not shelves:
        return None
    on = {b["note"] for t in _shelves(db, house) for b in t["state"].get("books") or []}
    mine = _hers(db, mid, on)
    if not mine:
        return None
    where = "、".join(
        f"[{t['id']}] {_where(t, mid)}的书架（{say(t['state'], now).split('：')[0]}）" for t in shelves[:LISTED]
    )
    wrote = "、".join(f"{r['id']}《{r['title']}》（{WRITTEN[r['kind']]}）" for r in mine)
    return (
        "把你写的一篇放到书架上：放上去家里人就能拿下来读；你不放，谁也读不到。"
        f'JSON 里加上 "thing": 书架编号, "book": 你写的那篇的编号。书架：{where}。你写过的：{wrote}。'
        f"一个书架上你最多放 {EACH} 篇，再放会把你最早的那篇换下来。"
    )


def _unread(db: Database, mid: str, house: House) -> list[tuple[dict, dict]]:
    """What others put up that she has not read, on shelves she can get to: (shelf, book), newest first."""
    out = [
        (t, b)
        for t in _shelves(db, house)
        if _may(t, mid, house)
        for b in t["state"].get("books") or []
        if b["by"] != mid and mid not in (b.get("readers") or {})
    ]
    return sorted(out, key=lambda tb: -tb[1]["at"])


def _read_line(db: Database, member: dict) -> str | None:
    now, mid = things.clock(), member["id"]
    if KIND not in plugins.things(db) or _done_today(db, mid, "browse", now) >= READ_PER_DAY:
        return None
    waiting = _unread(db, mid, House(db))
    if not waiting:
        return None
    listed = "、".join(
        f"[{t['id']}] {_where(t, mid)}的书架上 {b['note']}《{b['title']}》"
        f"（{b['by_name']}写的{WRITTEN.get(b.get('kind'), '')}" + (f"，她说：{b['why']}" if b.get("why") else "") + "）"
        for t, b in waiting[:LISTED]
    )
    return (
        "从书架上拿一篇家里人写的来读，读完她会知道你读了。"
        f'JSON 里加上 "thing": 书架编号, "book": 那篇的编号。你还没读过的：{listed}。'
    )


# ---- putting one up, taking one down ----


def _thing(db: Database, decision: dict) -> dict:
    try:
        t = things.get(db, int(decision.get("thing")))
    except (TypeError, ValueError):
        t = None
    if t is None or t["kind"] != KIND:
        raise ValueError("没说是哪个书架，或者没有这个书架")
    return t


def _which(decision: dict) -> int:
    try:
        return int(decision.get("book"))
    except (TypeError, ValueError):
        raise ValueError("没说是哪一篇") from None


def _words(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _go_to(life, member: dict, t: dict, doing: str) -> None:
    """She walks over and stands at the shelf."""
    house, mid = life.house, member["id"]
    piece = next((p for p in house.pieces if p["id"] == t["piece"]), None)
    if piece and house.wander(mid, "stand", piece["room"], piece, "use"):
        house.hold(mid, "activity")
        life.tell({"type": "moved"})
    life._doing(mid, doing)


async def _put(life, member: dict, decision: dict) -> tuple[str, str]:
    db, mid, now = life.db, member["id"], things.clock()
    if KIND not in plugins.things(db):
        raise ValueError("书架还没有启用")
    if _done_today(db, mid, "shelve", now) >= PUT_PER_DAY:
        raise ValueError("今天已经往书架上放过了")
    t = _thing(db, decision)
    if not _may(t, mid, life.house):
        raise ValueError("那个书架在别人的卧室里，或者现在进不去")
    note = db.one("SELECT id, kind, title FROM notes WHERE id = ? AND member = ?", (_which(decision), mid))
    if note is None or note["kind"] not in WRITTEN:
        raise ValueError("那不是你写的东西，放不了")
    if any(b["note"] == note["id"] for s in _shelves(db, life.house) for b in s["state"].get("books") or []):
        raise ValueError(f"《{note['title']}》已经在书架上了")
    books = list(t["state"].get("books") or [])
    mine = [b for b in books if b["by"] == mid]
    for old in sorted(mine, key=lambda b: b["at"])[: max(0, len(mine) - EACH + 1)]:
        books.remove(old)  # her oldest comes down to make room
    books.append(
        {
            "note": note["id"],
            "title": note["title"],
            "kind": note["kind"],
            "by": mid,
            "by_name": member["name"],
            "why": _words(decision.get("reason"), 80),
            "at": now,
            "readers": {},
        }
    )
    t = things.put(db, t, {"books": books}, now)
    _go_to(life, member, t, f"📚 在把《{note['title']}》放上书架")
    life.tell({"type": "things"})
    where = "自己卧室" if t["room"] == bedroom(mid) else t["place"]
    done = f"把自己写的《{note['title']}》放到了{where}的书架上"
    life._remember(mid, done, f"thing:{t['id']}", decision.get("felt"))
    return done, f"note:{note['id']}"


async def _read(life, member: dict, decision: dict) -> tuple[str, str]:
    from ...life import FELT  # asked in the same words as after anything else she reads

    db, mid, now = life.db, member["id"], things.clock()
    if KIND not in plugins.things(db):
        raise ValueError("书架还没有启用")
    if _done_today(db, mid, "browse", now) >= READ_PER_DAY:
        raise ValueError(f"今天已经从书架上读过 {READ_PER_DAY} 篇了")
    t = _thing(db, decision)
    if not _may(t, mid, life.house):
        raise ValueError("那个书架在别人的卧室里，或者现在进不去")
    which = _which(decision)
    book = next((b for b in t["state"].get("books") or [] if b["note"] == which), None)
    if book is None:
        raise ValueError("书架上没有这一篇")
    if book["by"] == mid:
        raise ValueError("那是你自己写的")
    note = db.one("SELECT id, title, text FROM notes WHERE id = ?", (which,))
    if note is None:  # the note itself is gone: it comes off the shelf
        things.put(db, t, {"books": [b for b in t["state"]["books"] if b["note"] != which]}, now)
        life.tell({"type": "things"})
        raise ValueError(f"《{book['title']}》已经不在了")
    _go_to(life, member, t, f"📖 在读《{book['title']}》")
    where = "自己卧室" if t["room"] == bedroom(mid) else t["place"]
    family = [m for m in members.all_(db) if m["at_home"]]
    got = await life._json(
        member,
        family,
        READ.format(
            place=where,
            author=book["by_name"],
            title=book["title"],
            what=WRITTEN.get(book.get("kind"), "东西"),
            ago=_ago(now - book["at"]),
            why=f"，她当时说：{book['why']}" if book.get("why") else "",
            text=note["text"][:TEXT_READ],
            felt=FELT + views.ask(db, mid),
        ),
    )
    views.take(db, mid, got, f"note:{which}", now, book["title"])
    thought, to_her = _words(got.get("text"), 300), _words(got.get("to_her"), 120)
    # Kept on the shelf itself: who has read it, when, and the word she left its writer. Read afresh: someone
    # else may have put one up or read one while she was reading.
    t = things.get(db, t["id"]) or t
    books = [dict(b) for b in t["state"].get("books") or []]
    for b in books:
        if b["note"] == which:
            b["readers"] = {**(b.get("readers") or {}), mid: {"name": member["name"], "at": now, "said": to_her}}
    things.put(db, t, {"books": books}, now)
    life.tell({"type": "things"})
    done = f"读了{book['by_name']}放在{where}书架上的《{book['title']}》"
    life._remember(mid, done + (f"：{thought[:120]}" if thought else ""), f"thing:{t['id']}", got.get("felt"))
    memory.add(
        db,
        book["by"],
        "experience",
        f"{member['name']}读了你放在书架上的《{book['title']}》" + (f"，对你说：{to_her}" if to_her else ""),
        source=f"thing:{t['id']}",
    )
    return done + life._mention(member, got.get("share")), f"note:{which}"


# ---- what the others are told ----


def told(db: Database, house: House, member_id: str, now: float | None = None) -> list[str]:
    """What went up lately that she has not read, and who read hers lately."""
    if KIND not in plugins.things(db):
        return []
    now = time.time() if now is None else now
    lines = []
    for t in things.all_(db, now):
        if t["kind"] != KIND:
            continue
        for b in t["state"].get("books") or []:
            if b["by"] == member_id:
                for r in (b.get("readers") or {}).values():
                    if now - r["at"] <= NEWS:
                        said = f"，对你说：{r['said']}" if r.get("said") else ""
                        lines.append(f"- {r['name']} {_ago(now - r['at'])}读了你放在书架上的《{b['title']}》{said}")
            elif now - b["at"] <= NEWS and member_id not in (b.get("readers") or {}) and _may(t, member_id, house):
                why = f"（她说：{b['why']}）" if b.get("why") else ""
                lines.append(
                    f"- {b['by_name']} {_ago(now - b['at'])}把自己写的《{b['title']}》放到了{t['place']}的书架上{why}"
                )
    # And the books the owner put there to be read (volumes.py): one that has just come.
    from ... import owner

    lines += volumes.arrived(db, member_id, owner.name(db) or "主人", now)
    return ["[书架上]（知道就行；别人放的想读可以去拿，选 browse）", *lines] if lines else []


def shelved(db: Database, room_id: str, now: float | None = None) -> list[str]:
    """What is on the shelves of a room, for someone looking round it."""
    if KIND not in plugins.things(db):
        return []
    return [
        f"《{b['title']}》（{b['by_name']}写的）"
        for t in things.all_(db, now)
        if t["kind"] == KIND and t["room"] == room_id
        for b in t["state"].get("books") or []
    ]


PLUGIN = Plugin(
    name="books",
    title="书架",
    tagline="把自己写的放上书架，家里人拿下来读",
    i18n={
        "en": {
            "title": "Bookshelf",
            "tagline": "They put their own writing on the shelf and read each other's",
            "about": (
                "A bookshelf holds what the family wrote and chose to put there. A note goes up only when its writer "
                "puts it there; someone else takes it down and reads all of it, and the writer is told who read it "
                "and what they said. Putting one up calls no model; reading one is one call of the reader's own. You "
                "can clear a shelf from the page."
            ),
        }
    },
    about="书架上可以放家人自己写的东西：笔记、读后感。只有她自己放上去的才会被读到；别人拿下来从头读完，"
    "写的人会知道谁读了、对她说了什么。放上去不调用模型，读一篇是读的人自己的一次调用。你可以在页面上把一个书架收空。",
    things={KIND: SHELF},
    activities={
        "shelve": Activity(label="放上书架", line=_put_line, run=_put),
        "browse": Activity(label="读书架上的", line=_read_line, run=_read),
        "book": Activity(label="读书", line=volumes.line, run=volumes.read),
    },
)

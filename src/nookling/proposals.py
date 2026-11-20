"""商量: a shared room is changed after the others have had their say (lively.md, 17).

Her own bedroom is hers to change as she likes. A shared room belongs to everyone who lives here, and so does what
the owner put in it: before she moves anything there she puts it to the others, in the family chat and in her own
words. Each of the others says yes or no when she next stops to think, with a reason or another idea if she has
one. Nobody against: she goes ahead. Someone against: it comes back to her with the reason, and she may think
again and ask again, or leave it. What she carries out of the storage room she places where she likes, without
asking (storage.py): that was put there for whoever wants it.

Only those at home who can speak are waited for (one whose plan has run out is not), and not for ever: a day with
nobody against is nobody against. The owner is not asked: this is between them.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import time

from . import budget, members
from .db import Database
from .house import House

WAIT = 24 * 3600  # this long with nobody against, and nobody is against
KEEP = 3 * 86400  # agreed: she has this long to do it
NEWS = 24 * 3600  # how long a no stays in front of her
WHAT_LEN = 120
WHY_LEN = 120
WORDS_LEN = 120
SHOWN = 12  # on the page
YES = ("ok", "yes", "行", "好", "可以", "同意", "没意见")
NO = ("no", "不行", "不好", "不同意", "反对", "别")

OPINION = (
    "- opinion：对「在商量的事」说你的看法，和你这回选做什么无关，想好了就写："
    "about 写编号，say 写 ok（行）或 no（不行），words 写一句你想跟她说的（不行要说理由，有别的主意也写这儿），"
    "会发到群里。还没想好就留空，下回再说。\n"
)
JSON = ', "opinion": {"about": 0, "say": "", "words": ""}'  # added to what she answers with


class Refused(ValueError):
    """Why it was not put to the others, in words for her."""


def _read(row: dict) -> dict:
    return {**row, "answers": json.loads(row["answers"] or "{}")}


def shared(house: House, room_id: str) -> dict | None:
    """The room, when it is one they share: nobody's bedroom, not a hall, and one that can be walked into."""
    room = next((r for r in house.rooms if r["id"] == room_id), None)
    if room is None or room.get("owner") or room.get("kind") == "hall" or room_id in house.shut_rooms():
        return None
    return room


def voters(db: Database, house: House, proposal: dict, now: float | None = None) -> list[str]:
    """Whose word is waited for: everyone at home but her, who can speak now."""
    out = []
    for m in members.all_(db):
        if m["id"] == proposal["member"] or not m["at_home"]:
            continue
        if house.where.get(m["id"], {}).get("pose") == "out":
            continue
        conn = budget.connection_of(db, m["id"])
        if conn is None or budget.connection_ok(db, conn):  # her plan has run out: she cannot say
            continue
        out.append(m["id"])
    return out


def _close(db: Database, proposal: dict, status: str, now: float, result: str = "") -> None:
    db.execute(
        "UPDATE proposals SET status = ?, closed = ?, result = ? WHERE id = ?", (status, now, result, proposal["id"])
    )


def settle(db: Database, house: House, now: float | None = None) -> None:
    """How each open one stands now: someone against, everyone waited for has said yes, or a day has gone by; and
    one agreed long ago that she never acted on is let go."""
    now = time.time() if now is None else now
    for row in db.all("SELECT * FROM proposals WHERE status IN ('open', 'agreed')"):
        p = _read(row)
        if p["status"] == "agreed":
            if now - (p["closed"] or p["at"]) > KEEP or shared(house, p["room"]) is None:
                _close(db, p, "lapsed", now)
            continue
        if shared(house, p["room"]) is None:
            _close(db, p, "lapsed", now)
        elif any(a.get("say") == "no" for a in p["answers"].values()):
            _close(db, p, "objected", now)
        elif all(v in p["answers"] for v in voters(db, house, p, now)) or now - p["at"] > WAIT:
            _close(db, p, "agreed", now)


def waiting(db: Database, house: House, now: float | None = None) -> list[dict]:
    """Those still open or agreed and not yet done, the earliest first."""
    settle(db, house, now)
    return [_read(r) for r in db.all("SELECT * FROM proposals WHERE status IN ('open', 'agreed') ORDER BY id")]


def propose(db: Database, house: House, member_id: str, room_id: str, what, why="", now: float | None = None) -> dict:
    """She puts a change to a shared room to the others. With nobody to ask, it is agreed at once."""
    now = time.time() if now is None else now
    room = shared(house, room_id)
    if room is None:
        raise Refused("那间房不是共用的，不用商量，也不能这样改")
    what = " ".join(str(what or "").split())[:WHAT_LEN]
    if not what:
        raise Refused("没说想怎么改，大家没法表态")
    names = {m["id"]: m["name"] for m in members.all_(db)}
    for p in waiting(db, house, now):
        if p["member"] == member_id:
            raise Refused("你上一件商量的事还没定下来，等它有了结果再提新的")
        if p["room"] == room_id:
            raise Refused(f"{names.get(p['member'], '有人')}正在商量{room['name']}的事，等那件定了再提")
    pid = db.execute(
        "INSERT INTO proposals (at, member, room, what, why) VALUES (?, ?, ?, ?, ?)",
        (now, member_id, room_id, what, " ".join(str(why or "").split())[:WHY_LEN]),
    ).lastrowid
    settle(db, house, now)
    return _read(db.one("SELECT * FROM proposals WHERE id = ?", (pid,)))


def _said(say) -> str:
    said = str(say or "").strip().lower()
    if any(said.startswith(w) for w in NO):
        return "no"
    return "ok" if any(said.startswith(w) for w in YES) else ""


def answer(db: Database, house: House, member_id: str, about, say, words="", now: float | None = None) -> dict | None:
    """One of the others says yes or no. None: nothing of the kind is open for her to answer, or she said neither."""
    now = time.time() if now is None else now
    try:
        pid = int(str(about).strip() or 0)
    except ValueError:
        return None
    said = _said(say)
    row = db.one("SELECT * FROM proposals WHERE id = ? AND status = 'open'", (pid,))
    if row is None or not said:
        return None
    p = _read(row)
    if member_id not in voters(db, house, p, now):
        return None
    p["answers"][member_id] = {"say": said, "words": " ".join(str(words or "").split())[:WORDS_LEN], "at": now}
    db.execute("UPDATE proposals SET answers = ? WHERE id = ?", (json.dumps(p["answers"], ensure_ascii=False), pid))
    settle(db, house, now)
    return _read(db.one("SELECT * FROM proposals WHERE id = ?", (pid,)))


def agreed(db: Database, house: House, member_id: str, room_id: str, now: float | None = None) -> dict | None:
    """What the others have let her do in this room and she has not done yet."""
    return next(
        (
            p
            for p in waiting(db, house, now)
            if p["status"] == "agreed" and p["member"] == member_id and p["room"] == room_id
        ),
        None,
    )


def done(db: Database, proposal_id: int, result: str, now: float | None = None) -> None:
    db.execute(
        "UPDATE proposals SET status = 'done', closed = ?, result = ? WHERE id = ?",
        (time.time() if now is None else now, result[:200], proposal_id),
    )


def _room(house: House, proposal: dict) -> str:
    return (shared(house, proposal["room"]) or {}).get("name") or "共用的房间"


def _answers(db: Database, house: House, p: dict, names: dict[str, str], now: float) -> str:
    """「阿紫：行；小夏：不行（挡着窗了）；小梅还没说」"""
    said = []
    for mid, a in p["answers"].items():
        words = f"（{a['words']}）" if a.get("words") else ""
        said.append(f"{names.get(mid, '家里人')}：{'行' if a['say'] == 'ok' else '不行'}{words}")
    if p["status"] == "open":
        said += [f"{names.get(v, '家里人')}还没说" for v in voters(db, house, p, now) if v not in p["answers"]]
    return "；".join(said)


def told(db: Database, house: House, member_id: str, names: dict[str, str], now: float | None = None) -> list[str]:
    """For her as she thinks or talks: what is being talked over about the shared rooms, where each stands, and
    how her own came out."""
    from .house_now import ago  # house_now tells her this too

    now = time.time() if now is None else now
    lines = []
    for p in waiting(db, house, now):
        room, who = _room(house, p), names.get(p["member"], "家里人")
        why = f"（{p['why']}）" if p["why"] else ""
        if p["member"] == member_id:
            if p["status"] == "agreed":
                lines.append(
                    f"- 你想动{room}的事「{p['what']}」大家没意见，可以动了：选 home，room 写 {p['room']}，照说好的来。"
                )
            else:
                heard = _answers(db, house, p, names, now)
                lines.append(f"- 你提的：想动{room}，{p['what']}。{heard or '还没人说话'}。")
        elif p["status"] == "agreed":
            lines.append(f"- {who}要动{room}：{p['what']}（大家没意见，她还没动手）")
        else:
            mine = p["answers"].get(member_id)
            can = member_id in voters(db, house, p, now)
            state = f"你说了{'行' if mine['say'] == 'ok' else '不行'}" if mine else "你还没说" if can else ""
            others = {**p, "status": "", "answers": {k: v for k, v in p["answers"].items() if k != member_id}}
            heard = _answers(db, house, others, names, now)  # what the rest have said so far
            lines.append(
                f"- [{p['id']}] {who}想动{room}：{p['what']}{why}，{ago(now - p['at'])}提的。"
                f"{heard + '。' if heard else ''}{state}"
            )
    for row in db.all(
        "SELECT * FROM proposals WHERE member = ? AND status = 'objected' AND closed > ? ORDER BY id",
        (member_id, now - NEWS),
    ):
        p = _read(row)
        lines.append(
            f"- 你想动{_room(house, p)}的事「{p['what']}」没成：{_answers(db, house, p, names, now)}。"
            "可以换个办法再提，也可以就算了。"
        )
    head = "[在商量的事]（共用的房间是大家的，要动先听听别人怎么说；自己的卧室不用问谁）"
    return [head, *lines] if lines else []


def to_answer(db: Database, house: House, member_id: str, now: float | None = None) -> list[dict]:
    """The open ones waiting for her word."""
    return [
        p
        for p in waiting(db, house, now)
        if p["status"] == "open" and member_id not in p["answers"] and member_id in voters(db, house, p, now)
    ]


def menu(db: Database, house: House, member_id: str, now: float | None = None) -> str:
    return OPINION if to_answer(db, house, member_id, now) else ""


def turn(db: Database, house: House, member_id: str, last: float, now: float | None = None) -> str:
    """Why it is her turn, if something to do with these came up since she last did anything: someone wants her
    word, or her own was settled. '' otherwise."""
    now = time.time() if now is None else now
    names = {m["id"]: m["name"] for m in members.all_(db)}
    for p in to_answer(db, house, member_id, now):
        if p["at"] > last:
            return f"{names.get(p['member'], '家里人')}想动{_room(house, p)}，想听听你的意见：{p['what']}"
    for row in db.all(
        "SELECT * FROM proposals WHERE member = ? AND status IN ('agreed', 'objected') AND closed > ? ORDER BY id",
        (member_id, last),
    ):
        p = _read(row)
        if p["status"] == "agreed":
            return f"你想动{_room(house, p)}的事（{p['what']}）大家没意见，可以动了"
        return f"你想动{_room(house, p)}的事没成，{_answers(db, house, p, names, now)}"
    return ""


def view(db: Database, house: House, now: float | None = None) -> list[dict]:
    """For the page: the latest, with names and what each said."""
    now = time.time() if now is None else now
    settle(db, house, now)
    names = {m["id"]: m["name"] for m in members.all_(db)}
    out = []
    for row in db.all("SELECT * FROM proposals ORDER BY id DESC LIMIT ?", (SHOWN,)):
        p = _read(row)
        out.append(
            {
                "id": p["id"],
                "at": p["at"],
                "member": p["member"],
                "name": names.get(p["member"], ""),
                "room": _room(house, p),
                "what": p["what"],
                "why": p["why"],
                "status": p["status"],
                "said": _answers(db, house, p, names, now),
                "result": p["result"],
            }
        )
    return out

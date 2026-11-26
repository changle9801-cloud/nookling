"""What she can see of the home right now (lively.md, 2): who is where and doing what, what is in each room, what has
changed lately. Told her whenever she thinks, in the chat and on her own. All of it is what is really so.
"""

from __future__ import annotations

import time

from . import (
    belongings,
    budget,
    came_by,
    cards,
    furniture,
    homeclock,
    interactions,
    jokes,
    looks,
    members,
    owner,
    owner_moves,
    platforms,
    proposals,
    redecorate,
    repairs,
    things,
    together,
    tools,
)
from .db import Database
from .house import House, bedroom
from .plugins import books, frames, happenings, hearth

DID_LATELY = 1800  # seconds: what someone finished this recently is still what she is seen to be doing
SAID_LEN = 24  # characters of it
DEEDS_WITHIN = 2 * 86400  # what she moved or put down herself this recently is listed for her
DEEDS_SHOWN = 6
DEED_LEN = 90
CHANGES = 5  # the latest changes to the house told
CHANGES_WITHIN = 3 * 86400
PASSED_WITHIN = 3600  # seconds a word left with the phone is still news
READ_WITHIN = 3 * 86400  # seconds the owner having read a note is still news
READ_TOLD = 5
HERE_LONG = 40 * 60  # seconds in one room before she is told how long it has been (lively.md, 49)


def ago(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} 分钟前"
    hours = round(minutes / 60)
    return f"{hours} 小时前" if hours < 24 else f"{round(hours / 24)} 天前"


def lasted(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f" {minutes} 分钟"
    hours = round(minutes / 60)
    return f" {hours} 小时" if hours < 12 else "大半天" if hours < 24 else f" {round(hours / 24)} 天"


def _here_for(house: House, mid: str, now: float) -> list[str]:
    """How long she has been in this room, and at this seat. One of them sat at her desk for six hours of the
    owner watching, twenty turns of 「坐在书桌前想……」, and nothing she was shown said so: every turn began as
    if she had just sat down. It is only told; whether to get up is hers to decide."""
    room, seat = house.been(mid, now)
    if room < HERE_LONG:
        return []
    line = f"- 你在这间屋已经待了{lasted(room)}"
    if seat >= HERE_LONG:
        line += "，一直在现在这个位置上" if seat > room * 0.9 else f"，在现在这个位置上{lasted(seat)}没挪过"
    return [line + "。"]


def _deeds(db: Database, member_id: str, now: float) -> list[str]:
    """What she herself has moved, carried or put down in the home lately, from the record of what she did, and
    that this is all of it. Asked about a cabinet the owner had put in the storage room, one of them said 「那个
    柜子是我放的 顺手就搁中间了」: nothing told her what she had and had not done."""
    rows = db.all(
        "SELECT at, summary FROM activities WHERE member = ? AND status = 'done' AND at > ? AND summary != '' "
        "AND ((action IN ('home', 'fetch', 'plant', 'water') AND summary NOT LIKE '看了看%') "
        "OR summary LIKE '%留在了%' OR summary LIKE '%收走了%') ORDER BY at DESC LIMIT ?",
        (member_id, now - DEEDS_WITHIN, DEEDS_SHOWN),
    )
    if not rows:
        return ["[你在家里动过的] 这两天你没有搬过、挪过、放下过家里的东西。别的东西都不是你动的。"]
    return ["[你在家里动过的]（这两天你搬过、挪过、放下的就是这些；别的都不是你动的）"] + [
        f"- {homeclock.world_at(db, r['at']).strftime('%m-%d %H:%M')} {r['summary'][:DEED_LEN]}" for r in reversed(rows)
    ]


def _lately(db: Database, member_id: str, now: float, within: float = DID_LATELY) -> dict | None:
    return db.one(
        "SELECT at, summary, trigger FROM activities WHERE member = ? AND status = 'done' AND summary != '' "
        "AND at > ? AND action != 'tool' ORDER BY at DESC LIMIT 1",
        (member_id, now - within),
    )


def _other(db: Database, house: House, member: dict, mine: str | None, busy: set[str], now: float) -> str:
    """Someone in the same room is seen properly; of anyone else she only knows the room."""
    where = house.where.get(member["id"], {})
    seen = house.describe(member["id"])
    if where.get("room") != mine and where.get("pose") != "lie":  # asleep is worth knowing from anywhere
        seen = seen.split("，")[0]
    extra = "，在忙" if member["id"] in busy else ""
    if budget.out_of_plan(db, budget.connection_of(db, member["id"])):
        back = budget.back_on(db, member["id"])
        name = owner.name(db) or "主人"
        extra += "，她的额度用完了，这阵子说不了话" + (f"（{name}说要到{back}）" if back else "")
    go = budget.energy(db, member, now)
    if go is not None and 0 < go["left"] < budget.TIRED_AT:  # she looks it (lively.md, 93)
        extra += "，看着挺累的"
    did = _lately(db, member["id"], now)
    if where.get("doing") and now < where.get("until", 0):
        extra += f"，在{where['doing'][:SAID_LEN].removeprefix('在')}"
    elif did:
        extra += f"，{ago(now - did['at'])}：{did['summary'][:SAID_LEN]}"
    return f"- {member['name']}：{seen}{extra}"


def _changes(db: Database, house: House, now: float, owner_calls: str) -> list[str]:
    """What changed in the house lately, and who changed it: a change one of them made starts with her name; any
    other is the owner's, and is said to be (a bed that "was moved" to the storage room was moved by someone)."""
    recent = [c for c in house.history() if now - c["at"] < CHANGES_WITHIN][:CHANGES]
    if not recent:
        return []
    names = [m["name"] for m in members.all_(db)]
    lines = ["[家里最近的变化]"]
    for c in reversed(recent):
        by = "" if any(c["what"].startswith(n) for n in names) else owner_calls
        lines.append(f"- {homeclock.world_at(db, c['at']).strftime('%m-%d %H:%M')} {by}{c['what']}")
    return lines


def _laid_out(house: House, mid: str) -> list[str]:
    """How her own room and the room she is in are laid out; of the others she only knows what is in them."""
    wanted = {bedroom(mid), house.where.get(mid, {}).get("room")}
    rooms = [r["id"] for r in house.rooms if r["id"] in wanted and r.get("kind") != "hall"]
    return ["[眼前怎么摆的]", *(redecorate.seen(house, r) for r in rooms)] if rooms else []


def _phone(db: Database, house: House, member: dict, family: list[dict], now: float) -> list[str]:
    """Who has the phone, when not everyone does, and how the rest get at it; someone left it on something to see."""
    names = {m["id"]: m["name"] for m in family}
    lines = []
    for server in tools.servers(db):
        if server.get("builtin") != "phone" or not server.get("enabled"):
            continue
        can = [m for m in family if house.tool_pieces(server["id"], m["id"])]
        without = [m["name"] for m in family if m not in can]
        if can and without and any(m["id"] == member["id"] for m in can):
            others = "、".join(m["name"] for m in can if m["id"] != member["id"])
            lines.append(
                f"- 平板只有你{'和' + others if others else ''}能用。"
                f"{'、'.join(without)}用不了，想看上面的东西（比如小黑盒）会来找你。"
                "愿意的话就拿起来看，用你自己的话讲给大家听，可以讲长一点，好玩的地方多说说。"
                "大家想一起留言，就等他们说完，把每个人真说过的话一行一个发出去（名字: 说的话），别替谁编。"
            )
        elif can and without:
            lines.append(
                f"- 平板只有{'、'.join(m['name'] for m in can)}能用，你用不了。想看上面的东西（比如小黑盒），"
                "就在群里找她们，让她们讲给你听，听不懂就问；想在帖子下面说句话，把你想说的告诉她们，她们能一起发出去。"
            )
        passed = platforms.phone_passed(server)
        if (
            passed
            and passed.get("who") != member["id"]
            and now - passed.get("at", 0) < PASSED_WITHIN
            and house.tool_pieces(server["id"], member["id"])
        ):
            who = names.get(passed.get("who"), "有人")
            said = f"放下手机时说：{passed.get('note', '')}（屏幕停在她看的地方，除非别人动过）"
            lines.append(f"- {who} {ago(now - passed['at'])}{said}")
    return ["[手机]", *lines] if lines else []


def _notes_read(db: Database, member: dict, family: list[dict], name: str, now: float) -> list[str]:
    """Which notes the owner has opened lately. The page told them everyone would know."""
    rows = db.all(
        "SELECT member, kind, title, owner_read FROM notes WHERE owner_read > ? ORDER BY owner_read DESC LIMIT ?",
        (now - READ_WITHIN, READ_TOLD),
    )
    names = {m["id"]: m["name"] for m in family}
    lines = []
    for r in rows:
        whose = "你" if r["member"] == member["id"] else names.get(r["member"], "家里人")
        what = f"{whose}{r['title']}的日记" if r["kind"] == "diary" else f"{whose}的笔记《{r['title']}》"
        lines.append(f"- {name} {ago(now - r['owner_read'])}看了{what}")
    return ["[看过的笔记]", *lines] if lines else []


def see(db: Database, house: House, member: dict, family: list[dict], busy: set[str], last_owner_word: float = 0.0,
        now: float | None = None, chatting: bool = False) -> str:  # fmt: skip
    """What she can see of the home now. ``chatting``: for a turn in the chat, which is not told what the owner did to
    her on the desktop the way her own thinking is (pokes.told), so it is said here (lively.md, 128)."""
    now = time.time() if now is None else now
    mid = member["id"]
    lines = ["[现在的家]", f"- 你：{house.describe(mid, me=True)}"]
    here = house.where.get(mid, {})
    if here.get("doing") and now < here.get("until", 0):
        left = max(1, round((here["until"] - now) / 60))
        lines[-1] += f"，在{here['doing'].removeprefix('在')}，打算再待 {left} 分钟"
    lines += _here_for(house, mid, now)
    if here.get("then"):
        lines.append(f"- 你接下来打算：{here['then']}")
    did = _lately(db, mid, now, 7200)
    if did:
        lines.append(f"- 你 {ago(now - did['at'])}：{did['summary']}")
        # What the owner did on the desktop that she answered (lively.md, 128): without it, "小林，拍到了" (her pat
        # felt) was read back in the chat as a photo taken, and a photo nobody had was asked after.
        why = str(did["trigger"] or "")
        if why.startswith(f"{owner.name(db) or '主人'}在桌面上"):
            lines[-1] += f"（那是因为{why}）"
    if chatting:
        from . import pokes  # here: pokes uses this module

        lines += pokes.lately(db, mid, owner.name(db) or "主人", now)
    if (go := budget.energy(db, member, now)) is not None:  # (lively.md, 93)
        lines.append(f"- 你的精力：{budget.energy_words(go)}")
    name = cards.calls(member, owner.name(db) or "主人")
    if any(r["id"] == bedroom(mid) for r in house.rooms) and not house.has_bed(bedroom(mid)):
        lines.append("- 你的卧室现在没有床。")  # what a room lacks is not seen in a list of what it has
    mine = house.where.get(mid, {}).get("room")
    lines += [_other(db, house, m, mine, busy, now) for m in family if m["id"] != mid]
    lines.append(f"- {name}：{f'{ago(now - last_owner_word)}在群里说过话' if last_owner_word else '最近没在群里说话'}")
    # Said before the rest: it happened to their own things, and nothing else here says so in as many words.
    lines[0:0] = owner_moves.told(db, house, mid, name, {m["id"]: m["name"] for m in family}, now)
    # And before that, what everyone is at together just now, if someone has started something (together.py).
    lines[0:0] = together.told(db, mid, {m["id"]: m["name"] for m in family}, now)
    lines += looks.named(db, member, family)  # how each of them looks, as each saw herself
    lines += jokes.lines(db, member, family, now)  # the funny moments they keep of one another (lively.md, 101)
    from . import threads  # here: threads uses cares, which uses this module

    lines += threads.together_lines(db, member, family, now)  # what she went through with each (lively.md, 102)
    lines += ["[家里有什么]", house.rooms_in_words()]
    lines += _laid_out(house, mid)
    lines += belongings.told(db, house, mid, {m["id"]: m["name"] for m in family}, now)
    lines += proposals.told(db, house, mid, {m["id"]: m["name"] for m in family}, now)
    lines += frames.told(db, house, mid, now)  # what went up on the walls lately
    lines += books.told(db, house, mid, now)  # what went on the shelves, and who read hers
    lines += hearth.told(db, house, mid, now)  # what is lit, playing and on the stove, and who ate hers
    lines += happenings.told(db, house, mid, now)  # what has happened where she is, or that she knows of
    lines += happenings.look_hint(db, mid)  # ...and that she may look at how a cat looks (lively.md, 104)
    # Who wanted her while she could not answer: for her to know, among the rest, not a summons at the top.
    lines += came_by.told(db, mid, {m["id"]: m["name"] for m in family}, now)
    lines += repairs.words(db, name, now)
    lines += _phone(db, house, member, family, now)
    lines += _notes_read(db, member, family, name, now)
    lines += _deeds(db, mid, now)
    lines += _changes(db, house, now, name)
    hers = things.hers(db, mid, now)
    if hers:
        lines.append(hers)
    lines.append(
        "（这是此刻能确认的位置和活动，不是要逐字复述的台词。没列出的近期经历并不知道，别编；"
        "闲着就可以是闲着，不用补一段刚做完的事。旧聊天里的临时状态不代表现在。）"
    )
    return "\n".join(lines)


def places(house: House, mid: str) -> tuple[str, dict[str, dict | None]]:
    """Where she can go now, in words for her to choose from, and what each mark means: a piece of furniture, or
    None for the middle of a room (the mark is then the room's id). Not someone else's bedroom, not a shut room."""
    kinds = house.all_kinds()
    shut = house.shut_rooms()
    lines = ["[能去的地方]（方括号里是 where 要写的编号）"]
    marks: dict[str, dict | None] = {}
    for room in house.rooms:
        rid = room["id"]
        if room.get("kind") == "hall" or rid in shut or (room.get("owner") and room["owner"] != mid):
            continue
        free = {p["id"] for p, _ in house.free_seats(rid, mid)}
        said = []
        for piece in house.pieces:
            kind = kinds.get(piece["type"])
            if piece["room"] != rid or "wall" in piece or kind is None:
                continue
            standing = set(kind.get("interactions", [])) & set(interactions.STANDING)
            if piece["id"] in free or standing:
                marks[piece["id"]] = piece
                said.append(f"{furniture.kind_name(piece, kinds)} [{piece['id']}]")
        marks[rid] = None
        lines.append(f"- {room.get('name') or rid} [{rid}]：{'、'.join(said) or '空着'}")
    return "\n".join(lines), marks

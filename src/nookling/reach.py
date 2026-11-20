"""对外: what of the outside a member can reach, in one place (2026-11-10).

Three things reach out: the tools on the furniture (each source switched on or off on its own), the reading list
the app fetches, and the sayings kept from comment sections. The owner can switch the reading list and the sayings
off, or take the whole home offline. Whatever is off is off everywhere: not offered, not fetched, not shown.

The same answer goes into every prompt, the life prompt, the chat and the notes: what she can reach now, and what
she really did out there lately, from the record of what she did. With nothing to reach, any "I just watched..."
is made up. Such a line is not kept as something she lived through: it is set aside (stale), where the owner can
still see it and bring it back. One she may have lived is kept: when she did go out lately, or runs on a CLI with
tools, whose steps in a chat are not recorded here.

What the owner switched off, she knows the owner did, and when (the author, 2026-11-10): she may grumble about it in
the chat, ask the owner to switch it back on, or pass the time with the others. Said once or twice, not every turn.
"""

from __future__ import annotations

import json
import re
import time

from .db import Database

KEY = "reach"
NEWS = "reach_news"  # the owner's latest switches, for the family to hear of: [{"at", "what"}]
NEWS_FOR = 12 * 3600
NEWS_KEPT = 5
DEFAULTS = {"offline": False, "reading": True, "sayings": True}
LATELY = 36 * 3600  # what she did out there this recently is what she may say she saw
SHOWN = 4  # of those, the latest this many are shown her
SHOWN_CHARS = 50

NOTHING = "现在视频、帖子、网站都打不开，阅读清单也读不了，想看也看不了。"
NO_TOOLS = "现在视频、帖子、网站都打不开（工具没开），只有家里的阅读清单还能读。"
RULE = "没真做过的，不要说成看过、刷到过、读过；想看就说想看。"
# What the owner did, as she hears it; {owner}: what she calls the owner.
SWITCHED = {
    ("offline", True): "{owner}把家里断网了，工具、阅读清单都用不了",
    ("offline", False): "{owner}把网又打开了",
    ("reading", False): "{owner}关了阅读清单",
    ("reading", True): "{owner}把阅读清单打开了",
    ("tools", False): "{owner}把工具都关了",
    ("tools", True): "{owner}把工具打开了",
}
BY_OWNER = (
    "这是{owner}关的。觉得没劲可以在群里说一句，想要就找{owner}问能不能打开，也可以和家里人聊聊、自己找点事做；"
    "说一两次就够了，不用老提。"
)

# Saying she saw something out there: a video, a post, something on a site. Reading an article from the reading list
# says 读了《…》, which is not this.
SAW = re.compile(
    r"(刷到|刷了|看了|看到|点开|听了|搜到|追了|翻到)[^，。；！？\n]{0,15}?"
    r"(视频|帖子|直播|吃播|评论区|短片|纪录片|番剧|网页)"
    r"|(在|上)(b站|哔哩哔哩|小黑盒|youtube|油管|网上)"
    r"|(b站|小黑盒|youtube|油管)上",
    re.I,
)
# Memories made of what she said or wrote; those from what she did (activity:) or the owner's word are not checked.
CHECKED = ("message:", "talk:", "note:", "tag")


def settings(db: Database) -> dict:
    """The switches, and ``feeds_off``: the reading list's feeds switched off one by one (2026-11-10)."""
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    saved = json.loads(row["value"]) if row else {}
    out = {k: bool(saved.get(k, v)) for k, v in DEFAULTS.items()}
    return {**out, "feeds_off": [int(f) for f in saved.get("feeds_off", [])]}


def change(db: Database, body: dict) -> dict:
    """``{offline|reading|sayings: bool}``, or ``{"feed": {"id", "on"}}`` for one feed of the reading list."""
    before = settings(db)
    now = {**before, **{k: bool(body[k]) for k in DEFAULTS if k in body}}
    if isinstance(body.get("feed"), dict):
        fid = int(body["feed"].get("id") or 0)
        if not db.one("SELECT 1 FROM feeds WHERE id = ?", (fid,)):
            raise ValueError("没有这个订阅")
        off = set(now["feeds_off"]) - {fid} if body["feed"].get("on") else set(now["feeds_off"]) | {fid}
        known = {r["id"] for r in db.all("SELECT id FROM feeds")}
        now["feeds_off"] = sorted(off & known)
    _put(db, KEY, now)
    for k in ("offline", "reading"):  # the sayings are only a manner of speaking: nothing to hear of
        if now[k] != before[k]:
            switched(db, k, now[k])
    return now


def _put(db: Database, key: str, value) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def switched(db: Database, what: str, on: bool, now: float | None = None) -> None:
    """The owner switched ``what`` (offline, reading, tools) on or off: news for the family."""
    row = db.one("SELECT value FROM home WHERE key = ?", (NEWS,))
    kept = json.loads(row["value"]) if row else []
    kept = [*kept, {"at": time.time() if now is None else now, "what": what, "on": on}][-NEWS_KEPT:]
    _put(db, NEWS, kept)


def tools_switched(db: Database, before_on: int, after_on: int) -> None:
    """Tool sources switched one by one: news when the last goes off, or the first comes back on."""
    if before_on and not after_on:
        switched(db, "tools", False)
    elif after_on and not before_on:
        switched(db, "tools", True)


def news(db: Database, owner_calls: str, now: float | None = None) -> str:
    """What the owner switched lately, as she hears of it: "3 小时前小林把家里断网了"."""
    now = time.time() if now is None else now
    row = db.one("SELECT value FROM home WHERE key = ?", (NEWS,))
    said = []
    for n in json.loads(row["value"]) if row else []:
        if now - n["at"] > NEWS_FOR or (n["what"], n["on"]) not in SWITCHED:
            continue
        hours = int((now - n["at"]) // 3600)
        when = "刚才" if hours < 1 else f"{hours} 小时前"
        said.append(when + SWITCHED[(n["what"], n["on"])].format(owner=owner_calls))
    return "；".join(said)


def by_owner(db: Database, *, tools: bool, reading: bool) -> bool:
    """Is what she can't reach the owner's doing: offline, the reading list off, or every tool source off (not a
    tool out of her reach by the furniture, or used enough today)."""
    from . import tools as tools_mod

    s = settings(db)
    if s["offline"]:
        return True
    tools_off = not tools and not any(x.get("enabled") for x in tools_mod.servers(db))
    reading_off = not reading and not s["reading"]
    return tools_off or reading_off


def offline(db: Database) -> bool:
    return settings(db)["offline"]


def reading_on(db: Database) -> bool:
    s = settings(db)
    return not s["offline"] and s["reading"]


def feed_on(db: Database, fid: int) -> bool:
    return fid not in settings(db)["feeds_off"]


def sayings_on(db: Database) -> bool:
    s = settings(db)
    return not s["offline"] and s["sayings"]


def any_tools(db: Database) -> bool:
    """A tool anyone could use, before the furniture and the day's limits."""
    from . import platforms, tools

    return not offline(db) and any(
        s.get("enabled") and platforms.ready(s) and any(t["mode"] == "read" for t in s["tools"])
        for s in tools.servers(db)
    )


def view(db: Database) -> dict:
    from . import tools

    s = settings(db)
    feeds = [
        {"id": f["id"], "title": f["title"], "url": f["url"], "items": f["items"], "error": f["error"],
         "fetched": f["fetched"], "on": f["id"] not in s["feeds_off"]}
        for f in db.all(
            "SELECT f.*, (SELECT count(*) FROM items i WHERE i.feed = f.id) AS items FROM feeds f ORDER BY f.id"
        )
    ]  # fmt: skip
    on = sum(1 for x in tools.servers(db) if x.get("enabled"))
    from . import sayings

    kept = sayings.read(sayings.home_file(db))
    latest = [{"text": k.get("text", ""), "why": k.get("why", "")} for k in kept[-5:][::-1]]
    return {**s, "feeds": len(feeds), "feed_list": feeds, "tools_on": on, "sayings_kept": len(kept),
            "sayings_latest": latest}  # fmt: skip


def did(db: Database, member_id: str, now: float | None = None) -> list[dict]:
    """What she really did out there lately, the latest first: tools she used, articles she read."""
    now = time.time() if now is None else now
    return db.all(
        "SELECT at, action, summary FROM activities WHERE member = ? AND action IN ('use', 'read', 'tool') "
        "AND status = 'done' AND at >= ? ORDER BY at DESC",
        (member_id, now - LATELY),
    )


def told(db: Database, member_id: str, *, tools: bool, reading: bool, now: float | None = None) -> str:
    """For her prompt: what she can reach now (``tools``, ``reading``: what is offered her), what she really did
    out there lately, and that nothing else is to be said as seen."""
    from . import cards, homeclock, members, owner

    member = members.get(db, member_id)
    calls = cards.calls(member, owner.name(db) or "主人") if member else owner.name(db) or "主人"
    if tools:
        can = ""
    elif reading:
        can = NO_TOOLS
    else:
        can = NOTHING
    if not (tools and reading) and by_owner(db, tools=tools, reading=reading):
        can += BY_OWNER.format(owner=calls)
    lines = [f"[外面] {can}{RULE}"]
    heard = news(db, calls, now)
    if heard:
        lines.insert(0, f"[家里刚变的] {heard}。")
    done = [d for d in did(db, member_id, now) if d["action"] != "tool"][:SHOWN]
    if done:
        said = [f"{homeclock.at(db, d['at']).strftime('%m-%d %H:%M')} {d['summary'][:SHOWN_CHARS]}" for d in done]
        lines.append("[你这一天半真做过的] " + "；".join(said))
    else:
        lines.append("[你这一天半真做过的] 没用过工具，也没读过阅读清单。")
    return "\n".join(lines)


def unfounded(db: Database, member_id: str, text: str, source: str, now: float | None = None) -> bool:
    """A memory of seeing something out there that she can't have seen: kept aside, not as her experience."""
    if not source.startswith(CHECKED) or not SAW.search(text):
        return False
    nobody_could = not any_tools(db) and not reading_on(db)
    if nobody_could:
        return True
    others = [r["name"] for r in db.all("SELECT name FROM members WHERE id != ?", (member_id,))]
    if any(n and n in text for n in others):  # what someone else said she saw
        return False
    if did(db, member_id, now):
        return False
    from . import members

    member = members.get(db, member_id)
    on_cli = member is not None and members.runs_on(db, member).get("kind") not in ("openai", "anthropic")
    return not (on_cli and any_tools(db))  # a CLI's tool steps in a chat are not recorded here

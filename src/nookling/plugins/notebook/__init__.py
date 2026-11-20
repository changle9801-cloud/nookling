"""写笔记的习惯: notes were on her menu all along, and she hardly ever chose them (6 of 604 in a week, none from Claude
or Codex). The notes she did write came from something that stayed with her after looking at it. So, while this is on,
when a plain turn comes and something from the last few hours is still with her, she goes to her desk and writes about
it instead of deciding what to do next. It takes the place of that turn, so it adds no calls of its own.

At most once a day each, counting the notes she wrote by herself. Nothing to say: she writes nothing, and that is fine.
Off, nothing changes. The notes themselves stay in the core: readings, drawings and the helpers keep theirs there too.
"""

from __future__ import annotations

from ... import homeclock, members
from ...db import Database
from .. import Activity, Plugin

WORD = "notebook"
TRIGGER = "刚才的事还在想"
WITHIN = 3 * 3600  # seconds: how long something counts as just now
LEAD = """\
刚才的事你还在想：{what}
去书桌前把它写下来吧，写它在你心里留下了什么。真没什么想写的，text 留空就好，不用凑。"""


def _rank(m: dict) -> int | None:
    """What stays with her most: what she found out, what she kept of what she looked at, what she read (which already
    has its write-up). None: not this kind of thing."""
    if m["text"].startswith("弄明白了「"):
        return 0
    if m["source"].startswith("activity:"):
        return 1
    if m["source"].startswith("note:") and m["text"].startswith("读了《"):
        return 2
    return None


def _on_her_mind(db: Database, member_id: str, now: float) -> str:
    rows = db.all(
        "SELECT text, source FROM memories WHERE member = ? AND layer = 'experience' AND status = 'active' "
        "AND created >= ? ORDER BY id DESC",
        (member_id, now - WITHIN),
    )
    ranked = [(rank, m["text"]) for m in rows if (rank := _rank(m)) is not None]
    return min(ranked, key=lambda x: x[0])[1] if ranked else ""  # the newest of the kind that stays most


def turn(db: Database, member: dict, now: float) -> dict | None:
    """What she does with a plain turn while this is on, or None: she decides as always."""
    start = homeclock.start_of_day(db, now)
    if db.one("SELECT 1 FROM activities WHERE member = ? AND action = 'note' AND at >= ?", (member["id"], start)):
        return None
    what = _on_her_mind(db, member["id"], now)
    return {"word": WORD, "trigger": TRIGGER, "details": {"what": what}} if what else None


async def run(life, member: dict, decision: dict) -> tuple[str, str]:
    what = str(decision.get("what") or decision.get("topic") or decision.get("reason") or "")
    family = [m for m in members.all_(life.db) if m["at_home"]]
    return await life._note(member, family, what, lead=LEAD.format(what=what))


PLUGIN = Plugin(
    name="notebook",
    title="写笔记的习惯",
    tagline="看完一件事，坐下来写几句",
    i18n={
        "en": {
            "title": "Note-writing habit",
            "tagline": "After something stays with her, she sits down and writes",
            "about": (
                "When something she just looked at, read or found out is still with her, her next free turn goes to "
                "writing about it at her desk, at most once a day each. If she has nothing to say, she writes nothing. "
                "It takes the place of that turn, so it adds no calls of its own. Off, she chooses for herself as "
                "before."
            ),
        }
    },
    about=(
        "她刚看完、读完或弄明白的事还在心里时，下一个空闲的回合就去书桌写下来，每人每天最多一次。"
        "真没什么想写的就不写。它占的是原本的那个回合，不额外多花调用。关掉后，和原来一样由她们自己选。"
    ),
    activities={WORD: Activity(label="写日记", line=lambda db, member: None, run=run, records="note")},
    turn=turn,
)

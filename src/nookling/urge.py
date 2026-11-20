"""How much a member wants to speak right now, and why.

When a message lands, everyone who may speak gets an Urge for it: named reasons added up, then multiplied by
modifiers, a chance from 0 to 1. The room rolls the dice for each and lets the most eager speak first. The
moderator's pick between equals is an Urge too. This module only does the sums, so each decision can be
explained ("大阪 0.35（接她的话 0.4 + 底子 0.05；×活跃度高 1.3 ×这轮说过 1 句 0.6）").

Moved over from the old project as it was, without what belonged to sleep schedules and memories.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Wanting to speak about the latest message: reasons, added up...
PENDING = 0.2  # the message that opened the round (the owner's, or a member's) she hasn't answered yet
TO_ALL = 0.35  # ...and it spoke to everyone ("你们", "大家")
ANSWERING = 0.6  # the owner goes on talking to her without an @
NAMED = 0.5  # a member's message calls her by name
FOLLOWS = 0.4  # a member's message goes right after hers (often against it); once a round
ASKED = 0.4  # someone asked her something and she hasn't spoken since, whatever the latest line is about
TOLD = 0.25  # someone just told the family something at length: people say something back (0.45 had everyone
# turn to each new story at once, 2026-11-08)
CARE = 0.35  # what is being said touches something she cannot put down
IN_THREAD = 0.1  # she said something in the last few messages: friends keep talking in pairs
BRIEF = 0.3  # the owner only said "嗯": wanting to answer it at all is this much less
INTEREST = 0.2  # the topic matches what she likes
BASE = 0.05  # nothing in particular, she may still chip in
# ...then multiplied.
ACTIVITY = {"low": 0.6, "normal": 1.0, "high": 1.3}
TIRED = 0.6  # for every line she already said this round
DEFAULT_LIVELINESS = 0.5  # the follow-up chance at which the numbers above apply as they are

# Between equally eager members the moderator picks: chattier ones and those into the topic more often.
PICK_WEIGHTS = {"low": 0.5, "normal": 1.0, "high": 2.0}
INTEREST_WEIGHT = 3

ACTIVITY_NAMES = {"low": "低", "normal": "中", "high": "高"}


@dataclass
class Urge:
    member: str  # display name
    parts: list[tuple[str, float]]  # reasons to speak, added up
    factors: list[tuple[str, float]] = field(default_factory=list)  # multiplied in, in order
    cap: float | None = 1.0  # a chance stops at 1; a pick weight has no cap
    sure: bool = False  # the room is set to everyone talking: always wants to (still ranked by raw)

    @property
    def raw(self) -> float:
        """Uncapped: how much, for putting the most eager first."""
        v = sum(n for _, n in self.parts)
        for _, f in self.factors:
            v *= f
        return v

    @property
    def value(self) -> float:
        if self.sure:
            return 1.0
        return max(0.0, self.raw if self.cap is None else min(self.raw, self.cap))

    def explain(self) -> str:
        parts = " + ".join(f"{name} {n:g}" for name, n in self.parts)
        factors = "".join(f" ×{name} {f:g}" for name, f in self.factors if f != 1)
        sure = "；热闹程度拉满" if self.sure else ""
        return f"{self.member} {self.value:.2f}（{parts}{'；' + factors.strip() if factors else ''}{sure}）"


def _activity(member: dict) -> str:
    return member.get("activity") or "normal"


def _activity_name(member: dict) -> str:
    level = _activity(member)
    return f"活跃度{ACTIVITY_NAMES.get(level, level)}" + ("（省着花）" if member.get("paced") else "")


def wants_to_speak(
    member: dict,
    *,
    pending: bool,
    replies: int,
    answering: bool,
    to_all: bool,
    named: bool,
    follows: bool,
    interested: bool,
    said: int,
    liveliness: float,
    crowding: float,
    owner: str,
    brief: bool = False,
    in_thread: bool = False,
    asked: bool = False,
    told: bool = False,
    care: bool = False,
    fondness: float = 0.0,
    of: str = "",
) -> Urge:
    """How much she wants to say something now that the latest message has landed.

    ``replies``: replies already started since the message that opened the round; the more there are, the less
    a further answer to that message is needed (``crowding`` per reply). ``said``: lines she already said this
    round. ``liveliness`` scales everything (the follow-up chance over DEFAULT_LIVELINESS: 0 means only owed
    answers; at a follow-up chance of 1 everyone always wants to, until their turns run out).
    """
    parts = []
    if pending:  # answering the opening message: less needed the more have already
        crowd = crowding ** max(0, replies - 1)
        parts.append(("还没回这条", PENDING * crowd))
        if to_all:
            parts.append(("说给大家", TO_ALL * crowd))
    if answering:
        parts.append((f"刚和{owner}说话的是她", ANSWERING))
    if named:
        parts.append(("被家人喊名字", NAMED))
    elif follows:
        parts.append(("接她的话", FOLLOWS))
    if asked:
        parts.append(("有人问了她还没回", ASKED))
    if told:
        parts.append(("有人讲了一大段", TOLD))
    if in_thread:
        parts.append(("在这段对话里", IN_THREAD))
    if care:
        parts.append(("说到她放不下的事", CARE))
    if interested:
        parts.append(("对上兴趣", INTEREST))
    parts.append(("底子", BASE))
    level = _activity(member)
    factors = [(_activity_name(member), ACTIVITY.get(level, 1.0))]
    if fondness:  # who just spoke: she answers some more readily than others (0.2 = a fifth keener)
        factors.append((f"爱接{of}的话" if fondness > 0 else f"懒得接{of}的话", 1 + fondness))
    if said:
        factors.append((f"这轮说过 {said} 句", TIRED**said))
    if brief and pending:
        factors.append((f"{owner}只是应了一声", BRIEF))
    if liveliness != 1:
        factors.append(("热闹程度", liveliness))
    return Urge(member["name"], parts, factors, sure=liveliness >= 1 / DEFAULT_LIVELINESS)


def interested(member: dict, text: str, words: list[str] | None = None) -> bool:
    """What she is into comes up in the text. ``words``: what to find it by (tastes.like_words); without them, the
    likes written on her card, as it was before she had any of her own."""
    if words is not None:
        return any(w in text for w in words)
    terms = re.split(r"[\s,，、;；/|（）()。]+", (member.get("interests") or "").casefold())
    return any(len(term) >= 2 and term in text for term in terms)


def pick_weight(member: dict, text: str, words: list[str] | None = None) -> Urge:
    """How likely she is the one picked among equally eager members (not a chance)."""
    level = _activity(member)
    factors = [("对上兴趣", INTEREST_WEIGHT)] if interested(member, text, words) else []
    return Urge(member["name"], [(_activity_name(member), PICK_WEIGHTS.get(level, 1.0))], factors, cap=None)

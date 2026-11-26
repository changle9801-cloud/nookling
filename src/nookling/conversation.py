"""The family chat at home: who speaks next, asking her, and keeping what was said.

Moved over from the old project's round loop. When a message lands, everyone who may speak rolls the dice for it
(urge.py) and the most eager goes first; whoever was @-ed is owed an answer and goes before the rest; the
message that opened the round always gets an answer, even if nobody especially wants to; a member may pass;
each has a few turns per round. A new message from the owner starts the round over. A slow model does not hold
the others up: after ``slow_after`` seconds another may start, up to ``max_parallel`` at once.

What the old loop also did for Telegram, stickers, drawings, sleep and corrections comes back with the steps
that bring those features, as hooks rather than inside this loop.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections import Counter, deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace

from . import (
    budget,
    cards,
    cares,
    chat_prompts,
    door,
    gateway,
    homeclock,
    jokes,
    looks,
    members,
    memory,
    owner,
    plugins,
    reach,
    reading,
    sayings,
    skills,
    tastes,
    threads,
    tools,
    transcript,
    urge,
    views,
)
from .db import Database
from .repetition import repeated_bits
from .transcript import OWNER, Message, find_mentions

log = logging.getLogger(__name__)

MAX_HISTORY = 400  # messages kept in memory
CONTEXT = 30  # most recent messages a member is shown on her turn
ANSWERING_SECONDS = 600  # the owner speaks right after a member: likely talking to that member,
ANSWERING_QUIET_SECONDS = 3 * 3600  # (longer when she was answering the owner and it stayed quiet since)
ANSWERING_STREAK = 2  # who usually answers first, unless she already did this many times in a row
# "你们…", "大家…": the owner talks to the whole family, so more members chime in.
TO_ALL = re.compile(r"你们|大家|各位|所有人|都在")
# "嗯", "好的", "哈哈": the owner only acknowledges; one answer is plenty.
BRIEF = re.compile(r"^\s*(?:嗯+|哦+|噢+|喔+|好+的?|行|ok|okay|哈+|嘿+|h{2,}|收到|了解|知道了)[\s。.!！~～…]*$", re.I)
THREAD = 3  # goes back that count as "she is in this exchange"; a go is someone's lines in a row
TOLD_LINES = 4  # a go this long is someone telling the family something: those who see it want to answer
GO_GAP = 120  # seconds between two lines of the same go
OWN_KEPT = 60  # lines she said of her own accord, kept to see whether someone takes them up
READ_AT_MOST = 25.0  # seconds to read what was said, however long
TYPE_AT_MOST = 8.0  # seconds to type a line, however long
DECISIONS_KEPT = 120  # recent dice rolls, owed answers and outcomes with their reasons
REPORTED_MESSAGES = 6  # messages shown under "刚才谁想说话"
NOTICES_KEPT = 20
LATE_SECONDS = 600  # a line this old has been talked past: wanting to answer it now is this much less
LATE_URGE = 0.5
WAITING_HOURS = 3  # a question put to her that she hasn't answered is told her for this long...
WAITING_TOLD = 3  # ...and this many times at most: whether to answer is up to her
WAITING_SHOWN = 3  # questions told at once
FOLLOWS_WITHIN = 900  # seconds: a question this soon after someone's line is put to her
TOPICS_WITHIN = 3600  # seconds back that topics are shown her, to carry on rather than start another
# A line in the middle of a round that turns to something else (lively.md, 118): 「对了 刚才看到个标题说 Anthropic 上市
# 了 @Claude 学姐你那边要发大财了吗」 went into the topic of the cats before it, so nobody thinking it over later saw
# it was there to carry on, and nothing gave it the while a new topic has before another comes in.
TURNS_TO = re.compile(r"^\s*(?:@\S+\s*)*(?:诶\s*)?(?:对了|话说|说起来|顺便问|顺便说)")
TOPICS_SHOWN = 3
SAID_ALREADY = 0.5  # of a held line's pairs of characters in what she said since: she has said it (lively.md, 85)
# ...or its opening sentence near enough word for word, or a name in it (a game's, a book's) she has said since: a
# held line that went on about the same find in other words came out a second time (lively.md, 130).
SAID_OPENING = 0.7
SAID_BEFORE = 600  # seconds before she meant to say it that count too: said in the round she was just in
_OPENING = re.compile(r"[。！？?\n]")
_NAMES = re.compile(r"《[^》]{2,}》|[A-Za-z][A-Za-z0-9'’&:.\-]*(?:\s+[A-Za-z0-9][A-Za-z0-9'’&:.\-]*)*")
NAME_LETTERS = 6  # a run of Latin letters this long at least is a name (Steam, town and iPad are not)
NAME_KEY = 12  # characters of a name looked for: 「Brick by Brick」 said is the same game as its whole title
TOPIC_WORDS = 120  # characters of a line, in the list of topics: whole, since a half one came back half (lively.md, 85)

# (member, system prompt, turn prompt) -> her raw answer. Raises gateway.ModelError or members.BadMember.
Asker = Callable[[dict, str, str], Awaitable[str]]


@dataclass
class RoundConfig:
    max_turns: int = 3  # lines each member may say per round
    pass_consumes_turn: bool = False
    slow_after: float = 8.0  # seconds before another may start while one is still thinking...
    max_parallel: int = 2  # ...with no more than this many thinking at once
    # After the first reply to a message, the chance that someone else chimes in, and how much that chance
    # shrinks for every further reply. Being @-ed always gets an answer. 1.0 and 1.0: everyone may speak.
    follow_up_chance: float = 0.5
    follow_up_decay: float = 0.4
    line_pause: tuple[float, float] = (0.6, 1.8)  # seconds between the messages one reply goes out as
    typing: float = 0.0  # characters a second she types at, on top of that; 0: no such wait
    read_pause: tuple[float, float] = (0.0, 0.0)  # seconds others take to read what was said before anyone answers...
    reading: float = 0.0  # ...and characters a second on top of that; 0: no such wait
    hold_floor: float = 0.0  # seconds nobody else starts while someone called on is answering; 0: they may
    # Who sees a line as it lands (lively.md, 13). 1.0: everyone, always looking at the chat. Called by name, spoken to
    # all, or in the middle of the exchange, she sees it. Otherwise she looks in later, between these many seconds on.
    sees_owner: float = 1.0
    sees_member: float = 1.0
    look_later: tuple[float, float] = (300.0, 1800.0)
    # Something of her own to say (a find, a word after a note) waits until nobody else has spoken for this many
    # seconds, and is dropped if no such gap comes in ``held_for``. 0: said at once, or not at all mid-round.
    gap: float = 0.0
    held_for: float = 1800.0
    # A new topic of hers waits until the last one someone brought up is this many seconds old: one every few minutes
    # left each a minute and a half before the next took everyone away (2026-11-08). 0: no such wait. Carrying on
    # what was said (said to someone) doesn't wait.
    topic_room: float = 0.0


@dataclass
class _Turn:
    speaker: dict
    task: asyncio.Task
    prev_cursor: int  # restored if the call fails, so the messages count as unseen again
    about: Message | None = None  # the message she was picked to answer
    asked: list[int] = field(default_factory=list)  # questions she was told are waiting for her, with this turn
    holds: bool = False  # she was called on: the others wait for her
    started: float = 0.0


@dataclass
class _RoundState:
    turns: dict[str, int] = field(default_factory=dict)  # lines said this round count down from max_turns
    last_speaker: str | None = None
    passed: set[str] = field(default_factory=set)  # passed since the last real message
    failed: set[str] = field(default_factory=set)  # errored this round; not retried
    started: int = 0  # replies started since the message that opened the round
    spoke: set[str] = field(default_factory=set)  # answered the opening message already
    said: dict[str, int] = field(default_factory=dict)  # lines each said this round
    queue_for: int | None = None  # the message the line below was rolled for
    queue: list[tuple[float, str]] = field(default_factory=list)  # (how much, who) wants to speak about it
    floor: list[tuple[float, str]] = field(default_factory=list)  # everyone, for when nobody wants to
    granted: set[str] = field(default_factory=set)  # owed an answer: @-ed and not yet spoken
    only: str | None = None  # the round is hers alone, until she speaks
    talked_back: set[str] = field(default_factory=set)  # one comeback each per round, so two can't go on forever
    keen: dict[str, float] = field(default_factory=dict)  # wanted to answer the opening message, not done yet
    weighed: set[str] = field(default_factory=set)  # already rolled for answering the opening message
    to_all: bool = False  # the owner spoke to everyone ("你们", "大家")
    brief: bool = False  # the owner only acknowledged something ("嗯")
    saw: dict[tuple[int, str], bool] = field(default_factory=dict)  # (line, who): whether she noticed it land
    read_by: float = 0.0  # loop time when the others have read what was just said


class Conversation:
    def __init__(
        self,
        db: Database,
        *,
        ask: Asker | None = None,
        config: RoundConfig | None = None,
        rng: random.Random | None = None,
        listener: Callable[[dict], None] | None = None,
        gate: Callable[[str, bool], str | None] | None = None,
        whereabouts: Callable[[dict, list[dict]], str] | None = None,
    ):
        self.db = db
        self.listener = listener  # told about every new message, change in who is thinking, and notice
        # gate(member id, background): None if she may take a turn now, else why not (the budget, say).
        self.gate = gate
        # whereabouts(speaker, family): where everyone is and what she was just doing, told her with each turn.
        self.whereabouts = whereabouts
        # wants(member, word, details): she took something on in the chat that a plugin's activity does (drawing
        # a picture she was asked for); started in the background.
        self.wants: Callable[[dict, str, dict], None] | None = None
        # goes(member, room name): she said she'd go to a room of the house ([去:书房]); she walks there.
        self.goes: Callable[[dict, str], None] | None = None
        # looks(member, name): she said she'd go and look at someone ([去看:Grok]); she goes over and looks.
        self.looks: Callable[[dict, str], None] | None = None
        # views(member, name): she said she'd look at how someone looks ([看样子:Grok]); the picture of her model.
        self.views: Callable[[dict, str], None] | None = None
        # taken_up(member id, what she said, who answered): something she brought up of her own accord, and
        # someone in the family took it up. Once for each.
        self.taken_up: Callable[[str, str, dict], None] | None = None
        self.own: dict[int, tuple[str, str]] = {}  # message id -> (who, all she said): her own, not yet taken up
        # The house, and how to tell open pages: using a tool on a piece of furniture, she walks over to it.
        self.house = None
        self.tell: Callable[[dict], None] | None = None
        # busy_now(): who is in the middle of something; she looks at the chat when she is done (free).
        self.busy_now: Callable[[], set[str]] = set
        self._looking: str | None = None  # the one who has just looked up: the round is hers, until she speaks
        self.look_at: dict[str, float] = {}  # who missed something, and when she will look in
        self.glancing: set[str] = set()  # who is looking at the chat because she came to it, this round
        self.told_waiting: Counter[tuple[str, int]] = Counter()  # (who, question): times she was told it waits for her
        self.held: list[tuple[str, str, float]] = []  # (who, what, since): hers to say, waiting for a gap
        self._background = False  # the round going on was started by a member, not the owner
        self.ask = ask or self._ask_model
        self.config = config or RoundConfig()
        self.rng = rng or random.Random()
        self.messages: list[Message] = transcript.load(db, MAX_HISTORY)
        # Members have read everything said before this start; after that, each keeps her own place.
        self._read_up_to = self.messages[-1].id if self.messages else 0
        self.cursors: dict[str, int] = {}
        self.thinking: dict[str, tuple[str, float]] = {}  # member id -> (name, since)
        self.decisions: deque[dict] = deque(maxlen=DECISIONS_KEPT)
        self.notices: deque[dict] = deque(maxlen=NOTICES_KEPT)  # shown in the chat, never to the members
        self.affinity: dict[str, dict[str, float]] = {}  # who answers whom more readily: -0.2 to 0.3
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._restart = False

    # --- the owner talks -------------------------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def say(self, text: str, *, via: str = "", image: str = "", addressed: Sequence[str] = ()) -> Message:
        """The owner says something; the family answers in the background. Call from the event loop.
        ``via``: a bridge it came through; ``image``: a picture with it; ``addressed``: members it answers
        (a reply to one of their messages over there), who speak first as if named."""
        door.open_up(self.db)  # from the page or from a bridge: the owner is here
        family = self._family()
        mentions = list(dict.fromkeys([*find_mentions(text, family, from_owner=True), *addressed]))
        message = self._append(OWNER, owner.name(self.db) or "主人", text.strip(), mentions, via=via, image=image)
        if self.busy:
            self._restart = True
            self._wake.set()
        else:
            self._task = asyncio.get_running_loop().create_task(self._run_round())
        return message

    def post(self, member_id: str, text: str, image: str = "", *, anyway: bool = False) -> Message | None:
        """A member says something of her own accord (the scheduler's 在群里说; a moment of a game she plays, with
        its picture: ``image``, a file in images/). The chat it sets off is background. Never in the middle of a
        round: returns None then, and nothing is said; unless ``anyway`` (a picture someone is waiting for), which
        joins the round going on."""
        if self.busy and not anyway:
            return None
        family = self._family()
        member = next((m for m in family if m["id"] == member_id), None)
        if member is None:
            return None
        text = chat_prompts.echo_off(text, member["name"])
        if not text:
            return None
        lines = [text] if image else chat_prompts.split_lines(text)
        # Said to someone (@乙, or 「乙，回你那句」): an answer to her, not something of her own to show.
        named = [[m for m in find_mentions(line, family, from_owner=False) if m != member_id] for line in lines]
        addressed = self._says_to(member_id, text, family) or any(named)
        for line, mentions in zip(lines, named, strict=True):
            # What she brought up is marked, so she can be shown later that the family has heard it.
            via = "" if addressed else transcript.OWN
            message = self._append(member_id, member["name"], line, mentions, image=image, via=via)
            self.own[message.id] = (member_id, text)
        if addressed:
            self.own = {k: v for k, v in self.own.items() if v != (member_id, text)}
        for old in list(self.own)[:-OWN_KEPT]:
            del self.own[old]
        if not self.busy:
            self._task = asyncio.get_running_loop().create_task(self._run_round())
        return message

    def to_owner(self, member_id: str, text: str) -> Message | None:
        """She came to find the owner on the desktop (desk.py, lively.md, 127): what she says to them is said here,
        in the family chat, and sets nobody else talking; it is the owner's to answer. None if nothing is said."""
        member = next((m for m in self._family() if m["id"] == member_id), None)
        if member is None:
            return None
        text = " ".join(chat_prompts.echo_off(text, member["name"]).split())
        if not text:
            return None
        return self._append(member_id, member["name"], text, [], via=transcript.DESK)

    def offer(self, member_id: str, text: str) -> Message | bool:
        """She has something of her own to say: a find, a word after a note. Said now if nobody else is in the
        middle of talking (the Message); else it waits for a gap (True) and is dropped if none comes. False:
        nothing was said and nothing waits."""
        text = text.strip()
        if not text:
            return False
        now = time.time()
        if (self.config.gap <= 0 or self._gap(member_id, now)) and self._room(member_id, text, now):
            return self.post(member_id, text) or False
        # Her latest in place of what she held before (lively.md, 130): the same find, looked up again while the
        # first was waiting, went out twice ten minutes apart.
        self.held = [h for h in self.held if h[0] != member_id]
        self.held.append((member_id, text, now))
        return True

    @staticmethod
    def _says_to(member_id: str, text: str, family: list[dict]) -> bool:
        """It opens with someone's name (「乙，回你那句」)."""
        others = [n for m in family if m["id"] != member_id for n in (m["name"], *m.get("aliases", ())) if n]
        return any(re.match(re.escape(n) + r"\s*[，,：:]", text, re.I) for n in others)

    def _room(self, member_id: str, text: str, now: float) -> bool:
        """A new topic has room: the last one someone brought up has had its while. Carrying on what was said, to
        someone, always has."""
        if self.config.topic_room <= 0:
            return True
        family = self._family()
        if self._says_to(member_id, text, family) or any(
            m != member_id for m in find_mentions(text, family, from_owner=False)
        ):
            return True
        last = next(
            (m for m in reversed(self.messages) if m.via == transcript.OWN or TURNS_TO.match(m.text)), None
        )  # one brought up in the middle of a round has its while too (lively.md, 118)
        return last is None or now - last.ts >= self.config.topic_room

    def open_topics(self, member_id: str, now: float | None = None) -> list[str]:
        """What the family talked about this past hour, topic by topic, and where each stopped: a round ends when
        nobody has more to say right then, and nothing ever went back to it (2026-11-08). For her to carry one on
        when she has something new for it, rather than start yet another."""
        now = time.time() if now is None else now
        topics: list[list[Message]] = []
        for m in self.messages:
            if now - m.ts >= TOPICS_WITHIN:
                continue
            prev = topics[-1][-1] if topics else None
            starts = (m.via == transcript.OWN and not (prev and prev.via == transcript.OWN
                      and prev.speaker_id == m.speaker_id and m.ts - prev.ts <= GO_GAP)) or (
                m.from_owner and not (prev and prev.from_owner)) or (
                not m.from_owner and m.via != transcript.OWN and TURNS_TO.match(m.text))  # fmt: skip
            if starts:
                topics.append([m])
            elif topics:
                topics[-1].append(m)
        if not topics:
            return []

        def cut(text: str) -> str:
            return text if len(text) <= TOPIC_WORDS else text[: TOPIC_WORDS - 1] + "…"

        lines = ["[这一个钟头群里聊过的]（停在哪的都有）"]
        for topic in topics[-TOPICS_SHOWN:]:
            first, last = topic[0], topic[-1]
            starter = "你" if first.speaker_id == member_id else first.speaker_name
            ago = max(1, int((now - last.ts) // 60))
            line = f"- {starter}起的头：「{cut(first.text)}」，{len(topic)} 句"
            if last is not first:
                who = "你" if last.speaker_id == member_id else last.speaker_name
                line += f"，停在{who}：「{cut(last.text)}」"
            lines.append(f"{line}（{ago} 分钟前）")
        # No example of how to open one (lively.md, 85): 「Grok，刚才那个…」 given as one came back as 「Codex 接你
        # 刚才。」 opening a line every hour.
        lines.append(
            "手上有新东西能接上哪个（又查到的、又想到的），就接着那个说，比再开个新话题自然；"
            "直接说那件事就行，想叫谁接就 @她。接不上就算了，不用硬接。"
        )
        return lines

    def _gap(self, member_id: str, now: float) -> bool:
        """Nobody else has said anything for a while, and no round is going on."""
        if self.busy:
            return False
        last = next((m for m in reversed(self.messages) if m.speaker_id != member_id), None)
        return last is None or now - last.ts >= self.config.gap

    def _say_held(self, now: float) -> bool:
        """One held word goes out once there is a gap; one that waited too long is dropped. True: one went out."""
        self.held = [h for h in self.held if now - h[2] <= self.config.held_for and not self._said_since(*h)]
        for held in self.held:
            if self._gap(held[0], now) and self._room(held[0], held[1], now):
                self.held.remove(held)
                return self.post(held[0], held[1]) is not None
        return False

    def _said_since(self, member_id: str, text: str, since: float) -> bool:
        """She has said this in the chat since she meant to (lively.md, 85): sent after, it came out a second time
        (「趴下了，蜷成一团睡着了」 at 07:22 in the round, again at 07:24 when the round was done). Said: at least
        half of its pairs of characters are in what she has said since (or just before, in the round she was in);
        or its opening sentence is, near enough; or a name in it is (lively.md, 130: 「Dirt Town」 talked over at
        10:02, her held line about it went out at 10:12). Something else she said leaves it be."""
        pairs = _pairs(text)
        mine = [m.text for m in self.messages if m.speaker_id == member_id and m.ts >= since - SAID_BEFORE]
        if not pairs or not mine:
            return False
        since_said = set().union(*(_pairs(t) for t in mine))
        family = {n.casefold() for m in self._family() for n in (m["name"], *m.get("aliases", ())) if n}
        opening = _pairs(" ".join(w for w in _OPENING.split(text.strip(), 1)[0].split() if w.lstrip("@").casefold()
                                  not in family))  # fmt: skip
        said = (
            len(pairs & since_said) >= SAID_ALREADY * len(pairs)
            or (len(opening) >= 6 and len(opening & since_said) >= SAID_OPENING * len(opening))
            or bool(_names(text, family) & _names(" ".join(mine), family, whole=True))
        )
        if said:
            log.info("held line dropped, she has said it since: %s", _preview(text, 30))
        return said

    def free(self, member_id: str) -> None:
        """She has finished what she was doing and looks at the chat: whatever she missed, she may answer."""
        self.look_at.pop(member_id, None)
        if not self._unseen_by(member_id):
            return
        self.glancing.add(member_id)
        if self.busy:
            self._wake.set()  # the round going on takes her in
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._looking = member_id
        self._task = loop.create_task(self._run_round())

    def _before(self, i: int) -> Message | None:
        """The line a member's line follows: the last one from anyone else, if it was just now."""
        m = self.messages[i]
        j = i - 1
        while j >= 0 and self.messages[j].speaker_id == m.speaker_id:
            j -= 1
        return self.messages[j] if j >= 0 and m.ts - self.messages[j].ts <= FOLLOWS_WITHIN else None

    def _asks_whom(self, i: int, family: list[dict], owner_name: str) -> list[str]:
        """Who a member's question is put to: whoever it names, else whoever she was just following."""
        m = self.messages[i]
        if m.from_owner or owner_name in m.text or not chat_prompts.is_question(m.text):
            return []
        named = [pid for pid in find_mentions(m.text, family, from_owner=True) if pid != m.speaker_id]
        before = self._before(i)
        return named or ([before.speaker_id] if before and not before.from_owner else [])

    def _waiting(self, member_id: str, now: float | None = None) -> list[int]:
        """Where the questions put to her are, oldest first: since she last spoke, not old, not told too often."""
        now = time.time() if now is None else now
        family = self._family()
        owner_name = owner.name(self.db) or "主人"
        found = []
        for i in range(len(self.messages) - 1, -1, -1):
            m = self.messages[i]
            if m.speaker_id == member_id or now - m.ts > WAITING_HOURS * 3600:
                break
            told = self.told_waiting[(member_id, m.id)]
            if told < WAITING_TOLD and member_id in self._asks_whom(i, family, owner_name):
                found.append(i)
        return found[:WAITING_SHOWN][::-1]

    def waiting_words(self, member_id: str, now: float | None = None) -> list[str]:
        """What is waiting for her, for a prompt. Told is told: it counts, so it stops coming up."""
        where = self._waiting(member_id, now)
        if not where:
            return []
        lines = ["[问你的话，你还没回]（回不回随你，不知道、不想回都行；隔了一阵才回的，带上是回谁的哪件事）"]
        for i in where:
            m = self.messages[i]
            self.told_waiting[(member_id, m.id)] += 1
            before = self._before(i)
            after = f"接着你说的「{before.text[:30]}」" if before and before.speaker_id == member_id else ""
            when = homeclock.world_at(self.db, m.ts).strftime("%H:%M")
            lines.append(f"- {when} {m.speaker_name}{after}问：{m.text[:100]}")
        return lines

    def glance(self, now: float | None = None) -> None:
        """Whoever missed something and has got to the time she looks in. One at a time: each may set off a round."""
        if door.shut(self.db):
            return
        now = time.time() if now is None else now
        if self._say_held(now):
            return
        for member_id, when in list(self.look_at.items()):
            if when <= now and member_id not in self.busy_now():
                self.free(member_id)
                return

    def notice(self, text: str) -> None:
        """A line in the chat for the owner only (what went wrong), never read by the members."""
        self._notice(text)

    async def wait_idle(self) -> None:
        while self.busy:
            await asyncio.shield(self._task)

    async def stop(self) -> None:
        if self.busy:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    def view(self, after_id: int = 0, latest: int = 60) -> dict:
        """What the page shows: messages (all after ``after_id``, else the latest), who is thinking, notices."""
        shown = transcript.after(self.db, after_id) if after_id else self.messages[-latest:]
        return {"messages": [m.to_json() for m in shown], "thinking": self._thinking(), "notices": list(self.notices)}

    def _thinking(self) -> list[dict]:
        return [{"id": mid, "name": name, "since": since} for mid, (name, since) in self.thinking.items()]

    def _tell(self, event: dict) -> None:
        if self.listener:
            try:
                self.listener(event)
            except Exception:  # noqa: BLE001 - a page that can't be told must never stop the chat
                log.exception("没能告诉页面")

    def _thinking_changed(self) -> None:
        self._tell({"type": "thinking", "thinking": self._thinking()})

    # --- the round ---------------------------------------------------------------------------------------------

    def _family(self) -> list[dict]:
        """Everyone at home, aliases as a list."""
        return [{**m, "aliases": json.loads(m["aliases"])} for m in members.all_(self.db) if m["at_home"]]

    async def _run_round(self) -> None:
        try:
            await self._round_loop()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("the round failed")
            self._notice("聊天出了点问题，这一轮先停下了。")

    def _new_state(self, opening: Message | None, last_speaker: str | None = None) -> _RoundState:
        state = _RoundState(last_speaker=last_speaker)
        state.only, self._looking = self._looking, None
        if state.only:
            # Whatever called her while she was away, she owes an answer to.
            state.granted.update(state.only for m in self._unseen_by(state.only) if state.only in m.mentions)
        if opening is not None:
            state.granted.update(opening.mentions)
            state.to_all = bool(TO_ALL.search(opening.text))
            if opening.from_owner:
                state.brief = bool(BRIEF.match(opening.text))
            else:  # a member's post opens the round: she has had her say
                state.spoke.add(opening.speaker_id)
                state.said[opening.speaker_id] = 1
        return state

    async def _round_loop(self) -> None:
        """Pick speakers until nobody has anything to add."""
        loop = asyncio.get_running_loop()
        opening = self.messages[-1] if self.messages else None
        state = self._new_state(opening)
        self._background = opening is not None and not opening.from_owner
        told_stop = False  # the owner has been told the chat budget is used up
        pending: dict[asyncio.Task, _Turn] = {}
        last_start = float("-inf")
        focus: Message | None = None  # the owner's message to answer after a restart
        try:
            while True:
                self._wake.clear()
                family = self._family()
                if self._restart:
                    self._restart = False
                    # A member may have posted after the owner's new message; still answer the owner's first.
                    focus = next((m for m in reversed(self.messages) if m.from_owner), None)
                    state = self._new_state(focus, state.last_speaker)
                    self._background = False
                    last_start = float("-inf")
                speaking = {t.speaker["id"] for t in pending.values()}
                latest = focus or self.messages[-1]
                forced = set(latest.mentions) | state.granted
                candidates = [
                    p
                    for p in family
                    if p["connection_id"] is not None
                    and state.turns.get(p["id"], self.config.max_turns) > 0
                    and p["id"] not in state.passed
                    and p["id"] not in state.failed
                    and p["id"] not in speaking
                    and p["id"] not in self.busy_now()
                    and (not state.only or p["id"] == state.only)
                    and self._unseen(p)
                    and self._sees(p, latest, state)
                ]
                if self.gate and candidates:
                    stopped = {c["id"]: self.gate(c["id"], self._background) for c in candidates}
                    if any(stopped.values()):
                        why = next(w for w in stopped.values() if w)
                        if not self._background and not told_stop:
                            held = [c["name"] for c in candidates if stopped[c["id"]]]
                            everyone = len(held) == len(candidates)
                            self._notice(f"{why}，{'家人们' if everyone else '、'.join(held)}先不回了。")
                            told_stop = True
                        for c in candidates:
                            if stopped[c["id"]]:
                                self._note("没轮到", c["name"], focus or self.messages[-1], stopped[c["id"]])
                                state.passed.add(c["id"])
                        candidates = [c for c in candidates if not stopped[c["id"]]]
                now_at = loop.time()
                # The owner's new words don't wait; everything else does: for whoever was called on to finish, and
                # for what was just said to be read.
                held_until = 0.0
                reading_until = 0.0
                if focus is None:
                    holds = [t.started + self.config.hold_floor for t in pending.values() if t.holds]
                    held_until = max((h for h in holds if h > now_at), default=0.0)
                    reading_until = state.read_by if candidates and state.read_by > now_at else 0.0
                room_for_more = bool(candidates) and len(pending) < self.config.max_parallel and not held_until
                speaker = None
                called_on = False
                if (
                    room_for_more
                    and not reading_until
                    and (not pending or now_at - last_start >= self.config.slow_after)
                ):
                    owed = [c for c in candidates if c["id"] in forced]  # whoever was @-ed goes first
                    if owed:
                        called_on = True
                        speaker = self._pick(owed, latest, state.last_speaker)
                        called = latest.from_owner and speaker["id"] in latest.mentions
                        self._note(
                            "欠的回答",
                            speaker["name"],
                            latest,
                            f"{latest.speaker_name}点了她" if called else "被家人 @，该她接着说",
                        )
                    else:
                        speaker = self._eager(candidates, latest, state)
                    room_for_more = speaker is not None  # else nobody wants to say anything about it
                if speaker is not None:
                    focus = None
                    sid = speaker["id"]
                    state.started += 1
                    state.spoke.add(sid)
                    state.said[sid] = state.said.get(sid, 0) + 1
                    state.granted.discard(sid)
                    turn = self._start_turn(speaker, family, latest)
                    turn.holds = called_on and self.config.hold_floor > 0
                    turn.started = loop.time()
                    pending[turn.task] = turn
                    last_start = loop.time()
                    continue
                if not pending and not reading_until:
                    return

                times = [t for t in (held_until, reading_until) if t]
                if room_for_more and pending:
                    times.append(last_start + self.config.slow_after)
                timeout = max(0.0, min(times) - loop.time()) if times else None
                waker = asyncio.ensure_future(self._wake.wait())  # a new message from the owner
                done, _ = await asyncio.wait([*pending, waker], timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
                waker.cancel()
                for task in done:
                    if task is not waker:
                        await self._finish_turn(pending.pop(task), state, family)
        finally:
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for turn in pending.values():  # cut off: what she was answering counts as unseen again
                self.cursors[turn.speaker["id"]] = turn.prev_cursor
                self.thinking.pop(turn.speaker["id"], None)
                self.glancing.discard(turn.speaker["id"])
            if pending:
                self._thinking_changed()
            if self.messages:  # she came and read it, whether or not she had anything to say
                for member_id in self.glancing:
                    self.cursors[member_id] = self.messages[-1].id
            self.glancing.clear()

    def _sees(self, p: dict, latest: Message, state: _RoundState) -> bool:
        """Is she looking at the chat as this line lands? If not it waits for her, and she looks in later."""
        pid = p["id"]
        i = self._index(latest)
        if (
            pid in self.glancing
            or pid == state.only
            or pid in latest.mentions
            or pid in state.granted
            or state.to_all
            or pid == self._answering(latest)
            or latest.from_owner
            and len(self._go(i)) >= TOLD_LINES  # a member's long story: whoever looks
            or pid in self._speakers_before(i)  # she is in the middle of it
        ):
            return True
        chance = self.config.sees_owner if latest.from_owner else self.config.sees_member
        if chance >= 1:
            return True
        key = (latest.id, pid)
        if key not in state.saw:
            state.saw[key] = self.rng.random() < chance
            if not state.saw[key]:
                self._note("没看到", p["name"], latest, "这会儿没在看群")
                self.look_at.setdefault(pid, time.time() + self.rng.uniform(*self.config.look_later))
        return state.saw[key]

    def _start_turn(self, speaker: dict, family: list[dict], about: Message) -> _Turn:
        sid = speaker["id"]
        prev = self._cursor(sid)
        recent = self.messages[-CONTEXT:]
        recent = [self._seen(m) for m in recent]
        stamp = time.time()
        now = homeclock.at(self.db, stamp)
        earlier = [m for m in recent if m.id <= prev]
        new = [m for m in recent if m.id > prev]
        own = [m.text for m in self.messages if m.speaker_id == sid]
        others = [m.text for m in recent if m.speaker_id != sid]
        # She starts thinking first: the house brings her over to talk, so where she is told she is, is where
        # she is while she answers.
        self.thinking[sid] = (speaker["name"], time.time())
        self._thinking_changed()
        prompt = chat_prompts.turn_prompt(
            earlier,
            new,
            sid,
            repeats=repeated_bits(own, others),
            now=now,
            world_now=homeclock.world_at(self.db, stamp),
            time_offset=homeclock.offset(self.db),
        )
        asked = [self.messages[i].id for i in self._waiting(sid)]
        waiting = self.waiting_words(sid)
        if waiting:
            prompt = "\n".join(waiting) + "\n\n" + prompt
        here = self.whereabouts(speaker, family) if self.whereabouts else ""
        if here:
            prompt = here + "\n\n" + prompt
        names = [m["name"] for m in family]
        talk = "\n".join(m.text for m in chat_prompts.current_exchange(recent, now)[-8:])
        # What she is answering: what came since she last looked, else the line she was asked about (lively.md, 126).
        focus = "\n".join(m.text for m in new[-4:]) or about.text
        likes = memory.interest_block(self.db, owner.name(self.db) or "主人")  # 多聊 / 少聊 (n3-memory.md, 5)
        extra = plugins.chat_prompt(self.db, speaker)  # stickers, kaomoji, memes (n4-takeover.md, 6)
        manner = "\n".join(sayings.words(self.db, self.rng))  # how people out there talk (sayings.py)
        # What of the outside she can reach, and what she really did out there: nothing else is said as seen.
        out_there = reach.told(
            self.db,
            sid,
            tools=bool(tools.usable(self.db, sid, self.house)),
            reading=bool(reading.for_her(self.db, speaker, limit=1)),
            now=stamp,
        )
        # Messages that arrive while she thinks stay unseen: the cursor is where she started reading.
        self.cursors[sid] = self.messages[-1].id

        async def think() -> str:
            # What she remembers about what is being said (n3-memory.md, 4): a recall engine may take its time.
            remembered = memory.block(
                self.db,
                await memory.remember(self.db, sid, talk, names=names, focus=focus),
                owner.name(self.db) or "主人",
            )
            whole = "\n\n".join(x for x in (extra, likes, manner, remembered, out_there, prompt) if x)
            return await self.ask(speaker, self._system(speaker, family), whole)

        task = asyncio.get_running_loop().create_task(think())
        return _Turn(speaker, task, prev, about, asked)

    def _seen(self, m: Message) -> Message:
        """A message as a member reads it: a picture she can't see, said in words if its plugin can (a drawing)."""
        said = (plugins.chat_picture(self.db, m.image) or looks.picture_words(self.db, m.image)) if m.image else ""
        return replace(m, text=f"{m.text}（{said}）") if said else m

    def _system(self, speaker: dict, family: list[dict]) -> str:
        owner_name = owner.name(self.db) or "主人"
        names = [m["name"] for m in family]
        others = [n for n in names if n != speaker["name"]]
        rules = chat_prompts.chat_rules(speaker["name"], cards.calls(speaker, owner_name), others)
        role = cards.render_role(
            speaker, owner_name, names, tastes.likes_line(self.db, speaker), looks.current(self.db, speaker)
        )
        parts = [role, views.block(self.db, speaker["id"]), owner.letter_block(self.db), rules]
        return "\n\n".join(p for p in parts if p)

    async def _ask_model(self, member: dict, system: str, prompt: str) -> str:
        """Her turn through her own connection, in the ledger under her name."""
        conn = members.runs_on(self.db, member)
        # A round the owner started is theirs; one a member started by herself is background (n2-alive.md, 3).
        answer = await gateway.ask(
            self.db,
            conn,
            system,
            [{"role": "user", "content": prompt}],
            purpose="chat",
            by_owner=not self._background,
            member=member["id"],
            max_tokens=4096,
            with_tools=True,  # n4-takeover.md, 5
            house=self.house,
            tell=self.tell,
            tools_likely=False,  # in a chat she seldom reaches for one (5% of turns, 2026-11-09)
        )
        return answer.text

    async def _finish_turn(self, turn: _Turn, state: _RoundState, family: list[dict]) -> None:
        speaker, sid = turn.speaker, turn.speaker["id"]
        self.thinking.pop(sid, None)
        self._thinking_changed()
        try:
            raw = turn.task.result()
        except (gateway.ModelError, members.BadMember) as e:
            log.warning("%s failed: %s", speaker["name"], e)
            self._note("出错了", speaker["name"], turn.about, str(e)[:120])
            self.cursors[sid] = turn.prev_cursor
            state.failed.add(sid)
            self._notice(f"{speaker['name']}没说成：{e}")
            return
        posted = await self._publish(speaker, raw, family, turn.about)
        self._note(
            "说了" if posted else "没说",
            speaker["name"],
            turn.about,
            _preview(posted.text, 40) if posted else "看了，觉得不用回（PASS）",
        )
        if posted is None:
            state.passed.add(sid)
            for question in turn.asked:  # she saw it and let it go
                self.told_waiting[(sid, question)] = WAITING_TOLD
            if self.config.pass_consumes_turn:
                state.turns[sid] = state.turns.get(sid, self.config.max_turns) - 1
            return
        state.turns[sid] = state.turns.get(sid, self.config.max_turns) - 1
        # She has read her own line; and if nobody spoke while she was thinking, she is up to date.
        if not any(self._cursor(sid) < m.id < posted.id and m.speaker_id != sid for m in self.messages):
            self.cursors[sid] = posted.id
        state.only = None  # she has spoken: anyone may answer her
        state.passed.clear()  # new content: those who passed may want to respond now
        state.last_speaker = sid
        state.granted.update(pid for pid in posted.mentions if pid != sid)  # whoever she @-ed is owed an answer
        if self.config.read_pause[1] > 0:
            said = sum(len(m.text) for m in self._go(self._index(posted)))
            pause = self.rng.uniform(*self.config.read_pause)
            if self.config.reading:
                pause += min(said / self.config.reading, READ_AT_MOST)
            state.read_by = asyncio.get_running_loop().time() + pause

    async def _publish(
        self, speaker: dict, raw: str, family: list[dict], about: Message | None = None
    ) -> Message | None:
        raw, remember = memory.take_tags(raw)  # [记住:…]: kept, never shown in the chat
        raw, follow = memory.take_follow_ups(raw)  # [跟进:什么时候|要问的事]: hers to take up then
        raw, found_out = cares.take_tags(raw)  # [弄明白:3|…]: something she can put down now
        raw, learned, heard = skills.take_tags(raw)  # [学会:…|…], [听会:谁|…|…]: how a thing is done
        raw, moves = chat_prompts.take_moves(raw)  # [去:书房]: she walks there
        raw, looks = chat_prompts.take_looks(raw)  # [去看:Grok]: she goes over and looks at her
        raw, views = chat_prompts.take_views(raw)  # [看样子:Grok]: how she looks (lively.md, 95)
        raw, funny = jokes.take(raw)  # [梗:谁|什么事]: a funny moment of hers, kept to tease her with (lively.md, 101)
        raw = threads.said_in_chat(self.db, speaker["id"], family, raw)  # [接着:…] [想做:…] (lively.md, 102)
        raw, after = plugins.chat_reply(self.db, speaker, raw)  # [表情:…] and such: posted after her words
        taken = [a for a in after if a.get("do")]  # [画:…]: something she took on, done after
        after = [a for a in after if not a.get("do")]
        text = chat_prompts.clean_reply(raw, speaker["name"])
        posted = None
        if text is None:
            if not after:
                log.info("%s: [PASS]", speaker["name"])
        else:
            everyone: list[str] = []
            for i, line in enumerate(chat_prompts.split_lines(text)):
                if i:
                    typing = min(len(line) / self.config.typing, TYPE_AT_MOST) if self.config.typing else 0.0
                    await asyncio.sleep(self.rng.uniform(*self.config.line_pause) + typing)
                mentions = [m for m in find_mentions(line, family, from_owner=False) if m != speaker["id"]]
                everyone += [m for m in mentions if m not in everyone]
                posted = self._append(speaker["id"], speaker["name"], line, mentions)
            posted = replace(posted, mentions=tuple(everyone))  # whoever any of the lines @-ed is owed an answer
            shared = self.own.get(about.id) if about is not None else None
            if shared and shared[0] != speaker["id"] and not BRIEF.match(text):  # 「哈哈」 takes nothing up
                for key in [k for k, v in self.own.items() if v == shared]:
                    del self.own[key]
                if self.taken_up:
                    self.taken_up(shared[0], shared[1], speaker)
        for more in after:
            posted = self._append(speaker["id"], speaker["name"], more["text"], [], image=more.get("image", ""))
        for job in taken if self.wants else ():
            asker = about.speaker_id if about is not None and about.speaker_id != speaker["id"] else ""
            if job.get("notice"):
                self._notice(job["notice"])
            self.wants(speaker, job["do"], {**job.get("details", {}), "asked_by": asker})
        if moves and self.goes:
            self.goes(speaker, moves[-1])  # one body: wherever she said last
        for who, what in funny:
            jokes.keep(self.db, speaker["id"], who, what, family, time.time())
        if looks and self.looks:
            self.looks(speaker, looks[-1])  # one pair of eyes, too
        elif views and self.views:
            self.views(speaker, views[-1])
        for which, answer in found_out:
            settled = cares.settle(self.db, speaker["id"], which, answer)
            if settled:
                memory.add(
                    self.db,
                    speaker["id"],
                    "experience",
                    f"弄明白了「{settled['text']}」：{settled['answer']}",
                    source=f"message:{posted.id}" if posted else "tag",
                    importance=3,
                )
        for what, how in learned:
            skills.learn(self.db, speaker["id"], what, how)
        for teacher, what, how in heard:
            skills.hear(self.db, speaker["id"], teacher, what, how)
        for item in remember:  # heard in the family chat: the family's to remember
            memory.add(
                self.db,
                speaker["id"],
                "knowledge",
                item,
                scope="family",
                source=f"message:{posted.id}" if posted else "tag",
            )
        for when, what in follow:
            memory.add(
                self.db,
                speaker["id"],
                "thread",
                what,
                scope="family",
                source=f"message:{posted.id}" if posted else "tag",
                topic=what[:30],
                due=memory.when(self.db, when),
            )
        return posted

    # --- who speaks ------------------------------------------------------------------------------------------

    def _pick(self, candidates: list[dict], last: Message, last_speaker: str | None) -> dict:
        """Between equals: whoever the message addressed; else a weighted draw that avoids the last speaker."""
        by_id = {p["id"]: p for p in candidates}
        for pid in last.mentions:
            if pid in by_id and pid != last.speaker_id:
                return by_id[pid]
        pool = [p for p in candidates if p["id"] != last_speaker] or list(candidates)
        text = last.text.casefold()
        weights = [urge.pick_weight(budget.paced(self.db, p), text, tastes.like_words(self.db, p)).value for p in pool]
        if len(set(weights)) == 1:
            return self.rng.choice(pool)
        return self.rng.choices(pool, weights=weights)[0]

    def _eager(self, candidates: list[dict], latest: Message, state: _RoundState) -> dict | None:
        """Whoever wants to say something about the latest message, most eager first.

        Everyone who may speak rolls once per message, and those who want to line up. When a new message lands,
        everyone rolls again for it. Nobody has to: only what was said to all of them, or to whoever is in the
        middle of answering, gets an answer anyway (lively.md, 6; being @-ed is owed, and goes before this).
        """
        if state.queue_for != latest.id:
            state.queue_for = latest.id
            state.queue, state.floor = self._line_up(candidates, latest, state)
        speaker = self._most_eager(state.queue, candidates, latest, state)
        if speaker is not None:
            state.queue = [(n, pid) for n, pid in state.queue if pid != speaker["id"]]
            return speaker
        if not state.started and (state.to_all or self._answering(latest) is not None):
            speaker = self._most_eager(state.floor, candidates, latest, state)
            if speaker is not None:
                self._note("保底", speaker["name"], latest, "没人想说，最想说的她先回一句")
            return speaker
        return None

    def _most_eager(
        self, scored: list[tuple[float, str]], candidates: list[dict], latest: Message, state: _RoundState
    ) -> dict | None:
        by_id = {c["id"]: c for c in candidates}
        here = [(n, pid) for n, pid in scored if pid in by_id]
        if not here:
            return None
        top = max(n for n, _ in here)
        return self._pick([by_id[pid] for n, pid in here if n >= top - 1e-9], latest, state.last_speaker)

    def _line_up(
        self, candidates: list[dict], latest: Message, state: _RoundState
    ) -> tuple[list[tuple[float, str]], list[tuple[float, str]]]:
        """Roll for everyone who may speak: ((how much, who) for those who want to, the same for everyone)."""
        wants, everyone = [], []
        late = time.time() - latest.ts > LATE_SECONDS
        for p, chance, comeback in self._urges(candidates, latest, state):
            pid = p["id"]
            if late and pid not in latest.mentions and not self._waiting(pid):
                chance.factors.append(("过了一会儿才看到", LATE_URGE))
            everyone.append((chance.raw, pid))
            if pid in state.keen and pid not in state.spoke:
                # She already wanted to answer the opening message; someone else just went first.
                wants.append((max(chance.raw, state.keen[pid]), pid))
                self._note("还想回", p["name"], latest, "之前就想回开头那条，别人先说了，她接着排队")
                continue
            opener = pid not in state.spoke and pid not in state.weighed
            state.weighed.add(pid)
            if self._roll(chance, "想说话", latest):
                wants.append((chance.raw, pid))
                if opener:
                    state.keen[pid] = chance.raw
                if comeback:
                    state.talked_back.add(pid)
        return wants, everyone

    def _urges(self, candidates: list[dict], latest: Message, state: _RoundState) -> list[tuple[dict, urge.Urge, bool]]:
        """(member, how much she wants to speak about ``latest``, whether that uses her comeback this round)."""
        i = self._index(latest)
        go = self._go(i) if i < len(self.messages) else [latest]
        recent = self._speakers_before(i)
        # What she answers is the go, not its last line: the line before it may be from someone else, a while back.
        before = self.messages[i - len(go)] if i >= len(go) and not latest.from_owner else None
        named = set() if latest.from_owner else set(find_mentions(latest.text, candidates, from_owner=True))
        answering = self._answering(latest)
        text = "\n".join(m.text for m in go).casefold()
        told = not latest.from_owner and len(go) >= TOLD_LINES
        liveliness = self.config.follow_up_chance / urge.DEFAULT_LIVELINESS
        owner_name = owner.name(self.db) or "主人"
        out = []
        for p in candidates:
            pid = p["id"]
            if pid == latest.speaker_id:
                continue
            comeback = not latest.from_owner and pid not in state.talked_back
            follows = comeback and before is not None and not before.from_owner and before.speaker_id == pid
            chance = urge.wants_to_speak(
                budget.paced(self.db, p),
                pending=pid not in state.spoke and pid not in state.weighed,
                replies=state.started,
                answering=pid == answering,
                to_all=state.to_all,
                brief=state.brief,
                named=comeback and pid in named,
                follows=follows,
                in_thread=pid in recent,
                asked=bool(self._waiting(pid)),
                told=told,
                care=cares.touches(self.db, pid, text),
                interested=urge.interested(p, text, tastes.like_words(self.db, p)),
                said=state.said.get(pid, 0),
                liveliness=liveliness,
                crowding=self.config.follow_up_decay,
                fondness=self.affinity.get(pid, {}).get(latest.speaker_id, 0.0),
                of=latest.speaker_name,
                owner=owner_name,
            )
            out.append((p, chance, comeback and (follows or pid in named)))
        return out

    def _index(self, message: Message) -> int:
        return next(
            (k for k in range(len(self.messages) - 1, -1, -1) if self.messages[k].id == message.id), len(self.messages)
        )

    def _go(self, i: int) -> list[Message]:
        """That line and those just before it by the same person: what reads as one go of hers."""
        if i >= len(self.messages):
            return []
        go = [self.messages[i]]
        for m in reversed(self.messages[:i]):
            if m.speaker_id != go[-1].speaker_id or go[-1].ts - m.ts > GO_GAP:
                break
            go.append(m)
        return go[::-1]

    def _speakers_before(self, i: int) -> set[str]:
        """Who is in the exchange: the speaker of that line and of the few goes before it. By goes, not by lines, or
        someone telling a long story would push everyone she is telling it to out of it."""
        speakers: set[str] = set()
        i = min(i, len(self.messages) - 1)
        for _ in range(THREAD + 1):
            if i < 0:
                break
            speakers.add(self.messages[i].speaker_id)
            i -= len(self._go(i))
        return speakers

    def _answering(self, latest: Message) -> str | None:
        """Who the owner is most likely talking to without an @: whoever spoke just before the owner's latest
        message(s), a moment ago. Usually that one answers first."""
        if not latest.from_owner or latest.mentions:
            return None
        i = next((k for k in range(len(self.messages) - 1, -1, -1) if self.messages[k].id == latest.id), -1)
        while i >= 0 and self.messages[i].from_owner:
            i -= 1
        if i < 0:
            return None
        # She was answering the owner and nobody spoke since: "你" still means her a good while later.
        was_answering = i > 0 and self.messages[i - 1].from_owner
        if latest.ts - self.messages[i].ts > (ANSWERING_QUIET_SECONDS if was_answering else ANSWERING_SECONDS):
            return None
        who = self.messages[i].speaker_id
        # The owner called her by name and only the two of them have spoken since (lively.md, 94): it is her they
        # are talking to, however many times she has answered. Left to the dice, an un-@ed 「那你明天……」 went
        # unanswered.
        k = i
        while k >= 0 and (self.messages[k].from_owner or self.messages[k].speaker_id == who):
            if self.messages[k].from_owner and who in self.messages[k].mentions:
                return who
            k -= 1
        # Already answered first several times running: let someone else have a go.
        streak, k = 0, i
        while streak < ANSWERING_STREAK:
            while k >= 0 and not self.messages[k].from_owner:
                k -= 1
            if k < 0 or self.messages[k + 1].speaker_id != who:
                break
            streak += 1
            while k >= 0 and self.messages[k].from_owner:
                k -= 1
        return None if streak >= ANSWERING_STREAK else who

    # --- bookkeeping -------------------------------------------------------------------------------------------

    def _cursor(self, member_id: str) -> int:
        return self.cursors.get(member_id, self._read_up_to)

    def _unseen_by(self, member_id: str) -> list[Message]:
        return self._unseen({"id": member_id})

    def _unseen(self, member: dict) -> list[Message]:
        cursor = self._cursor(member["id"])
        return [m for m in self.messages if m.id > cursor and m.speaker_id != member["id"]]

    def _append(
        self, speaker_id: str, name: str, text: str, mentions: list[str], *, via: str = "", image: str = ""
    ) -> Message:
        message = transcript.save(self.db, speaker_id, name, text, mentions, time.time(), via=via, image=image)
        self.messages.append(message)
        del self.messages[:-MAX_HISTORY]
        self._tell({"type": "message", "message": message.to_json()})
        return message

    def _notice(self, text: str) -> None:
        self.notices.append({"at": time.time(), "text": text})
        self._tell({"type": "notice", "notice": self.notices[-1]})

    def _roll(self, chance: urge.Urge, what: str, about: Message | None = None) -> bool:
        """Roll the dice for one chance, and keep why."""
        roll = self.rng.random()
        hit = roll < chance.value
        self._note(
            what, chance.member, about, chance.explain(), chance=round(chance.value, 2), roll=round(roll, 2), hit=hit
        )
        return hit

    def _note(self, what: str, who: str, about: Message | None, why: str = "", **roll) -> None:
        """Keep one step of who-speaks-next: a roll, an owed answer, or what came of it."""
        self.decisions.append(
            {
                "at": time.time(),
                "what": what,
                "who": who,
                "why": why,
                "for": f"{about.speaker_name}：{_preview(about.text, 40)}" if about else "",
                "for_id": about.id if about else 0,
                "chance": roll.get("chance"),
                "roll": roll.get("roll"),
                "hit": roll.get("hit"),
            }
        )

    def decision_report(self) -> list[dict]:
        """ "刚才谁想说话": the latest messages, newest first, each with who rolled, was owed, spoke or passed."""
        groups: dict[int, dict] = {}
        for d in self.decisions:
            if d["for_id"]:
                groups.setdefault(d["for_id"], {"for": d["for"], "id": d["for_id"], "steps": []})["steps"].append(d)
        return sorted(groups.values(), key=lambda g: g["id"], reverse=True)[:REPORTED_MESSAGES]


def _preview(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def _names(text: str, family: set[str], whole: bool = False) -> set[str]:
    """The names in a text (a 《book》, a game's English title), each by its first NAME_KEY characters; ``whole``:
    every NAME_KEY-long stretch of each, to find a name said shorter or longer in."""
    keys, got = [], set()
    for run in _NAMES.findall(text):
        part: list[str] = []
        for word in [*run.casefold().split(), ""]:  # someone's name in the run ends a name there (「@DeepSeek Dirt」)
            if word and word.strip(":.") not in family:
                part.append(word)
            elif part:
                keys.append(" ".join(part))
                part = []
    for key in keys:
        if not key.startswith("《") and sum(c.isalpha() for c in key) < NAME_LETTERS:
            continue
        got |= {key[i : i + NAME_KEY] for i in range(max(1, len(key) - NAME_KEY + 1))} if whole else {key[:NAME_KEY]}
    return got


def _pairs(text: str) -> set[str]:
    """Pairs of characters next to each other, with spaces and punctuation gone: what two lines share if they say
    the same thing in a few words more or less."""
    bare = re.sub(r"[\W_]", "", text)
    return {bare[i : i + 2] for i in range(len(bare) - 1)}

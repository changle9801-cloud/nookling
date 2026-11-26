"""Who does something on her own, and when (n2-alive.md, 2 and 3).

Every minute: who is due. While the owner is home (or the home runs always), each member gets a chance every
15 to 30 minutes (sooner if she is lively, later if quiet). In semi-offline with the owner away, the whole home
gets one chance about every two hours, at most 8 a day; offline, none. A member mentioned in the chat with no
answer has her turn sooner. At most four are busy at once;
whoever has spent least today goes first; nothing starts past the budget. One who has only rested lately is
mostly passed by, without asking her. An open thread that has come due
(n3-memory.md, 3) makes it her turn too: she takes it up, or puts it off a day.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable

from . import (
    budget,
    cares,
    diary,
    door,
    environment,
    homeclock,
    looks,
    members,
    memory,
    owner,
    owner_moves,
    plugins,
    pokes,
    proposals,
    reading,
    repairs,
    selves,
    storage,
    tablet_inbox,
    tastes,
    threads,
)
from .life import Life
from .plugins import happenings

EVERY = (15, 30)  # minutes between a member's chances while the owner is home
PACE = {"low": 1.5, "normal": 1.0, "high": 0.7}
AWAY_EVERY = (90, 150)  # minutes between the whole home's chances in semi-offline with the owner away
AWAY_PER_DAY = 8
FIRST = (5, 20)  # minutes before a member's first chance (after a start): not everyone at once
MENTION_WAIT = 120  # seconds a mention waits for the chat to answer before she takes it up herself
MAX_ACTIVE = 4
RESTED = 2  # she rested this many times in a row...
PULL_EVERY = 3600  # seconds between the turns that something she cannot put down gets her
PULLED = "还惦记着："
TAKE_UP = "想起来要接着说："
NEW_READING = "阅读清单里来了你可能感兴趣的"
# The reading list brought her turn forward once in this long at most (lively.md, 128): with one for every new item,
# in a day 8 of Codex's turns were a different headline each, read and dropped, and the home looked all over the place.
READING_EVERY = 3 * 3600
# ...and one of them at a time (lively.md, 130): at 09:30 three were got up by three headlines at once, none read.
READING_APART = 30 * 60
# A thread that got her a turn and came to nothing (she stayed where she was) comes back later each time
# (lively.md, 65): after two days, then four, then eight, and no further apart than that.
NOTHING_CAME = ("stay", "rest")
LATER_AT_MOST = 3  # doublings of memory.SNOOZE
SKIP_AFTER_REST = 0.6  # ...then a plain chance is this likely to pass her by without asking (no call, no money)


class Scheduler:
    def __init__(
        self,
        db,
        life: Life,
        *,
        present: Callable[[], bool],
        rng: random.Random | None = None,
        now=time.time,
        max_active: int = MAX_ACTIVE,
    ):
        self.db = db
        self.life = life
        self.house = life.house
        self.chat = life.chat
        self.present = present
        self.rng = rng or random.Random()
        self.now = now
        self.max_active = max_active
        self.next_at: dict[str, float] = {}
        self.away_next: float | None = None
        self.tasks: set[asyncio.Task] = set()
        self.threads: dict[str, int] = {}  # member id -> the open thread her turn is about
        self.pulled: dict[str, float] = {}  # member id -> when something she cannot put down last got her a turn
        self.inbox = tablet_inbox.Watcher(db, now=now)  # what came back on 小黑盒, looked at with no model

    def _gap(self, member: dict) -> float:
        low, high = EVERY
        level = budget.paced(self.db, member).get("activity") or "normal"
        return self.rng.uniform(low, high) * 60 * PACE.get(level, 1.0)

    def _free(self, family: list[dict]) -> list[dict]:
        """Members who could start something now."""
        out = []
        for m in family:
            w = self.house.where.get(m["id"], {})
            if (
                m["connection_id"] is None
                or w.get("pose") in ("out", "lie")
                or w.get("why") == "talk"
                or m["id"] in self.life.active
                or m["id"] in self.chat.thinking
            ):
                continue
            out.append(m)
        return out

    def _mentioned(self, member: dict) -> str | None:
        """Someone mentioned her in the chat a while ago and she hasn't spoken since, nor done anything about it."""
        now = self.now()
        last = self._last(member["id"])
        for m in reversed(self.chat.messages[-30:]):
            if m.speaker_id == member["id"]:
                return None
            if member["id"] in m.mentions and m.ts > last and MENTION_WAIT <= now - m.ts < 86400:
                return f"{m.speaker_name}在群里提到你，还没人接：「{m.text[:60]}」"
        return None

    def _last(self, member_id: str) -> float:
        """When she last did something on her own (0: never)."""
        return self.db.one("SELECT max(at) AS at FROM activities WHERE member = ?", (member_id,))["at"] or 0

    def _new_reading(self, member: dict) -> str | None:
        """Something about what she is into came in on the reading list since she last did anything: one of her
        own words in it whole (tastes.own_words), not a piece cut from one."""
        words, own = tastes.like_words(self.db, member, self.now()), tastes.own_words(self.db, member, self.now())
        if not own:
            return None
        sql = "SELECT max(at) AS at FROM activities WHERE member = ? AND trigger LIKE ?"
        brought = self.db.one(sql, (member["id"], NEW_READING + "%"))["at"]
        if brought and self.now() - brought < READING_EVERY:
            return None
        anyone = self.db.one("SELECT max(at) AS at FROM activities WHERE trigger LIKE ?", (NEW_READING + "%",))["at"]
        if anyone and self.now() - anyone < READING_APART:
            return None
        since = max(self._last(member["id"]), self.now() - 86400)
        for item in reading.for_her(self.db, member, limit=5, since=since, words=words):
            if reading.matches(item, own):
                return f"{NEW_READING}《{item['title']}》"
        return None

    def _thread(self, member: dict) -> dict | None:
        """Her open thread whose time has come, the earliest first. With the outside off, in four days 86 of
        their turns were begun by one of these and 59 ended in staying where she was: the same thread four
        days running, a turn each time, nothing said. One that came to nothing waits twice as long as the time
        before; one she did something about (anything but staying) comes back the next day as it always did,
        and one she spoke of is closed (life.run)."""
        now = self.now()
        threads = memory.due_threads(self.db, member["id"], now)
        if not threads:
            return None
        marks = ",".join("?" * len(NOTHING_CAME))
        rows = self.db.all(
            f"SELECT trigger, count(*) AS n, max(at) AS last FROM activities WHERE member = ? AND trigger LIKE ? "
            f"AND action IN ({marks}) GROUP BY trigger",
            (member["id"], TAKE_UP + "%", *NOTHING_CAME),
        )
        nothing = {r["trigger"]: r for r in rows}
        for thread in threads:
            came = nothing.get(TAKE_UP + thread["text"])
            if came and now - came["last"] < memory.SNOOZE * 2 ** min(came["n"], LATER_AT_MOST):
                continue
            return thread
        return None

    def _pulling(self, member: dict) -> dict | None:
        """Something she cannot put down has built up enough that she does not wait for her turn: at most once an
        hour, so that it is a pull and not a leash."""
        if self.now() - self.pulled.get(member["id"], 0.0) < PULL_EVERY:
            return None
        top = cares.strongest(self.db, member["id"], self.now())
        return top if top and top["pull"] >= cares.URGE else None

    def _tired(self, member: dict, now: float) -> bool:
        go = budget.energy(self.db, member, now)
        return go is not None and go["left"] < budget.TIRED_AT

    def _spent(self, member_id: str) -> float:
        return budget.spent(self.db, by_owner=False, member=member_id, now=self.now())["cost"]

    def due(self) -> list[tuple[dict, str]]:
        """Who starts something now, and what made it her turn."""
        now = self.now()
        threads.wake(self.db, self.house, now)  # what was put off till something came: it came (lively.md, 102)
        cares.sweep(self.db, now)
        if repairs.sync(self.db):  # a tool said it is stopped; asleep or not, the owner should hear
            self.life.tell({"type": "wishes"})
        present = self.present()
        s = budget.settings(self.db)
        if s["mode"] == "offline" and not present:
            return []
        slots = self.max_active - len(self.life.active)
        if slots <= 0:
            return []
        self.next_at.update(self.life.next_up)  # she thinks again when she said she would
        self.life.next_up.clear()
        family = [m for m in members.all_(self.db) if m["at_home"]]
        free = self._free(family)
        for m in free:
            self.next_at.setdefault(m["id"], now + self.rng.uniform(*FIRST) * 60)
        picks: list[tuple[dict, str]] = []
        waiting: dict[str, dict] = {}  # open threads come due
        pulling: dict[str, dict] = {}  # what she cannot put down, built up
        for m in free:
            why = self._mentioned(m)
            # What has just happened in the home comes before what she carries about in her head: with the outside
            # switched off, thirty turns in thirty-eight went to things she could only look up out there.
            last = self._last(m["id"])
            asked = owner.name(self.db) or "主人"
            if not why:  # something of hers the owner carried off: said in so many words, before anything else
                why = owner_moves.turn(self.db, self.house, m["id"], last, asked)
            if not why:  # the owner poked her on the desktop (lively.md, 117)
                why = pokes.turn(self.db, m["id"], asked, now)
            if not why and (thing := storage.arrived(self.house, m["id"], last)):
                # What she asked for is there: she need not wait out the hour she had settled in for.
                why = f"{asked}把{thing}放进了储物间，是给你的"
            if not why and (things := storage.put_out(self.house, last)):
                why = f"{asked}往储物间放了{'、'.join(things)}，没说给谁，谁想要都可以去搬"
            if not why:
                why = proposals.turn(self.db, self.house, m["id"], last, now)
            if not why:  # something that happened in the home reached her (lively.md, 66)
                why = happenings.turn(self.db, self.house, m["id"], last, now)
            if not why and (thread := self._thread(m)):
                waiting[m["id"]] = thread
                why = TAKE_UP + thread["text"]
            # Tired, what she carries in her head and what came in on the reading list wait for her own turn
            # (lively.md, 128): called up by one, she lay down, and the next time it was another.
            tired = not why and self._tired(m, now)
            if not why and not tired and (care := self._pulling(m)):
                pulling[m["id"]] = care
                why = PULLED + cares.what_pulls(care)
            if not why and not tired and not any(w.startswith(NEW_READING) for _, w in picks):
                why = self._new_reading(m)  # one at a time (READING_APART)
            if why:
                picks.append((m, why))
        if present or s["mode"] == "always":
            self.away_next = None
            picks += [
                (m, "该她了")
                for m in free
                if now >= self.next_at[m["id"]] and all(p[0]["id"] != m["id"] for p in picks)
            ]
        else:  # semi-offline, the owner away: one chance for the whole home now and then
            if self.away_next is None:
                self.away_next = now + self.rng.uniform(*AWAY_EVERY) * 60
            since = homeclock.start_of_day(self.db, now)
            done_away = self.db.one(
                "SELECT count(*) AS n FROM activities WHERE present = 0 AND action != 'stopped' AND at >= ?", (since,)
            )["n"]
            if done_away + len(picks) >= AWAY_PER_DAY:
                return []
            if now >= self.away_next and free and not picks:
                self.away_next = now + self.rng.uniform(*AWAY_EVERY) * 60
                last = {m["id"]: self._last(m["id"]) for m in free}
                picks.append((min(free, key=lambda m: (self._spent(m["id"]), last[m["id"]])), "该她了"))
        picks.sort(key=lambda p: (p[1] == "该她了", self._spent(p[0]["id"])))
        chosen = []
        for m, why in picks:
            if len(chosen) >= slots:
                break
            stop = budget.background_ok(self.db, m["id"], present=present, now=now)
            if stop:
                if not stop.startswith("她"):  # the whole home's: said once a day (those on free connections go on)
                    self.life.stopped(stop)
                continue
            self.next_at[m["id"]] = now + self._gap(m)
            if (
                why == "该她了"
                and not environment.pending(self.db, self.house, m, now=now)
                and self.life.rests_in_row(m["id"]) >= RESTED
                and self.rng.random() < SKIP_AFTER_REST
            ):
                continue  # she'd only rest again: the life layer keeps her moving, for nothing
            if m["id"] in pulling and why.startswith(PULLED):  # it starts building again from here
                cares.got_her_going(self.db, pulling[m["id"]]["id"], now)
                self.pulled[m["id"]] = now
            if m["id"] in waiting and why.startswith(TAKE_UP):  # put off, it comes back tomorrow, or later
                memory.reminded(self.db, waiting[m["id"]]["id"], now)
                self.threads[m["id"]] = waiting[m["id"]]["id"]
            chosen.append((m, why))
        return chosen

    def step(self) -> list[asyncio.Task]:
        """Start whoever is due (on the running loop). Returns the started activities."""
        if door.shut(self.db):
            return []
        self.inbox.step()
        revision = self.house.revision
        if happenings.step(self.db, self.house, self.now()):  # the home's own clock: no model, no money
            self.life.tell({"type": "happenings"})
            if self.house.revision != revision:  # a cat moved in, and its bowl and bed were put in
                self.life.tell({"type": "house", "revision": self.house.revision})
        present = self.present()
        started = []
        for member, why in self.due():
            thread = self.threads.pop(member["id"], None)
            # A changed room gets her attention at her own next pause, never a forced redecorating turn.
            # A model she has not seen herself in takes the turn first (looks.py); in the evening, a day she has
            # not written about (diary.py); a while lived since she last looked at her card (selves.py); then
            # a plugin's.
            instead = (
                looks.due(self.db, member, self.now())
                or diary.due(self.db, member, self.now())
                or selves.due(self.db, member, self.now())
                or plugins.turn(self.db, member, self.now())
                if why == "该她了" and not environment.pending(self.db, self.house, member, now=self.now())
                else None
            )
            task = asyncio.get_running_loop().create_task(
                self.life.do(member, instead["word"], trigger=instead["trigger"], details=instead.get("details"),
                             present=present)
                if instead
                else self.life.run(member, trigger=why, present=present, thread=thread)
            )  # fmt: skip
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
            started.append(task)
        return started

    async def stop(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

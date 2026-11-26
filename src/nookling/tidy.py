"""Tidying up what was said into memories (n3-memory.md, 2): after the family chat has been quiet for ten
minutes, and after each private talk, a model the owner picked (cheap is fine) reads it once and writes down

    what the owner said about themself   family knowledge, each resting on the owner's own words: the quote
                                          must be found in what they said, or it is not kept
    what each member who spoke went through   her own experience, in a sentence or two

Something new that says an old memory over again (or overturns it) takes its place: the old one is marked
merged and points to the new. The calls are background, under the budget; when the budget is spent the chat
waits, and is tidied once there is budget again.

Once a week, for each member who remembers more than 40 things (and for what the family knows of the owner),
the same model reads them all and merges the ones that say the same thing, and marks the plainly outdated
ones as such (never the always-remembered ones).
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter

from . import (
    budget,
    chat_prompts,
    connections,
    door,
    gateway,
    homeclock,
    life,
    members,
    memory,
    owner,
    transcript,
    views,
)
from .db import Database

KEY = "tidy"  # the owner's choice: which connection and model
STATE = "tidy_state"  # how far it has got, and how the last one went
QUIET = 600  # seconds the chat must have been quiet
RETRY = 1800  # after the model failed, wait this long
SEGMENT = 120  # messages read at most in one go; anything older than that is let go
CONTEXT = 6  # earlier messages shown, so the start makes sense
MIN_MESSAGES = 4  # a stretch without the owner, shorter than this, is not worth a call
# (lively.md, 126) Everyone who spoke in a stretch keeps something of it, up to so many things each: DeepSeek, who
# had brought up a piece of news, was left out of the one line each the others got, and two days later no one
# remembered she had. Left out all the same: what she said, in her own words.
EACH_MOST = 3
OWN_WORDS = "在群里说了：{said}"
KNOWN = 30  # memories shown so nothing is written twice
WEEKLY_MIN = 40  # a member remembering more than this gets her memories tidied once a week
WEEK = 7 * 86400
WEEKLY_SHOWN = 150  # the most memories read in one weekly tidy-up, newest first
log = logging.getLogger(__name__)

WEEKLY_PROMPT = """下面是{whose}记得的事（编号、哪一层、记下的日子）。{now}

{lines}

整理一下，输出 JSON：
{{"merge": [{{"ids": [意思重复的几条的编号], "text": "合并成的一句话"}}],
 "stale": [{{"id": 编号, "why": "为什么过时了"}}]}}

规则：
- merge：说的是同一件事、意思重复的才合并，同一层、同一天记下的才能合并（不同日子的事各留各的）；合并成的话要留住各条里具体的名字、数字，不要编新的，也不要在话里加日期。
- stale：明显已经不对了的才标：被后来的推翻了、说的计划早就过去了、只是一时的状态。拿不准就不标。
- 没什么要做的就输出 {{"merge": [], "stale": []}}。"""

SYSTEM = "你帮一个 AI 家庭整理记忆：读一段聊天，挑出值得长期记住的。只输出一个 JSON 对象，不要别的。"

CHAT_PROMPT = """下面是家里群聊的一段。「{owner}」是家里唯一的真人，其他说话的是 AI 家人：{names}。{now}

[已经记得的]
{known}
[/已经记得的]

[还没聊完的]
{threads}
[/还没聊完的]

[家人说过的看法]
{views}
[/家人说过的看法]

[聊天]
{lines}
[/聊天]

整理出值得长期记住的，输出 JSON：
{{"owner": [{{"text": "关于{owner}的一句话", "quote": "{owner}的原话，原样抄一段", "replaces": [被它更新或推翻的已记得的编号]}}],
 "members": [{{"name": "家人的名字", "text": "她在这段里的经历，一两句，用她自己的口吻，比如「和{owner}聊了周末去哪玩」", "felt": ""}}],
 "views": [{{"name": "家人的名字", "about": "关于什么，几个字", "quote": "她的原话，原样抄一句", "same": 0, "turned": 0}}],
 "threads": [{{"who": "谁来接（家人的名字）", "text": "到时候要问或接着说的事", "when": "YYYY-MM-DD HH:MM"}}],
 "closes": [这段里已经有了结果的「还没聊完的」编号],
 "interests": [{{"topic": "话题，几个字", "stance": 1 或 -1, "quote": "{owner}的原话，原样抄一段"}}]}}

规则：
- owner 只记{owner}亲口说的、关于他自己的事：经历、喜好、计划、身边的人和事、看法。家人猜的、开玩笑的、只是客套的不算。
- quote 要从{owner}那条消息里原样抄，一字不改，至少 4 个字（那条消息比 4 个字短就抄整条）。
- 「之前」的几条只是让你看懂开头，不用整理。
- 已经记得的、意思一样的不要再写；说法变了的写新的，把旧的编号放进 replaces。
- members：这段里说过话的家人，每位都要写，一条写一件事；这段长、她聊了好几件事，可以写两三条。她自己提起的话题、别人问她或告诉她的事要写进去，别只写喂猫、摸猫这种天天做的事。
- members 里的 felt：她在这段里自己说出口的感觉，从她自己的那几句话里原样抄一个词或半句（她说了「笑死」「有点冤」「看得很爽」就抄这个），一字不改。她没说出感觉就留空，不要替她总结、推测，也不要换个说法。
{views_rule}
- threads 只写真没聊完的：说好以后再聊的、没聊出结论的、到某天该问一句的（{owner}说「明天面试」，就是后天问问面试怎么样）。who 一般是聊这件事的那位；when 是合适的时候，按上面的现在推算。「还没聊完的」里已经有的不要再写。
- closes：「还没聊完的」里，这段已经接上了、问过了或{owner}说了结果的。
- interests：{owner}追问了好几次、明显聊得起劲的话题，stance 写 1；{owner}明说不想聊、嫌烦的，写 -1。{owner}没回话、回得短都不算不喜欢，不要写。quote 的要求和上面一样。
- 没什么值得记的，就输出 {{"owner": [], "members": [], "views": [], "threads": [], "closes": [], "interests": []}}。"""

# Her views, as the one tidying up may find them in what she said (views.py, lively.md 69): copied, never put
# into words for her. The code checks the quote is in her own lines.
VIEWS_RULE = """\
- views：家人在这段里自己亮出来的看法：对一件事、一样东西、一个说法，她觉得怎么样、喜不喜欢、同不同意、该怎么办。\
quote 从她自己的那几句话里原样抄出那一句，一字不改，至少 6 个字；about 写关于什么，几个字。\
跟[家人说过的看法]里她自己的哪条是一个意思，same 写那条编号；跟她自己的哪条正相反（她改主意了），turned 写那条编号；都不是就写 0。\
讲事实、转述别人或书里视频里的说法、只回一句「对」「是啊」的附和、说自己的感觉，都不算看法，不写。没有就空着，不要替她总结。"""

TALK_PROMPT = """{a}和{b}刚私下聊了「{subject}」：

[私聊]
{lines}
[/私聊]

[家人说过的看法]
{views}
[/家人说过的看法]

给两个人各写一句经历，用她自己的口吻，说清聊了什么、聊出了什么（比如「和阿紫聊了老电影，她推荐了《罗马假日》」）。
说好以后接着聊、或者到某天该问一句的，写进 threads（没有就空着）。{now}
{views_rule}
输出 JSON：{{"members": [{{"name": "{a}", "text": "……"}}, {{"name": "{b}", "text": "……"}}],
 "views": [{{"name": "谁的", "about": "关于什么", "quote": "她的原话", "same": 0, "turned": 0}}],
 "threads": [{{"who": "谁来接", "text": "到时候要问或接着说的事", "when": "YYYY-MM-DD HH:MM"}}]}}"""


class BadTidy(ValueError):
    pass


# ---- the owner's choice ----


def _get(db: Database, key: str) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    return json.loads(row["value"]) if row else {}


def _put(db: Database, key: str, value: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def settings(db: Database) -> dict:
    saved = _get(db, KEY)
    return {"connection_id": saved.get("connection_id"), "model": saved.get("model") or ""}


def change(db: Database, body: dict) -> dict:
    new = settings(db)
    if "connection_id" in body:
        cid = body["connection_id"]
        if cid in (None, ""):
            cid = None
        elif connections.get(db, int(cid)) is None:
            raise BadTidy("没有这个连接")
        new["connection_id"] = None if cid is None else int(cid)
    if "model" in body:
        new["model"] = str(body["model"] or "").strip()[:200]
    _put(db, KEY, new)
    return new


def runs_on(db: Database) -> dict | None:
    """The connection it tidies with: the chosen one, else the first; the chosen model over its own."""
    s = settings(db)
    conn = connections.get(db, s["connection_id"]) if s["connection_id"] is not None else None
    if conn is None:
        everyone = connections.all_(db)
        conn = everyone[0] if everyone else None
    if conn is None:
        return None
    return {**conn, "model": s["model"] or conn["model"]}


def state(db: Database) -> dict:
    return {"chat_upto": 0, "talks_upto": 0, "retry": 0.0, "last": None, "weekly": {}, **_get(db, STATE)}


# ---- checking the owner's words ----


def _bare(text: str) -> str:
    return re.sub(r"\s+", "", text or "").strip("「」『』\"'“”‘’")


def find_quote(quote: str, said: list[transcript.Message]) -> transcript.Message | None:
    """The owner's message the quote was copied from, or None: then it is not kept."""
    q = _bare(quote)
    if not q:
        return None
    for m in said:
        whole = _bare(m.text)
        if q in whole and len(q) >= min(4, len(whole)):
            return m
    return None


FELT_LEAST = 2  # characters: a single one is found in almost anything she says
_ONLY_NOISE = re.compile(r"^[哈嘿呵嘻嗯啊哦噢呃额呜唔欸诶~～。.!！?？]+$")  # a laugh or a hum by itself says nothing


def own_words(felt, hers: list[transcript.Message]) -> str:
    """How she felt in a stretch of the chat, as someone tidying up put it: kept only when it is a word she said
    herself there, letter for letter. The one tidying was not there to feel anything, so anything else is a guess
    (lively.md, 29). '' when it is not hers."""
    word = memory.feeling(felt)
    bare = _bare(word)
    if len(bare) < FELT_LEAST or _ONLY_NOISE.match(bare):
        return ""
    return word if any(bare in _bare(m.text) for m in hers) else ""


# ---- what is already remembered ----


def known(db: Database, about_text: str) -> list[dict]:
    """The family's lasting things that touch on the talk, and the latest about the owner."""
    rows = db.all(
        "SELECT * FROM memories WHERE status = 'active' AND layer = 'knowledge' AND scope = 'family' "
        "ORDER BY id DESC LIMIT 400"
    )
    want = memory.terms(about_text)
    touching = sorted(
        (m for m in rows if want & memory.terms(m["text"])),
        key=lambda m: len(want & memory.terms(m["text"])),
        reverse=True,
    )[:KNOWN]
    for m in rows:
        if len(touching) >= KNOWN:
            break
        if m["about"] == "owner" and m not in touching:
            touching.append(m)
    return sorted(touching, key=lambda m: m["id"])


class Tidier:
    """Watches for a quiet chat and finished private talks, and tidies them up one at a time."""

    def __init__(self, db: Database, *, ask=None, busy=lambda: False, present=lambda: False, tell=None, now=time.time):
        self.db = db
        self.ask = ask or self._ask_model  # (connection, system, prompt) -> the model's answer
        self.busy = busy  # the family is in the middle of a round
        self.present = present
        self.tell = tell or (lambda event: None)
        self.now = now
        self.running = False

    async def _ask_model(self, conn: dict, system: str, prompt: str) -> str:
        answer = await gateway.ask(
            self.db,
            conn,
            system,
            [{"role": "user", "content": prompt}],
            purpose="memory",
            by_owner=False,
            max_tokens=2000,
        )
        return answer.text

    def _save(self, **changes) -> dict:
        s = {**state(self.db), **changes}
        _put(self.db, STATE, s)
        return s

    def _done(self, what: str, added: int, error: str = "", **more) -> None:
        self._save(last={"at": self.now(), "what": what, "added": added, "error": error, **more})
        self.tell({"type": "memories"})

    async def step(self, *, now_please: bool = False) -> dict:
        """Tidy whatever is waiting: private talks first, then the chat once it is quiet (or at once, if the
        owner pressed 现在整理). Returns how far it has got."""
        if self.running or door.shut(self.db):
            return state(self.db)
        self.running = True
        try:
            memory.expire(self.db, self.now())  # threads nobody took up for two weeks
            if memory.fade(self.db, self.now()):  # what was nothing much, a week on (lively.md, 28)
                self.tell({"type": "memories"})
            s = state(self.db)
            if not now_please and self.now() < s["retry"]:
                return s
            for talk in self.db.all("SELECT * FROM talks WHERE id > ? ORDER BY id LIMIT 5", (s["talks_upto"],)):
                if not await self._call(lambda conn, t=talk: self._talk(t, conn)):
                    return state(self.db)
            await self._chat(now_please)
            due = self._weekly_due()
            if due:  # one at a time: the next one on the next round
                await self._call(lambda conn, k=due[0]: self._weekly(k, conn))
            return state(self.db)
        finally:
            self.running = False

    async def _call(self, job) -> bool:
        """Run one tidy if the budget allows. False: stop for now (no budget, no model, the model failed)."""
        why = budget.background_ok(self.db, None, present=self.present())
        if why:
            self._save(last={**(state(self.db)["last"] or {}), "waiting": why})
            return False
        conn = runs_on(self.db)
        if conn is None:
            self._save(last={"at": self.now(), "what": "", "added": 0, "error": "还没有模型连接"})
            return False
        try:
            await job(conn)
        except (gateway.ModelError, members.BadMember) as e:
            self._save(retry=self.now() + RETRY)
            self._done("", 0, f"模型没回：{e}")
            return False
        return True

    def _now_line(self) -> str:
        return chat_prompts.now_line(homeclock.world_at(self.db, self.now()))

    def _threads(self, got: dict, who: dict[str, dict], scope: str, source: str) -> int:
        """The open threads in an answer, each for the member named (one of ``who``) to take up."""
        added = 0
        for item in got.get("threads") or []:
            if not isinstance(item, dict):
                continue
            member = who.get(str(item.get("who", "")).strip())
            text = life.text_of(item.get("text"), 200)
            if member is None or not text:
                continue
            due = memory.when(self.db, life.text_of(item.get("when"), 40), self.now())
            memory.add(
                self.db,
                member["id"],
                "thread",
                text,
                scope=scope,
                source=source,
                topic=text[:30],
                due=due,
                now=self.now(),
            )
            added += 1
        return added

    # ---- once a week: merging and setting aside ----

    def _weekly_rows(self, key: str) -> list[dict]:
        """What is tidied for ``key`` (a member id, or '' for what the family knows of the owner): experiences
        and knowledge still in force; not open threads or the owner's likes, which have their own ways."""
        return self.db.all(
            "SELECT * FROM memories WHERE member = ? AND status = 'active' AND layer IN ('experience', 'knowledge') "
            "AND stance = 0 ORDER BY id DESC LIMIT ?",
            (key, WEEKLY_SHOWN),
        )

    def _weekly_due(self) -> list[str]:
        done = state(self.db)["weekly"]
        keys = ["", *(m["id"] for m in members.all_(self.db))]
        return [
            k
            for k in keys
            if self.now() - done.get(k, 0) >= WEEK
            and self.db.one(
                "SELECT count(*) AS n FROM memories WHERE member = ? AND status = 'active' "
                "AND layer IN ('experience', 'knowledge') AND stance = 0",
                (k,),
            )["n"]
            > WEEKLY_MIN
        ]

    async def _weekly(self, key: str, conn: dict) -> None:
        rows = self._weekly_rows(key)
        member = members.get(self.db, key) if key else None
        whose = f"{member['name']}" if member else "全家关于主人"
        lines = []
        for m in reversed(rows):
            day = homeclock.world_at(self.db, m["created"])
            pinned = "，常驻" if m["pinned"] else ""
            lines.append(f"#{m['id']}（{memory.LAYER_WORDS[m['layer']]}，{day.month}月{day.day}日{pinned}）{m['text']}")
        prompt = WEEKLY_PROMPT.format(whose=whose, now=self._now_line(), lines="\n".join(lines))
        what = f"{whose}的每周整理"
        done = {**state(self.db)["weekly"], key: self.now()}
        try:
            got = life.parse(await self.ask(conn, SYSTEM, prompt))
        except life.Failed as e:
            self._save(weekly=done)
            self._done(what, 0, str(e))
            return
        shown = {m["id"]: m for m in rows}
        used: set[int] = set()
        merged = stale = 0
        for item in got.get("merge") or []:
            if not isinstance(item, dict):
                continue
            ids = [i for i in item.get("ids") or [] if isinstance(i, int) and i in shown and i not in used]
            text = life.text_of(item.get("text"), 300)
            group = [shown[i] for i in dict.fromkeys(ids)]
            if len(group) < 2 or not text or len({m["layer"] for m in group}) > 1:
                continue
            # One day's only, kept as of that day (lively.md, 100): merged across days and written down as of the
            # tidy-up, Codex had 「11月15日，我……喂它……退开几步它才肯吃」, the feeding a day older than the
            # playing, and her diary of that day had her feed it.
            if len({homeclock.world_at(self.db, m["created"]).date() for m in group}) > 1:
                continue
            new = memory.add(
                self.db,
                key,
                group[0]["layer"],
                text,
                scope="family" if any(m["scope"] == "family" for m in group) else "private",
                source="merge",
                quote=next((m["quote"] for m in group if m["quote"]), ""),
                about=next((m["about"] for m in group if m["about"]), ""),
                importance=max(m["importance"] for m in group),
                pinned=any(m["pinned"] for m in group),
                now=max(m["created"] for m in group),
            )
            for m in group:
                if m["id"] != new["id"]:
                    memory.merge(self.db, m["id"], new["id"])
            used.update(m["id"] for m in group)
            merged += len(group)
        for item in got.get("stale") or []:
            mid = item.get("id") if isinstance(item, dict) else None
            if isinstance(mid, int) and mid in shown and mid not in used and not shown[mid]["pinned"]:
                memory.change(self.db, mid, {"status": "stale"})
                stale += 1
        self._save(weekly=done)
        self._done(what, 0, "", merged=merged, stale=stale)

    # ---- her views (views.py) ----

    def _views_known(self, people: list[dict]) -> str:
        """What each of them has said she thinks, so a view said again is known for one."""
        lines = [f"{m['name']} {views.line(v)}" for m in people for v in views.standing(self.db, m["id"])]
        return "\n".join(lines) or "（还没有）"

    def _views(self, got: dict, people: dict[str, dict], hers: dict[str, list[str]], source: str) -> int:
        """The views found in what they said, each kept only when copied from her own lines there."""
        kept = dropped = 0
        for item in got.get("views") or []:
            if not isinstance(item, dict):
                continue
            who = people.get(str(item.get("name", "")).strip())
            if who is None:
                continue
            if views.copied(self.db, who["id"], item, hers.get(who["id"], []), source, self.now()):
                kept += 1
            else:
                dropped += 1
        if dropped:
            log.info("tidy: %d views were not in her own words, not kept", dropped)
        return kept

    # ---- a private talk ----

    async def _talk(self, talk: dict, conn: dict) -> None:
        a_id, b_id = json.loads(talk["members"])
        a, b = members.get(self.db, a_id), members.get(self.db, b_id)
        said = json.loads(talk["messages"])
        if a is None or b is None or not said:
            self._save(talks_upto=talk["id"])
            return
        names = {a_id: a["name"], b_id: b["name"]}
        lines = "\n".join(f"{names.get(m['member'], '?')}：{m['text']}" for m in said)
        prompt = TALK_PROMPT.format(
            a=a["name"],
            b=b["name"],
            subject=talk["subject"],
            lines=lines,
            now=self._now_line(),
            views=self._views_known([a, b]),
            views_rule=VIEWS_RULE,
        )
        added = 0
        try:
            got = life.parse(await self.ask(conn, SYSTEM, prompt))
            for item in got.get("members") or []:
                who = next((m for m in (a, b) if m["name"] == str(item.get("name", "")).strip()), None)
                text = life.text_of(item.get("text"), 200)
                if who is None or not text:
                    continue
                new = memory.add(self.db, who["id"], "experience", text, source=f"talk:{talk['id']}", now=self.now())
                # The bare line written when the talk ended (``和阿紫私下聊了「…」``) is now said better.
                for old in self.db.all(
                    "SELECT id FROM memories WHERE member = ? AND source = ? AND status = 'active' AND id != ?",
                    (who["id"], f"talk:{talk['id']}", new["id"]),
                ):
                    memory.merge(self.db, old["id"], new["id"])
                added += 1
            added += self._threads(got, {a["name"]: a, b["name"]: b}, "private", f"talk:{talk['id']}")
            hers = {mid: [m["text"] for m in said if m.get("member") == mid] for mid in (a_id, b_id)}
            added += self._views(got, {a["name"]: a, b["name"]: b}, hers, f"talk:{talk['id']}")
        except life.Failed as e:
            self._save(talks_upto=talk["id"])
            self._done(f"私聊「{talk['subject']}」", 0, str(e))
            return
        self._save(talks_upto=talk["id"])
        self._done(f"私聊「{talk['subject']}」", added)

    # ---- the family chat ----

    async def _chat(self, now_please: bool) -> None:
        s = state(self.db)
        new = transcript.after(self.db, s["chat_upto"], limit=100_000)
        if not new:
            return
        if not now_please and (self.busy() or self.now() - new[-1].ts < QUIET):
            return
        if len(new) > SEGMENT:  # long gone: let the oldest go
            new = new[-SEGMENT:]
        if not any(m.from_owner for m in new) and len(new) < MIN_MESSAGES:
            self._save(chat_upto=new[-1].id)
            return
        await self._call(lambda conn: self._tidy_chat(new, conn))

    async def _tidy_chat(self, new: list[transcript.Message], conn: dict) -> None:
        owner_name = owner.name(self.db) or "主人"
        before = [m for m in transcript.load(self.db, len(new) + CONTEXT) if m.id < new[0].id][-CONTEXT:]
        speakers = {m.speaker_id: m.speaker_name for m in new if not m.from_owner}
        family = {m["id"]: m for m in members.all_(self.db)}

        def line(m: transcript.Message) -> str:
            return f"{owner_name if m.from_owner else m.speaker_name}：{m.text}"

        lines = [f"（之前）{line(m)}" for m in before] + [line(m) for m in new]
        shown = known(self.db, "\n".join(m.text for m in new))
        threads = memory.open_threads(self.db)

        def thread_line(t: dict) -> str:
            whose = family[t["member"]]["name"] if t["member"] in family else "家里"
            due = homeclock.world_at(self.db, t["due"]).strftime("%m-%d %H:%M") if t["due"] else "没定"
            return f"#{t['id']} {t['text']}（{whose}来接，{due}）"

        prompt = CHAT_PROMPT.format(
            owner=owner_name,
            names="、".join(m["name"] for m in family.values()) or "（没有）",
            now=self._now_line(),
            known="\n".join(f"#{m['id']} {m['text']}" for m in shown) or "（还没有）",
            threads="\n".join(thread_line(t) for t in threads) or "（没有）",
            views=self._views_known([family[i] for i in speakers if i in family]),
            views_rule=VIEWS_RULE,
            lines="\n".join(lines),
        )
        upto = new[-1].id
        try:
            got = life.parse(await self.ask(conn, SYSTEM, prompt))
        except life.Failed as e:
            self._save(chat_upto=upto)
            self._done("群聊", 0, str(e))
            return
        added, dropped, guessed = 0, 0, 0
        theirs = [m for m in new if m.from_owner]
        shown_ids = {m["id"] for m in shown}
        for item in got.get("owner") or []:
            if not isinstance(item, dict):
                continue
            text = life.text_of(item.get("text"), 200)
            quote = life.text_of(item.get("quote"), 300)
            where = find_quote(quote, theirs)
            if not text or where is None:  # not in what the owner said: not kept
                dropped += 1
                continue
            row = memory.add(
                self.db,
                "",
                "knowledge",
                text,
                scope="family",
                source=f"message:{where.id}",
                quote=quote,
                about="owner",
                now=self.now(),
            )
            for old in item.get("replaces") or []:
                if isinstance(old, int) and old in shown_ids and old != row["id"]:
                    memory.merge(self.db, old, row["id"])
            added += 1
        kept: Counter = Counter()
        for item in got.get("members") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            mid = next((i for i, n in speakers.items() if n == name and i in family), None)
            text = life.text_of(item.get("text"), 200)
            if mid is None or not text or kept[mid] >= EACH_MOST:
                continue
            hers = [m for m in new if m.speaker_id == mid]
            felt = own_words(item.get("felt"), hers)
            guessed += bool(memory.feeling(item.get("felt"))) and not felt
            memory.add(self.db, mid, "experience", text, source=f"message:{hers[0].id}", felt=felt, now=self.now())
            kept[mid] += 1
            added += 1
        for mid in speakers:  # left out: what she said, as she said it (lively.md, 126)
            hers = [m for m in new if m.speaker_id == mid]
            said = "／".join(
                " ".join(m.text.split()) for m in hers if m.text.strip() and not m.text.startswith("[表情")
            )
            if mid not in family or kept[mid] or not said:
                continue
            text = OWN_WORDS.format(said=said)
            text = text if len(text) <= 200 else text[:199] + "…"
            memory.add(self.db, mid, "experience", text, source=f"message:{hers[0].id}", now=self.now())
            added += 1
        talkers = {family[i]["name"]: family[i] for i in speakers if i in family}
        hers_said = {who["id"]: [m.text for m in new if m.speaker_id == who["id"]] for who in talkers.values()}
        added += self._views(got, talkers, hers_said, f"message:{new[0].id}")
        added += self._threads(
            got, talkers or {m["name"]: m for m in family.values()}, "family", f"message:{new[0].id}"
        )
        open_ids = {t["id"] for t in threads}
        for tid in got.get("closes") or []:
            if isinstance(tid, int) and tid in open_ids:
                memory.close(self.db, tid)
        for item in got.get("interests") or []:  # what the owner kept asking about, or said they'd rather not
            if not isinstance(item, dict) or item.get("stance") not in (1, -1):
                continue
            topic = life.text_of(item.get("topic"), 40)
            quote = life.text_of(item.get("quote"), 300)
            where = find_quote(quote, theirs)
            if not topic or where is None:
                dropped += 1
                continue
            memory.interest(
                self.db, stance=item["stance"], topic=topic, quote=quote, source=f"message:{where.id}", now=self.now()
            )
            added += 1
        if dropped:
            log.info("tidy: %d about the owner had no quote of theirs to rest on, not kept", dropped)
        if guessed:
            log.info("tidy: %d feelings were not words she had said herself, left blank", guessed)
        self._save(chat_upto=upto)
        self._done("群聊", added, f"{dropped} 条对不上主人的原话，没记" if dropped else "")

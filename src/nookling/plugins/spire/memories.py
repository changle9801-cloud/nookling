"""What she remembers of Slay the Spire (n4g-spire.md, 4; from the old project's game_memories.py).

Sessions are put together into climbs (a run from the start until she dies or wins). When a climb ends, the
code works out what happened (story.py) and what stood out against her earlier climbs (a new best, a monster that
keeps killing her), and a model writes one to three things she will remember, in her own words, using only what
is in the record; what can't be backed by the record is thrown away, and plain sentences stand in. They are kept
as her memories (经历), with the rest of what she remembers. What keeps happening turns into her views (认知),
one per subject, worded by the code: "觉得力量流太看脸", "跟某个敌人有仇". Her views also go with her next game.

    <data_dir>/games/slay-the-spire/climbs.json   {"climbs": {id: {member, receipts, ended, ...}}, "opinions": {...}}
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from ... import memory
from ...db import Database
from . import story
from .bridge import atomic_json

log = logging.getLogger(__name__)

KINDS = ("流派", "遭遇", "手气", "时刻", "成绩")
FEELINGS = ("兴奋", "得意", "满足", "遗憾", "郁闷", "不服", "记仇", "后怕", "无语", "好笑")
MAX_STORY = 60
SOURCE = "杀戮尖塔"  # memories of a climb: source 杀戮尖塔：<climb id>
VIEWS = "杀戮尖塔的看法"  # her views, one memory per subject
_NUMBER = re.compile(r"\d+")
_NAME = re.compile(r"[A-Za-z][A-Za-z'.-]+(?: [A-Za-z][A-Za-z'.-]+)*")  # an English card or monster name


class Climbs:
    """Which sessions make up which climb, and what keeps happening to each member."""

    def __init__(self, root: Path, now: Callable[[], float] = time.time):
        self.path = root / "climbs.json"
        self.now = now
        data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.climbs: dict[str, dict] = data.get("climbs", {})
        self.opinions: dict[str, dict] = data.get("opinions", {})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(self.path, {"climbs": self.climbs, "opinions": self.opinions})

    def attach(self, receipt: dict) -> tuple[str, bool]:
        """Put a session into its climb: a new one if she started over (or had none going). Returns the climb's id
        and whether it just ended."""
        rid, member = receipt["id"], receipt["member"]
        for cid, climb in self.climbs.items():
            if rid in climb["receipts"]:
                return cid, False
        first = receipt.get("first") or {}
        going = [c for c, v in self.climbs.items() if v["member"] == member and not v["ended"]]
        if first.get("floor") == 0 or not going:
            for c in going:  # started over: the one before was left
                self.climbs[c]["ended"] = True
            cid = "c_" + rid
            self.climbs[cid] = {"member": member, "receipts": [], "ended": False, "remembered": False,
                                "started_at": receipt.get("started_at", self.now())}  # fmt: skip
        else:
            cid = max(going, key=lambda c: self.climbs[c]["started_at"])
        climb = self.climbs[cid]
        climb["receipts"].append(rid)
        if receipt.get("stopped_because") == "game_over" or receipt.get("status") == "finished":
            climb["ended"] = True
            climb["game_over"] = receipt.get("game_over") or {}
        self.save()
        return cid, climb["ended"]

    def record(self, member: str, sig: dict) -> dict:
        """Add a finished climb to her tallies; what stood out against the ones before."""
        op = self.opinions.setdefault(
            member, {"builds": {}, "monsters": {}, "wanted": {}, "best_floor": 0, "climbs": 0}
        )
        now = self.now()
        floor = sig.get("floor") or 0
        stood_out = {"new_record": op["climbs"] > 0 and floor > op["best_floor"], "nemesis": ""}
        op["climbs"] += 1
        op["best_floor"] = max(op["best_floor"], floor)
        build = sig.get("build")
        if build:
            b = op["builds"].setdefault(build["name"], {"tries": 0, "formed": 0, "deaths": 0, "best_floor": 0})
            b["tries"] += 1
            b["formed"] += bool(build["formed"])
            b["deaths"] += bool(sig.get("died"))
            b["best_floor"] = max(b["best_floor"], floor)
            b["at"] = now
        for fight in sig.get("fights", []):
            for name in fight.get("monsters", []):
                op["monsters"].setdefault(name, {"met": 0, "killed_me": 0})["met"] += 1
        for name in sig.get("killer", []):
            mon = op["monsters"].setdefault(name, {"met": 1, "killed_me": 0})
            mon["killed_me"] += 1
            mon["at"] = now
            if mon["killed_me"] >= 2:
                stood_out["nemesis"] = name
        for card in sig.get("wanted", []):
            w = op["wanted"].setdefault(card, {"count": 0})
            w["count"] += 1
            w["at"] = now
        self.save()
        return stood_out

    def views(self, member: str, limit: int = 3) -> list[tuple[str, str]]:
        """Her views, newest first, as (subject, sentence): worded by the code from the tallies, never a model."""
        op = self.opinions.get(member)
        if not op:
            return []
        found: list[tuple[float, str, str]] = []
        for name, b in op["builds"].items():
            if b["tries"] >= 3 and b["formed"] / b["tries"] < 0.3:
                found.append(
                    (b.get("at", 0), f"{name}流", f"觉得{name}流太看脸（试了 {b['tries']} 次只成过 {b['formed']} 次）")
                )
            elif b["formed"] and b["best_floor"] >= op["best_floor"] > 0:
                found.append((b.get("at", 0), f"{name}流", f"最喜欢{name}流（打得最远的一次就是它）"))
        for name, mon in op["monsters"].items():
            if mon["killed_me"] >= 2:
                found.append((mon.get("at", 0), name, f"跟 {name} 有仇（被它打死过 {mon['killed_me']} 次）"))
        for card, w in op["wanted"].items():
            if w["count"] >= 2:
                found.append((w.get("at", 0), card, f"每次都等不到 {card}"))
        return [(subject, text) for _, subject, text in sorted(found, reverse=True)[:limit]]

    def profile(self, member: str) -> str:
        """What goes with her next game: what she's come to think, and how far she's got (n4g-spire.md, 4)."""
        op = self.opinions.get(member)
        if not op or not op.get("climbs"):
            return ""
        said = [text for _, text in self.views(member)]
        said.append(f"最远打到第 {op['best_floor']} 层，一共爬过 {op['climbs']} 次")
        return f"你以前玩过：{'；'.join(said)}。这些是你自己的偏好，可以照着来，也可以这次偏要试试别的。\n"


# ---- putting it into words ----


def prompt(name: str, persona: str, sig: dict, before: Sequence[str]) -> str:
    facts = {k: sig.get(k) for k in ("class", "floor", "act", "hp", "max_hp", "died", "won_game", "killer", "death_floor",
                                     "hp_before_death_fight", "build", "wanted", "close_calls", "key_plays",
                                     "skipped_rewards", "stood_out")}  # fmt: skip
    return (
        f"你是 {name}。你刚打完一局《杀戮尖塔》，下面是这局的真实记录（程序从操作日志里算出来的）。\n"
        f"你的性格：{persona[:300]}\n"
        "把这局里你自己会记住的事写成 1 到 3 条记忆，用你自己的口吻，像过后跟朋友提起时会说的一句话。\n规则：\n"
        f"- kind 只能是：{'、'.join(KINDS)}。流派=这局走了什么、成没成；遭遇=某个敌人或事件；手气=等不到的牌或天降好牌；"
        "时刻=险胜、关键一手；成绩=新纪录、死得特别早。\n"
        f"- feeling 只能是：{'、'.join(FEELINGS)}。\n"
        "- subject 是这条记忆的主角：流派名（如「力量流」）、敌人名、牌名，照记录里的写法。\n"
        "- story 一句话，不超过 40 个字。只能用记录里有的牌名、敌人名和数字，不要补出没发生的事。\n"
        "- intensity 是 0 到 1 的小数，这件事让你多上心。\n"
        "- 没什么值得记的就返回空列表。\n"
        + (
            f"你以前的游戏记忆（别重复一样的话）：{json.dumps(list(before)[-5:], ensure_ascii=False)}\n"
            if before
            else ""
        )
        + "记录："
        + json.dumps(facts, ensure_ascii=False)
        + '\n只输出 JSON：[{"kind":"…","subject":"…","feeling":"…","intensity":0.6,"story":"…"}]'
    )


def checked(story_text: str, sig: dict) -> bool:
    """Every card, monster and number she names is in what happened (not just somewhere in the game)."""
    folded = story_text.casefold()
    allowed = {n.casefold() for n in sig.get("fact_names", [])}
    for n in sig.get("names_seen", []):
        if len(n) >= 3 and n.casefold() in folded and n.casefold() not in allowed:
            return False
    # The game is played in English: any card or monster name in her words must be one of what happened, so a name
    # the model made up (one never in the climb) is caught too.
    for word in _NAME.findall(story_text):
        if not any(word.casefold() in n for n in allowed):
            return False
    numbers = {str(n) for n in sig.get("numbers", [])}
    return all(x in numbers for x in _NUMBER.findall(story_text))


def parse(raw: str, sig: dict) -> list[dict]:
    """The model's blocks that hold up against the record; the rest are dropped."""
    match = re.search(r"\[.*\]", raw or "", re.S)
    try:
        items = json.loads(match.group(0)) if match else []
    except ValueError:
        return []
    bonus = (
        0.2 if (sig.get("stood_out") or {}).get("new_record") or (sig.get("stood_out") or {}).get("nemesis") else 0.0
    )
    out = []
    for item in items[:3] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("story", "")).split())
        if item.get("kind") not in KINDS or item.get("feeling") not in FEELINGS or not text or len(text) > MAX_STORY:
            continue
        if not checked(text, sig):
            continue
        try:
            intensity = min(1.0, max(0.1, float(item.get("intensity", 0.5)) + bonus))
        except (TypeError, ValueError):
            intensity = 0.5
        out.append({"kind": item["kind"], "subject": str(item.get("subject") or item["kind"])[:30],
                    "feeling": item["feeling"], "intensity": intensity, "story": text})  # fmt: skip
    return out


def plain(sig: dict) -> list[dict]:
    """Plain sentences straight from the facts, when the model's answer couldn't be used."""
    stood = sig.get("stood_out") or {}
    build, floor = sig.get("build"), sig.get("floor")
    out = []
    if sig.get("won_game"):
        out.append(
            {
                "kind": "成绩",
                "subject": "通关",
                "feeling": "得意",
                "intensity": 0.9,
                "story": f"打通了，最后在第 {floor} 层",
            }
        )
    elif sig.get("died") and sig.get("killer"):
        killer = sig["killer"][0]
        out.append({"kind": "遭遇", "subject": killer, "feeling": "记仇" if stood.get("nemesis") == killer else "不服",
                    "intensity": 0.6, "story": f"第 {sig.get('death_floor')} 层死在 {killer} 手里"})  # fmt: skip
    if build:
        formed = build["formed"]
        out.append({"kind": "流派", "subject": f"{build['name']}流", "feeling": "兴奋" if formed else "遗憾",
                    "intensity": 0.6 if formed else 0.5,
                    "story": f"{build['name']}流{'成型了' if formed else '没成型'}，打到第 {floor} 层"})  # fmt: skip
    if sig.get("wanted"):
        card = sig["wanted"][0]
        out.append(
            {
                "kind": "手气",
                "subject": card,
                "feeling": "郁闷",
                "intensity": 0.4,
                "story": f"一直等 {card}，一张都没来",
            }
        )
    if stood.get("new_record") and not sig.get("won_game"):
        out.append(
            {
                "kind": "成绩",
                "subject": "新纪录",
                "feeling": "得意",
                "intensity": 0.7,
                "story": f"打到第 {floor} 层，是我最远的一次",
            }
        )
    lift = 0.2 if stood.get("nemesis") or stood.get("new_record") else 0
    return [{**b, "intensity": min(1.0, b["intensity"] + lift)} for b in out[:3]]


# ---- after a session ----


def _keep_views(db: Database, member: str, climbs: Climbs) -> None:
    """Her views as her memories (认知): one per subject, the words changed in place when they change."""
    for subject, text in climbs.views(member, limit=10):
        line = f"玩《杀戮尖塔》：{text}"
        row = db.one(
            "SELECT id, text FROM memories WHERE member = ? AND layer = 'knowledge' AND source = ? AND topic = ? "
            "AND status = 'active'",
            (member, VIEWS, subject),
        )
        if row is None:
            memory.add(db, member, "knowledge", line, source=VIEWS, topic=subject, about=member)
        elif row["text"] != line:
            memory.change(db, row["id"], {"text": line})


async def after_session(
    db: Database, svc, receipt: dict, write: Callable[[str, str], Awaitable[str]], persona: Callable[[str], tuple]
) -> list[dict]:
    """Put the session into its climb; if the climb is over, remember it. ``write(member, prompt)``: her model's
    words; ``persona(member)``: (her name, a few words of her role card). Returns what was remembered."""
    climbs = Climbs(svc.root)
    known = {r for c in climbs.climbs.values() for r in c["receipts"]}
    for older in sorted(svc.receipts(receipt["member"], limit=1000), key=lambda r: r.get("started_at", 0)):
        if older["id"] not in known and older["id"] != receipt["id"] and older.get("actions"):
            climbs.attach(older)  # sessions from before climbs were kept
    cid, ended = climbs.attach(receipt)
    climb = climbs.climbs[cid]
    if not ended or climb.get("remembered"):
        return []
    events = []
    for rid in climb["receipts"]:
        try:
            r = json.loads((svc.root / "runs" / rid / "receipt.json").read_text(encoding="utf-8"))
            events += svc.events(r)
        except (OSError, ValueError) as e:  # a session whose record doesn't check out adds nothing
            log.warning("climb %s: session %s left out: %s", cid, rid, e)
    member = receipt["member"]
    sig = story.signals(events, climb.get("game_over"))
    sig["stood_out"] = climbs.record(member, sig)
    climb["remembered"] = True
    climbs.save()
    _keep_views(db, member, climbs)
    if not story.worth_remembering(sig):
        return []
    name, card = persona(member)
    before = [
        r["text"]
        for r in db.all(
            "SELECT text FROM memories WHERE member = ? AND source LIKE ? AND status = 'active' ORDER BY id DESC LIMIT 5",
            (member, f"{SOURCE}：%"),
        )
    ]
    try:
        blocks = parse(await write(member, prompt(name, card, sig, before)), sig)
    except Exception:  # noqa: BLE001 - her model being unreachable mustn't lose the climb
        log.exception("climb %s: the memories could not be written by the model", cid)
        blocks = []
    blocks = blocks or plain(sig)
    for b in blocks:
        memory.add(db, member, "experience", f"玩《杀戮尖塔》：{b['story']}（{b['feeling']}）", source=f"{SOURCE}：{cid}",
                   topic=b["subject"], importance=1 + round(b["intensity"] * 2))  # fmt: skip
    return blocks

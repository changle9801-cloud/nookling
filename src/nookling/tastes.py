"""What she has come to like and not like (lively.md, 13). What she used to do left no mark on what she wanted next:
her interests were fixed on her card, and what she remembered was what happened, not how it felt. Now a word she leaves
after using something stays with her, in her own words, and can change.

She also says what kind of thing it was and how it felt; this adds that up into what she is into lately. She only ever
sees that in words, never the numbers: a number is something to aim at. The owner sees them on the family page.

What her card says she likes is where she started, not what she has to stay: it fades like anything she leaves
alone, unless what she really looks at takes it up. More of the same soon after counts for less each time.
"""

from __future__ import annotations

import json
import random
import re
import time
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

from .db import Database
from .house_now import ago

THING_LEN = 20
WORDS_LEN = 120
TAG_LEN = 10
RECENT = 5  # the latest things shown each time
OLDER = 3  # and a few older ones, so that what isn't being talked about still comes back
DAY = 86400
FEELS = {"上头": 3.0, "还行": 1.0, "没感觉": 0.0, "腻了": -2.0}  # how she felt, as points for that kind of thing
SHARED = 1.0  # she told the family about it
CAME_BACK = 1.0  # she went back to it by herself...
BACK_AFTER = 6 * 3600  # ...at least this long after the last time
HALF_LIFE = 5 * DAY  # what she leaves alone fades
TREND_OVER = 3 * DAY  # rising or falling, against this long ago
TREND_BY = 0.5
NEW_WITHIN = 2 * DAY
TAGS_SHOWN = 8
TAGS_OFFERED = 15  # the ones she has used, offered back so she doesn't call the same thing something else each time
FOLLOWING_WITHIN = 7 * DAY
FOLLOWING_SHOWN = 5
JUST_THE_APP = ("", "首页", "搜索", "推荐", "首页推荐", "信息流")  # 「小黑盒首页」 says what she used, not what she saw
SAME_NAME = 0.75  # how alike two names are to be one thing: 「多洛可小镇」, 「多洛克小镇」
HOT = 3.0  # 挺迷
WARM = 1.0  # 也看
SATED = 0.7  # the same kind again within a couple of days is worth this much less each time
SATED_WITHIN = 2 * DAY
MANY = 4  # this often in a few days and she is told so: whether that is enough is hers to say
MANY_WITHIN = 3 * DAY
SEED = 3.0  # what her card says she likes counts this much to begin with, and fades like the rest
SEED_GONE = 0.5
SEED_KEY = "likes_seed"  # in the home table: when each card's likes were written, to fade from then
ONE_TAG = re.compile(r"[、，,/；;]")
# Words too plain to find a subject by.
PLAIN = {"各国", "好懂", "什么", "原理", "背后", "来历", "话题", "新闻", "东西", "技巧", "产品", "相关", "出来"}


def add(
    db: Database,
    member_id: str,
    thing: str,
    words: str,
    tool: str = "",
    now: float | None = None,
    *,
    tag: str = "",
    feel: str = "",
    shared: bool = False,
) -> None:
    thing, words = " ".join(thing.split())[:THING_LEN], " ".join(words.split())[:WORDS_LEN]
    tag = " ".join(ONE_TAG.split(tag)[0].split())[:TAG_LEN]  # one kind: 「萌宠、鲸鱼」 would join the two for good
    if thing and (words or tag):
        db.execute(
            "INSERT INTO tastes (at, member, thing, words, tool, tag, feel, shared) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                time.time() if now is None else now,
                member_id,
                thing,
                words,
                tool,
                tag,
                feel if feel in FEELS else "",
                int(shared),
            ),
        )


def _same(a: str, b: str) -> bool:
    """One thing under two names; numbers have to agree: 第 99 发 and 第 100 发 are two."""
    if a in b or b in a:
        return True
    return re.findall(r"\d+", a) == re.findall(r"\d+", b) and SequenceMatcher(None, a, b).ratio() >= SAME_NAME


def _grouped(db: Database, member_id: str) -> list[dict]:
    """Each thing and what she said of it, latest first. 「数织」 and 「那个数织游戏」 are the same thing."""
    groups: list[dict] = []
    rows = db.all("SELECT at, thing, words FROM tastes WHERE member = ? AND words != '' ORDER BY id", (member_id,))
    for row in rows:
        name = row["thing"].lower()
        group = next((g for g in groups if _same(name, g["key"])), None)
        if group is None:
            group = {"key": name, "thing": row["thing"], "said": []}
            groups.append(group)
        group["said"].append(row["words"])
        group["at"] = row["at"]
    return sorted(groups, key=lambda g: g["at"], reverse=True)


def _tagged(db: Database, member_id: str) -> list[dict]:
    """Each kind of thing she has named, with its rows. 「太空」 and 「太空新闻」 are the same kind."""
    groups: list[dict] = []
    rows = db.all("SELECT at, tag, feel, shared FROM tastes WHERE member = ? AND tag != '' ORDER BY id", (member_id,))
    for row in rows:
        tag = ONE_TAG.split(row["tag"])[0].strip()  # one kept before as 「萌宠、鲸鱼」 would join the two
        name = tag.lower()
        group = next((g for g in groups if name in g["key"] or g["key"] in name), None)
        if group is None:
            group = {"key": name, "tag": tag, "rows": []}
            groups.append(group)
        group["rows"].append(row)
    return groups


def _points(rows: list[dict], upto: float) -> float:
    """How much she is into it at that moment: what she felt, told and came back for, fading with time. More of
    the same soon after is worth less: nobody is as keen the sixth time in two days."""
    total, last = 0.0, None
    for i, row in enumerate(rows):
        if row["at"] > upto:
            break
        worth = FEELS.get(row["feel"], 0.0) + (SHARED if row["shared"] else 0.0)
        if last is not None and row["at"] - last >= BACK_AFTER and row["feel"] != "腻了":
            worth += CAME_BACK
        if worth > 0:
            worth *= SATED ** sum(1 for r in rows[:i] if row["at"] - r["at"] < SATED_WITHIN)
        total += worth * 0.5 ** ((upto - row["at"]) / HALF_LIFE)
        last = row["at"]
    return total


def interests(db: Database, member_id: str, now: float | None = None) -> list[dict]:
    """The kinds of thing she is into lately, most first; those she has lost interest in without saying so drop off."""
    now = time.time() if now is None else now
    out = []
    for group in _tagged(db, member_id):
        rows = group["rows"]
        score = _points(rows, now)
        tired = rows[-1]["feel"] == "腻了"
        if score <= 0.1 and not tired:
            continue
        then = _points(rows, now - TREND_OVER)
        out.append(
            {
                "tag": group["tag"],
                "score": round(score, 1),
                "times": len(rows),
                "lately": sum(1 for r in rows if 0 <= now - r["at"] < MANY_WITHIN),
                "tired": tired,
                "new": now - rows[0]["at"] < NEW_WITHIN,
                "trend": "up" if score > then + TREND_BY else "down" if score < then - TREND_BY else "same",
            }
        )
    return sorted(out, key=lambda x: x["score"], reverse=True)[:TAGS_SHOWN]


def following(db: Database, member_id: str, skip: Iterable[str] = (), now: float | None = None) -> list[dict]:
    """The particular things she has been on about lately, what she keeps going back to first. ``skip``: names of
    what she was using, which isn't what she was looking at: 「小黑盒首页」."""
    now = time.time() if now is None else now
    skip = {s.lower() + end for s in skip if s for end in JUST_THE_APP}
    groups: list[dict] = []
    for row in db.all("SELECT at, thing, words FROM tastes WHERE member = ? ORDER BY id", (member_id,)):
        name = row["thing"].lower()
        if name.replace(" ", "") in skip:
            continue
        group = next((g for g in groups if _same(name, g["key"])), None)
        if group is None:
            group = {"key": name, "thing": row["thing"], "times": 0, "first": row["at"], "words": ""}
            groups.append(group)
        group["times"] += 1
        group["at"] = row["at"]
        group["words"] = row["words"] or group["words"]
    recent = [g for g in groups if now - g["at"] < FOLLOWING_WITHIN]
    recent.sort(key=lambda g: (g["times"] > 1, g["at"]), reverse=True)
    return [
        {
            "thing": g["thing"],
            "times": g["times"],
            "days": int((g["at"] - g["first"]) // DAY) + 1,
            "words": g["words"],
        }
        for g in recent[:FOLLOWING_SHOWN]
    ]


def view(
    db: Database, member_id: str, skip: Iterable[str] = (), now: float | None = None, member: dict | None = None
) -> dict:
    """For the family page."""
    start = [{"name": x["name"], "score": x["score"]} for x in likes(db, member, now)["start"]] if member else []
    return {
        "following": following(db, member_id, skip, now),
        "tags": interests(db, member_id, now),
        "start": start,
    }


# ---- where she started, and what is left of it ----


def card_likes(member: dict) -> list[dict]:
    """What her card says she likes, thing by thing: 「神话（北欧、山海经）」 is 神话, with 神话, 北欧 and 山海经."""
    things, depth, word = [], 0, ""
    for ch in (member.get("interests") or "") + "\n":
        depth += (ch in "（(") - (ch in "）)")
        if depth <= 0 and ch in "、，,；;。\n":
            things.append(word)
            word, depth = "", 0
        else:
            word += ch
    out = []
    for thing in things:
        name = re.split(r"[（(]", thing)[0].strip()
        if len(name) >= 2 and "随兴趣" not in thing:
            said = [w for w in re.split(r"[（()）、，,；;/和与及的\s]+", thing) if len(w) >= 2]
            out.append({"name": name, "words": said})
    return out


def seed(db: Database, now: float | None = None) -> None:
    """Note when each card's likes were written or last changed: they fade from then. When the home starts, and
    when a card changes."""
    now = time.time() if now is None else now
    row = db.one("SELECT value FROM home WHERE key = ?", (SEED_KEY,))
    kept = json.loads(row["value"]) if row else {}
    fresh = {}
    for m in db.all("SELECT id, interests FROM members"):
        old = kept.get(m["id"])
        fresh[m["id"]] = old if old and old["text"] == m["interests"] else {"text": m["interests"], "at": now}
    if fresh != kept:
        db.execute(
            "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (SEED_KEY, json.dumps(fresh, ensure_ascii=False)),
        )


def _seeded(db: Database, member: dict, now: float) -> float:
    row = db.one("SELECT value FROM home WHERE key = ?", (SEED_KEY,))
    kept = (json.loads(row["value"]) if row else {}).get(member["id"])
    return kept["at"] if kept and kept["text"] == member.get("interests") else now


def _keys(word: str) -> set[str]:
    """What to look for in a text for this word: itself, and for a longer one its first and last two characters
    (「都市传说考据」: 都市, 考据). Two letters alone find too much (ai is in said). Crude, and wrong now and
    then."""
    word = word.casefold()
    keys = {word, word[:2], word[-2:]} if 4 <= len(word) <= 6 else {word}
    return {k for k in keys if len(k) >= 2 and k not in PLAIN and not (k.isascii() and len(k) < 3)}


def likes(db: Database, member: dict, now: float | None = None) -> dict:
    """What she is into now, and what is left of where she started: her own kinds of thing, and those of her
    card's likes that have not faded yet and that nothing she looks at has taken up (or that she is tired of)."""
    now = time.time() if now is None else now
    tags = interests(db, member["id"], now)
    left = SEED * 0.5 ** (max(0.0, now - _seeded(db, member, now)) / HALF_LIFE)
    start = []
    if left >= SEED_GONE:
        hers = set().union(*(_keys(x["tag"]) for x in tags)) if tags else set()
        for thing in card_likes(member):
            if not hers & set().union(*(_keys(w) for w in thing["words"])):
                start.append({**thing, "score": round(left, 1)})
    return {"now": [x for x in tags if x["score"] >= WARM and not x["tired"]], "start": start}


def likes_line(db: Database, member: dict, now: float | None = None) -> str:
    """For her card as she is told it: what she is into, in place of the likes written for her."""
    got = likes(db, member, now)
    into = "、".join(x["tag"] for x in got["now"][:4])
    start = "、".join(x["name"] for x in got["start"][:4])
    if into and start:
        return f"你这阵子在看：{into}。一开始喜欢的还有：{start}（那是起点，会变）"
    if into:
        return f"你这阵子在看：{into}（会变，看什么随你）"
    return f"你一开始喜欢的：{start}（只是起点，会变，看什么随你）" if start else ""


def like_words(db: Database, member: dict, now: float | None = None) -> list[str]:
    """Words to find what she is into by: in what is said in the chat, in an article, in what a tool is for."""
    got = likes(db, member, now)
    said = [x["tag"] for x in got["now"]] + [w for x in got["start"] for w in x["words"]]
    return sorted(set().union(*(_keys(w) for w in said))) if said else []


def own_words(db: Database, member: dict, now: float | None = None) -> list[str]:
    """Her words whole, not cut down to their ends: what a headline has to say for it to be worth bringing her turn
    forward (lively.md, 130). Cut down, 林间小世界, 游戏开发 and 模型对比 found 世界, 开发 and 模型 in a piece on
    Jeep's new cars, and she was got up for it."""
    got = likes(db, member, now)
    # Her own kinds of thing, and of her card's words those of three characters or more: two cut from a sentence
    # of it (原来, 都行) are in any headline. Nobody's name: 「最黏 Claude」 is not a liking for news of Claude.
    said = [x["tag"] for x in got["now"]] + [w for x in got["start"] for w in x["words"] if len(w) >= 3]
    family = db.all("SELECT name, aliases FROM members")
    names = {n.casefold() for m in family for n in (m["name"], *json.loads(m["aliases"] or "[]"))}
    words = {w.casefold() for w in said} - names
    return sorted(w for w in words if len(w) >= 2 and w not in PLAIN and not (w.isascii() and len(w) < 3))


def tags_used(db: Database, member_id: str) -> list[str]:
    """What she has called things, those she says most first."""
    used = Counter({g["tag"]: len(g["rows"]) for g in _tagged(db, member_id)})
    return [tag for tag, _ in used.most_common(TAGS_OFFERED)]


def into_lately(db: Database, member_id: str, now: float | None = None) -> str:
    """What she is into lately, in words and no scores; "" while there is nothing to say."""
    tags = interests(db, member_id, now)
    hot = [x["tag"] for x in tags if x["score"] >= HOT and not x["tired"]][:2]
    warm = [x["tag"] for x in tags if WARM <= x["score"] < HOT and not x["tired"]][:2]
    tired = [x["tag"] for x in tags if x["tired"]][:2]
    parts = [
        f"挺迷{'、'.join(hot)}" if hot else "",
        f"也看{'、'.join(warm)}" if warm else "",
        f"{'、'.join(tired)}有点腻了" if tired else "",
        *(f"{x['tag']}这几天看了 {x['lately']} 回" for x in tags if x["lately"] >= MANY and not x["tired"]),
    ]
    said = "，".join(p for p in parts if p)
    return f"[你这阵子] {said}（这阵子的样子，会变，不用照着做）" if said else ""


def words(db: Database, member_id: str, rng: random.Random, now: float | None = None) -> list[str]:
    """What she knows of her own taste, whether or not anyone has brought it up lately."""
    now = time.time() if now is None else now
    lately = into_lately(db, member_id, now)
    groups = _grouped(db, member_id)
    if not groups:
        return [lately] if lately else []
    older = groups[RECENT:]
    shown = groups[:RECENT] + rng.sample(older, min(OLDER, len(older)))
    lines = [lately] if lately else []
    lines.append("[你的口味]（你自己用过、感觉过的，会变。只是你知道这些，不用照着做）")
    for g in shown:
        said = g["said"]
        felt = f"先是「{said[0]}」，后来「{said[-1]}」" if len(said) > 1 else f"「{said[0]}」"
        lines.append(f"- {g['thing']}（{len(said)} 回，上回 {ago(now - g['at'])}）：{felt}")
    return lines


def thought_of(db: Database, member_id: str, rng: random.Random, now: float | None = None) -> str:
    """Something of her own that comes back to her, the older the likelier; "" if she has nothing yet."""
    now = time.time() if now is None else now
    groups = _grouped(db, member_id)
    if not groups:
        return ""
    aged = [g for g in groups if now - g["at"] > DAY] or groups
    g = rng.choice(aged)
    return f"你之前说「{g['thing']}」：{g['said'][-1]}。现在还惦记吗？（只是个由头，不想就算）"


def has_any(db: Database, member_id: str) -> bool:
    return db.one("SELECT 1 FROM tastes WHERE member = ? AND words != '' LIMIT 1", (member_id,)) is not None

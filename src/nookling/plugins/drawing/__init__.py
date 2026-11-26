"""画画 (n4h-drawing.md): a member draws a picture, and the family chat sees it.

Off until turned on in 扩展 → 插件. The pictures come from one brush, a Codex (subscription) connection, whoever
draws: the members the owner allows think up what to draw with their own model, and the brush draws it
(codex.py). In the family chat she takes a request by writing [画:名字|画面描述] (or [画:表情:名字|…] for a
sticker); the picture is drawn in the background and she posts it in the chat. In her own time she may also
choose to draw something of her own: it becomes her note, and she may show it in the chat. Every picture is kept in the
``drawings`` table, the files as ``images/dr-<id>.png``.

With the 画笔 (lively.md, 129) she paints with her own hand instead: stroke by stroke, in a few passes, the open pages
watching (hand.py, web/paintview.js). No Codex brush is needed for that, and it has its own who and how many.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from pathlib import Path

from ... import budget, engines, gateway, homeclock, members, owner
from ...db import Database
from ...gateway import ModelError
from ...transcript import OWNER
from .. import Activity, Plugin
from ..stickers import library
from . import codex, hand

KEY = "plugin.drawing"
STYLE = (
    "Q 版卡通表情包，方形构图，纯白背景，线条干净，颜色鲜明，人物表情夸张有趣；"
    "如果画面里有文字，用大号粗体中文，字要写对；内容健康，不画真实存在的人。"
)
# hand: who may paint by hand (None: everyone in the family); hand_per_day, passes: how many, in how many goes each.
DEFAULTS = {"members": [], "brush": None, "per_day": 5, "style": STYLE, "hand": None, "hand_per_day": 2, "passes": 4}
LIMITS = {"per_day": (1, 20), "hand_per_day": (1, 10), "passes": (2, 6)}
LIMIT_SAID = {"per_day": "每天几张", "hand_per_day": "每天手绘几张", "passes": "一张画几遍"}
PAINT_TOKENS = 8000  # a pass of strokes is long
TAG = re.compile(r"\[\s*画\s*[:：]\s*(?:(表情)\s*[:：]\s*)?([^|｜\]\n]{1,20}?)\s*[|｜]\s*([^\]]{1,2000}?)\s*\]")
MAX_DESCRIPTION = 600  # a long description is still a drawing (cut down), not raw text in the chat
BRUSH_KIND = "codex_cli"
LOOKS = 200  # characters of each member's appearance told to the brush
IDEA = """\
你决定画一张画：{topic}
想好这张画，再用你自己的口吻给它配一段话（像一篇小笔记：为什么画它、画的时候在想什么，100 字以内）。
- 名字 2 到 8 个字；画面描述要具体（300 字以内）：画什么、谁、什么动作和表情、图上有没有字。内容健康，不画真人。
- 画好了想给家人们看，share 写 true，message 写发到群里时配的一句话；只想自己留着就写 false。{share_note}
{looks}
只输出一个 JSON 对象：{{"label": "名字", "description": "画面描述", "text": "配的话", "share": false, "message": ""}}"""

_one_at_a_time = asyncio.Lock()  # the whole home draws one picture at a time


def settings(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    return {**DEFAULTS, **(json.loads(row["value"]) if row else {})}


def _save(db: Database, s: dict) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(s, ensure_ascii=False)),
    )


def brushes(db: Database) -> list[dict]:
    return [c for c in db.all("SELECT id, name, kind, command, model FROM connections ORDER BY id")
            if c["kind"] == BRUSH_KIND]  # fmt: skip


def brush(db: Database) -> dict | None:
    """The connection that draws: the one chosen, else the Codex one an allowed member thinks with, else any."""
    found = brushes(db)
    s = settings(db)
    chosen = next((c for c in found if c["id"] == s["brush"]), None)
    if chosen:
        return chosen
    theirs = {m["connection_id"] for m in members.all_(db) if m["id"] in s["members"]}
    return next((c for c in found if c["id"] in theirs), found[0] if found else None)


def drawn_today(db: Database, member_id: str) -> int:
    since = homeclock.start_of_day(db, time.time())
    return db.one("SELECT count(*) AS n FROM drawings WHERE member = ? AND at >= ?", (member_id, since))["n"]


def left_today(db: Database, member_id: str) -> int:
    return max(0, settings(db)["per_day"] - drawn_today(db, member_id))


def has_brush(db: Database) -> bool:
    """A Codex brush, or another brush engine picked in 扩展 → 引擎 (plug-points.md, 5)."""
    return brush(db) is not None or engines.current(db, "brush")[1] is not None


def can_draw(db: Database, member_id: str) -> bool:
    return member_id in settings(db)["members"] and has_brush(db)


def painters(db: Database) -> list[str]:
    """Who may paint by hand (lively.md, 129): those chosen, or everyone until the owner chooses."""
    chosen = settings(db)["hand"]
    return list(chosen) if isinstance(chosen, list) else [m["id"] for m in members.all_(db)]


def painted_today(db: Database, member_id: str) -> int:
    since = homeclock.start_of_day(db, time.time())
    sql = "SELECT count(*) AS n FROM drawings WHERE member = ? AND hand = 1 AND at >= ?"
    return db.one(sql, (member_id, since))["n"]


def hand_left(db: Database, member_id: str) -> int:
    return max(0, settings(db)["hand_per_day"] - painted_today(db, member_id))


# ---- 扩展 → 插件 → 画画 ----


class Settings:
    @staticmethod
    def view(db: Database) -> dict:
        s = settings(db)
        names = {m["id"]: m["name"] for m in members.all_(db)}
        recent = db.all("SELECT * FROM drawings ORDER BY at DESC LIMIT 12")
        found = brush(db)
        cut_off = time.time() - codex.TIMEOUT - 60  # still not done by now: the home stopped while she drew
        return {
            **s,
            "brush": found["id"] if found else None,
            "brushes": [{"id": c["id"], "name": c["name"]} for c in brushes(db)],
            "today": {mid: drawn_today(db, mid) for mid in s["members"]},
            "hand": painters(db),
            "hand_today": {m["id"]: painted_today(db, m["id"]) for m in members.all_(db)},
            "default_style": STYLE,
            "recent": [
                {
                    **r,
                    "name": names.get(r["member"], r["member"]),
                    "asked_by_name": _who(db, r["asked_by"], names),
                    "error": r["error"] or ("没画完（家里中途停了）" if not r["ok"] and r["at"] < cut_off else ""),
                }
                for r in recent
            ],
        }

    @staticmethod
    def change(db: Database, body: dict) -> dict:
        s = settings(db)
        known = {m["id"] for m in members.all_(db)}
        if "members" in body:
            given = body["members"]
            if not isinstance(given, list) or any(m not in known for m in given):
                raise ValueError("只能选家里的家人")
            s["members"] = list(dict.fromkeys(given))
        if "hand" in body:
            given = body["hand"]
            if not isinstance(given, list) or any(m not in known for m in given):
                raise ValueError("只能选家里的家人")
            s["hand"] = list(dict.fromkeys(given))
        if "brush" in body:
            if body["brush"] not in (None, "") and not any(c["id"] == body["brush"] for c in brushes(db)):
                raise ValueError("画笔要选一个 Codex（订阅）的连接")
            s["brush"] = body["brush"] or None
        for key, (low, high) in LIMITS.items():
            if key in body:
                try:
                    value = int(body[key])
                except (TypeError, ValueError):
                    raise ValueError(f"{LIMIT_SAID[key]}要写数字") from None
                if not low <= value <= high:
                    raise ValueError(f"{LIMIT_SAID[key]}要在 {low} 到 {high} 之间")
                s[key] = value
        if "style" in body:
            style = " ".join(str(body["style"] or "").split())[:300]
            s["style"] = style or STYLE
        _save(db, s)
        return Settings.view(db)


def _who(db: Database, asked_by: str, names: dict) -> str:
    if asked_by == OWNER:
        return owner.name(db) or "主人"
    return names.get(asked_by, "")


# ---- in the chat (n4h-drawing.md, 3) ----


class Chat:
    @staticmethod
    def prompt(db: Database, member: dict) -> str:
        if not has_brush(db):
            return ""
        s = settings(db)
        if member["id"] not in s["members"]:
            painters = [m["name"] for m in members.all_(db) if m["id"] in s["members"] and m["at_home"]]
            if not painters:
                return ""
            return (
                f"家里的{'、'.join(painters)}会画画。真的想要一张图时（想要个专属表情、想看她画点什么），"
                "可以 @她 用大白话说想要什么；偶尔请一次就好，别动不动就找她。"
            )
        left = left_today(db, member["id"])
        if left <= 0:
            return "画画：你今天已经画不动了，有人请你画，就用你的口吻说明天再说。"
        lines = [
            "画画：",
            "- 你会画画。群里有人请你画一张图时，如果你愿意，就在回复末尾写 [画:名字|画面描述]，群里看不到这个标记；"
            "图会在后台画好（大约一分钟），画好了你会把它发到群里。",
            "- 要的是表情包，就写 [画:表情:名字|画面描述]：画好了还会存进表情包库，之后大家用 [表情:名字] 就能发。",
            "- 一定要用这个标记让它真的画出来，不要用文字、符号拼一个假的图糊弄。",
            "- 名字 2 到 8 个字；画面描述要具体（300 字以内）：画谁、什么动作和表情、图上写什么字。画家里人时照下面的外形来。",
            "- 回复里正常说一句接活的话就行（比如「行，等我一会儿」），不要提标记或系统。一次只画一张。",
            f"- 只在有人请你时才画，不要主动给人画。内容健康，不画真人。今天你还能画 {left} 张。",
        ]
        looks = _looks(db)
        if looks:
            lines.append(looks)
        return "\n".join(lines)

    @staticmethod
    def reply(db: Database, member: dict, text: str) -> tuple[str, list[dict]]:
        """Her answer without its [画:…] tags; the drawing she took on, to be done after it (the first one)."""
        found = [
            (bool(m.group(1)), m.group(2).strip(), m.group(3).strip()[:MAX_DESCRIPTION]) for m in TAG.finditer(text)
        ]
        if not found:
            return text, []
        text = TAG.sub(" ", text)
        text = "\n".join(re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.splitlines()).strip()
        if not can_draw(db, member["id"]) or left_today(db, member["id"]) <= 0:
            return text, []
        sticker, label, description = found[0]
        return text, [{
            "do": "draw",
            "details": {"label": label, "description": description, "sticker": sticker, "in_chat": True},
            "notice": f"🖌 {member['name']}在画：{label}",
        }]  # fmt: skip

    @staticmethod
    def picture(db: Database, file: str) -> str:
        """A drawing in the chat, in words: the members read the chat, they don't see it."""
        row = drawing_of(db, file)
        if row is None:
            return ""
        m = members.get(db, row["member"])
        return f"附图：{m['name'] if m else '家里人'}画的「{row['label']}」，画的是{row['description'][:200]}"


def _looks(db: Database) -> str:
    lines = [f"- {m['name']}：{m['appearance'][:LOOKS]}" for m in members.all_(db) if m["appearance"].strip()]
    return "家里人的外形（画她们时照这个来）：\n" + "\n".join(lines) if lines else ""


def draw_prompt(db: Database, label: str, description: str, sticker: bool) -> str:
    parts = [f"画一张{'表情包' if sticker else '图'}，名字叫「{label}」。", f"画面：{description}"]
    looks = _looks(db)
    if looks:
        parts.append(looks)
    parts.append(f"风格要求：{settings(db)['style']}")
    parts.append("直接画出来，不用解释，也不要追问。")
    return "\n".join(parts)


# ---- drawing (an activity: the record, the 动态 and being busy come with it) ----


def _sit_at_a_desk(life, member: dict) -> None:
    """She goes to a desk to draw: in her room, where she is, the study, anywhere; a computer will do."""
    house, mid = life.house, member["id"]
    kinds = house.all_kinds()
    here = (house.where.get(mid) or {}).get("room")
    # The study and where the family gathers are whichever rooms are for that now (lively.md, 33).
    near = [f"bed-{mid}", here, house.room_of("study"), house.gathering_room()]
    order = list(dict.fromkeys(r for r in [*near, *(r["id"] for r in house.rooms)] if r))
    for category in ("desk", "computer"):
        for rid in order:
            try:
                seats = house.free_seats(rid, mid)
            except Exception:  # noqa: BLE001 - a room that isn't there is just skipped
                continue
            for piece, use in seats:
                if kinds.get(piece["type"], {}).get("category") == category:
                    if house.wander(mid, "seat", piece, use, "draw"):
                        house.hold(mid, "activity")
                        life.tell({"type": "moved"})
                    return


def _picture(found) -> Path:
    """What a brush engine handed back, if it is a picture file."""
    path = Path(found)
    if path.suffix.lower() not in codex.PICTURES or not path.is_file() or not 0 < path.stat().st_size <= 20_000_000:
        raise ValueError("画笔交回来的不是一张图")
    return path


def keep(db: Database, picture) -> str:
    """The picture copied into images/: its file name there."""
    folder = db.path.parent / "images"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"dr-{uuid.uuid4().hex[:10]}{picture.suffix.lower()}"
    (folder / name).write_bytes(picture.read_bytes())
    return name


def make_sticker(db: Database, drawing_id: int) -> dict:
    """The drawing into the sticker library, under its name (with a number if the name is taken)."""
    row = db.one("SELECT * FROM drawings WHERE id = ?", (drawing_id,))
    if row is None or not row["ok"] or not row["file"]:
        raise ValueError("没有这张画")
    lib = library.load(db)
    have = next((s for s in lib["stickers"] if s["id"] == row["sticker"]), None)
    if have:
        return have
    taken = {s["label"] for s in lib["stickers"]}
    label, n = row["label"][:28], 2
    while label in taken:
        label, n = f"{row['label'][:26]}{n}", n + 1
    data = (db.path.parent / "images" / row["file"]).read_bytes()
    sticker = library.add_sticker(db, row["file"], data, label, row["description"][:100])
    db.execute("UPDATE drawings SET sticker = ? WHERE id = ?", (sticker["id"], drawing_id))
    return sticker


def picture_of(db: Database, ref: str) -> str:
    """The drawing an activity's ref leads to (her note, or the drawing itself), for the 动态: its file, or ''."""
    kind, _, rid = (ref or "").partition(":")
    if not rid.isdigit():
        return ""
    if kind == "note":
        row = db.one("SELECT image FROM notes WHERE id = ?", (int(rid),))
        return row["image"] if row else ""
    if kind == "drawing":
        row = db.one("SELECT file FROM drawings WHERE id = ? AND ok = 1", (int(rid),))
        return row["file"] if row else ""
    return ""


def drawing_of(db: Database, file: str) -> dict | None:
    return db.one("SELECT * FROM drawings WHERE file = ? AND ok = 1", (file,)) if file.startswith("dr-") else None


def _words(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def shared_today(db: Database, member_id: str) -> int:
    """Her own drawings she showed the chat today: each counts as speaking up by herself."""
    since = homeclock.start_of_day(db, time.time())
    return db.one(
        "SELECT count(*) AS n FROM drawings WHERE member = ? AND asked_by = '' AND message IS NOT NULL AND at >= ?",
        (member_id, since),
    )["n"]


def _shares_left(life, member_id: str) -> int:
    from ...life import SHARES_PER_DAY

    return SHARES_PER_DAY - life.shares_today(member_id) - shared_today(life.db, member_id)


class _Spoilt(Exception):
    """The brush didn't draw it."""


async def _paint(life, member: dict, conn: dict, label: str, description: str, **row) -> tuple[int, str]:
    """The brush draws it, one picture at a time in the whole home: its row in ``drawings``, and its file."""
    db, mid = life.db, member["id"]
    sticker, asked_by, by_owner = row["sticker"], row["asked_by"], row["by_owner"]
    async with _one_at_a_time:
        _sit_at_a_desk(life, member)
        did = db.execute(
            "INSERT INTO drawings (at, member, asked_by, label, description) VALUES (?, ?, ?, ?, ?)",
            (time.time(), mid, asked_by, label, description),
        ).lastrowid
        prompt = draw_prompt(db, label, description, sticker)

        async def own():
            if conn is None:
                raise ModelError("还没有画笔：要先有一个 Codex（订阅）的连接")
            return await codex.draw(db, conn, prompt, member=mid, by_owner=by_owner)

        try:
            picture = await engines.use(db, "brush", own, db, prompt, member=mid, by_owner=by_owner, check=_picture)
            file = keep(db, picture)
        except (ModelError, OSError) as e:
            db.execute("UPDATE drawings SET error = ? WHERE id = ?", (str(e)[:300], did))
            raise _Spoilt(str(e)) from None
        db.execute("UPDATE drawings SET ok = 1, file = ? WHERE id = ?", (file, did))
    return did, file


async def _draw(life, member: dict, decision: dict) -> tuple[str, str]:
    """One she was asked for in the chat (posted there), or her own idea (her note, n4h-drawing.md, 3)."""
    db, mid = life.db, member["id"]
    if mid not in settings(db)["members"]:
        raise ValueError("她没有被允许画画")
    conn = brush(db)
    if not has_brush(db):
        raise ValueError("还没有画笔：要先有一个 Codex（订阅）的连接")
    if left_today(db, mid) <= 0:
        raise ValueError("今天画满了")
    if decision.get("in_chat"):
        return await _asked(life, member, conn, decision)
    return await _own(life, member, conn, decision)


async def _asked(life, member: dict, conn: dict, decision: dict) -> tuple[str, str]:
    db, mid = life.db, member["id"]
    label, description = _words(decision.get("label"), 20), _words(decision.get("description"), MAX_DESCRIPTION)
    if not label or not description:
        raise ValueError("没说要画什么")
    sticker, asked_by = bool(decision.get("sticker")), str(decision.get("asked_by") or "")
    try:
        did, file = await _paint(life, member, conn, label, description, sticker=sticker, asked_by=asked_by,
                                 by_owner=asked_by == OWNER)  # fmt: skip
    except _Spoilt as e:
        life.chat.post(mid, f"「{label}」这张翻车了，没画出来。", anyway=True)
        life.chat.notice(f"{member['name']}没画出「{label}」：{e}")
        raise ValueError(f"没画出「{label}」：{e}") from None
    if sticker:
        make_sticker(db, did)
    asker = _who(db, asked_by, {m["id"]: m["name"] for m in members.all_(db)})
    to = f" @{asker}" if asker and asked_by != mid else ""
    said = f"画好了{to}，「{label}」" + ("，存进表情包了，拿去用。" if sticker else "。")
    message = life.chat.post(mid, said, image=file, anyway=True)
    if message:
        db.execute("UPDATE drawings SET message = ? WHERE id = ?", (message.id, did))
    whose = f"（{asker}要的）" if asker and asked_by != mid else ""
    return f"画了一张「{label}」{whose}" + ("，存成了表情包" if sticker else ""), f"drawing:{did}"


async def _own(life, member: dict, conn: dict, decision: dict) -> tuple[str, str]:
    """Her own idea: she thinks it up, the brush draws it, it becomes her note; shown to the chat if she likes."""
    db, mid = life.db, member["id"]
    _sit_at_a_desk(life, member)
    left = _shares_left(life, mid)
    share_note = "" if left > 0 else "今天你已经在群里说够了，share 只能写 false。"
    family = [m for m in members.all_(db) if m["at_home"]]
    topic = _words(decision.get("topic") or decision.get("reason"), 200) or "随便画点你想画的"
    idea = await life._json(member, family, IDEA.format(topic=topic, share_note=share_note, looks=_looks(db)))
    label, description = _words(idea.get("label"), 20), _words(idea.get("description"), MAX_DESCRIPTION)
    text = _words(idea.get("text"), 500) or description[:200]
    if not label or not description:
        raise ValueError("想画画，但没想好画什么")
    try:
        did, file = await _paint(life, member, conn, label, description, sticker=False, asked_by="",
                                 by_owner=bool(decision.get("manual")))  # fmt: skip
    except _Spoilt as e:
        raise ValueError(f"没画出「{label}」：{e}") from None
    note = db.execute(
        "INSERT INTO notes (at, member, kind, title, text, image) VALUES (?, ?, 'drawing', ?, ?, ?)",
        (life.now(), mid, label, text, file),
    ).lastrowid
    db.execute("UPDATE drawings SET note = ? WHERE id = ?", (note, did))
    life._remember(mid, f"画了一张画「{label}」：{text[:60]}", f"note:{note}")
    shared = False
    if idea.get("share") is True and _shares_left(life, mid) > 0:
        message = life.chat.post(mid, _words(idea.get("message"), 300) or f"画了一张「{label}」", image=file)
        if message:  # None in the middle of a round: she keeps it to herself then
            db.execute("UPDATE drawings SET message = ? WHERE id = ?", (message.id, did))
            shared = True
    return f"画了一张画「{label}」" + ("，发到了群里" if shared else ""), f"note:{note}"


# ---- 画笔: by her own hand (lively.md, 129) ----


async def _ask_painting(life, member: dict, family: list[dict], prompt_for, picture: Path | None) -> dict:
    """A pass, as JSON: shown the sheet as it stands if her model can see, else from what she remembers of it."""
    from ...life import AGAIN, Failed, Life, _by_owner, parse

    db, mid = life.db, member["id"]
    if getattr(life.ask, "__func__", None) is not Life._ask_model:  # a stand-in model (tests): words only
        return await life._json(member, family, prompt_for(False))
    conn = members.runs_on(db, member)
    key = (conn["id"], conn["kind"], conn["model"])
    system = life._system(member, family)

    async def say(content) -> str:
        messages = [{"role": "user", "content": content}]
        answer = await gateway.ask(db, conn, system, messages, purpose="life", by_owner=_by_owner.get(), member=mid,
                                   max_tokens=PAINT_TOKENS)  # fmt: skip
        return answer.text

    seen = picture is not None and picture.is_file() and conn["kind"] != "grok_cli" and key not in life.text_only
    try:
        if seen:
            try:
                raw = await say(gateway.picture_content(conn, picture, prompt_for(True)))
            except gateway.ModelError as e:
                if not re.search(r"image|vision|multimodal|图|视觉", str(e), re.I):
                    raise
                life.text_only.add(key)
                seen = False
        if not seen:
            raw = await say(prompt_for(False))
        try:
            return parse(raw)
        except Failed:
            said = " ".join(str(raw or "").split())[:300]
            again = await say(prompt_for(False) + AGAIN.format(said=said))
            try:
                return parse(again)
            except Failed:
                raise Failed(f"回答不是合法的 JSON（她回的是：「{said[:200]}」）") from None
    except (gateway.ModelError, members.BadMember) as e:
        raise Failed(f"模型没回：{e}") from None


async def _by_hand(life, member: dict, decision: dict) -> tuple[str, str]:
    """She paints one with the 画笔: a few passes, each shown to the open pages as it is laid down; then her note,
    and the chat if she likes."""
    from ...life import Failed, _by_owner

    db, mid = life.db, member["id"]
    if mid not in painters(db):
        raise ValueError("她没有被允许拿画笔画画")
    if hand_left(db, mid) <= 0:
        raise ValueError("今天手绘画满了")
    _sit_at_a_desk(life, member)
    family = [m for m in members.all_(db) if m["at_home"]]
    most = settings(db)["passes"]
    topic = _words(decision.get("topic") or decision.get("reason"), 200) or "随便画点你想画的"
    folder, file = db.path.parent / "images", hand.new_file()
    did = db.execute(
        "INSERT INTO drawings (at, member, asked_by, label, description, hand) VALUES (?, ?, '', '', '', 1)",
        (time.time(), mid),
    ).lastrowid
    passes: list[dict] = []
    title = plan = ""
    final: dict = {}
    for n in range(1, most + 1):
        last = n == most
        notes = "\n".join(f"- 第 {i} 遍：{p['note']}" for i, p in enumerate(passes, 1))
        share_note = "" if _shares_left(life, mid) > 0 else "今天你已经在群里说够了，share 只能写 false。"

        def prompt_for(seen: bool, n=n, last=last, notes=notes, share_note=share_note, title=title, plan=plan) -> str:
            if n == 1:
                return hand.FIRST.format(topic=topic, passes=most, guide=hand.guide())
            return hand.NEXT.format(
                title=title, plan=plan, done=n - 1, notes=notes, seen=hand.SEEN if seen else hand.BLIND, n=n,
                passes=most, step=hand.LAST_STEP if last else hand.STEPS.get(n, hand.STEPS[3]), guide=hand.guide(),
                ending=hand.ENDING.format(share_note=share_note) if last else hand.GOING,
            )  # fmt: skip

        try:
            got = await _ask_painting(life, member, family, prompt_for, folder / file if passes else None)
        except Failed as e:
            if not passes:
                db.execute("UPDATE drawings SET error = ? WHERE id = ?", (str(e)[:300], did))
                raise ValueError(f"想拿画笔画画，但{e}") from None
            break  # what is on the sheet is the painting
        room = hand.TOTAL - sum(len(p["strokes"]) for p in passes)
        made = hand.strokes(got.get("strokes"), room)
        if n == 1:
            title = _words(got.get("title"), 20) or "无题"
            plan = _words(got.get("plan"), 200) or topic
        passes.append({"note": _words(got.get("note"), 200) or f"画了 {len(made)} 笔", "strokes": made})
        hand.keep(folder, file, passes)
        life.tell({"type": "painting", "member": mid, "name": member["name"], "drawing": did, "pass": n, "of": most, "title": title,
                   "strokes": made, "done": False})  # fmt: skip
        if last or (n >= 2 and got.get("done") is True):
            final = got
            break
        if not _by_owner.get() and budget.background_ok(db, mid, present=True, now=life.now()):
            break  # out of go: she stops where she is
    if not any(p["strokes"] for p in passes):
        db.execute("UPDATE drawings SET error = ? WHERE id = ?", ("一笔也没画上", did))
        raise ValueError("拿起画笔，一笔也没画上")
    label = _words(final.get("title"), 20) or title
    description = _words(final.get("description"), 300) or plan
    text = _words(final.get("text"), 500) or plan
    db.execute("UPDATE drawings SET ok = 1, file = ?, label = ?, description = ? WHERE id = ?",
               (file, label, description, did))  # fmt: skip
    note = db.execute(
        "INSERT INTO notes (at, member, kind, title, text, image) VALUES (?, ?, 'drawing', ?, ?, ?)",
        (life.now(), mid, label, text, file),
    ).lastrowid
    db.execute("UPDATE drawings SET note = ? WHERE id = ?", (note, did))
    life._remember(mid, f"拿画笔画了一张画「{label}」：{text[:60]}", f"note:{note}")
    life.tell({"type": "painting", "member": mid, "name": member["name"], "drawing": did, "pass": len(passes), "of": most, "title": label,
               "strokes": [], "done": True, "file": file})  # fmt: skip
    shared = False
    if final.get("share") is True and _shares_left(life, mid) > 0:
        message = life.chat.post(mid, _words(final.get("message"), 300) or f"画了一张「{label}」", image=file)
        if message:
            db.execute("UPDATE drawings SET message = ? WHERE id = ?", (message.id, did))
            shared = True
    said = f"拿画笔画了一张画「{label}」（{len(passes)} 遍）"
    return said + ("，发到了群里" if shared else ""), f"note:{note}"


def _hand_line(db: Database, member: dict) -> str | None:
    if member["id"] not in painters(db) or (left := hand_left(db, member["id"])) <= 0:
        return None
    return (
        "拿画笔画一张画：在画布上一笔一笔自己画（不是让别人替你画），分几遍画完，配几句话存成你的笔记，"
        f"画得满意可以发到群里。topic 写想画什么。今天还能画 {left} 张。"
    )


def _line(db: Database, member: dict) -> str | None:
    """Her menu line while she can draw now: allowed, a brush, some left today, the brush not busy."""
    left = left_today(db, member["id"])
    if not can_draw(db, member["id"]) or left <= 0 or _one_at_a_time.locked():
        return None
    return (
        "画一张画：想好画什么，用画笔画出来，配几句话存成你的笔记，画得满意可以发到群里。"
        f"topic 写想画什么。今天还能画 {left} 张。"
    )


PLUGIN = Plugin(
    name="drawing",
    title="画画",
    tagline="画画，也画表情包",
    i18n={
        "en": {
            "title": "Drawing",
            "tagline": "Drawing, and making stickers",
            "about": (
                "The family can draw: asked in the chat, she draws with the Codex (subscription) brush and posts it, "
                "keeping stickers in the library; in her own time she draws and writes a note about it."
            ),
        }
    },
    about="家人们可以画画：群里有人请她画，她用 Codex（订阅）的画笔画好发到群里，要的是表情包就存进表情包库；"
    "闲下来也会自己画一张，配几句话存成笔记。",
    settings=Settings,
    chat=Chat,
    activities={
        "draw": Activity(label="画画", line=_line, run=_draw),
        "paint": Activity(label="拿画笔画画", line=_hand_line, run=_by_hand),
    },
)

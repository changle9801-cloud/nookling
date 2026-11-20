"""Engines (plug-points.md, 5): steps the home does its own way, which a plugin may offer to do another way.

    recall  which memories come to her mind now (memory.recall)
    brush   a drawing's picture (plugins/drawing)
    read    a page of her reading list, as its title and text (reading.read)
    look    what is in a picture the owner sent over Telegram (plugins/telegram)

The owner picks one for each kind in 扩展 → 引擎; "home" is the home's own way, and the one used unless another
is picked. An engine is only ever an aid: what it hands back is checked, and when it fails or hands back
something wrong, that time is done the home's own way, the trouble kept (shown under 引擎) and the owner told
once in a while. The memory store itself never changes hands: a recall engine only picks from what she may
remember, and hands back their ids.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any
from weakref import WeakKeyDictionary

from . import plugins
from .db import Database

KEY = "engines"  # in the home table: {kind: engine id}
TROUBLE = "engine_trouble"  # {kind: {"engine", "error", "at"}}: the last time each failed
HOME = "home"
KINDS = {
    "recall": ("想起来", "她说话或想做什么时，从她能记得的事里挑出和眼前有关的"),
    "brush": ("画笔", "画画时，把画面描述画成一张图"),
    "read": ("读网页", "她读阅读清单里的一篇时，把网页变成标题和正文"),
    "look": ("看图", "你在 Telegram 群里发图时，说说图里是什么"),
}
OWN = {  # the home's own way of each: what it is, and where what it is given goes
    "recall": ("家里自带", "字面重合 + 新近 + 重要程度（n3-memory.md）", "本机"),
    "brush": ("家里自带", "Codex 出图，用画画设置里选的画笔", "你的 Codex 订阅"),
    "read": ("家里自带", "直接打开网页、取出正文", "本机（只去那个网页）"),
    "look": ("家里自带", "交给一位能看图的家人自己的模型", "那位家人的模型连接"),
}
TELL_EVERY = 3600  # seconds: the owner hears of an engine's trouble at most this often
log = logging.getLogger(__name__)

tell: Callable[[str], None] | None = None  # the app's: a line in the chat for the owner only
_told: dict[str, float] = {}
_memory_locks: WeakKeyDictionary = WeakKeyDictionary()


def chosen(db: Database) -> dict[str, str]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    return json.loads(row["value"]) if row else {}


def current(db: Database, kind: str) -> tuple[str, plugins.Engine | None]:
    """The engine picked for this kind: its id and itself, or ("home", None) for the home's own way (also when
    the one picked is gone, or its plugin is off)."""
    eid = chosen(db).get(kind, HOME)
    found = plugins.engines(db).get(eid)
    if eid == HOME or found is None or found[1].kind != kind:
        return HOME, None
    return eid, found[1]


def choose(db: Database, kind: str, eid: str) -> None:
    if kind not in KINDS:
        raise ValueError("没有这种引擎")
    found = plugins.engines(db).get(eid)
    if eid != HOME and (found is None or found[1].kind != kind):
        raise ValueError("没有这个引擎（它的插件可能没开）")
    now = chosen(db)
    now[kind] = eid
    _put(db, KEY, now)


def _put(db: Database, key: str, value) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def troubles(db: Database) -> dict[str, dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (TROUBLE,))
    return json.loads(row["value"]) if row else {}


def trouble(db: Database, kind: str, eid: str, error: BaseException | str) -> None:
    """It failed this time: kept for 引擎, and the owner told (not more than once an hour for each kind)."""
    why = str(error) or type(error).__name__
    log.warning("engine %s (%s) failed: %s", eid, kind, why)
    now = troubles(db)
    now[kind] = {"engine": eid, "error": why[:300], "at": time.time()}
    _put(db, TROUBLE, now)
    if tell and time.monotonic() - _told.get(kind, -TELL_EVERY) >= TELL_EVERY:
        _told[kind] = time.monotonic()
        try:
            tell(f"「{KINDS[kind][0]}」用的引擎出错了，这次用了家里自带的：{why[:120]}")
        except Exception:  # noqa: BLE001 - telling must never stop what it is about
            log.exception("could not tell the owner")


async def recall(
    db: Database,
    member_id: str,
    about: str,
    memories: list[dict],
    eid: str | None = None,
    strict: bool = False,
    *,
    namespace: str = "live",
) -> list[dict] | None:
    """The memories the recall engine picks (``eid``, else the one picked), in its order, only from those
    given; None: the home's own way. ``strict`` (a replay): its trouble is raised, not kept or told."""
    selected = eid is None
    if eid is None:
        eid, engine = current(db, "recall")
    else:
        found = plugins.engines(db).get(eid)
        engine = found[1] if found and found[1].kind == "recall" else None
    if engine is None:
        return None
    try:
        if namespace not in ("live", "replay"):
            raise ValueError("没有这种记忆用途")
        if engine.sync is not None:
            loop = asyncio.get_running_loop()
            locks = _memory_locks.setdefault(loop, {})
            lock = locks.setdefault((str(db.path.resolve()), eid, member_id, namespace), asyncio.Lock())
            async with lock:
                synced = engine.sync(db, member_id, memories, namespace=namespace)
                if inspect.isawaitable(synced):
                    await synced
                if eid not in plugins.engines(db) or (selected and current(db, "recall")[0] != eid):
                    return None
                ids = engine.run(db, member_id, about, memories, namespace=namespace)
                if inspect.isawaitable(ids):
                    ids = await ids
        else:
            ids = engine.run(db, member_id, about, memories)
            if inspect.isawaitable(ids):
                ids = await ids
        by_id = {m["id"]: m for m in memories}
        if not isinstance(ids, list | tuple) or any(i not in by_id for i in ids):
            raise ValueError("它给的不是这些记忆里的编号")
        if selected and current(db, "recall")[0] != eid:
            return None
        if engine.sync is not None:
            # A network call may overlap an edit, deletion, or scope change. Never deliver the old snapshot.
            from . import memory

            visible = {m["id"]: m for m in memory.candidates(db, member_id)}
            return [visible[i] for i in dict.fromkeys(ids) if i in visible]
        return [by_id[i] for i in dict.fromkeys(ids)]
    except Exception as e:  # noqa: BLE001 - another's code: any trouble means the home's own way
        if strict:
            raise
        trouble(db, "recall", eid, e)
        return None


async def use(
    db: Database, kind: str, own: Callable[[], Awaitable[Any]], *args, check: Callable[[Any], Any] = None, **kw
):
    """Do this step with the engine picked for it (``args``, ``kw``: what it is given), or the home's own way
    (``own()``): when none is picked, or when it fails or hands back something ``check`` refuses."""
    eid, engine = current(db, kind)
    if engine is None:
        return await own()
    try:
        got = engine.run(*args, **kw)
        if inspect.isawaitable(got):
            got = await got
        return check(got) if check else got
    except Exception as e:  # noqa: BLE001 - another's code: any trouble means the home's own way
        trouble(db, kind, eid, e)
        return await own()


def where(db: Database, engine: plugins.Engine) -> str:
    """Where what it is given goes: said by the engine, or worked out from its settings (``where(db)``)."""
    try:
        return engine.where(db) if callable(engine.where) else engine.where
    except Exception:  # noqa: BLE001 - another's code
        return "说不清"


# A ``where`` that starts with one of these says what it is given stays on this computer (shown green).
LOCAL_WORDS = ("本机", "local", "this computer")


def is_local(where_to: str) -> bool:
    return (where_to or "").strip().lower().startswith(LOCAL_WORDS)


def view(db: Database) -> list[dict]:
    """For 扩展 → 引擎: each kind, what may do it, which is picked, and its last trouble."""
    picked, bad, found = chosen(db), troubles(db), plugins.engines(db)
    out = []
    for kind, (label, about) in KINDS.items():
        name, how, goes = OWN[kind]
        options = [{"id": HOME, "label": name, "about": how, "where": goes, "plugin": ""}]
        options += [{"id": eid, "label": e.label, "about": e.about, "where": where(db, e), "plugin": p.title,
                     "syncs_memory": e.sync is not None}
                    for eid, (p, e) in found.items() if e.kind == kind]  # fmt: skip
        for o in options:
            o["local"] = is_local(o["where"])
        eid, _ = current(db, kind)
        out.append({"kind": kind, "label": label, "about": about, "chosen": eid, "options": options,
                    "picked_gone": picked.get(kind, HOME) not in (HOME, eid), "trouble": bad.get(kind)})  # fmt: skip
    return out

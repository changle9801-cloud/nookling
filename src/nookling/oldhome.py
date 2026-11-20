"""Bringing the old home over (n4-takeover.md, 3): ``nookling --import-old <old data folder>``.

The old folder is only read, never written. Everything goes into a new home that has no members yet, in one
go: the import runs as one transaction, so a look first (the default) is the very same import rolled back, and
a real one (``--yes``) either lands whole or not at all. The database is backed up before a real one.

What comes over, each with where it came from:

    members         role cards, nicknames, colours, activity, sleep; what she likes to read becomes her interests
    connections     one per kind of model they used: the CLI subscriptions (the plugin is turned on), API ones
                    with their address and model but no key: the owner types the keys in themself
    chat            the family chat, the owner's lines as the owner's
    memories        what the old home knew of the owner (family knowledge); 名场面 (family experiences);
                    follow-ups (open threads); long-running interests and discoveries (her own)
    notes           diaries and 见闻 (with an experience each), the text of her written works
    private talks   and the old daily records, as things she did
    the house       rooms, doors, floors as they were; furniture as the nearest new kind, where it still fits
"""

from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import catalog, connections, furniture, members, memory, plugins
from .db import Database
from .house import House, bedroom
from .transcript import OWNER

# Old furniture kinds that are called something else now.
KIND_NOW = {"base/rug-small": "base/rug", "base/sofa-3": "base/sofa", "base/writing-desk": "base/desk"}
CLI_NAMES = {"claude_cli": "Claude Code", "codex_cli": "Codex", "grok_cli": "Grok"}
# Old daily records -> what she did, and how it went.
ACTIONS = {
    "idle": ("rest", "rest"),
    "private": ("chat", "done"),
    "work": ("note", "done"),
    "browse": ("read", "done"),
    "explore": ("read", "done"),
    "play": ("note", "done"),
    "shared": ("share", "done"),
    "blocked": ("rest", "failed"),
    "interrupted": ("rest", "failed"),
}
KEEP_WORKS = ("note", "creative", "game")  # her written works that become notes; "reading" ones are page copies


class CannotImport(Exception):
    """Why the import cannot go ahead; the message is for the owner."""


class _LookOnly(Exception):
    """Raised at the end of a look, to roll everything back."""


@dataclass
class Report:
    counts: Counter = field(default_factory=Counter)
    skipped: list[str] = field(default_factory=list)  # what was left behind, and why
    todo: list[str] = field(default_factory=list)  # what the owner does next

    def lines(self) -> list[str]:
        out = [f"- {what}：{n}" for what, n in self.counts.items()]
        if self.skipped:
            out += ["", "没搬的："] + [f"- {s}" for s in self.skipped]
        if self.todo:
            out += ["", "搬完以后要做的："] + [f"- {t}" for t in self.todo]
        return out


def _load(folder: Path, name: str, default):
    path = folder / name
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CannotImport(f"读不了 {name}：{e}") from None


class Importer:
    def __init__(self, db: Database, old: Path, now: float | None = None):
        self.db, self.old = db, Path(old)
        self.now = time.time() if now is None else now
        self.report = Report()
        self.ids: dict[str, str] = {}  # old member id -> new member id
        self.names: dict[str, str] = {}  # old member id -> her name
        self.since = 0.0  # catching up: only what is newer than the last import
        self.chat_since = 0.0
        self.newest = 0.0  # the newest thing brought over: the next catch-up starts after it
        settings = _load(self.old, "settings.json", None)
        if not isinstance(settings, dict) or "participants" not in settings:
            raise CannotImport(f"{self.old} 不像旧家的数据文件夹（找不到 settings.json 里的家人）")
        self.settings = settings
        self.owner_name = str((settings.get("prompts") or {}).get("owner_name") or "")
        self.home = _load(self.old, "home.json", {})

    def count(self, what: str, n: int = 1) -> None:
        if n:
            self.report.counts[what] += n

    def skip(self, why: str) -> None:
        self.report.skipped.append(why)

    def who(self, old_id: str) -> str | None:
        return self.ids.get(old_id)

    def new(self, at) -> bool:
        """Whether something of the old home is newer than the last import (always, the first time)."""
        try:
            when = float(at or 0)
        except (TypeError, ValueError):
            return not self.since
        self.newest = max(self.newest, when) if when > self.since else self.newest
        return when > self.since

    # ---- the whole thing ----

    def run(self, write: bool) -> Report:
        if members.all_(self.db):
            raise CannotImport("这个家里已经有家人了：只能往还没有家人的新家里导一次。想重来就换一个空的数据文件夹。")
        if write:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.db.backup(self.db.path.parent / "backups" / f"before-import-{stamp}.db")
        try:
            with self.db.transaction():
                self._members()
                self._chat()
                self._memories()
                self._notes()
                self._life()
                self._house()
                self._stickers(write)
                self._tools()
                self._spire(write)
                self._drawings()
                self._remember_import()
                if not write:
                    raise _LookOnly
        except _LookOnly:
            pass
        return self.report

    def catch_up(self, write: bool) -> Report:
        """The old home kept going after the import (the days of trying the new one): what it said, remembered,
        wrote and did since then comes over too. Members, connections, the house and the rest stay as they are."""
        done = _get(self.db, IMPORTED)
        if not done:
            raise CannotImport("这个家不是从旧家导进来的，没有可以接着搬的")
        if Path(done["from"]).resolve() != self.old.resolve():
            raise CannotImport(f"上次是从 {done['from']} 导的，接着搬也要从那里")
        self.ids = {k: v for k, v in done["ids"].items() if members.get(self.db, v)}
        self.names = {k: (members.get(self.db, v) or {}).get("name", "") for k, v in self.ids.items()}
        self.since, self.chat_since = done["at"], done["chat_until"]
        if write:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.db.backup(self.db.path.parent / "backups" / f"before-catch-up-{stamp}.db")
        try:
            with self.db.transaction():
                self._chat()
                self._memories()
                self._notes()
                self._life()
                self._spire(write)
                self._drawings()
                self._remember_import()
                if not write:
                    raise _LookOnly
        except _LookOnly:
            pass
        return self.report

    def _spire(self, write: bool) -> None:
        """杀戮尖塔 (n4g-spire.md, 6): the game, its mods and Java (linked where the drive allows, else copied),
        each member's save, and who could play for how long. Only what isn't here yet; the play records stay
        behind in the old folder."""
        import shutil

        from .plugins import spire

        old = self.old / "games" / "slay-the-spire"
        if not (old / "runtime").is_dir():
            return
        new = spire.root(self.db)

        def link(source, target):
            try:
                os.link(source, target)
            except OSError:
                shutil.copy2(source, target)

        if not (new / "runtime").exists():
            self.count("杀戮尖塔的游戏文件")
            if write:
                shutil.copytree(old / "runtime", new / "runtime", copy_function=link)
        manifest = old / "setup" / "asset-manifest.json"
        if manifest.is_file() and not (new / "setup" / "asset-manifest.json").exists() and write:
            (new / "setup").mkdir(parents=True, exist_ok=True)
            shutil.copy2(manifest, new / "setup" / "asset-manifest.json")
        for profile in sorted(p for p in (old / "profiles").glob("*") if p.is_dir()):
            mid = self.who(profile.name)
            if mid is None or (new / "profiles" / mid / "saves").exists():
                continue
            self.count("杀戮尖塔的存档")
            if write:
                for part in ("saves", "preferences"):
                    if (profile / part).is_dir():
                        shutil.copytree(profile / part, new / "profiles" / mid / part)
                if (profile / "info.displayconfig").is_file():
                    shutil.copy2(profile / "info.displayconfig", new / "profiles" / mid / "info.displayconfig")
        # Climbs she was in the middle of, with their sessions' records, so the story is whole when one ends; and
        # what she had come to think (n4g-spire.md, 6).
        from .plugins.spire.memories import Climbs

        kept = _load(self.old, "game_memories.json", {}) or {}
        climbs = Climbs(new)
        for cid, climb in (kept.get("climbs") or {}).items():
            mid = self.who(str(climb.get("member")))
            if mid is None or climb.get("ended") or cid in climbs.climbs:
                continue
            self.count("杀戮尖塔没打完的局")
            if not write:
                continue
            for rid in climb.get("receipts") or []:
                src, dst = old / "runs" / rid, new / "runs" / rid
                if (src / "receipt.json").is_file() and not dst.exists():
                    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("screenshots", "model"))
                    receipt = json.loads((dst / "receipt.json").read_text(encoding="utf-8"))
                    receipt["member"] = mid
                    (dst / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
            climbs.climbs[cid] = {**climb, "member": mid, "remembered": False}
        for old_id, tallies in (kept.get("opinions") or {}).items():
            mid = self.who(str(old_id))
            if mid and mid not in climbs.opinions:
                climbs.opinions[mid] = tallies
        if write and (climbs.climbs or climbs.opinions):
            climbs.save()
        allowed = _load(self.old / "games", "permissions.json", None)
        if isinstance(allowed, dict) and not self.db.one("SELECT 1 FROM home WHERE key = ?", (spire.KEY,)):
            given = {
                "members": [m for m in (self.who(str(o)) for o in allowed.get("members") or []) if m],
                "install_dir": str(allowed.get("install_dir") or ""),
                "autoplay": bool(allowed.get("autoplay")),
                "companions": bool(allowed.get("companions", True)),
                "share": bool(allowed.get("share_to_group", True)),
            }
            for key, (low, high) in spire.LIMITS.items():
                if isinstance(allowed.get(key), int):
                    given[key] = max(low, min(high, allowed[key]))
            _put(self.db, spire.KEY, {**spire.DEFAULTS, **given})
            if allowed.get("enabled"):
                plugins.switch(self.db, "spire", True)
                self.report.todo.append("「杀戮尖塔」插件已经打开了（扩展 → 插件），谁能玩、玩多久照旧")

    def _drawings(self) -> None:
        """画画 (n4h-drawing.md, 7): what was drawn, so she knows she drew it (linked to the sticker it became, if
        that is still in the library), and who could draw how many a day."""
        from .plugins import drawing
        from .plugins.stickers import library

        by_name = {name: mid for old_id, name in self.names.items() if (mid := self.who(old_id))}
        stickers = {s["label"]: s for s in library.load(self.db)["stickers"]}
        for d in (_load(self.old, "drawings.json", {}) or {}).get("items") or []:
            mid, at = self.who(str(d.get("drawer") or "")), d.get("ts")
            if mid is None:  # not only what is new: the first catch-up after drawing came brings them all
                continue
            if self.db.one("SELECT 1 FROM drawings WHERE member = ? AND at = ?", (mid, float(at or 0))):
                continue
            label = str(d.get("label") or "")[:20]
            asker = str(d.get("requester") or "")
            asked_by = "owner" if asker and asker == self.owner_name else by_name.get(asker, "")
            kept = stickers.get(label) if d.get("ok") else None
            self.db.execute(
                "INSERT INTO drawings (at, member, asked_by, label, description, ok, error, file, sticker) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (float(at or self.now), mid, asked_by, label, str(d.get("description") or "")[:drawing.MAX_DESCRIPTION],
                 int(bool(d.get("ok"))), "" if d.get("ok") else "没画出来", kept["file"] if kept else "",
                 kept["id"] if kept else ""),
            )  # fmt: skip
            self.count("画过的画")
        painters = [p for p in self.settings["participants"] if p.get("can_draw") and self.who(str(p.get("id")))]
        if painters and not self.db.one("SELECT 1 FROM home WHERE key = ?", (drawing.KEY,)):
            first = members.get(self.db, self.who(str(painters[0]["id"])))
            per_day = max(int(p.get("draws_per_day") or 5) for p in painters)
            _put(self.db, drawing.KEY, {
                **drawing.DEFAULTS,
                "members": [self.who(str(p["id"])) for p in painters],
                "brush": first["connection_id"] if first else None,
                "per_day": max(1, min(20, per_day)),
            })  # fmt: skip
            plugins.switch(self.db, "drawing", True)
            self.report.todo.append("「画画」插件已经打开了（扩展 → 插件），谁能画、每天几张照旧")

    def _remember_import(self) -> None:
        """Where it came from, when, and who is who: for catching up later."""
        last = self.db.one("SELECT max(at) AS at FROM messages WHERE chat = 'home'")["at"] or 0
        _put(self.db, IMPORTED, {"from": str(self.old), "at": max(self.now, self.newest), "ids": self.ids,
                                 "chat_until": max(last, self.chat_since)})  # fmt: skip

    # ---- members and their connections ----

    def _connection(self, p: dict) -> dict | None:
        kind = p.get("kind")
        effort = p.get("effort") if p.get("effort") in connections.EFFORTS else ""
        if kind in CLI_NAMES:
            return {"name": CLI_NAMES[kind], "kind": kind, "model": p.get("model") or "", "effort": effort}
        if kind == "api":
            preset = next((x for x in connections.PRESETS if x["id"] == p.get("provider")), None)
            base = p.get("base_url") or (preset or {}).get("base_url") or ""
            if not base and (preset or {}).get("kind") != "anthropic":
                return None
            return {
                "name": (preset or {}).get("label", p.get("provider") or "API").split("（")[0],
                "kind": (preset or {}).get("kind", "openai"),
                "base_url": base,
                "model": p.get("model") or "",
                "effort": effort,
                "currency": (preset or {}).get("currency", "USD"),
            }
        return None

    def _members(self) -> None:
        made: dict[str, dict] = {}  # what a connection is -> the one made for it
        looks = self.home.get("looks") or {}
        for p in self.settings["participants"]:
            old_id = str(p.get("id") or "")
            if not p.get("enabled", True):
                self.skip(f"「{p.get('name') or old_id}」：在旧家里是停用的")
                continue
            conn_id = None
            body = self._connection(p)
            if body is None:
                self.skip(f"「{p.get('name')}」的模型（{p.get('kind')}）：新家里没有对应的连接，她先没有连接")
            else:
                key = json.dumps({k: v for k, v in body.items() if k != "name"}, sort_keys=True)
                if key not in made:
                    if body["kind"] in CLI_NAMES and "cli" not in plugins.enabled(self.db):
                        plugins.switch(self.db, "cli", True)
                        self.report.todo.append("「CLI 订阅」插件已经打开了（设置 → 插件）")
                    name, n = body["name"], 2
                    while self.db.one("SELECT 1 FROM connections WHERE name = ?", (name,)):
                        name, n = f"{body['name']} {n}", n + 1
                    made[key] = connections.add(self.db, {**body, "name": name})
                    self.count("模型连接")
                    if body["kind"] in ("openai", "anthropic"):
                        self.report.todo.append(f"给连接「{name}」填 API key（设置 → 模型连接 → 改）")
                conn_id = made[key]["id"]
            interests = "、".join(t for t in (p.get("browse_topics"), p.get("proactive_topics")) if t)
            examples = p.get("examples") or ""
            row = members.add(
                self.db,
                {
                    "name": p.get("name") or old_id,
                    "aliases": p.get("aliases") or [],
                    "tagline": p.get("tagline") or "",
                    "persona": p.get("persona") or "",
                    "style": p.get("style") or "",
                    "relationships": p.get("relationships") or "",
                    "examples": "\n".join(examples) if isinstance(examples, list) else examples,
                    "appearance": p.get("appearance") or "",
                    "interests": interests[: members.TEXT["interests"]],
                    "activity": p.get("activity") if p.get("activity") in members.ACTIVITY else "normal",
                    "sleep": p.get("sleep") or "",
                    "color": (looks.get(old_id) or {}).get("color") or "#d9822b",
                    "connection_id": conn_id,
                },
            )
            self.ids[old_id] = row["id"]
            self.names[old_id] = row["name"]
            self.count("家人")

    # ---- the family chat ----

    def _chat(self) -> None:
        chats = sorted((self.old / "chats").glob("*.jsonl")) if (self.old / "chats").is_dir() else []
        if len(chats) > 1:
            self.skip(f"另外 {len(chats) - 1} 个聊天：新家只有一个家庭群聊，只搬了最大的那个")
        if not chats:
            return
        path = max(chats, key=lambda p: p.stat().st_size)
        left = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if float(m.get("ts") or 0) <= self.chat_since:
                continue
            speaker = str(m.get("speaker_id") or "")
            if speaker == "user":
                sid = OWNER
            elif speaker in self.ids:
                sid = self.ids[speaker]
            else:
                left += 1
                continue
            mentions = [self.ids[x] for x in m.get("mentions") or [] if x in self.ids]
            self.db.execute(
                "INSERT INTO messages (chat, at, speaker, name, text, mentions) VALUES ('home', ?, ?, ?, ?, ?)",
                (float(m.get("ts") or 0), sid, str(m.get("speaker_name") or ""), str(m.get("text") or ""),
                 json.dumps(mentions)),
            )  # fmt: skip
            self.count("群聊消息")
        if left:
            self.skip(f"{left} 条群聊消息：说话的人没有搬过来")

    # ---- memories ----

    def _memory(self, member: str, layer: str, text: str, kind: str, at: float, **more) -> None:
        try:
            memory.add(self.db, member, layer, text, source=f"import:{kind}", now=at or self.now, **more)
        except memory.BadMemory:
            return
        self.count("记忆")

    def _memories(self) -> None:
        for m in (_load(self.old, "memory.json", {}) or {}).get("items") or []:
            if not self.new(m.get("created")):
                continue
            if not m.get("enabled", True) or m.get("status", "active") != "active":
                continue
            about = "owner" if not m.get("about") or m.get("about") == self.owner_name else ""
            self._memory(
                "", "knowledge", m.get("text", ""), "memory", m.get("created") or 0, scope="family",
                quote=m.get("quote") or "", about=about, importance=3 if m.get("core") else 2,
                pinned=bool(m.get("core")),
            )  # fmt: skip
        for moment in (_load(self.old, "chronicle.json", {}) or {}).get("moments") or []:
            if not self.new(moment.get("created")):
                continue
            who = "、".join(moment.get("people") or [])
            text = f"{moment.get('title', '')}：{moment.get('what', '')}" + (f"（{who}）" if who else "")
            self._memory("", "experience", text, "chronicle", moment.get("created") or 0, scope="family")
        for f in (_load(self.old, "followups.json", {}) or {}).get("followups") or []:
            if not self.new(f.get("created")):
                continue
            member = self.who(str(f.get("noted_by") or ""))
            if member is None or f.get("status") not in ("pending", "asked"):
                continue
            self._memory(
                member, "thread", f.get("text", ""), "followup", f.get("created") or 0, scope="family",
                topic=str(f.get("text", ""))[:30], due=f.get("due"),
            )  # fmt: skip

    # ---- notes: diaries, 见闻 ----

    def _note(self, member: str, kind: str, title: str, text: str, at: float, sources=()) -> int:
        nid = self.db.execute(
            "INSERT INTO notes (at, member, kind, title, text, sources) VALUES (?, ?, ?, ?, ?, ?)",
            (at or self.now, member, kind, title[:60] or "无题", text, json.dumps(list(sources), ensure_ascii=False)),
        ).lastrowid
        self.count("笔记")
        return nid

    def _notes(self) -> None:
        for e in (_load(self.old, "diary.json", {}) or {}).get("entries") or []:
            if not self.new(e.get("at")):
                continue
            member = self.who(str(e.get("member") or ""))
            if member is None:
                continue
            feelings = "、".join(e.get("feelings") or {})
            body = "\n\n".join(x for x in (e.get("event"), e.get("thoughts"), feelings and f"（{feelings}）") if x)
            sources = [{"url": s.get("url", ""), "title": s.get("title", "")} for s in e.get("sources") or []]
            self._note(member, "note", e.get("title", ""), body, e.get("at") or 0, sources)
            self._memory(
                member, "experience", f"写了一篇日记《{e.get('title', '')}》：{str(e.get('event', ''))[:60]}",
                "diary", e.get("at") or 0,
            )  # fmt: skip
        for e in (_load(self.old, "journal.json", {}) or {}).get("entries") or []:
            if not self.new(e.get("ts")):
                continue
            member = self.who(str(e.get("member") or ""))
            if member is None:
                continue
            body = "\n\n".join(x for x in (e.get("summary"), e.get("take")) if x)
            sources = [{"url": e.get("url", ""), "title": e.get("title", ""), "read": e.get("read_level", "")}]
            self._note(member, "reading", e.get("title", ""), body, e.get("ts") or 0, sources)
            take = str(e.get("take") or e.get("summary", ""))[:60]
            self._memory(member, "experience", f"读了《{e.get('title', '')}》，{take}", "journal", e.get("ts") or 0)

    # ---- the old daily life: interests, works, private talks, what she did ----

    def _life(self) -> None:
        life = _load(self.old, "life.json", {}) or {}
        for i in life.get("interests") or []:
            if not self.new(i.get("created_at")):
                continue
            member = self.who(str(i.get("owner") or ""))
            if member is None:
                continue
            done = i.get("status") == "done"
            goal = f"（想做到：{i['goal']}）" if i.get("goal") else ""
            progress = f"，进展：{i['progress']}" if i.get("progress") else ""
            text = f"{'我研究过' if done else '我在研究'}：{i.get('title', '')}{goal}{progress}"
            self._memory(member, "knowledge", text, "interest", i.get("created_at") or 0)
        for d in life.get("discoveries") or []:
            if not self.new(d.get("created_at")):
                continue
            member = self.who(str(d.get("owner") or ""))
            if member is not None:
                text = f"发现：{d.get('title', '')}——{d.get('take') or d.get('summary', '')}"
                self._memory(member, "experience", text, "discovery", d.get("created_at") or 0)
        pages = 0
        for a in life.get("artifacts") or []:
            if not self.new(a.get("created_at")):
                continue
            member = self.who(str(a.get("owner") or ""))
            if member is None:
                continue
            if a.get("kind") not in KEEP_WORKS:
                pages += 1
                continue
            path = self.old / "life_artifacts" / Path(str(a.get("file") or "")).name
            if not path.is_file():
                self.skip(f"作品《{a.get('title', '')}》：文件不见了")
                continue
            kind = "creative" if a.get("kind") == "creative" else "note"
            self._note(member, kind, a.get("title", ""), path.read_text(encoding="utf-8"), a.get("created_at") or 0)
        if pages:
            self.skip(f"{pages} 份读网页时存下的原文：见闻里已经有她们的读后感")
        for t in life.get("threads") or []:
            if not self.new(t.get("created_at")):
                continue
            pair = [self.who(str(x)) for x in t.get("members") or []]
            said = [
                {"member": self.who(str(m.get("sender"))), "text": str(m.get("text", "")), "at": m.get("ts") or 0}
                for m in t.get("messages") or []
            ]
            if len(pair) != 2 or None in pair or not said or any(m["member"] is None for m in said):
                continue
            tid = self.db.execute(
                "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
                (t.get("created_at") or said[0]["at"], json.dumps(pair), str(t.get("subject", "")),
                 json.dumps(said, ensure_ascii=False)),
            ).lastrowid  # fmt: skip
            self.count("私聊")
            names = {self.ids[k]: v for k, v in self.names.items()}
            for me, other in ((pair[0], pair[1]), (pair[1], pair[0])):
                self._memory(
                    me, "experience", f"和{names[other]}私下聊了「{t.get('subject', '')}」", "talk",
                    t.get("created_at") or 0,
                )  # fmt: skip
            self.db.execute("UPDATE memories SET source = ? WHERE source = 'import:talk'", (f"talk:{tid}",))
        for e in life.get("events") or []:
            if not self.new(e.get("ts")):
                continue
            member = self.who(str(e.get("member") or ""))
            if member is None:
                continue
            action, status = ACTIONS.get(str(e.get("action")), ("rest", "rest"))
            at = float(e.get("ts") or 0)
            self.db.execute(
                "INSERT INTO activities (at, ended, member, action, status, summary, trigger) "
                "VALUES (?, ?, ?, ?, ?, ?, '旧家')",
                (at, at, member, action, status, str(e.get("note") or "")[:200]),
            )
            self.count("做过的事")

    # ---- stickers, memes, kaomoji: the 表情包 plugin (n4-takeover.md, 6) ----

    def _stickers(self, write: bool) -> None:
        old_stickers = (_load(self.old, "stickers.json", {}) or {}).get("stickers") or []
        old_memes = (_load(self.old, "memes.json", {}) or {}).get("memes") or []
        old_faces = (_load(self.old, "kaomoji.json", {}) or {}).get("kaomoji") or []
        if not (old_stickers or old_memes or old_faces):
            return
        from .plugins.stickers import library

        lib = library.load(self.db)
        mine = lambda ids: [self.ids[x] for x in ids or [] if x in self.ids]  # noqa: E731
        missing = 0
        for s in old_stickers:
            source = self.old / "stickers" / Path(str(s.get("file") or "")).name
            ext = source.suffix.lower()
            if not source.is_file() or ext not in library.KINDS:
                missing += 1
                continue
            file = f"st-{re.sub(r'[^0-9A-Za-z_-]', '', str(s.get('id') or ''))[:20] or library._new_id()}{ext}"
            if write:  # a look copies nothing
                (self.db.path.parent / "images").mkdir(parents=True, exist_ok=True)
                (self.db.path.parent / "images" / file).write_bytes(source.read_bytes())
            lib["stickers"].append({
                "id": file[3:].rsplit(".", 1)[0], "file": file, "label": str(s.get("label") or "表情")[:30],
                "description": str(s.get("description") or "")[:100], "enabled": bool(s.get("enabled", True)),
                "members": mine(s.get("members")), "tg_ids": list(s.get("tg_ids") or []),
            })  # fmt: skip
            self.count("表情包")
        for m in old_memes:
            lib["memes"].append({
                "id": str(m.get("id") or library._new_id()), "text": str(m.get("text") or "")[:200],
                "url": m.get("url") or "",
                "added_by": self.ids.get(str(m.get("added_by") or ""), ""), "ts": m.get("ts") or self.now,
                "enabled": bool(m.get("enabled", True)),
            })  # fmt: skip
            self.count("梗")
        if old_faces:
            lib["kaomoji"] = [
                {"id": str(k.get("id") or library._new_id()), "text": str(k.get("text") or "")[:40],
                 "mood": k.get("mood") or "", "members": mine(k.get("members")),
                 "enabled": bool(k.get("enabled", True))}
                for k in old_faces
            ]  # fmt: skip
            self.count("颜文字", len(old_faces))
        lib["per_message"] = int(((self.settings.get("stickers") or {}).get("max_per_message")) or 1)
        library.save(self.db, lib)
        plugins.switch(self.db, "stickers", True)
        self.report.todo.append("「表情包」插件已经打开了（设置 → 插件）")
        if missing:
            self.skip(f"{missing} 个表情包：图片文件不见了")

    # ---- tools (n4-takeover.md, 5) ----

    def _tools(self) -> None:
        """The old MCP servers: the two that came with the old project now run from this one; their secrets stay
        behind (the owner types them in again if they are needed)."""
        from . import tools

        old = self.settings.get("tools") or []
        if not old:
            return
        functions = {tid.split(":", 1)[1]: fn for fn, ids in (self.settings.get("functions") or {}).items()
                     for tid in ids if str(tid).startswith("tool:")}  # fmt: skip
        built_in = {"reader.py": tools.BUILT_IN / "reader.py", "video.py": tools.BUILT_IN / "video.py"}
        items = tools.servers(self.db)
        for t in old:
            sid = str(t.get("id") or "")
            if not tools.ID.match(sid) or any(s["id"] == sid for s in items):
                continue
            if t.get("transport") not in tools.TRANSPORTS:
                self.skip(f"工具「{t.get('name') or sid}」：新家不支持 {t.get('transport')} 这种连接")
                continue
            args = [str(built_in.get(Path(str(a)).name, a)) for a in t.get("args") or []]
            items.append({
                "id": sid, "name": str(t.get("name") or sid)[:30], "description": str(t.get("description") or "")[:200],
                "enabled": bool(t.get("enabled", True)), "transport": t["transport"], "command": t.get("command") or "",
                "args": args, "url": t.get("url") or "", "env": {}, "headers": {},
                "members": [self.ids[m] for m in t.get("members") or [] if m in self.ids],
                "timeout": int(t.get("timeout") or 600), "function": functions.get(sid, ""),
                "tools": [{"name": n, "description": "", "schema": {"type": "object", "properties": {}}, "mode": "read"}
                          for n in t.get("allowed") or []],
            })  # fmt: skip
            self.count("工具")
        tools._save(self.db, items)
        house = House(self.db)
        tools.move_over(self.db, house)
        tools.move_to_pieces(self.db, house)
        self.report.todo.append(
            "在 布置 → 模型管理 → 工具来源 里给每个工具点一下「看看有哪些工具」（用 API 的家人要知道工具怎么调）"
        )

    # ---- the house ----

    def _house(self) -> None:
        old = self.home
        if not old.get("rooms"):
            return
        house = House(self.db)
        palettes = {rid: palette for rid, _, _, _, _, palette in catalog.SHARED_ROOMS}
        room_ids: dict[str, str] = {}
        rooms = []
        for r in old["rooms"]:
            rid, owner = r["id"], ""
            if r.get("owner") or rid.startswith("bed-"):
                old_owner = r.get("owner") or rid[4:]
                owner = self.who(old_owner) or ""
                if owner:
                    rid = bedroom(owner)
            room_ids[r["id"]] = rid
            color = next((m["color"] for m in members.all_(self.db) if m["id"] == owner), "")
            room = {
                **{k: v for k, v in r.items() if k in ("name", "icon", "shared", "size", "at", "level", "kind")},
                "id": rid,
                "palette": catalog.palette_for(color) if owner else palettes.get(rid, "base"),
            }
            if owner:
                room |= {"owner": owner, "shared": False}
            rooms.append(room)
        house.rooms = rooms
        house.doors = [dict(d) for d in old.get("doors") or []]
        house.floors = [dict(f) for f in old.get("floors") or house.floors]
        house.pieces = []
        kinds = house.all_kinds()
        left = Counter()
        for p in old.get("pieces") or []:
            kind = KIND_NOW.get(p.get("type"), p.get("type"))
            if kind not in kinds or p.get("room") not in room_ids:
                left["新家里没有这种家具，或者它在的房间没搬过来"] += 1
                continue
            piece = {
                "id": p.get("id") or furniture.new_id(),
                "type": kind,
                "room": room_ids[p["room"]],
                "name": p.get("name"),
                "color": p.get("color"),
                "functions": list(p.get("functions") or []),
                "owner": self.who(p.get("owner") or "") or "",
            }
            if "wall" in p:
                piece |= {"wall": p["wall"], "along": p.get("along", 0), "y": p.get("y", 1.2)}
            elif kinds[kind].get("mount") == "wall":
                left["挂的东西没挂在墙上"] += 1
                continue
            else:
                piece |= {"at": p.get("at"), "turn": p.get("turn", 0)}
            placed = _nearest_fit(house, piece)
            if placed is None:
                left["新的样子大小不一样，原来的地方和旁边都放不下"] += 1
                continue
            house.pieces.append(placed)
            self.count("家具")
            if placed != piece:
                self.count("家具（新的样子大一点，挪了一点地方）")
        for why, n in left.items():
            self.skip(f"{n} 件家具：{why}")
        if old.get("pictures"):
            self.skip("挂画里的画：新家还不能挂画")
        house.where = {}
        house.save()
        house.ensure(members.all_(self.db))
        self.count("房间", len(house.rooms))


NUDGE = 4  # cells a piece may move from where it stood when its new look is bigger


def _nearest_fit(house: House, piece: dict) -> dict | None:
    """The piece where it stood if it still fits there, else at the nearest spot that fits (turned the way it
    was, else any way); None if nothing near does."""

    def fits(p: dict) -> bool:
        try:
            house._fits(p, pieces=house.pieces)
        except furniture.PlacementError:
            return False
        return True

    if fits(piece):
        return piece
    if "wall" in piece:
        for step in range(1, NUDGE + 1):
            for along in (piece["along"] - step, piece["along"] + step):
                if along >= 0 and fits(moved := {**piece, "along": along}):
                    return moved
        return None
    x, z = piece["at"]
    turns = [piece["turn"], *(t for t in (0, 90, 180, 270) if t != piece["turn"])]
    for turn in turns:
        for step in range(1, NUDGE + 1):
            ring = [
                (dx, dz) for dx in range(-step, step + 1) for dz in range(-step, step + 1) if abs(dx) + abs(dz) == step
            ]
            for dx, dz in ring:
                if x + dx >= 0 and z + dz >= 0 and fits(moved := {**piece, "at": [x + dx, z + dz], "turn": turn}):
                    return moved
    return None


IMPORTED = "imported"  # in the home table: from where, when, who is who


def _get(db: Database, key: str):
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    return json.loads(row["value"]) if row else None


def _put(db: Database, key: str, value) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def catch_up(db: Database, old: Path, *, write: bool) -> Report:
    """What the old home did since the import."""
    return Importer(db, old).catch_up(write)


def run(db: Database, old: Path, *, write: bool) -> Report:
    """Look at (``write=False``) or carry out the import; what came (or would come) over, and what did not."""
    return Importer(db, old).run(write)

"""Slay the Spire, played for real (n4g-spire.md, 2 and 3; from the old project's games/spire.py).

The real game runs with CommunicationMod, which hands over the situation as structured data. She picks one of
the legal actions listed for it; the game does it. No screen reading, mouse, keyboard, console or system
command reaches her; the draw order and the seed are kept from her. Each member has a save of her own (never
the owner's), saved at the game's own room checkpoints. Every action is written down with what the game said
before and after, and the record's hash goes into the receipt: only what checks out counts as done.

Where things are, under <data_dir>/games/slay-the-spire/:

    runtime/            the game and mod jars, and the game's Java (from the owner's install; not in the repo)
    setup/asset-manifest.json   their hashes, checked before every start
    profiles/<member>/  her save, preferences, and links to the runtime
    runs/<run id>/      one session: actions.jsonl, receipt.json, game.log
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from .bridge import atomic_json

ASSETS = ("desktop-1.0.jar", "ModTheSpire.jar", "BaseMod.jar", "CommunicationMod.jar", "RoundtableControl.jar")
CONTROL_MOD = "roundtable-control"  # RoundtableControl.jar's own modid (its name from before the rename)
INVALID_RETRIES = 2  # chances to choose again after picking an action that isn't on offer
HISTORY = 8  # her last moves, told with each decision (the model keeps no session)


class GameError(ValueError):
    """Why a session can't go on; the message is for the owner."""


def idle_seconds() -> float:
    """How long nobody has touched this computer's keyboard or mouse (0 where that can't be known)."""
    if os.name != "nt":
        return 0
    import ctypes
    from ctypes import wintypes

    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return ((ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF) - info.dwTime & 0xFFFFFFFF) / 1000


def process_alive(pid: int) -> bool:
    if os.name != "nt" or not pid:
        return False
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if not handle:
        return False
    try:
        return kernel.WaitForSingleObject(handle, 0) == 0x102
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def exclusive_game(root: Path):
    """One game at a time, even across processes; the system lets go of a crashed one's lock."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / "control.lock").open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise GameError("另一局游戏正在进行") from error
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise GameError("另一局游戏正在进行") from error
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


# ---- what she sees, and what she may do ----


def legal_actions(payload: dict) -> list[dict]:
    if not payload.get("ready_for_command"):
        return []
    commands = set(payload.get("available_commands", []))
    state = payload.get("game_state", {})
    combat = state.get("combat_state", {})
    out = []

    def add(command, label):
        out.append({"id": command, "label": label})

    if "resume" in commands:
        add("resume", "继续自己的游戏存档")
    elif "start" in commands:
        add("start ironclad 0", "用铁甲战士开始一局，进阶 0")
    if "play" in commands:
        targets = [
            (i, m)
            for i, m in enumerate(combat.get("monsters", []))
            if not m.get("is_gone") and not m.get("half_dead") and m.get("current_hp", 0) > 0
        ]
        for index, card in enumerate(combat.get("hand", []), 1):
            if not card.get("is_playable"):
                continue
            if card.get("has_target"):
                for target, monster in targets:
                    add(f"play {index} {target}", f"{card['name']} → {monster['name']}")
            else:
                add(f"play {index}", card["name"])
    if "end" in commands:
        add("end", "结束当前回合")
    if "choose" in commands:
        for index, choice in enumerate(state.get("choice_list", [])):
            add(f"choose {index}", str(choice))
    if commands & {"proceed", "confirm"}:
        add("proceed", "继续 / 确认选择")
    if commands & {"return", "skip", "cancel", "leave"}:
        add("return", "跳过 / 返回 / 离开")
    if "potion" in commands:
        for index, potion in enumerate(state.get("potions", [])):
            if potion.get("can_use"):
                if potion.get("requires_target"):
                    for target, monster in enumerate(combat.get("monsters", [])):
                        if not monster.get("is_gone") and monster.get("current_hp", 0) > 0:
                            add(f"potion use {index} {target}", f"{potion['name']} → {monster['name']}")
                else:
                    add(f"potion use {index}", potion["name"])
            if potion.get("can_discard"):
                add(f"potion discard {index}", "丢弃药水：" + potion["name"])
    return out


def retry_prompt(command, actions: list[dict]) -> str:
    """She picked something that isn't on offer (often a card not in hand): ask again."""
    options = "；".join(f"{a['id']}（{a['label']}）" for a in actions)
    return (
        f"「{command}」不在这一步的可选动作里，可能你手里没有那张牌，或者编号记错了。"
        f'只能从这些里选：{options}。只回复 JSON：{{"action":"完整的动作 id","reason":"这一步的简短理由"}}。'
    )


def visible_state(payload: dict) -> dict:
    """The situation as she may see it: the draw pile only counted, no seed, no enemy move ids."""
    state = copy.deepcopy(payload.get("game_state", {}))
    state.pop("seed", None)
    combat = state.get("combat_state", {})
    if "draw_pile" in combat:
        combat["draw_pile_count"] = len(combat.pop("draw_pile"))
    for monster in combat.get("monsters", []):
        monster.pop("move_id", None)
    return {"in_game": bool(payload.get("in_game")), "game": state}


def progress(payload: dict) -> dict:
    state = payload.get("game_state", {})
    keys = ("floor", "act", "current_hp", "max_hp", "gold", "class", "screen_type", "room_phase")
    return {k: state.get(k) for k in keys}


def highlights(events: list[dict]) -> list[str]:
    """What stood out in a session, from the record: cards gained and lost, gold, fights won (at most 6)."""
    result = []
    played_types = set()
    for event in events:
        before, after = event["before"].get("game", {}), event["after"].get("game", {})
        if not event["before"].get("in_game") or event.get("error"):
            continue
        old = Counter(c["name"] for c in before.get("deck", []))
        new = Counter(c["name"] for c in after.get("deck", []))
        changes = []
        gained = new - old
        changes += [f"获得 {n} 张 {name}" for name, n in gained.items()]
        changes += [f"移除 {n} 张 {name}" for name, n in (old - new).items()]
        delta = (after.get("gold") or 0) - (before.get("gold") or 0)
        if delta:
            changes.append(f"{'获得' if delta > 0 else '花费'} {abs(delta)} 金币")
        elif gained and before.get("screen_type") == "CARD_REWARD":
            changes.append("这是选牌奖励，本步没有花费金币")
        if changes:
            result.append(
                f"第 {after.get('floor')} 层：{'；'.join(changes)}。当时想法：{event.get('reason', '')[:100]}"
            )
        command = str(event.get("command", "")).split()
        if command and command[0] == "play":
            hand = before.get("combat_state", {}).get("hand", [])
            index = int(command[1]) - 1
            if 0 <= index < len(hand):
                card = hand[index]
                won = before.get("room_phase") == "COMBAT" and after.get("room_phase") == "COMPLETE"
                kind = card.get("type", "UNKNOWN")
                if kind not in played_types or won:
                    played_types.add(kind)
                    detail = f"第 {after.get('floor')} 层使用 {card['name']}"
                    if won:
                        detail += f"，打赢这场，战后生命 {after.get('current_hp')}"
                    result.append(detail + "。当时想法：" + event.get("reason", "")[:100])
    return result[-6:]


def parse_decision(raw: str) -> dict:
    """The JSON object in her answer (she may wrap it in words or a code block)."""
    match = re.search(r"\{.*\}", raw or "", re.S)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


# ---- the game process ----


class SpireProcess:
    """One run of the real game for one member, through CommunicationMod and the bridge's files."""

    def __init__(self, root: Path, install: Path, member: str, run_dir: Path):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", member):
            raise GameError("家人的 id 不合法")
        self.root, self.install, self.member, self.run_dir = root, install, member, run_dir
        self.profile = root / "profiles" / member
        self.bridge = self.profile / "bridge"
        self.session = uuid.uuid4().hex
        self.proc = None
        self.last = None
        self.log = None

    def prepare(self):
        if not self.profile.resolve().is_relative_to(self.root.resolve()) or self.profile.is_symlink():
            raise GameError("存档目录要在游戏自己的数据目录里")
        self.profile.mkdir(parents=True, exist_ok=True)
        self.bridge.mkdir(exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = self.root / "setup" / "asset-manifest.json"
        if not manifest_path.exists():
            raise GameError("游戏接口还没装好（缺校验清单）")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        shared_jre = self.root / "runtime" / "jre"
        if not shared_jre.exists():
            shutil.copytree(self.install / "jre", shared_jre)

        def link(source, target):
            try:
                os.link(source, target)
            except OSError:
                shutil.copy2(source, target)

        if not (self.profile / "jre").exists():
            shutil.copytree(shared_jre, self.profile / "jre", copy_function=link)
        for name in ASSETS:
            source = self.root / "runtime" / name
            if not source.is_file():
                raise GameError("游戏接口文件缺失：" + name)
            if hashlib.sha256(source.read_bytes()).hexdigest() != manifest.get(name, {}).get("sha256"):
                raise GameError("游戏接口文件变了，要重新校验：" + name)
            target = self.profile / ("mods" if name not in ASSETS[:2] else "") / name
            target.parent.mkdir(exist_ok=True)
            if not target.exists():
                link(source, target)
            elif hashlib.sha256(target.read_bytes()).hexdigest() != manifest[name]["sha256"]:
                raise GameError("她的游戏接口版本对不上：" + name)
        prefs = self.profile / "preferences"
        prefs.mkdir(exist_ok=True)
        defaults = {
            "STSSaveSlots": {"DEFAULT_SLOT": "0", "PROFILE_NAME": self.member, "COMPLETION": "0.0", "PLAYTIME": "0"},
            "STSGameplaySettings": {
                "Fast Mode": "true",
                "Upload Data": "false",
                "LANGUAGE": "ENG",
                "Controller Enabled": "false",
            },
            "STSSound": {"Master Volume": "0.0", "Music Volume": "0.0", "Sound Volume": "0.0"},
        }
        for name, value in defaults.items():
            if not (prefs / name).exists():
                atomic_json(prefs / name, value)
        display = self.profile / "info.displayconfig"
        if not display.exists():
            display.write_text("1280\n720\n60\nfalse\nfalse\ntrue\n", encoding="utf-8")
        config_dir = self.profile / "appdata" / "ModTheSpire" / "CommunicationMod"
        config_dir.mkdir(parents=True, exist_ok=True)
        if any(" " in str(p) for p in (sys.executable, self.bridge)):
            raise GameError("CommunicationMod 不支持带空格的 Python 或数据目录路径")
        command = f"{sys.executable} -X utf8 -m nookling.plugins.spire.bridge --directory {self.bridge} --session {self.session}"
        command = command.replace("\\", "\\\\").replace(":", "\\:")
        (config_dir / "config.properties").write_text(
            f"command={command}\nrunAtGameStart=true\nverbose=false\nmaxInitializationTimeout=30\n", encoding="utf-8"
        )
        history = config_dir.parent / "BaseMod" / "console-history.txt"
        history.parent.mkdir(exist_ok=True)
        if not history.exists():
            history.touch()

    async def start(self):
        self.prepare()
        java = self.install / "jre" / "bin" / ("java.exe" if os.name == "nt" else "java")
        if not java.is_file():
            raise GameError("游戏自带的 Java 找不到了：看看插件设置里的游戏目录")
        self.log = (self.run_dir / "game.log").open("wb")
        env = {
            **os.environ,
            "LOCALAPPDATA": str(self.profile / "appdata"),
            "APPDATA": str(self.profile / "appdata"),
            "SteamAppId": "646570",
            "ROUNDTABLE_CAPTURE_DIR": str((self.run_dir / "screenshots").resolve()),
        }
        self.proc = subprocess.Popen(
            [str(java), "-Xmx768M", "-Dfile.encoding=UTF-8", "-Duser.home=" + str(self.profile / "home"), "-jar",
             "ModTheSpire.jar", "--mods", f"basemod,CommunicationMod,{CONTROL_MOD}", "--skip-intro"],
            cwd=self.profile, env=env, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )  # fmt: skip
        atomic_json(
            self.root / "active.json",
            {"member": self.member, "pid": self.proc.pid, "session": self.session, "started_at": time.time()},
        )
        return await self.observe(timeout=90)

    async def observe(self, after=0, timeout=25):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if self.proc and self.proc.poll() is not None:
                raise GameError(f"游戏自己退出了（{self.proc.returncode}），看看这次的 game.log")
            try:
                value = json.loads((self.bridge / "state.json").read_text(encoding="utf-8"))
                if (
                    value["session"] == self.session
                    and value["sequence"] > after
                    and value["payload"].get("ready_for_command")
                ):
                    self.last = value
                    return value
            except (OSError, ValueError, KeyError):
                pass
            await asyncio.sleep(0.1)
        raise GameError("等游戏回话等太久了：这次先停下，免得重复操作")

    async def act(self, observation: dict, command: str):
        current = json.loads((self.bridge / "state.json").read_text(encoding="utf-8"))
        if current["session"] != self.session or current["sequence"] != observation["sequence"]:
            raise GameError("局面已经变了，这一步没有执行")
        atomic_json(
            self.bridge / "command.json",
            {"session": self.session, "sequence": observation["sequence"], "command": command},
        )
        return await self.observe(after=observation["sequence"])

    async def capture(self, observation: dict) -> Path:
        """The game's own picture of this moment (nothing else of the screen), as a PNG in the session's folder."""
        current = json.loads((self.bridge / "state.json").read_text(encoding="utf-8"))
        if (
            current["session"] != self.session
            or current["sequence"] != observation["sequence"]
            or "capture" not in current["payload"].get("available_commands", [])
        ):
            raise GameError("画面已经变了，或者截图的模组没装")
        folder = self.run_dir / "screenshots"
        marker = folder / "latest.json"
        previous = marker.read_bytes() if marker.exists() else b""
        atomic_json(
            self.bridge / "command.json",
            {"session": self.session, "sequence": observation["sequence"], "command": "capture"},
        )
        until = time.monotonic() + 8
        while time.monotonic() < until:
            if marker.exists() and marker.read_bytes() != previous:
                data = json.loads(marker.read_text(encoding="utf-8"))
                path = folder / data["file"]
                if not path.resolve().is_relative_to(folder.resolve()) or path.is_symlink():
                    raise GameError("截图的路径不对")
                if path.is_file() and path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                    return path
            await asyncio.sleep(0.1)
        raise GameError("没取到游戏自己的截图，这次不发图")

    async def close(self) -> bool:
        """Save at the game's checkpoint and quit. Whether there is a checkpoint to go on from."""
        checkpoint = False
        try:
            if self.proc and self.proc.poll() is None and self.last:
                observation = await self.observe()
                if "pause_run" in observation["payload"].get("available_commands", []):
                    observation = await self.act(observation, "pause_run")
                    until = time.monotonic() + 10  # the mod may show a frame in between on its way to the menu
                    while observation["payload"].get("in_game") and time.monotonic() < until:
                        await asyncio.sleep(0.25)
                        observation = await self.observe()
                        observation = await self.act(observation, "state")
                checkpoint = "resume" in observation["payload"].get("available_commands", [])
                if "quit" in observation["payload"].get("available_commands", []):
                    atomic_json(
                        self.bridge / "command.json",
                        {"session": self.session, "sequence": observation["sequence"], "command": "quit"},
                    )
                    await asyncio.to_thread(self.proc.wait, 10)
        except (GameError, OSError, ValueError, subprocess.TimeoutExpired):
            pass
        finally:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                await asyncio.to_thread(self.proc.wait, 10)
            if self.log:
                self.log.close()
        return checkpoint


# ---- sessions ----


class GameService:
    """Sessions of the game: one at a time, each with its receipt. ``decide(member, prompt) -> text``: her
    model's answer to one decision (the plugin brings it, through her own connection). ``process``: how the
    game is started (tests put a fake one here)."""

    def __init__(self, root: Path, decide, process=SpireProcess, idle=idle_seconds):
        self.root = root
        self.decide = decide
        self.process = process
        self.idle = idle
        self.profile = lambda member: ""  # what she has come to think of the game, for her decisions
        self.running = ""
        self.latest: dict = {}
        self._stop = asyncio.Event()
        self._task = None

    def receipts(self, member: str | None = None, limit: int = 20) -> list[dict]:
        records = []
        for p in (self.root / "runs").glob("*/receipt.json"):
            try:
                r = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if member is None or r.get("member") == member:
                records.append(r)
        return sorted(records, key=lambda r: r.get("started_at", 0), reverse=True)[:limit]

    def events(self, receipt: dict) -> list[dict]:
        """The record of a session, checked against its receipt."""
        rid = receipt.get("id", "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", rid):
            raise GameError("回执的 id 不合法")
        path = self.root / "runs" / rid / "actions.jsonl"
        if not path.resolve().is_relative_to((self.root / "runs").resolve()) or not path.is_file():
            raise GameError("这次没有操作记录")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != receipt.get("trace_sha256"):
            raise GameError("操作记录和回执对不上")
        result = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
        if sum(not e.get("error") for e in result) != receipt["actions"]:
            raise GameError("回执里的步数和操作记录对不上")
        return result

    def stop(self) -> None:
        """Save and pause: the step under way finishes and is written down first."""
        if self._stop.is_set():
            return
        self._stop.set()
        if self._task and not self._task.done():
            self._task.cancel()

    async def play(self, member: str, settings: dict, *, automatic: bool, budget_ok=lambda: None, social=None) -> dict:
        """One session. ``social(member, run_dir)``: company for it (social.Together), or None to play alone."""
        with exclusive_game(self.root):
            return await self._play(member, settings, automatic=automatic, budget_ok=budget_ok, social=social)

    async def _play(self, member, settings, *, automatic, budget_ok, social):
        if self.running:
            raise GameError("另一局游戏正在进行")
        active = self.root / "active.json"
        if active.exists():
            old = json.loads(active.read_text(encoding="utf-8"))
            if process_alive(old.get("pid", 0)):
                raise GameError("上一次的游戏进程还开着：先关掉它")
        self.running, self._stop = member, asyncio.Event()
        self._task = asyncio.current_task()
        run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + member + "-" + uuid.uuid4().hex[:8]
        run_dir = self.root / "runs" / run_id
        process = self.process(self.root, Path(settings["install_dir"]), member, run_dir)
        started = time.time()
        receipt = {"id": run_id, "member": member, "game": "Slay the Spire", "started_at": started,
                   "automatic": automatic, "actions": 0, "battles_won": [], "status": "starting",
                   "first": {}, "last": {}}  # fmt: skip
        self.latest = dict(receipt)
        trace = run_dir / "actions.jsonl"
        reason = "decision_limit"
        idle_needed = settings["idle_minutes"] * 60
        history: list[str] = []
        together = None
        try:
            run_dir.mkdir(parents=True, exist_ok=True)
            together = social(member, run_dir) if social else None
            observation = await process.start()
            receipt["status"] = "playing"
            seen_combat = set()
            deadline = time.monotonic() + settings["minutes"] * 60
            for _ in range(settings["decisions"]):
                if self._stop.is_set():
                    reason = "owner_stopped"
                    break
                if automatic and self.idle() < idle_needed:
                    reason = "owner_returned"
                    break
                if time.monotonic() >= deadline:
                    reason = "time_limit"
                    break
                if automatic and (why := budget_ok()):
                    reason = "budget: " + why
                    break
                payload = observation["payload"]
                actions = legal_actions(payload)
                current = progress(payload)
                receipt["last"] = current
                self.latest = {**current, "member": member, "actions": receipt["actions"], "run_id": run_id}
                if payload.get("in_game") and not receipt["first"]:
                    receipt["first"] = current
                if current["room_phase"] == "COMBAT":
                    seen_combat.add(current["floor"])
                elif current["floor"] in seen_combat and (current["current_hp"] or 0) > 0:
                    _won(receipt, current["floor"])
                if current["screen_type"] == "GAME_OVER":
                    receipt["status"], reason = "finished", "game_over"
                    receipt["game_over"] = payload.get("game_state", {}).get("screen_state", {})
                    break
                remaining = max(1, min(120, deadline - time.monotonic()))
                if together and payload.get("in_game"):  # a turn of attention for her friend, apart from the cards
                    seen = observation
                    await asyncio.wait_for(
                        together.before_turn(
                            visible_state(payload), receipt["actions"], lambda seen=seen: process.capture(seen)
                        ),
                        remaining,
                    )
                    if self._stop.is_set():
                        reason = "owner_stopped"
                        break
                    if automatic and self.idle() < idle_needed:
                        reason = "owner_returned"
                        break
                if not actions:
                    raise GameError("这个局面还没有支持的动作：停在这里，等处理")
                done = "\n".join(history[-HISTORY:])
                prompt = (
                    self.profile(member) + "这是你本人正在实际玩的《杀戮尖塔》，程序只会执行下面列出的合法动作。"
                    "牌面与意图来自真实游戏；做自己的策略选择，关注生命、能量、格挡与敌人伤害。"
                    + (f"\n[你这次刚做过的]\n{done}\n" if done else "\n")
                    + '只回复 JSON：{"action":"完整的动作 id","reason":"这一步的简短理由"}。不要声称还没发生的结果。\n'
                    + json.dumps({"state": visible_state(payload), "legal_actions": actions}, ensure_ascii=False)
                )
                if together and payload.get("in_game"):
                    prompt += together.context(visible_state(payload))
                remaining = max(1, min(120, deadline - time.monotonic()))
                decision = parse_decision(await asyncio.wait_for(self.decide(member, prompt), remaining))
                command = decision.get("action")
                legal = {a["id"] for a in actions} | ({"pause", "talk", "share", "listen"} if together else set())
                for _ in range(INVALID_RETRIES):  # e.g. a card she thought she had: let her choose again
                    if command in legal:
                        break
                    raw = await asyncio.wait_for(self.decide(member, retry_prompt(command, actions)), remaining)
                    decision = parse_decision(raw)
                    command = decision.get("action")
                if command not in legal:
                    raise GameError("她选了一个没有的动作，这一步没有执行")
                if together and command == "pause":
                    reason = "chose_to_stop"
                    break
                if together and command in ("talk", "share", "listen"):  # not a game move: back to the cards
                    seen, state = observation, visible_state(payload)
                    doing = (
                        together.listen() if command == "listen"
                        else together.talk(decision.get("peer") or together.companion, decision.get("message"), state)
                        if command == "talk"
                        else together.share(decision.get("message"), state, lambda seen=seen: process.capture(seen))
                    )  # fmt: skip
                    await asyncio.wait_for(doing, remaining)
                    continue
                if automatic and self.idle() < idle_needed:
                    reason = "owner_returned"
                    break
                before = observation
                # Once sent, the action is seen through and written down before anything else, so a pause
                # can't save over it.
                action_task = asyncio.create_task(process.act(observation, command))
                interrupted = False
                try:
                    observation = await asyncio.shield(action_task)
                except asyncio.CancelledError:
                    interrupted = True
                    observation = await action_task
                event = {"at": time.time(), "sequence": before["sequence"], "command": command,
                         "reason": str(decision.get("reason", ""))[:400], "before": visible_state(payload),
                         "after": visible_state(observation["payload"]), "error": observation["payload"].get("error")}  # fmt: skip
                with trace.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
                if event["error"]:
                    raise GameError("游戏没接受这一步：" + str(event["error"]))
                label = next((a["label"] for a in actions if a["id"] == command), command)
                history.append(f"- {label}（{event['reason'][:60]}）")
                receipt["actions"] += 1
                receipt["last"] = after = progress(observation["payload"])
                if after["floor"] in seen_combat and after["room_phase"] != "COMBAT" and (after["current_hp"] or 0) > 0:
                    _won(receipt, after["floor"])
                if interrupted or self._stop.is_set():
                    reason = "owner_stopped"
                    break
                if together:
                    await asyncio.wait_for(
                        together.observe(visible_state(observation["payload"]), receipt["actions"], event),
                        max(1, min(120, deadline - time.monotonic())),
                    )
            if receipt["status"] == "playing":
                receipt["status"] = "paused"
        except asyncio.CancelledError:
            receipt["status"], reason = "paused", "owner_stopped" if self._stop.is_set() else "interrupted"
            if not self._stop.is_set():
                raise
        except Exception as error:  # noqa: BLE001 - whatever went wrong is said, and the game still saved
            receipt["status"], reason = "error", str(error)[:400]
        finally:
            if together:
                together.finish()
                receipt.update(together.receipt())
            receipt["checkpoint_available"] = await process.close()
            receipt.update(stopped_because=reason, ended_at=time.time(), seconds=round(time.time() - started, 1))
            if trace.exists():
                receipt["trace_sha256"] = hashlib.sha256(trace.read_bytes()).hexdigest()
            run_dir.mkdir(parents=True, exist_ok=True)
            atomic_json(run_dir / "receipt.json", receipt)
            self.latest = receipt
            self.running, self._task = "", None
        return receipt


def _won(receipt: dict, floor) -> None:
    """A fight on this floor was won (she came out of it alive)."""
    if floor not in receipt["battles_won"]:
        receipt["battles_won"].append(floor)


STOPPED = {
    "decision_limit": "做满了这次的步数",
    "time_limit": "到了这次的时间",
    "owner_stopped": "有人按了保存并暂停",
    "owner_returned": "有人回到了电脑前",
    "game_over": "这一局结束了",
    "interrupted": "被打断了",
    "chose_to_stop": "她自己不想玩了",
}


def summary(receipt: dict) -> str:
    """One line for the 动态: how far, what she won, how she is, why she stopped."""
    last = receipt.get("last") or {}
    parts = [f"第 {last['floor']} 层" if last.get("floor") is not None else "还在开局"]
    if receipt.get("battles_won"):
        parts.append(f"打赢 {len(receipt['battles_won'])} 场")
    if last.get("current_hp") is not None:
        parts.append(f"{last['current_hp']}/{last.get('max_hp')} 血")
    why = receipt.get("stopped_because", "")
    said = STOPPED.get(why) or (why.removeprefix("budget: ") if why.startswith("budget: ") else f"停下了：{why}")
    return f"玩了一会儿《杀戮尖塔》（{receipt.get('actions', 0)} 步）：{'，'.join(parts)}。{said}"

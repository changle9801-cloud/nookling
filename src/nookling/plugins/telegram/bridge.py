"""The family chat in a Telegram group (n4-takeover.md, 4): one controller bot listens, each member speaks
through her own bot (from the old project's apps/telegram.py).

    the owner in the group      -> the family chat, as the owner (via "telegram"); a reply to a member's
                                   message counts as addressing her; a picture is kept, and looked at
    the family chat             -> the group: each member through her bot, in bubbles with typing pauses
                                   (the first quoting the owner's message when others spoke since); what
                                   the owner said at home, through the controller, marked （在家里说）
    the owner's reactions       -> 多聊 / 少聊 on that line (n3-memory.md, 5)

Only the owner's Telegram accounts count; anyone else in the group is ignored. The group is the one set, or
else the first one the owner speaks in.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time

from ... import engines, gateway, members, memory, plugins
from . import settings
from .api import Bot, TelegramError

log = logging.getLogger(__name__)

TG_LIMIT = 4000  # Telegram caps messages at 4096 characters
MAX_BUBBLES = 4
LOOK_MAX_SIDE = 1280  # a smaller copy of a photo is plenty to describe
LIKE = set(["👍", "❤", "❤️", "🔥", "🥰", "👏", "😁", "🤣", "💯", "🎉", "😍", "🤩", "🙏", "👌", "🏆", "⚡", "😘"])
DISLIKE = set(["👎", "🥱", "💩", "🤮", "😐", "🤨", "🙄", "😴"])
COMMANDS = [
    {"command": "stop", "description": "让这一轮停下"},
    {"command": "status", "description": "看看群 id 和谁在"},
    {"command": "home", "description": "看看她们在家里哪儿"},
    {"command": "help", "description": "怎么用"},
]
HELP = "直接在群里说话，家人们会接话；@名字、叫名字，或者回复她的消息，她会先说。\n/stop 让这一轮停下\n/status 群 id 和谁在\n/home 她们在家里哪儿"


def bubbles(text: str) -> list[str]:
    """A reply as people send it: a message per paragraph, up to a few."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(parts) > MAX_BUBBLES:
        parts = parts[: MAX_BUBBLES - 1] + ["\n\n".join(parts[MAX_BUBBLES - 1 :])]
    return parts or [text]


def typing_pause(text: str, first: bool) -> float:
    """Seconds of "typing…" before a message; the first already waited for the model."""
    return min(0.6 + len(text) / 30, 3.0) if first else min(1.0 + len(text) / 12, 5.0)


def split_text(text: str, limit: int = TG_LIMIT) -> list[str]:
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        cut = cut if cut > 0 else limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return [*chunks, text]


class TelegramBridge:
    def __init__(self, home: plugins.Home):
        self.home, self.db = home, home.db
        self.state = "还没开始"
        self.warnings: list[str] = []
        self.controller: Bot | None = None
        self.controller_name = ""
        self.bots: dict[str, Bot] = {}  # member id -> her bot
        self.bot_users: dict[int, str] = {}  # a member bot's Telegram user id -> member id
        self.usernames: dict[str, str] = {}  # member id -> her bot's @name
        self.chat: int | None = None
        self.outbox: asyncio.Queue = asyncio.Queue()
        self.typing: dict[str, asyncio.Task] = {}
        self.pacing = True  # typing pauses between bubbles; tests turn them off
        self.offset: int | None = None
        self.file_ids: dict[tuple[str, str], str] = {}  # (bot token, sticker file) -> its id at Telegram
        self.last_owner: int | None = None  # the owner's last message over there
        self.since_owner = 0  # messages sent there since
        self._changed = asyncio.Event()

    # ---- what the app sees ----

    def status(self) -> dict:
        return {"state": self.state, "controller": self.controller_name, "warnings": self.warnings, "chat": self.chat}

    def changed(self) -> None:
        self._changed.set()

    def heard(self, event: dict) -> None:
        if self.controller is None or self.chat is None:
            return
        if event["type"] == "thinking":
            self._typing({t["id"] for t in event["thinking"]})
        elif event["type"] in ("message", "notice"):
            self.outbox.put_nowait(event)

    # ---- running ----

    async def run(self) -> None:
        while True:
            s = settings.load(self.db)
            self.chat = s["chat"]
            wrong = settings.problems(s)
            if wrong:
                self.state = "还没设好：" + "；".join(wrong)
                await self._wait_changed()
                continue
            try:
                await self._connect(s)
            except TelegramError as e:
                self.state = f"连不上 Telegram，30 秒后再试：{e}"
                self.controller = None
                await self._wait_changed(30)
                continue
            self.state = "在运行" if self.chat else "在运行：等你在群里说第一句话，就接到那个群"
            jobs = [asyncio.create_task(self._poll()), asyncio.create_task(self._send())]
            changed = asyncio.create_task(self._changed.wait())
            done, _ = await asyncio.wait([*jobs, changed], return_when=asyncio.FIRST_COMPLETED)
            for job in [*jobs, changed]:
                job.cancel()
            self._typing(set())
            self.controller = None
            if changed not in done:
                trouble = next((j.exception() for j in jobs if j in done and not j.cancelled()), None)
                self.state = f"收发消息断了，5 秒后重连：{trouble}"
                await asyncio.sleep(5)
            self._changed.clear()

    async def _wait_changed(self, timeout: float | None = None) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._changed.wait(), timeout)
        self._changed.clear()

    async def _connect(self, s: dict) -> None:
        controller = Bot(s["controller"])
        me = await controller.call("getMe")
        self.controller, self.controller_name = controller, me.get("username", "")
        self.warnings = []
        if not me.get("can_read_all_group_messages"):
            self.warnings.append(
                "总控 bot 开着 privacy mode，收不到群里的普通消息：在 @BotFather 里关掉它（/setprivacy）"
            )
        with contextlib.suppress(TelegramError):
            await controller.call("setMyCommands", commands=COMMANDS)
        if self.chat:
            with contextlib.suppress(TelegramError):
                member = await controller.call("getChatMember", chat_id=self.chat, user_id=me["id"])
                if member.get("status") not in ("administrator", "creator"):
                    self.warnings.append("总控 bot 不是群管理员：收不到你在群里点的表情回应")
        self.bots, self.bot_users, self.usernames = {}, {}, {}
        for m in members.all_(self.db):
            token = s["bots"].get(m["id"])
            if not token:
                self.warnings.append(f"{m['name']}还没有自己的 bot：她的话由总控 bot 代发")
                continue
            bot = Bot(token)
            try:
                bot_me = await bot.call("getMe")
            except TelegramError as e:
                self.warnings.append(f"{m['name']}的 bot 连不上：{e}")
                continue
            self.bots[m["id"]] = bot
            self.bot_users[bot_me["id"]] = m["id"]
            self.usernames[m["id"]] = bot_me.get("username", "")
            await self._profile(bot, bot_me, m)

    async def _profile(self, bot: Bot, me: dict, member: dict) -> None:
        """Her bot shows her name and one-line intro (Telegram limits how often; tried again next time)."""
        try:
            if me.get("first_name") != member["name"]:
                await bot.call("setMyName", name=member["name"])
            intro = await bot.call("getMyShortDescription")
            if (intro or {}).get("short_description", "") != (member["tagline"] or ""):
                await bot.call("setMyShortDescription", short_description=member["tagline"] or "")
        except TelegramError as e:
            log.info("%s's bot profile not updated: %s", member["name"], e)

    # ---- from the group ----

    async def _poll(self) -> None:
        while True:
            updates = await self.controller.call(
                "getUpdates", offset=self.offset, timeout=25, wait=25, allowed_updates=["message", "message_reaction"]
            )
            for update in updates or []:
                self.offset = update["update_id"] + 1
                try:
                    if "message" in update:
                        await self._message(update["message"])
                    elif "message_reaction" in update:
                        self._reaction(update["message_reaction"])
                except Exception:  # noqa: BLE001 - one odd update must not stop the rest
                    log.exception("telegram update %s failed", update.get("update_id"))

    def _owner(self, user: dict | None) -> bool:
        return bool(user) and not user.get("is_bot") and user.get("id") in settings.load(self.db)["owners"]

    async def _say(self, text: str, reply_to: int | None = None) -> dict | None:
        """The controller says something in the group."""
        if self.controller is None or self.chat is None:
            return None
        quote = {"message_id": reply_to, "allow_sending_without_reply": True} if reply_to else None
        try:
            return await self.controller.call("sendMessage", chat_id=self.chat, text=text, reply_parameters=quote)
        except TelegramError as e:
            log.warning("controller could not send: %s", e)
            return None

    async def _message(self, msg: dict) -> None:
        chat, user = msg.get("chat") or {}, msg.get("from")
        if msg.get("migrate_to_chat_id") and chat.get("id") == self.chat:  # the group became a supergroup
            self.chat = msg["migrate_to_chat_id"]
            settings.set_chat(self.db, self.chat)
            return
        if chat.get("type") == "private":
            if user and not user.get("is_bot"):
                await self.controller.call(
                    "sendMessage",
                    chat_id=chat["id"],
                    text=f"你的 Telegram 用户 id 是 {user['id']}。把它填到小窝的 设置 → Telegram 里，再把我和家人们的 bot 拉进同一个群。",
                )
            return
        if not self._owner(user):
            log.info("ignored a message in %s from someone who is not the owner", chat.get("id"))
            return
        if self.chat is None:
            self.chat = chat["id"]
            settings.set_chat(self.db, self.chat)
            self.state = "在运行"
            await self._say("⚙️ 以后小窝的家庭群聊就接在这个群里了。")
        if chat.get("id") != self.chat:
            return
        text = msg.get("text") or ""
        if text.startswith("/"):
            await self._command(text.split()[0][1:].split("@")[0], msg["message_id"], msg)
            return
        image = ""
        caption = msg.get("caption") or ""
        known = self._library_sticker(msg)
        if known is not None:  # one of the family's stickers: named, so they know what was meant
            hint = f"（{known['description'][:30]}）" if known["description"] else ""
            text, image = f"[发了表情：{known['label']}{hint}]" + (f" {caption}" if caption else ""), known["file"]
        elif msg.get("photo"):
            image, seen = await self._picture(msg["photo"], caption)
            text = f"[发了一张图片{'：' + seen if seen else ''}]" + (f" {caption}" if caption else "")
        elif msg.get("sticker"):
            text = f"[发了一个表情 {msg['sticker'].get('emoji', '')}]".replace(" ]", "]")
        elif msg.get("animation"):
            text = "[发了一个动图]" + (f" {caption}" if caption else "")
        if not text.strip():
            return
        for mid, username in self.usernames.items():  # @her_bot is @her
            if username:
                name = (members.get(self.db, mid) or {}).get("name", "")
                text = re.sub(rf"@{re.escape(username)}\b", f"@{name}", text, flags=re.I)
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        addressed = [self.bot_users[replied["id"]]] if replied.get("id") in self.bot_users else []
        said = self.home.chat.say(text, via="telegram", image=image, addressed=addressed)
        self._keep(said.id, msg["message_id"])
        self.last_owner, self.since_owner = msg["message_id"], 0

    async def _command(self, command: str, reply_to: int, msg: dict | None = None) -> None:
        chat = self.home.chat
        if command in ("save", "收藏") and self._stickers() is not None:
            await self._collect(msg or {}, reply_to)
        elif command == "stop":
            busy = chat.busy
            await chat.stop()
            await self._say("这一轮停了。" if busy else "现在没有在聊。", reply_to)
        elif command == "status":
            family = members.all_(self.db)
            who = "、".join(m["name"] + ("" if m["id"] in self.bots else "（没有 bot）") for m in family)
            await self._say(
                f"群 id：{self.chat}\n家人：{who or '还没有'}\n现在：{'在聊' if chat.busy else '空闲'}", reply_to
            )
        elif command in ("home", "家"):
            house = self.home.house
            lines = []
            for m in members.all_(self.db):
                where = house.where.get(m["id"]) or {}
                room = next((r.get("name") for r in house.rooms if r["id"] == where.get("room")), "") or "不在家"
                lines.append(f"{m['name']}：{room}")
            await self._say("\n".join(lines) or "家里还没有人。", reply_to)
        else:
            await self._say(HELP, reply_to)

    # ---- the family's stickers (the 表情包 plugin, when it is on) ----

    def _stickers(self):
        """The sticker library, if its plugin is on."""
        if "stickers" not in plugins.enabled(self.db):
            return None
        from ..stickers import library

        return library

    @staticmethod
    def _media(msg: dict) -> tuple[str, str, str] | None:
        """(file id, unique id, file extension) of the sticker, GIF or picture in a message."""
        if msg.get("sticker"):
            st = msg["sticker"]
            ext = ".tgs" if st.get("is_animated") else ".webm" if st.get("is_video") else ".webp"
            return st["file_id"], st["file_unique_id"], ext
        if msg.get("animation"):
            a = msg["animation"]
            return a["file_id"], a["file_unique_id"], ".gif" if a.get("mime_type") == "image/gif" else ".mp4"
        if msg.get("photo"):
            p = msg["photo"][-1]
            return p["file_id"], p["file_unique_id"], ".jpg"
        return None

    def _library_sticker(self, msg: dict) -> dict | None:
        library, media = self._stickers(), self._media(msg)
        return library.find_tg(self.db, media[1]) if library is not None and media else None

    async def _collect(self, msg: dict, reply_to: int) -> None:
        """/收藏 名字 | 什么时候用, as a reply to a sticker, GIF or picture: into the family's stickers."""
        target = msg.get("reply_to_message") or {}
        media = self._media(target)
        if media is None:
            await self._say("用法：回复一个贴纸、动图或图片，发 /收藏 名字（后面可以加「| 什么时候用」）", reply_to)
            return
        args = (msg.get("text") or "").split(maxsplit=1)[1:] or [""]
        label, _, description = args[0].replace("｜", "|").partition("|")
        label = (
            label.strip()
            or (target.get("sticker") or {}).get("emoji")
            or ("动图" if target.get("animation") else "图片")
        )
        library = self._stickers()
        try:
            data = await self.controller.download(media[0])
            sticker = library.add_sticker(self.db, f"x{media[2]}", data, label, description.strip(), tg_id=media[1])
        except (TelegramError, library.BadSticker) as e:
            await self._say(f"收藏没成：{e}", reply_to)
            return
        await self._say(f"收藏好了：{sticker['label']}。家人们以后也能发它。", reply_to)

    async def _send_sticker(self, bot: Bot, file: str) -> dict:
        """A sticker of the family's, as Telegram sends that kind of file; known to it from then on."""
        library = self._stickers()
        kind = library.kind(file) if library is not None else "photo"
        method, field = {"sticker": ("sendSticker", "sticker"), "animation": ("sendAnimation", "animation")}.get(
            kind, ("sendPhoto", "photo")
        )
        cached = self.file_ids.get((bot.token, file))
        if cached:
            with contextlib.suppress(TelegramError):
                return await bot.call(method, chat_id=self.chat, **{field: cached})
        path = self.home.data_dir / "images" / file
        sent = await bot.call(method, chat_id=self.chat, files={field: (file, path.read_bytes())})
        media = (
            sent.get("sticker") or sent.get("animation") or sent.get("document") or (sent.get("photo") or [None])[-1]
        )
        if media:
            self.file_ids[(bot.token, file)] = media.get("file_id", "")
            if library is not None and media.get("file_unique_id"):
                library.remember_tg(self.db, file, media["file_unique_id"])
        return sent

    async def _picture(self, sizes: list[dict], caption: str) -> tuple[str, str]:
        """Keep the picture (a size small enough to look at) and have someone look at it."""
        fitting = [p for p in sizes if max(p.get("width", 0), p.get("height", 0)) <= LOOK_MAX_SIDE]
        photo = fitting[-1] if fitting else sizes[0]
        name = re.sub(r"[^0-9A-Za-z_-]", "", photo.get("file_unique_id", "")) or str(int(time.time()))
        path = self.home.data_dir / "images" / f"{name}.jpg"
        try:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(await self.controller.download(photo["file_id"]))
        except TelegramError as e:
            log.warning("could not keep a picture: %s", e)
            return "", ""
        return path.name, await self._look(path, caption)

    async def _look(self, path, caption: str) -> str:
        choice = settings.load(self.db)["look"]
        if choice == "off":
            return ""
        family = members.all_(self.db)
        looker = next((m for m in family if m["id"] == choice), None) if choice else None
        prompt = "主人在家里的群里发了这张图" + (f"，配的话是：{caption}" if caption else "") + "。说说图里是什么。"

        def said(text) -> str:
            if not isinstance(text, str) or not text.strip():
                raise ValueError("看图的引擎什么也没说")
            return " ".join(text.split())[:300]

        # The look engine picked in 扩展 → 引擎 (plug-points.md, 5), or the family's own eyes.
        return await engines.use(
            self.db, "look", lambda: self._look_ourselves(path, prompt, looker, family), self.db, path, prompt,
            member=looker["id"] if looker else None, check=said,
        )  # fmt: skip

    async def _look_ourselves(self, path, prompt: str, looker, family) -> str:
        for m in [looker] if looker else family:
            try:
                conn = members.runs_on(self.db, m)
            except members.BadMember:
                continue
            if conn["kind"] == "grok_cli":  # cannot look
                continue
            try:
                answer = await gateway.look(self.db, conn, path, prompt, member=m["id"])
            except gateway.ModelError as e:
                log.warning("%s could not look at a picture: %s", m["name"], e)
                continue
            return " ".join(answer.text.split())[:300]
        return ""

    def _reaction(self, r: dict) -> None:
        """The owner's emoji on a member's line: 多聊 for the liked, 少聊 for the disliked; taken back, gone."""
        if not self._owner(r.get("user")) or (r.get("chat") or {}).get("id") != self.chat:
            return
        row = self.db.one(
            "SELECT message FROM bridged WHERE bridge = 'telegram' AND outside = ? AND outside_id = ?",
            (str(self.chat), r["message_id"]),
        )
        said = self.db.one("SELECT * FROM messages WHERE id = ?", (row["message"],)) if row else None
        if said is None or said["speaker"] == "owner":
            return
        emoji = [x.get("emoji", "") for x in r.get("new_reaction") or [] if x.get("type") == "emoji"]
        source = f"message:{said['id']}"
        stance = 1 if any(e in LIKE for e in emoji) else -1 if any(e in DISLIKE for e in emoji) else 0
        if stance:
            memory.interest(self.db, stance=stance, topic="", quote=said["text"], source=source)
        elif not emoji:
            memory.unmark(self.db, source)
        self.home.tell({"type": "memories"})

    # ---- to the group ----

    def _keep(self, message: int, outside_id: int) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO bridged (bridge, message, outside, outside_id) VALUES ('telegram', ?, ?, ?)",
            (message, str(self.chat), outside_id),
        )

    async def _send(self) -> None:
        while True:
            event = await self.outbox.get()
            try:
                if event["type"] == "notice":
                    await self._say(f"⚙️ {event['notice']['text']}")
                else:
                    await self._post(event["message"])
            except Exception:  # noqa: BLE001 - one message that would not go must not stop the rest
                log.exception("could not send to telegram")

    async def _post(self, m: dict) -> None:
        if m.get("via") == "telegram":  # it came from there
            return
        if m["speaker"] == "owner":
            sent = await self._say(f"（在家里说）{m['text']}")
            if sent:
                self._keep(m["id"], sent["message_id"])
                self.since_owner += 1
            return
        bot = self.bots.get(m["speaker"])
        quote = self.last_owner if self.last_owner and self.since_owner >= 1 else None
        if (m.get("image") or "").startswith("st-") and self._stickers() is not None:  # one of the family's stickers
            try:
                sent = await self._send_sticker(bot or self.controller, m["image"])
                self._keep(m["id"], sent["message_id"])
                self.since_owner += 1
                return
            except (TelegramError, OSError) as e:
                log.warning("%s's sticker did not go: %s", m["name"], e)
        if bot is not None:
            self._typing(set(self.typing) - {m["speaker"]})  # she is done thinking
            try:
                first = True
                for i, bubble in enumerate(bubbles(m["text"])):
                    for chunk in split_text(bubble):
                        with contextlib.suppress(TelegramError):
                            await bot.call("sendChatAction", chat_id=self.chat, action="typing")
                        if self.pacing:
                            await asyncio.sleep(typing_pause(chunk, first=i == 0))
                        reply = {"message_id": quote, "allow_sending_without_reply": True} if quote and first else None
                        sent = await bot.call("sendMessage", chat_id=self.chat, text=chunk, reply_parameters=reply)
                        self._keep(m["id"], sent["message_id"])
                        first = False
                self.since_owner += 1
                return
            except TelegramError as e:
                log.warning("%s's bot could not send: %s", m["name"], e)
        sent = await self._say(f"{m['name']}：{m['text']}", quote)  # no bot of her own, or it failed
        if sent:
            self._keep(m["id"], sent["message_id"])
            self.since_owner += 1

    def _typing(self, thinking: set[str]) -> None:
        """Her bot shows "typing…" while she thinks of a reply."""
        for mid in list(self.typing):
            if mid not in thinking:
                self.typing.pop(mid).cancel()
        for mid in thinking:
            if mid in self.bots and mid not in self.typing:
                self.typing[mid] = asyncio.get_running_loop().create_task(self._keep_typing(self.bots[mid]))

    async def _keep_typing(self, bot: Bot) -> None:
        while True:
            with contextlib.suppress(TelegramError):
                await bot.call("sendChatAction", chat_id=self.chat, action="typing")
            await asyncio.sleep(4.5)

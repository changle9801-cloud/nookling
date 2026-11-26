"""The web app: the page, and the API it talks to.

Everything under /api/ needs a signed-in owner, except what a browser needs before it is signed in: the health
check, whether the home is set up, setting it up, signing in and out.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import mimetypes
import re
import secrets
import time
from collections import Counter, defaultdict, deque
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from urllib.parse import urlencode

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import (
    __version__,
    ambient,
    art,
    avatars,
    belongings,
    budget,
    cards,
    cares,
    catalog,
    connections,
    desk,
    desktop_pet,
    door,
    engines,
    envcheck,
    extensions,
    figures,
    floorplan,
    furniture,
    gateway,
    homeclock,
    hometools,
    house_now,
    interactions,
    layouts,
    ledger,
    library,
    life,
    members,
    memory,
    notes,
    owner,
    owner_moves,
    photos,
    platform_accounts,
    platforms,
    plugins,
    pokes,
    proposals,
    reach,
    reading,
    redecorate,
    repairs,
    replay,
    seen,
    selves,
    skills,
    storage,
    tastes,
    things,
    thumbs,
    tidy,
    tools,
    transcript,
    views,
)
from .conversation import Conversation, RoundConfig
from .db import Database
from .events import Hub
from .furniture import PlacementError
from .house import PURPOSES, House, first_layout, outdoors
from .plugins import drawing, happenings, helpers, hindsight, spire, vectors
from .plugins import plants as plants_plugin
from .plugins.books import volumes
from .plugins.hindsight import relay as hindsight_relay
from .plugins.plants import own as own_plants
from .plugins.spire import game as spire_game
from .scheduler import Scheduler

WEB = Path(__file__).parent / "web"
# People take turns (lively.md, 13): one thinks at a time unless she takes very long, whoever was called on gets to
# finish, and nobody answers before she could have read it. A long story goes out at the pace of someone telling it.
HOME_CHAT = RoundConfig(
    sees_owner=0.8,
    sees_member=0.4,
    slow_after=90.0,
    hold_floor=300.0,
    read_pause=(2.0, 6.0),
    reading=25.0,
    typing=12.0,
    gap=120.0,
    topic_room=600.0,
)
COOKIE = "nookling_session"  # followed by a few characters of the home's data folder, so two homes on one
# computer (both at localhost, which browsers do not tell apart by port) each keep their own sign-in
PUBLIC = {"/api/health", "/api/session", "/api/setup", "/api/login", "/api/logout"}
RELAY = "/api/hindsight/llm/"
QUIET = 600  # seconds without a word before those who came to talk go back to their rooms
QUIET_CHECK = 30
PET_AFTER = 4  # seconds after starting before the desktop pet, left on, is called up (lively.md, 119)
AMBIENT_TICK = 30  # seconds between looks at who gets up and goes somewhere
SCHEDULE_TICK = 60  # seconds between looks at who does something on her own
READING_EVERY = 3600  # seconds between fetches of the reading list
FEED_SEEN = "feed_seen"  # the latest 动态 the owner has seen


class SetupBody(BaseModel):
    name: str
    password: str
    code: str = ""
    timezone: str = ""  # the browser's, which is the owner's: the home keeps their time of day


class ChatBody(BaseModel):
    text: str


class LoginBody(BaseModel):
    password: str
    timezone: str = ""


class Attempts:
    """Wrong passwords and setup codes, per address: after LIMIT within WINDOW seconds, that address waits."""

    LIMIT, WINDOW = 5, 600

    def __init__(self) -> None:
        self._seen: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, who: str) -> deque[float]:
        seen, now = self._seen[who], owner.clock()
        while seen and seen[0] < now - self.WINDOW:
            seen.popleft()
        return seen

    def blocked(self, who: str) -> bool:
        return len(self._recent(who)) >= self.LIMIT

    def failed(self, who: str) -> None:
        self._recent(who).append(owner.clock())

    def cleared(self, who: str) -> None:
        self._seen.pop(who, None)


def problem(status: int, code: str, message: str, **values) -> HTTPException:
    """What went wrong, for the page to say in the owner's language (pages.md, 6): a code it looks up in its
    words (``error.<code>``, filled from ``values`` and ``message``), and the Chinese for when it has none."""
    return HTTPException(status, {"code": code, "message": message, **values})


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def new_setup_code() -> str:
    return f"{secrets.randbelow(10**6):06d}"


mimetypes.add_type("image/svg+xml", ".svg")  # some Windows set it to image/svg, which browsers won't draw


def create_app(db: Database, setup_code: str | None = None, chat: Conversation | None = None) -> FastAPI:
    """setup_code: asked for when the home is set up from another device (printed where it was started).
    chat: the family chat; tests pass one with a fake model and fixed dice."""
    chat = chat or Conversation(db, config=HOME_CHAT)
    hub = Hub()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        def every(seconds: float, what: str, job):
            """Run ``job`` every so often; a failure is logged and the next round goes ahead."""

            async def loop():
                while True:
                    await asyncio.sleep(seconds() if callable(seconds) else seconds)
                    try:
                        result = job()
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception:  # noqa: BLE001 - one bad round must never stop the home for good
                        logging.getLogger(__name__).exception("%s failed", what)

            return loop

        async def fetch_now():
            if door.shut(db):
                return
            try:
                await reading.refresh_all(db)
            except Exception:  # noqa: BLE001 - logged; the next hour tries again
                logging.getLogger(__name__).exception("fetching the reading list failed")

        jobs = (
            every(QUIET_CHECK, "going back after a quiet chat", lambda: quiet(time.time())),
            every(AMBIENT_TICK, "the life layer", stir),
            every(lambda: SCHEDULE_TICK, "the scheduler", scheduler.step),
            every(lambda: SCHEDULE_TICK, "things growing", things_changed),
            every(lambda: READING_EVERY, "fetching the reading list", fetch_now),
            every(QUIET_CHECK, "tidying up memories", tidier.step),
            every(QUIET_CHECK, "someone looking in on the chat", chat.glance),
        )
        tasks = [asyncio.get_running_loop().create_task(job()) for job in jobs]
        tasks.append(asyncio.get_running_loop().create_task(fetch_now()))  # the reading list, at once
        tasks.append(asyncio.get_running_loop().create_task(tools.ask_the_unasked(db)))
        sync_bridges()
        if getattr(app.state, "home_url", "") and desktop_pet.state(db)["on"]:  # left on: back again (lively.md, 119)
            tasks.append(asyncio.get_running_loop().create_task(call_pet_up()))
        yield
        for name in list(bridges):
            stop_bridge(name)
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await scheduler.stop()
        await chat.stop()
        accounts.close()

    app = FastAPI(title="Nookling", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.db = db
    app.state.chat = chat
    app.state.hub = hub
    house = House(db)
    tools.move_over(db, house)  # tool settings from before models.md, once
    tools.move_to_pieces(db, house)  # and from before tool-cards.md, once
    platforms.split_video(db, house)
    platforms.upgrade_bilibili(db)
    platforms.upgrade_phone(db)
    tools.bring_browsing(db, house)
    tools.share_browsing(db)
    tastes.seed(db)  # her card's likes are where she started: they fade from when they were written
    plugins.load_outside(db)  # plugins others wrote, that the owner turned on (extensions.md, 3)
    app.state.house = house
    data_dir = db.path.parent
    accounts = platform_accounts.Accounts(db)
    cookie = f"{COOKIE}_{hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:8]}"
    figures.settle(data_dir, {m["id"]: m["name"] for m in members.all_(db)})  # each old model, still hers
    happenings.settle(db, data_dir)  # a home from before events were added by the owner keeps what it had

    def people() -> list[dict]:
        return [
            {
                "id": m["id"],
                "name": m["name"],
                "color": m["color"],
                "at_home": bool(m["at_home"]),
                "avatar": figures.member_version(data_dir, m["id"]),
                "offline": bool(budget.out_of_plan(db, budget.connection_of(db, m["id"]))),
                "energy": (go := budget.energy(db, m)) and go["left"],  # (lively.md, 93)
            }
            for m in members.all_(db)
        ]

    def people_event() -> dict:
        return {
            "type": "people",
            "where": house.where,
            "people": people(),
            "hurry": doing.hurrying(),  # who runs where she is going just now (lively.md, 68)
            "actions": avatars.library_version(data_dir),
        }

    def settle_house() -> None:
        """Every member has her bedroom and her place; a new home gets its house. Open pages are told."""
        rooms = len(house.rooms)
        house.ensure(members.all_(db))
        hub.publish({"type": "house", "revision": house.revision} if len(house.rooms) != rooms else people_event())

    # Who came to talk: whoever starts thinking of a reply walks to the living room, where the owner's voice is.
    # When it has been quiet for a while, they go back to their rooms.
    last_word = [chat.messages[-1].ts if chat.messages else 0.0]
    owner_word = [next((m.ts for m in reversed(chat.messages) if m.from_owner), 0.0)]

    def present() -> bool:
        """The owner is home: a page of the house is open, or they spoke in the last ten minutes."""
        return budget.present(hub.watched, owner_word[0])

    def gate(member_id: str, background: bool) -> str | None:
        if house.where.get(member_id, {}).get("why") == "sleep":
            return "她在睡觉"
        if background:
            return budget.background_ok(db, member_id, present=present())
        return budget.chat_ok(db, member=member_id)

    def on_chat(event: dict) -> None:
        hub.publish(event)
        for bridge, _ in bridges.values():  # the chat over there too
            try:
                bridge.heard(event)
            except Exception:  # noqa: BLE001 - a bridge's trouble must never stop the chat
                logging.getLogger(__name__).exception("a bridge failed to take an event")
        if event["type"] == "message":
            last_word[0] = event["message"]["at"]
            if event["message"]["speaker"] == "owner":
                owner_word[0] = event["message"]["at"]
        elif event["type"] == "thinking":
            last_word[0] = time.time()

    def goes(member: dict, name: str) -> None:
        """She said in the chat she'd go somewhere in the house ([去:书房]): she walks there and stays a while."""
        room = house.find_room(name, member["id"])
        if room is None:
            chat.notice(f"{member['name']}想去「{name}」，但家里没有这个房间")
            return
        if house.where.get(member["id"], {}).get("room") == room["id"]:
            return
        house.gather([member["id"]], room["id"], why="called")
        hub.publish(people_event())

    def whereabouts(speaker: dict, family: list[dict]) -> str:
        """What she can see of the home right now (lively.md, 2)."""
        seen = house_now.see(db, house, speaker, family, doing.active, owner_word[0], chatting=True)
        return "\n".join([seen, *cares.words(db, speaker["id"])])

    def quiet(now: float) -> None:
        if chat.busy or now - last_word[0] < QUIET:
            return
        talkers = [mid for mid, w in house.where.items() if w.get("why") == "talk"]
        if talkers:
            house.send_home(talkers)
            hub.publish(people_event())

    # What members do on their own: the scheduler picks who, life carries it out. Open pages see them move,
    # their bubbles while two talk privately, and each activity as it finishes.
    def tell(event: dict) -> None:
        if event["type"] == "moved":
            hub.publish(people_event())
        elif event["type"] == "house":
            hub.publish({"type": "house", "revision": house.revision})
        elif event["type"] == "things":
            things_changed(force=True)
        elif event["type"] == "left":  # a small thing put down or taken away (belongings.py)
            hub.publish({"type": "left", "left": belongings.view(db, house)})
        elif event["type"] == "pet":  # one of them came to find the owner on the desktop (desk.py)
            hub.tell_quiet(event)
        else:
            hub.publish(event)

    # Things that change by themselves (living-things.md): looked at every minute, and open pages are told when
    # one looks different (a plant came into flower, or is thirsty).
    looked = [{}]

    def things_changed(force: bool = False) -> None:
        now = things.view(db, house)
        seen = {pid: (t["icon"], t["scale"], tuple(t["acts"])) for pid, t in now.items()}
        if force or seen != looked[0]:
            looked[0] = seen
            hub.publish({"type": "things", "things": now})

    doing = life.Life(db, house, chat, tell=tell, plans=True)
    scheduler = Scheduler(db, doing, present=present)
    taken_on: set[asyncio.Task] = set()

    def wants(member: dict, word: str, details: dict) -> None:
        """She took something on in the chat (a drawing she was asked for, n4h-drawing.md, 3): done now."""
        task = asyncio.get_running_loop().create_task(doing.do(member, word, trigger="群里有人请她", details=details))
        taken_on.add(task)
        task.add_done_callback(taken_on.discard)

    def looks(member: dict, name: str) -> None:
        """She said in the chat she'd go and look at someone ([去看:Grok], lively.md 46): she goes over and looks,
        as something she does; what she saw she remembers, and may say in the chat. Not while she is at something
        else, not past the day's looks, not past the budget: then it stays a thing she said."""
        mid = member["id"]
        if mid in doing.active or doing.looks_today(mid) >= life.LOOKS_PER_DAY:
            return
        if budget.background_ok(db, mid, present=True, now=time.time()):
            return
        task = asyncio.get_running_loop().create_task(
            doing.do(member, "look", trigger=f"在群里说要去看看{name[:20]}", details={"who": name})
        )
        taken_on.add(task)
        task.add_done_callback(taken_on.discard)

    def sees(member: dict, name: str) -> None:
        """She said in the chat she'd look at how someone looks ([看样子:Grok], lively.md 95): the picture of
        that one's model, as something she does. Not while she is at something else, not past the day's, not
        past the budget."""
        mid = member["id"]
        if mid in doing.active or doing.albums_today(mid) >= life.ALBUM_PER_DAY:
            return
        if budget.background_ok(db, mid, present=True, now=time.time()):
            return
        task = asyncio.get_running_loop().create_task(
            doing.do(member, "album", trigger=f"在群里说要看看{name[:20]}的样子", details={"who": name})
        )
        taken_on.add(task)
        task.add_done_callback(taken_on.discard)

    chat.wants = wants
    chat.goes = goes
    chat.looks = looks
    chat.views = sees
    chat.taken_up = doing.wants_out
    chat.house, chat.tell = house, tell
    chat.busy_now = lambda: doing.active
    engines.tell = chat.notice  # an engine that failed: the owner hears of it in the chat (plug-points.md, 5)
    app.state.doing = doing
    app.state.scheduler = scheduler

    # Bridges (n4-takeover.md, 4): the family chat in another app too, while their plugin is on.
    bridges: dict[str, tuple[plugins.Bridge, asyncio.Task]] = {}
    plugin_home = plugins.Home(db=db, chat=chat, house=house, data_dir=data_dir, tell=hub.publish)

    def sync_bridges() -> None:
        """Start the bridges of plugins that are on, stop those of plugins that are off (on the running loop)."""
        on = plugins.enabled(db)
        for name, plugin in plugins.available().items():
            if plugin.bridge is None:
                continue
            if name in on and name not in bridges:
                bridge = plugin.bridge(plugin_home)
                task = asyncio.get_running_loop().create_task(bridge.run())
                task.add_done_callback(lambda t, n=name: _bridge_ended(n, t))
                bridges[name] = (bridge, task)
            elif name not in on and name in bridges:
                stop_bridge(name)

    def stop_bridge(name: str) -> None:
        _, task = bridges.pop(name)
        task.cancel()

    def _bridge_ended(name: str, task: asyncio.Task) -> None:
        if not task.cancelled() and task.exception():
            logging.getLogger(__name__).error("bridge %s stopped", name, exc_info=task.exception())

    app.state.bridges = bridges

    # After a quiet chat and each private talk, a model reads it once and writes down what is worth keeping.
    tidier = tidy.Tidier(db, busy=lambda: chat.busy, present=present, tell=hub.publish)
    app.state.tidier = tidier

    # Sleep: asleep, they lie in bed.
    wandering = ambient.Ambient(house)

    def stir() -> None:
        busy = set(chat.thinking) | doing.active
        if wandering.tick(members.all_(db), busy=busy):
            hub.publish(people_event())

    app.state.stir = stir
    app.state.life = wandering
    chat.listener = on_chat
    chat.gate = gate
    chat.whereabouts = whereabouts
    app.state.quiet = quiet
    app.state.present = present

    settle_house()
    code = setup_code or new_setup_code()
    attempts = Attempts()

    def client(request: Request) -> str:
        return request.client.host if request.client else ""

    def signed_in(request: Request) -> bool:
        return owner.session_ok(db, request.cookies.get(cookie))

    def sign_in(request: Request, response: Response) -> None:
        response.set_cookie(
            cookie,
            owner.start_session(db),
            max_age=owner.SESSION_DAYS * 86400,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            path="/",
        )

    @app.middleware("http")
    async def owner_only(request: Request, call_next):
        path = request.url.path
        if (
            path.startswith("/api/")
            and path not in PUBLIC
            and not path.startswith(RELAY)  # Hindsight's service, with a key of its own (hindsight/relay.py)
            and not signed_in(request)
            and not photos.may(data_dir, request.cookies.get(photos.COOKIE), request.method, path)
            # The home's own tools, asked by a CLI's MCP server with the key of one go (hometools.py)
            and not (path.startswith("/api/hometools/") and hometools.find(request.headers.get(hometools.HEADER)))
        ):
            return JSONResponse({"detail": "请先登录"}, status_code=401)
        response = await call_next(request)
        if path.startswith("/static/") or path == "/":
            # Asked again every time (a quick "not changed" when it hasn't), so an update is never half old.
            response.headers.setdefault("Cache-Control", "no-cache")
        elif request.query_params.get("v") and response.status_code == 200:
            # A model asked for by its version: that version never changes.
            response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
        return response

    @app.get("/api/hometools/tools")
    def hometools_list(request: Request) -> dict:
        """The tools of one go at something, for the MCP server a CLI runs (lively.md, 83)."""
        session = hometools.find(request.headers.get(hometools.HEADER))
        if session is None:
            raise HTTPException(404, "这回的事已经结束了")
        return {"tools": hometools.specs(session)}

    @app.post("/api/hometools/call")
    async def hometools_call(request: Request) -> dict:
        session = hometools.find(request.headers.get(hometools.HEADER))
        if session is None:
            raise HTTPException(404, "这回的事已经结束了")
        try:
            body = await request.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        got = await hometools.call(session, str(body.get("name") or ""), body.get("arguments"))
        return hometools.as_json(got)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "schema": db.version}

    @app.get("/api/session")
    def session(request: Request) -> dict:
        set_up, signed = owner.is_set_up(db), signed_in(request)
        return {
            "set_up": set_up,
            "signed_in": signed,
            "owner": owner.name(db) if signed else None,
            "code_needed": not set_up and not is_loopback(client(request)),
        }

    @app.post("/api/setup")
    def setup(body: SetupBody, request: Request, response: Response) -> dict:
        who = client(request)
        if owner.is_set_up(db):
            raise HTTPException(409, "这个家已经设置过了，直接登录就行")
        if not is_loopback(who):
            if attempts.blocked(who):
                raise HTTPException(429, "试错太多次了，过十分钟再试")
            if not hmac.compare_digest(body.code.strip().encode(), code.encode()):
                attempts.failed(who)
                raise HTTPException(403, "设置码不对：它印在启动 Nookling 的那个窗口或日志里")
        try:
            owner.set_up(db, body.name, body.password)
            homeclock.set_zone(db, body.timezone)
        except owner.OwnerError as e:
            raise HTTPException(400, str(e)) from None
        attempts.cleared(who)
        sign_in(request, response)
        return {"set_up": True, "signed_in": True, "owner": owner.name(db), "code_needed": False}

    @app.post("/api/login")
    def login(body: LoginBody, request: Request, response: Response) -> dict:
        who = client(request)
        if not owner.is_set_up(db):
            raise HTTPException(409, "这个家还没设置过")
        if attempts.blocked(who):
            raise HTTPException(429, "试错太多次了，过十分钟再试")
        if not owner.password_ok(db, body.password):
            attempts.failed(who)
            raise HTTPException(401, "密码不对")
        attempts.cleared(who)
        homeclock.set_zone(db, body.timezone)
        sign_in(request, response)
        return {"set_up": True, "signed_in": True, "owner": owner.name(db), "code_needed": False}

    @app.post("/api/logout")
    def logout(request: Request, response: Response) -> dict:
        owner.end_session(db, request.cookies.get(cookie))
        response.delete_cookie(cookie, path="/")
        return {"signed_in": False}

    @app.get("/api/home")
    def home() -> dict:
        created = db.one("SELECT value FROM home WHERE key = 'created_at'")
        return {"owner": owner.name(db), "created_at": created["value"] if created else None}

    @app.get("/api/clock")
    def read_clock() -> dict:
        return homeclock.view(db)

    @app.put("/api/clock")
    async def change_clock(body: dict) -> dict:
        try:
            saved = homeclock.change(db, body)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        hub.publish({"type": "clock", "clock": saved})
        stir()
        return saved

    # Model connections and the ledger. Bodies are plain dicts: connections.check() says what is wrong, in words.
    def connection(cid: int) -> dict:
        row = connections.get(db, cid)
        if row is None:
            raise HTTPException(404, "没有这个连接")
        return row

    def connection_kinds() -> list[dict]:
        """The kinds a connection can be: built in, and those of every plugin (``on``: its plugin is on)."""
        on = plugins.enabled(db)
        return [
            {"id": "openai", "label": "OpenAI 兼容", "on": True, "command": False},
            {"id": "anthropic", "label": "Claude（Anthropic）", "on": True, "command": False},
            *(
                {
                    "id": kid,
                    "label": k.label,
                    "hint": k.hint,
                    "model_hint": k.model_hint,
                    "command": k.command,
                    "form": list(k.form),
                    "risky": k.risky,
                    "subscription": k.subscription,
                    "on": p.name in on,
                    "plugin": p.title,
                }
                for p in plugins.available().values()
                for kid, k in p.kinds.items()
            ),
        ]

    @app.get("/api/connections")
    def list_connections() -> dict:
        return {
            "connections": [{**connections.view(c), "use": budget.connection_use(db, c)} for c in connections.all_(db)],
            "kinds": connection_kinds(),
            "presets": connections.PRESETS,
            "claude_prices": connections.CLAUDE_PRICES,
        }

    @app.get("/api/plugins")
    def list_plugins() -> dict:
        return {"plugins": plugin_list()}

    @app.put("/api/plugins/{name}")
    async def switch_plugin(name: str, body: dict) -> dict:
        """Turn a plugin on or off. Off, what it brings stops working (a CLI connection says so when used)."""
        try:
            plugins.switch(db, name, bool(body.get("on")), trusted=bool(body.get("trusted")))
        except KeyError:
            raise HTTPException(404, "没有这个插件") from None
        except plugins.PluginError as e:
            raise HTTPException(400, str(e)) from None
        sync_bridges()
        return {"plugins": plugin_list()}

    def plugin_settings(name: str) -> plugins.Plugin:
        plugin = plugins.available().get(name)
        if plugin is None or plugin.settings is None:
            raise HTTPException(404, "这个插件没有设置")
        return plugin

    def plugin_view(name: str) -> dict:
        plugin = plugin_settings(name)
        running = bridges.get(name)
        if plugin.bridge is None:  # only a bridge has a state of its own (connected, waiting...)
            return plugin.settings.view(db)
        return {**plugin.settings.view(db), "status": running[0].status() if running else {"state": "插件没开"}}

    @app.get("/api/plugins/{name}/settings")
    def read_plugin_settings(name: str) -> dict:
        return plugin_view(name)

    @app.put("/api/plugins/{name}/settings")
    def change_plugin_settings(name: str, body: dict) -> dict:
        try:
            plugin_settings(name).settings.change(db, body)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if name in bridges:
            bridges[name][0].changed()
        return plugin_view(name)

    # 工具来源 (n4-takeover.md 5, models.md 5): MCP servers, and the kinds of furniture each one is on.
    def tools_view() -> dict:
        on: dict[str, list[str]] = {}
        for k in house.all_kinds().values():
            for sid in k.get("tools") or []:
                on.setdefault(sid, []).append(k["name"])
        view = tools.view(db)
        view["servers"] = [{**s, "art": art.url(data_dir, "tool", s["id"])} for s in view["servers"]]
        return {**view, "on": on}

    def plugin_list() -> list[dict]:
        return [{**p, "art": art.url(data_dir, "plugin", p["name"])} for p in plugins.view(db)]

    # The cards' pictures (tool-cards.md, 6): the owner's own, for a tool source or a plugin.
    def art_owner(kind: str, name: str) -> None:
        known = (
            {s["id"] for s in tools.servers(db)} if kind == "tool" else {p["name"] for p in plugins.view(db)}
            if kind == "plugin" else set()
        )  # fmt: skip
        if name not in known:
            raise HTTPException(404, "没有这张卡片")

    @app.put("/api/art/{kind}/{name}")
    async def set_art(kind: str, name: str, request: Request) -> dict:
        art_owner(kind, name)
        try:
            art.keep(data_dir, kind, name, await upload(request))
        except art.BadArt as e:
            raise HTTPException(400, str(e)) from None
        return {"art": art.url(data_dir, kind, name)}

    @app.delete("/api/art/{kind}/{name}")
    def remove_art(kind: str, name: str) -> dict:
        art_owner(kind, name)
        art.forget(data_dir, kind, name)
        return {"art": art.url(data_dir, kind, name)}

    @app.get("/api/art/{kind}/{name}")
    def get_art(kind: str, name: str) -> FileResponse:
        found = art.file(data_dir, kind, name) if kind in art.KINDS else None
        if found is None:
            raise HTTPException(404, "没有图")
        types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
        return FileResponse(found, media_type=types.get(found.suffix.lower(), "application/octet-stream"))

    @app.get("/api/tools")
    def read_tools() -> dict:
        return tools_view()

    @app.put("/api/tools")
    def change_tools(body: dict) -> dict:
        try:
            on_before = sum(1 for s in tools.servers(db) if s.get("enabled"))
            tools.change(db, body)
            reach.tools_switched(db, on_before, sum(1 for s in tools.servers(db) if s.get("enabled")))
            if body.get("delete"):
                accounts.cancel(body["delete"])
        except (tools.ToolError, ValueError) as e:
            raise HTTPException(400, str(e)) from None
        return tools_view()

    @app.get("/api/reach")
    def read_reach() -> dict:
        """对外: the switches over what the family can reach out there (reach.py)."""
        return reach.view(db)

    @app.put("/api/reach")
    def change_reach(body: dict) -> dict:
        reach.change(db, body)
        return reach.view(db)

    @app.post("/api/tools/{sid}/login")
    def start_platform_login(sid: str) -> dict:
        try:
            return accounts.start(sid)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/tools/{sid}/login")
    def platform_login_state(sid: str) -> dict:
        try:
            return accounts.status(sid)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/tools/{sid}/login/image")
    def platform_login_image(sid: str):
        try:
            return FileResponse(accounts.picture(sid), media_type="image/png", headers={"Cache-Control": "no-store"})
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/tools/{sid}/check")
    def check_platform_account(sid: str) -> dict:
        try:
            return accounts.check(sid)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/tools/{sid}/cookies")
    async def import_platform_cookies(sid: str, request: Request) -> dict:
        try:
            content = await upload(request)
            accounts.video_cookies(sid, content.decode("utf-8-sig"))
            return tools_view()
        except (ValueError, UnicodeError) as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/tools/{sid}/log")
    def phone_log(sid: str) -> dict:
        """What they did on the tablet: a CLI runs it where the activities can't see, and it reaches real people."""
        server = tools.get(db, sid)
        if server is None or server.get("builtin") != "phone":
            raise HTTPException(404, "没有这部手机")
        names = {m["id"]: m["name"] for m in members.all_(db)}
        return {
            "log": [
                {
                    **e,
                    "name": names.get(e.get("who"), "有人"),
                    "when": homeclock.world_at(db, e.get("at", 0)).strftime("%m-%d %H:%M"),
                }
                for e in platforms.phone_log(server)
            ]
        }

    @app.put("/api/tools/{sid}/lock")
    def save_phone_lock(sid: str, body: dict) -> dict:
        """The device's lock password, typed by the owner: only the phone tool reads it, she never sees it."""
        server = tools.get(db, sid)
        if server is None or server.get("builtin") != "phone":
            raise HTTPException(404, "没有这部手机")
        try:
            platforms.save_lock(server, str(body.get("password") or "").strip())
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return tools_view()

    @app.post("/api/tools/import")
    def import_tools(body: dict) -> dict:
        """A pasted configuration (extensions.md, 2): every server in it added; the page then asks each for its
        tools."""
        try:
            done = tools.import_config(db, body.get("config"))
        except tools.ToolError as e:
            raise HTTPException(400, str(e)) from None
        return {**tools_view(), **done}

    # The extensions folder (extensions.md, 2): what the owner dropped in, recognised, added with a click.
    @app.get("/api/extensions/folder")
    def read_extensions_folder() -> dict:
        return extensions.scan(db)

    @app.post("/api/extensions/folder")
    def add_from_folder(body: dict) -> dict:
        try:
            sid = extensions.add(db, str(body.get("key") or ""))
        except tools.ToolError as e:
            raise HTTPException(400, str(e)) from None
        return {**tools_view(), "added": sid, "folder": extensions.scan(db)}

    # 扩展 (extensions.md, 1): everything that extends the home in one table.
    @app.get("/api/extensions")
    def read_extensions() -> dict:
        names = {m["id"]: m["name"] for m in members.all_(db)}
        kinds = house.all_kinds()
        shown = []
        for s in tools.servers(db):
            places = []
            for p in house.pieces:
                if s["id"] in (kinds.get(p["type"], {}).get("tools") or []) and s["id"] in (p.get("tools") or {}):
                    users = house.users_of(p, s["id"])
                    places.append({
                        "kind": furniture.kind_name(p, kinds), "room": house.room(p["room"]).get("name", ""),
                        "users": None if users is None else [names.get(u, u) for u in users],
                    })  # fmt: skip
            ready = [t for t in s["tools"] if t["mode"] == "read"]
            problem = (
                "关着" if not s.get("enabled")
                else "还没问过它有哪些工具" if not s["tools"]
                else "没有标成只读的小工具，家人用不了" if not ready
                else "还没在哪件家具上打开" if not places
                else ""
            )  # fmt: skip
            shown.append({
                "id": s["id"], "name": s["name"], "description": s.get("description", ""), "enabled": s.get("enabled"),
                "tools": [{"name": t["name"], "mode": t["mode"], "description": t["description"]} for t in s["tools"]],
                "kinds": sorted({k["name"] for k in kinds.values() if s["id"] in (k.get("tools") or [])}),
                "places": places,
                "who": [names[m] for m in names if s.get("enabled") and ready and house.tool_pieces(s["id"], m)],
                "problem": problem,
            })  # fmt: skip
        return {"servers": shown, "plugins": plugin_list(), **overview_by_member(shown)}

    def overview_by_member(shown: list[dict]) -> dict:
        """总览 (2026-11-10): what each of the family can reach, and what is wrong anywhere, worst first."""
        kinds = house.all_kinds()
        offline = reach.offline(db)
        recall_id, _ = engines.current(db, "recall")
        recall = next(
            (
                o["label"]
                for k in engines.view(db)
                if k["kind"] == "recall"
                for o in k["options"]
                if o["id"] == recall_id
            ),
            recall_id,
        )
        servers = {s["id"]: s for s in tools.servers(db)}
        family = []
        for m in members.all_(db):
            conn = connections.get(db, m["connection_id"]) if m.get("connection_id") else None
            reachable = []
            for sid, s in servers.items():
                ready = [t for t in s["tools"] if t["mode"] == "read"]
                pieces = house.tool_pieces(sid, m["id"]) if s.get("enabled") and ready else []
                if pieces:
                    where = sorted({f"{furniture.kind_name(x, kinds)}（{house.room(x['room']).get('name', '')}）"
                                    for x in pieces})  # fmt: skip
                    reachable.append({"name": s["name"], "where": where})
            family.append({
                "id": m["id"], "name": m["name"],
                "connection": {"name": conn["name"], "model": conn["model"]} if conn else None,
                "why_not": (budget.connection_ok(db, conn) or "") if conn else "没有选连接",
                "tools": reachable,
            })  # fmt: skip
        problems = []
        for m in family:
            if m["why_not"]:
                problems.append({"what": m["name"], "why": m["why_not"], "go": "family"})
        for s in shown:
            if s["enabled"] and s["problem"]:
                problems.append({"what": s["name"], "why": s["problem"], "go": "sources", "id": s["id"]})
            account = platforms.account(servers.get(s["id"], {}))
            if s["enabled"] and account.get("state") == "login_required":
                problems.append({"what": s["name"], "why": "要重新登录", "go": "sources", "id": s["id"]})
        for x in plugin_list():
            if x.get("on") and x.get("trouble"):
                problems.append({"what": x["title"], "why": x["trouble"], "go": "plugins", "id": x["name"]})
        for k in engines.view(db):
            if k.get("trouble") and time.time() - k["trouble"]["at"] < 86400:
                problems.append(
                    {"what": k["label"], "why": k["trouble"]["error"][:120], "go": "engine", "kind": k["kind"]}
                )
        for f in reading.feeds(db):
            if f["error"]:
                problems.append(
                    {"what": f["title"] or f["url"], "why": f["error"], "go": "sources", "id": f"reach/feed/{f['id']}"}
                )
        return {
            "family": family,
            "problems": problems,
            "reach": {**reach.settings(db), "tools_on": sum(1 for s in shown if s["enabled"])},
            "recall": recall,
            "offline": offline,
        }

    @app.post("/api/tools/{sid}/discover")
    async def discover_tools(sid: str) -> dict:
        """Start the server once and ask what tools it has."""
        try:
            await tools.discover(db, sid)
        except tools.ToolError as e:
            raise HTTPException(400, str(e)) from None
        return tools_view()

    @app.get("/photo/{key}")
    def open_photo_page(
        key: str,
        member: str = "",
        name: str = "",
        room: str = "",
        who: str = "",
        portrait: str = "",
        held: str = "",
        cat: str = "",
    ) -> Response:
        """The tablet's tool opens this in a hidden browser (photos.py). ``who``: the member the picture is close
        on (she went over to look at her, lively.md 46), or several standing in a row for a picture of them all
        (lively.md 52). ``portrait``: her model alone, from in front, and nothing of the house (lively.md 95)."""
        if not photos.right(data_dir, key):
            raise HTTPException(404, "没有这个页面")
        query = urlencode({"member": member, "name": name})
        if portrait:
            if cat and photos.CAT.match(cat):  # one of the cats, by its id and model (lively.md, 103)
                cid, _, model = cat.partition(":")
                query += "&" + urlencode({"cat": cid, "catmodel": model})
            response = RedirectResponse(f"/static/portrait.html?{query}", status_code=303)
            response.set_cookie(photos.COOKIE, key, max_age=photos.MINUTES * 60, httponly=True, samesite="lax")
            return response
        if room:
            query += "&" + urlencode({"room": room})
        if who and photos.WHO.match(who):
            query += "&" + urlencode({"who": who})
        if held:  # she holds the camera herself (lively.md, 98)
            query += "&held=1"
        response = RedirectResponse(f"/static/photo.html?{query}", status_code=303)
        response.set_cookie(photos.COOKIE, key, max_age=photos.MINUTES * 60, httponly=True, samesite="lax")
        return response

    @app.put("/api/photos/{name}")
    async def keep_photo(name: str, request: Request) -> dict:
        try:
            return {"file": photos.keep(data_dir, name, await request.body())}
        except photos.BadPhoto as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/images/{file}")
    def image(file: str) -> FileResponse:
        """A picture someone sent (kept in the data folder's images/)."""
        if not re.fullmatch(r"[0-9a-zA-Z_-]{1,80}\.(jpg|jpeg|png|webp|gif)", file):
            raise HTTPException(404, "没有这张图")
        path = data_dir / "images" / file
        if not path.is_file():
            raise HTTPException(404, "没有这张图")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.post("/api/connections")
    def add_connection(body: dict) -> dict:
        try:
            return connections.view(connections.add(db, body))
        except connections.BadConnection as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/connections/{cid}")
    def change_connection(cid: int, body: dict) -> dict:
        connection(cid)
        try:
            return connections.view(connections.change(db, cid, body))
        except connections.BadConnection as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/connections/{cid}")
    def remove_connection(cid: int) -> dict:
        connection(cid)
        connections.remove(db, cid)
        return {"removed": cid}

    @app.post("/api/connections/{cid}/try")
    async def try_connection(cid: int) -> dict:
        try:
            answer = await gateway.try_out(db, connection(cid))
        except gateway.ModelError as e:
            raise HTTPException(502, str(e)) from None
        return {
            "text": answer.text,
            "model": answer.model,
            "usage": vars(answer.usage),
            "cost": answer.cost,
            "ms": answer.ms,
        }

    @app.post("/api/connections/models")
    async def connection_models(body: dict) -> dict:
        """The models on offer, for a connection being filled in; a blank key uses the saved one's."""
        saved = connection(int(body["id"])) if body.get("id") else None
        try:
            fields = connections.check(
                {**body, "name": body.get("name") or "-", "model": body.get("model") or "-"},
                keep_key=saved["api_key"] if saved else "",
                extra=plugins.kinds(db),
            )
            return {"models": await gateway.list_models(fields)}
        except connections.BadConnection as e:
            raise HTTPException(400, str(e)) from None
        except gateway.ModelError as e:
            raise HTTPException(502, str(e)) from None

    # The family.
    def member(mid: str) -> dict:
        row = members.get(db, mid)
        if row is None:
            raise HTTPException(404, "没有这位家人")
        return row

    def member_view(m: dict) -> dict:
        today = homeclock.world_at(db, time.time()).strftime("%Y-%m-%d")
        plan = db.one("SELECT text FROM plans WHERE member = ? AND day = ?", (m["id"], today))
        return {
            **members.view(m, db),
            "avatar": figures.member_version(data_dir, m["id"]),
            "figure": (figures.of(data_dir, m["id"]) or {}).get("id"),
            "plan": plan["text"] if plan else "",
            "taste": tastes.view(db, m["id"], [n for s in tools.servers(db) for n in (s["id"], s["name"])], member=m),
            "cares": cares.view(db, m["id"]),
            "skills": skills.view(db, m["id"]),
            "views": views.view(db, m["id"]),
            "card_changes": selves.changes(db, m["id"]),
        }

    @app.get("/api/members")
    def list_members() -> dict:
        return {"members": [member_view(m) for m in members.all_(db)]}

    @app.post("/api/members")
    def add_member(body: dict) -> dict:
        try:
            added = members.add(db, body)
        except members.BadMember as e:
            raise HTTPException(400, str(e)) from None
        settle_house()
        return member_view(added)

    @app.put("/api/members/{mid}")
    def change_member(mid: str, body: dict) -> dict:
        member(mid)
        try:
            changed = members.change(db, mid, body)
        except members.BadMember as e:
            raise HTTPException(400, str(e)) from None
        tastes.seed(db)
        settle_house()
        return member_view(changed)

    @app.delete("/api/members/{mid}")
    def remove_member(mid: str) -> dict:
        member(mid)
        members.remove(db, mid)
        figures.forget_member(data_dir, mid)
        settle_house()
        return {"removed": mid}

    @app.post("/api/members/{mid}/card-changes/{change}/undo")
    def put_card_back(mid: str, change: int) -> dict:
        """She changed her card; the owner puts one change back."""
        member(mid)
        try:
            selves.put_back(db, change)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return member_view(member(mid))

    @app.post("/api/members/{mid}/hello")
    async def say_hello(mid: str) -> dict:
        try:
            answer = await cards.hello(db, member(mid), owner.name(db))
        except members.BadMember as e:
            raise HTTPException(400, str(e)) from None
        except gateway.ModelError as e:
            raise HTTPException(502, str(e)) from None
        return {
            "text": answer.text,
            "model": answer.model,
            "usage": vars(answer.usage),
            "cost": answer.cost,
            "ms": answer.ms,
        }

    @app.post("/api/members/draft")
    async def draft_member(body: dict) -> dict:
        """A role card drafted by a model from the owner's answers; nothing is saved until they save it."""
        try:
            conn = connection(int(body.get("connection_id") or 0))
            return await cards.draft(db, conn, body.get("answers") or {}, owner.name(db))
        except members.BadMember as e:
            raise HTTPException(400, str(e)) from None
        except gateway.ModelError as e:
            raise HTTPException(502, str(e)) from None

    async def upload(request: Request) -> bytes:
        size = int(request.headers.get("content-length") or 0)
        if size > avatars.MAX_BYTES:
            raise HTTPException(413, f"文件太大了（最多 {avatars.MAX_BYTES // 1024 // 1024} MB）")
        return await request.body()

    def known() -> set[str]:
        return {m["id"] for m in members.all_(db)}

    def figure_view() -> dict:
        names = {m["id"]: m["name"] for m in members.all_(db)}
        shown = figures.view(data_dir)
        for f in shown["figures"]:
            f["names"] = [names[x] for x in f["members"] if x in names]
        return shown

    # The family's models (figures.py): a library of their own, each given to someone from either side.
    @app.get("/api/figures")
    def list_figures() -> dict:
        return figure_view()

    @app.post("/api/figures")
    async def add_figure(request: Request, name: str = "", actions: bool = False, member: str = "") -> dict:
        """A rigged .glb (the request body) into the library. ``actions``: the actions it was made with go into
        the family's library too (actions.md, 1). ``member``: given to her straight away."""
        if member and member not in known():
            raise HTTPException(404, "没有这位家人")
        raw = await upload(request)
        try:
            made = figures.add(data_dir, raw, name or "模型", [member] if member else [])
            if actions:
                avatars.add_batch(data_dir, raw, f"{made['name']}带的动作")
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return {**figure_view(), "added": made["id"]}

    @app.patch("/api/figures/{fid}")
    def change_figure(fid: str, body: dict) -> dict:
        """``name``, and ``members``: whose it is (each of them leaves the one she had)."""
        try:
            figures.change(data_dir, fid, body, known())
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return figure_view()

    @app.delete("/api/figures/{fid}")
    def remove_figure(fid: str) -> dict:
        try:
            figures.remove(data_dir, fid)
        except avatars.BadModel as e:
            raise HTTPException(404, str(e)) from None
        hub.publish(people_event())
        return figure_view()

    @app.get("/api/figures/{fid}/file")
    def figure_file(fid: str) -> FileResponse:
        f = next((f for f in figures.load(data_dir)["figures"] if f["id"] == fid), None)
        if f is None or not figures.path(data_dir, f).is_file():
            raise HTTPException(404, "没有这个模型")
        return FileResponse(figures.path(data_dir, f), media_type="model/gltf-binary")

    @app.put("/api/members/{mid}/figure")
    def give_figure(mid: str, body: dict) -> dict:
        """Her model from the family page: ``figure`` an id from the library, or null for the simple figure."""
        member(mid)
        try:
            figures.give(data_dir, mid, body.get("figure") or None)
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return member_view(member(mid))

    @app.put("/api/members/{mid}/avatar")
    async def set_avatar(mid: str, request: Request, actions: bool = False) -> dict:
        """A model sent for her: into the library as hers (figures.add), its actions too when ``actions``."""
        m = member(mid)
        raw = await upload(request)
        try:
            made = figures.add(data_dir, raw, f"{m['name']}的模型", [mid])
            if actions:
                avatars.add_batch(data_dir, raw, f"{made['name']}带的动作")
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return member_view(member(mid))

    @app.delete("/api/members/{mid}/avatar")
    def remove_avatar(mid: str) -> dict:
        """She is the simple figure again; the model stays in the library."""
        figures.give(data_dir, member(mid)["id"], None)
        hub.publish(people_event())
        return member_view(member(mid))

    @app.get("/api/members/{mid}/avatar")
    def get_avatar(mid: str) -> FileResponse:
        f = figures.of(data_dir, member(mid)["id"])
        if f is None or not figures.path(data_dir, f).is_file():
            raise HTTPException(404, "她还没有自己的模型")
        return FileResponse(figures.path(data_dir, f), media_type="model/gltf-binary")

    # The family chat at home.
    def chat_view(after: int = 0) -> dict:
        """The chat as the page shows it, with the owner's 多聊 / 少聊 marks on members' messages."""
        view = chat.view(after)
        return {**view, "rated": memory.rated(db, [m["id"] for m in view["messages"]])}

    @app.get("/api/chat")
    def read_chat(after: int = 0) -> dict:
        return chat_view(after)

    @app.post("/api/chat/{message_id}/interest")
    def mark_interest(message_id: int, body: dict) -> dict:
        """多聊这个 / 少聊这个 on something a member said: the owner's liking, for the whole family to know."""
        row = db.one("SELECT * FROM messages WHERE id = ?", (message_id,))
        if row is None or row["speaker"] == "owner":
            raise HTTPException(400, "只能标家人说的话")
        try:
            stance = int(body.get("stance"))
        except (TypeError, ValueError):
            raise HTTPException(400, "多聊还是少聊？") from None
        if stance not in (1, -1):
            raise HTTPException(400, "多聊还是少聊？")
        return memory_view(
            [
                memory.interest(
                    db,
                    stance=stance,
                    topic=str(body.get("topic") or ""),
                    quote=row["text"],
                    source=f"message:{message_id}",
                )
            ]
        )[0]

    @app.post("/api/chat")
    async def say(body: ChatBody) -> dict:
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "说点什么吧")
        if len(text) > 2000:
            raise HTTPException(400, "一次最多 2000 个字")
        return chat.say(text).to_json()

    @app.get("/api/chat/why")
    def why() -> dict:
        """刚才谁想说话: for each recent message, who rolled the dice, who was owed an answer, who spoke."""
        return {"messages": chat.decision_report()}

    # The house.
    @app.get("/api/house")
    def read_house() -> dict:
        """Rooms, doors, floors and furniture, the kinds of furniture and how to draw them, where people sit;
        who lives here, where each one is, and what she looks like."""
        view = house.view()
        kinds = house.all_kinds()
        pictures = {
            kid: {"thumb_key": thumbs.key(kinds.get(kid, k)), "thumb": thumbs.url(data_dir, kinds.get(kid, k))}
            for kid, k in view["kinds"].items()
        }  # for the furniture shelf in 布置
        return {
            **view,
            "kinds": {kid: {**k, **pictures[kid]} for kid, k in view["kinds"].items()},
            "people": people(),
            "actions": avatars.library_version(data_dir),
            "things": things.view(db, house),
            "left": belongings.view(db, house),
            "clock": homeclock.view(db),
            "cat": happenings.drawn(db),  # drawn in the garden when the home has a model of it
            "cats": happenings.drawn_all(db),  # every cat the home has a model of (lively.md, 77)
        }

    @app.get("/api/things")
    def read_things() -> dict:
        """Things that change by themselves, by the piece they are on: how they look, what they are, what the
        owner can do to them now."""
        return {"things": things.view(db, house)}

    @app.post("/api/things/{thing_id}/{word}")
    def do_to_thing(thing_id: int, word: str) -> dict:
        """The owner does something to a thing (浇水)."""
        try:
            things.act(db, thing_id, word)
        except things.ThingError as e:
            raise problem(400, "thing_refused", str(e)) from None
        things_changed(force=True)
        return {"things": things.view(db, house)}

    # ---- books to read: text files in a folder (plugins/books/volumes.py) ----

    @app.get("/api/books")
    def read_books() -> dict:
        """Where the books folder is, the books in it, and how far each of the family is in each."""
        return volumes.view(db, house)

    @app.put("/api/books/folder")
    def choose_books_folder(body: dict) -> dict:
        """The owner names the books folder (``{"folder": full path}``; empty: the usual place again)."""
        try:
            volumes.choose(db, data_dir, body.get("folder") or "")
        except library.BadFolder as e:
            raise HTTPException(400, str(e)) from e
        return volumes.view(db, house)

    # ---- plants the owner makes from models in the folder (plugins/plants/own.py) ----

    def own_plants_view() -> dict:
        rows = library.scan(data_dir, folder=library.chosen(db, data_dir))
        return own_plants.view(db, data_dir, rows)

    @app.get("/api/plants/own")
    def read_own_plants() -> dict:
        """The plants the owner made, and the models in the folder that look like one plant at its stages."""
        return own_plants_view()

    @app.post("/api/plants/own")
    def make_own_plant(body: dict) -> dict:
        """Make a plant (or change the one of that name): ``name``, ``stages`` (ids of models in the folder, in
        the order it grows), ``days`` between them, ``thirst``, ``lasts``; and if wanted ``grown``, ``icon``,
        ``size``."""
        found = {r["id"]: r for r in library.scan(data_dir, folder=library.chosen(db, data_dir))}
        try:
            own_plants.save(db, own_plants.checked(body, found, set(plants_plugin.SPECIES)))
        except own_plants.BadPlant as e:
            raise HTTPException(400, str(e)) from e
        return own_plants_view()

    @app.delete("/api/plants/own")
    def remove_own_plant(name: str) -> dict:
        """Taken off the list of what can be planted; one already growing goes on as it was planted."""
        own_plants.remove(db, name)
        return own_plants_view()

    @app.post("/api/house/gather")
    def gather(body: dict) -> dict:
        """Everyone at home comes to a room (the living room unless said) and sits down."""
        try:
            house.gather(
                [m["id"] for m in members.all_(db) if m["at_home"]], str(body.get("room") or ""), why="called"
            )
        except PlacementError as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return read_house()

    @app.post("/api/pet/poke")
    def poke(body: dict) -> dict:
        """The owner clicked her on the desktop (lively.md, 117): she is told when she next thinks. Clicking is
        the owner being there, as saying something is."""
        member = members.get(db, str(body.get("member") or ""))
        if member is None:
            raise HTTPException(404, "家里没有这个人")
        act = str(body.get("act") or "poke")  # what was done to her (lively.md, 120), or the owner's own (121)
        words = desktop_pet.words_of(db, act)
        if words is None:
            raise HTTPException(400, "没有这种互动")
        door.open_up(db)
        owner_word[0] = time.time()
        got = pokes.poke(db, house, member["id"], act=act, words=words)
        return {"member": member["id"], "n": got["n"], "act": act}

    # The small one on the desktop, opened and closed from 设置 (lively.md, 119).
    def home_url(request: Request | None = None) -> str:
        """Where the shell on this computer finds the home."""
        known = getattr(app.state, "home_url", "")
        if known or request is None:
            return known
        return f"http://127.0.0.1:{request.url.port or 8790}"

    def start_pet(url: str) -> None:
        """Start the shell, signed in with a session of its own."""
        desktop_pet.launch(url, (cookie, owner.start_session(db)), desktop_pet.state(db)["member"])

    async def call_pet_up() -> None:
        await asyncio.sleep(PET_AFTER)  # the home listening first
        if hub.quiet:
            return  # she is there already (the shell came back to the home by itself)
        try:
            start_pet(home_url())
        except (desktop_pet.PetError, OSError):
            logging.getLogger(__name__).exception("the desktop pet did not start")

    def pet_view(request: Request) -> dict:
        s = desktop_pet.state(db)
        return {
            "on": s["on"],
            "member": s["member"],
            "acts": s["acts"],
            "items": desktop_pet.items(db),  # everything that can be done to her, shown or not (lively.md, 121)
            "available": desktop_pet.shell() is not None,
            "running": bool(hub.quiet),
            "here": is_loopback(client(request)),  # whether she shows up on the screen this page is on
            "desk": desk.view(db),  # the owner at the computer, and 先别打扰 (lively.md, 127)
        }

    @app.post("/api/pet/desk")
    def at_desk(body: dict) -> dict:
        """The desktop shell (lively.md, 127): how long the computer has been left alone, in seconds, and nothing
        else; or 先别打扰 (``quiet``: minutes, "day", or 0). Neither is the owner being home."""
        if "idle" in body:
            try:
                desk.report(db, float(body["idle"]))
            except (TypeError, ValueError):
                raise HTTPException(400, "idle 要是秒数") from None
        if "quiet" in body:
            q = body["quiet"]
            try:
                desk.quiet(db, q if q == "day" else float(q or 0))
            except (TypeError, ValueError):
                raise HTTPException(400, "quiet 要是分钟数或 day") from None
        return desk.view(db)

    @app.post("/api/pet/reply")
    async def reply_on_desk(body: dict) -> dict:
        """The owner answers her from the desktop (lively.md, 127): said in the family chat, to her."""
        member = members.get(db, str(body.get("member") or ""))
        if member is None:
            raise HTTPException(404, "家里没有这个人")
        text = str(body.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "说点什么吧")
        if len(text) > 2000:
            raise HTTPException(400, "一次最多 2000 个字")
        return chat.say(text, via=transcript.DESK, addressed=[member["id"]]).to_json()

    @app.get("/api/pet")
    def read_pet(request: Request) -> dict:
        return pet_view(request)

    @app.put("/api/pet")
    def switch_pet(body: dict, request: Request) -> dict:
        """{on}: open or close her; {member}: whom she shows; {acts}: what can be done when she is clicked."""
        if "items" in body:  # the whole list as the owner left it in 设置 (lively.md, 121)
            desktop_pet.set_items(db, body.get("items"))
            hub.tell_quiet({"type": "pet", "items": [i for i in desktop_pet.items(db) if i["on"]]})
        elif "acts" in body:
            asked = body.get("acts") if isinstance(body.get("acts"), list) else []
            desktop_pet.keep(db, acts=[i["id"] for i in desktop_pet.items(db) if i["id"] in asked])
            hub.tell_quiet({"type": "pet", "items": [i for i in desktop_pet.items(db) if i["on"]]})
        if "member" in body:
            member = str(body.get("member") or "")
            if member and members.get(db, member) is None:
                raise HTTPException(404, "家里没有这个人")
            desktop_pet.keep(db, member=member)
            if member:
                hub.tell_quiet({"type": "pet", "member": member})
        if body.get("on") is True:
            desktop_pet.keep(db, on=True)
            if not hub.quiet:
                try:
                    start_pet(home_url(request))
                except desktop_pet.PetError as e:
                    desktop_pet.keep(db, on=False)
                    raise HTTPException(409, str(e)) from None
                except OSError as e:
                    desktop_pet.keep(db, on=False)
                    raise HTTPException(500, f"桌面小人没打开：{e}") from None
        elif body.get("on") is False:
            desktop_pet.keep(db, on=False)
            hub.tell_quiet({"type": "pet", "quit": True})
        return pet_view(request)

    @app.post("/api/pet/icons")
    async def add_pet_icon(request: Request) -> dict:
        """A small picture for one of the buttons beside her (lively.md, 121)."""
        try:
            return {"icon": desktop_pet.keep_icon(data_dir, await request.body())}
        except desktop_pet.PetError as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/pet/icons/{name}")
    def pet_icon(name: str):
        path = desktop_pet.icon_path(data_dir, name)
        if path is None:
            raise HTTPException(404, "没有这张图")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.post("/api/house/home")
    def go_home() -> dict:
        """Everyone goes back to her own room."""
        house.send_home([m["id"] for m in members.all_(db)])
        hub.publish(people_event())
        return read_house()

    # Arranging the house. Every change is kept in 家里的变化 and can be undone; open pages redraw.
    def change(what: str, fn, *args, **kwargs):
        try:
            result = house.edit(what, fn, *args, **kwargs)
        except PlacementError as e:
            raise HTTPException(400, str(e)) from None
        hub.publish({"type": "house", "revision": house.revision})
        return result

    def named(pid: str) -> str:
        try:
            return furniture.kind_name(house.piece(pid), house.all_kinds())
        except PlacementError as e:
            raise HTTPException(404, str(e)) from None

    def placed(piece: dict) -> dict:
        """One piece of a kind, for 摆在哪儿: its room, and who may use its tools (``users`` None: the default)."""
        room = house.room(piece["room"])
        return {"id": piece["id"], "name": piece.get("name"), "room": room["name"], "owner": room.get("owner"),
                "tools": piece.get("tools") or {}}  # fmt: skip

    # What furniture lets someone do (models.md, 3 and 4).
    @app.get("/api/interactions")
    def read_interactions() -> dict:
        kinds = house.all_kinds()
        return {
            **interactions.view(),
            "actions": avatars.library_version(data_dir),
            "palettes": catalog.PALETTES,
            "tag_words": tag_words(),
            "kinds": [
                {
                    **k,
                    "id": kid,
                    "category": k.get("category", "decor"),
                    "interactions": k.get("interactions", []),
                    "can": interactions.supported(k.get("category", "decor")),
                    "own": kid in house.kinds,
                    "tools": k.get("tools") or [],
                    "placed": [placed(p) for p in house.pieces if p["type"] == kid],
                    "thumb_key": thumbs.key(k),  # its card's picture (pages.md, 2): there, or to be drawn
                    "thumb": thumbs.url(data_dir, k),
                }
                for kid, k in kinds.items()
                if kid != "base/stairs"  # the stairs are part of the house, not furniture to look after
            ],
        }

    @app.get("/api/thumbs/{name}")
    def read_thumb(name: str):
        found = thumbs.path(data_dir, name)
        if found is None or not found.is_file():
            raise HTTPException(404, "没有这张图")
        return FileResponse(
            found, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"}
        )

    @app.put("/api/thumbs/{name}")
    async def keep_thumb(name: str, request: Request) -> dict:
        """A card's picture a browser drew (the request body, a PNG)."""
        body = await request.body()
        try:
            return {"thumb": thumbs.keep(data_dir, name, body)}
        except thumbs.BadThumb as e:
            raise problem(400, "thumb_refused", str(e)) from None

    @app.put("/api/kinds/interactions")
    def change_interactions(body: dict) -> dict:
        """What one kind of furniture lets someone do; positions for sitting or lying are worked out."""
        kid = str(body.get("kind") or "")
        name = house.all_kinds().get(kid, {}).get("name", "家具")
        try:
            change(f"改了「{name}」能做什么", house.set_interactions, kid, list(body.get("interactions") or []))
        except interactions.BadInteraction as e:
            raise HTTPException(400, str(e)) from None
        return read_interactions()

    # The owner's own furniture (models.md, 2): a model they upload becomes a kind like any other.
    kinds_dir = data_dir / "kinds"

    @app.post("/api/kinds")
    async def add_kind(request: Request, name: str, category: str = "decor", box: str = "", scale: float = 1.0) -> dict:
        """A .glb (the request body) as a new kind. ``box``: the model's bounds as the page measured them
        (x0,y0,z0,x1,y1,z1, in its own units); ``scale``: metres per unit."""
        try:
            data = avatars.prepare_model(await upload(request))
            bounds = [float(v) for v in box.split(",")]
            if len(bounds) != 6:
                raise ValueError
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        except ValueError:
            raise HTTPException(400, "量不出模型有多大") from None
        name = " ".join(name.split())[:20] or "我的家具"
        file = f"{secrets.token_hex(5)}.glb"
        kind = {
            **catalog._base("x", name, size=(1, 1), height=1.0, tags=["自己的"]),
            "id": f"own/{file[:-4]}",
            "category": category,
            "model": {"kit": "glb", "file": file, "box": bounds, "scale": scale},
        }
        kinds_dir.mkdir(exist_ok=True)
        (kinds_dir / file).write_bytes(data)
        try:
            change(f"加了自己的家具「{name}」", house.add_kind, kind)
        except HTTPException:
            (kinds_dir / file).unlink(missing_ok=True)
            raise
        return {"kind": house.all_kinds()[kind["id"]]}

    @app.get("/api/kinds/models/{file}")
    def kind_model(file: str) -> FileResponse:
        if not re.fullmatch(r"[0-9a-f]{10}\.glb", file) or not (kinds_dir / file).is_file():
            raise HTTPException(404, "没有这个模型")
        return FileResponse(kinds_dir / file, media_type="model/gltf-binary",
                            headers={"Cache-Control": "private, max-age=31536000, immutable"})  # fmt: skip

    # ---- 模型库 (library.py): the models unpacked in the data folder, made furniture with a press ----

    def library_view(fresh: bool = False) -> dict:
        from_here = {kid: k.get("model") or {} for kid, k in house.kinds.items()}
        added = {m["path"]: kid for kid, m in from_here.items() if m.get("kit") == "lib"}
        rows = []
        folder = library.chosen(db, data_dir)
        found, more = library.survey(data_dir, fresh=fresh, folder=folder)
        tagged = library.tags(db)
        for row in found:
            look = {"model": {"kit": "lib", "path": row["path"], "box": row["box"], "scale": row["scale"]}}
            rows.append(
                {
                    **row,
                    "size": library.size(row),
                    "kind": added.get(row["path"], ""),  # the kind it already is, if it was added
                    "tags": tagged.get(row["path"], []),
                    "thumb_key": thumbs.key(look),
                    "thumb": thumbs.url(data_dir, look),
                }
            )
        here = {row["path"] for row in found}
        counted: dict[str, int] = {}
        for row in rows:
            for word in row["tags"]:
                counted[word] = counted.get(word, 0) + 1
        return {
            "root": str(folder),
            "usual": str(library.root(data_dir)),  # where it is when the owner names nowhere
            "named": library.named(db),
            "there": folder.is_dir(),  # a named folder may be away: a drive not plugged in
            "more": more,  # there was more than the home looks through
            # Furniture made from a model that is not in this folder: it was in the one before.
            "lost": sorted(house.kinds[kid]["name"] for path, kid in added.items() if path not in here),
            "models": rows,
            # The tags on the models here, the most used first; and those offered before any is written.
            "tags": [{"name": k, "n": n} for k, n in sorted(counted.items(), key=lambda kv: (-kv[1], kv[0]))],
            "suggested": list(library.SUGGESTED_TAGS),
            "tag_max": library.TAG_MAX,
        }

    @app.get("/api/library")
    def read_library(fresh: bool = False) -> dict:
        """What is in the models folder now (``fresh``: measured anew, not from what was kept)."""
        return library_view(fresh)

    @app.get("/api/library/files/{path:path}")
    def library_file(path: str) -> FileResponse:
        found = library.file(data_dir, path, library.chosen(db, data_dir))
        if found is None:
            raise HTTPException(404, "模型库里没有这个文件")
        return FileResponse(found, headers={"Cache-Control": "private, max-age=3600"})

    @app.put("/api/library/folder")
    def choose_library_folder(body: dict) -> dict:
        """The owner names the models folder (``{"folder": full path}``; empty: the usual place again). It is a
        path on the machine the home runs on, whichever machine the page is open on."""
        try:
            library.choose(db, data_dir, body.get("folder") or "")
        except library.BadFolder as e:
            raise HTTPException(400, str(e)) from e
        return library_view()

    @app.put("/api/library/tags")
    def tag_library(body: dict) -> dict:
        """Tags put on models in the folder (``add``) or taken off them (``remove``): those named (``ids``), or
        every one in a ``folder``. Only the home's own note of them changes; the files are not touched."""
        rows = library.scan(data_dir, folder=library.chosen(db, data_dir))
        folder = body.get("folder")
        if isinstance(folder, str):
            paths = [r["path"] for r in rows if r["folder"] == folder]
        else:
            wanted = set(body.get("ids") or [])
            paths = [r["path"] for r in rows if r["id"] in wanted]
        try:
            library.retag(db, paths, body.get("add") or [], body.get("remove") or [])
        except library.BadTag as e:
            raise HTTPException(400, str(e)) from e
        return library_view()

    @app.post("/api/library/add")
    def add_from_library(body: dict) -> dict:
        """Models in the folder become kinds of the owner's own: those named (``ids``), or every one in a
        ``folder``. One that is already a kind, is a figure, or has no sensible size at its scale is passed over
        and said why."""
        rows = {r["id"]: r for r in library.scan(data_dir, folder=library.chosen(db, data_dir))}
        folder = body.get("folder")
        wanted = [r for r in rows.values() if r["folder"] == folder] if isinstance(folder, str) else [
            rows[i] for i in body.get("ids") or [] if i in rows
        ]  # fmt: skip
        if not wanted:
            raise HTTPException(400, "没有选中模型库里的模型")
        if len(wanted) > library.ADD_AT_ONCE:
            raise HTTPException(400, f"一次最多加 {library.ADD_AT_ONCE} 个，这个文件夹有 {len(wanted)} 个")
        scale = body.get("scale")
        have = {(k.get("model") or {}).get("path") for k in house.kinds.values()}
        made, passed = [], []
        tagged = library.tags(db)

        def add_all() -> None:
            for row in wanted:
                if row["path"] in have:
                    passed.append({"name": row["name"], "why": "已经是家具了"})
                elif row["figure"]:
                    passed.append({"name": row["name"], "why": "是带骨骼的人物，不是家具"})
                else:
                    base = catalog._base("x", row["name"], size=(1, 1), height=1.0)
                    kind = library.as_kind(base, row, float(scale) if scale else None)
                    # The tags it has in the folder come with it (lively.md, 55), then its folder's.
                    kind["tags"] = list(dict.fromkeys([*tagged.get(row["path"], []), *kind["tags"]]))[:12]
                    try:
                        house.add_kind(kind)
                        made.append(kind["id"])
                    except PlacementError as e:
                        passed.append({"name": row["name"], "why": str(e)})

        if any(r["path"] not in have and not r["figure"] for r in wanted):
            one = len(wanted) == 1
            name = wanted[0]["name"] if one else f"{library.shelf(wanted[0]['folder'])}等 {len(wanted)} 个"
            change(f"从模型库加了家具「{name}」", add_all)
        else:
            add_all()
        return {"added": made, "passed": passed, **library_view()}

    @app.put("/api/kinds/own")
    def change_kind(body: dict) -> dict:
        kid = str(body.get("kind") or "")
        changes = {k: body[k] for k in ("name", "category", "scale", "mount", "wall_y") if k in body}
        change(f"改了「{house.all_kinds().get(kid, {}).get('name', '家具')}」", house.change_kind, kid, changes)
        return {"kind": house.all_kinds()[kid]}

    @app.put("/api/kinds/tags")
    def change_tags(body: dict) -> dict:
        """The tags a kind is shelved under in 布置 (lively.md, 55), written on the model page."""
        kid = str(body.get("kind") or "")
        name = house.all_kinds().get(kid, {}).get("name", "家具")
        change(f"改了「{name}」的标签", house.set_tags, kid, body.get("tags"))
        return {"kind": house.all_kinds()[kid], "tag_words": tag_words()}

    def tag_words() -> list[dict]:
        """Every tag in use, on furniture or on models in the folder, the most used first: offered as the owner
        writes one."""
        counts: Counter = Counter()
        for k in house.all_kinds().values():
            counts.update(k.get("tags") or [])
        for words in library.tags(db).values():
            counts.update(words)
        return [{"name": w, "n": n} for w, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]

    @app.put("/api/kinds/picture")
    def change_picture(body: dict) -> dict:
        """Where on a frame a picture hung in it is drawn (lively.md, 54); ``picture`` null: the middle again."""
        kid = str(body.get("kind") or "")
        name = house.all_kinds().get(kid, {}).get("name", "相框")
        change(f"调了「{name}」放图片的地方", house.set_picture, kid, body.get("picture"))
        return {"kind": house.all_kinds()[kid]}

    @app.delete("/api/kinds/own")
    def remove_kind(kind: str) -> dict:
        own = house.kinds.get(kind)
        change(f"删了自己的家具「{(own or {}).get('name', '家具')}」", house.remove_kind, kind)
        return {"removed": kind}

    @app.put("/api/kinds/uses")
    def change_uses(body: dict) -> dict:
        """Where people sit or lie on a kind, as placed on the model page."""
        kid = str(body.get("kind") or "")
        name = house.all_kinds().get(kid, {}).get("name", "家具")
        change(f"调了「{name}」上坐和躺的位置", house.set_uses, kid, list(body.get("uses") or []))
        return {"kind": house.all_kinds()[kid]}

    @app.put("/api/kinds/tools")
    def change_kind_tools(body: dict) -> dict:
        """The tools a kind carries (models.md, 5): ids of registered servers."""
        kid = str(body.get("kind") or "")
        ids = [str(i) for i in body.get("tools") or []]
        known = {s["id"] for s in tools.servers(db)}
        if any(i not in known for i in ids):
            raise HTTPException(400, "没有这个工具来源")
        name = house.all_kinds().get(kid, {}).get("name", "家具")
        change(f"改了「{name}」上的工具", house.set_kind_tools, kid, ids)
        return {"kind": house.all_kinds()[kid]}

    @app.post("/api/house/pieces")
    def add_piece(body: dict) -> dict:
        """A new piece: where it first fits in a room (``{"type", "room"}``), or at a place given (``at`` and
        ``turn``, or ``wall``, ``along`` and ``y``). Put in the storage room, it is there for whoever in the
        family wants it (storage.py)."""
        kind = house.all_kinds().get(str(body.get("type")))
        if kind is None:
            raise HTTPException(400, "没有这种家具")
        what = partial(redecorate.added_words, house)
        if not any(k in body for k in ("at", "wall")):
            return change(what, storage.by_owner, house, house.put, kind["id"], str(body.get("room") or ""))
        fields = {k: body[k] for k in ("type", "room", "at", "turn", "wall", "along", "y", "on") if k in body}
        return change(what, storage.by_owner, house, house.place, fields)

    @app.put("/api/house/pieces/{pid}")
    def change_piece(pid: str, body: dict) -> dict:
        name = named(pid)
        if "wall" in body or "at" in body or "room" in body or ("on" in body and "tool" not in body):
            before = dict(house.piece(pid))
            what = partial(redecorate.moved_words, house, before)
        elif "turn" in body:
            what = partial(redecorate.turned_words, house)
        elif "tool" in body:
            ids = {m["id"] for m in members.all_(db)}
            if any(u not in ids for u in body.get("users") or []):
                raise HTTPException(400, "家里没有这个人")
            server = tools.get(db, str(body["tool"]))
            label = f"「{server['name']}」" if server else "工具"
            what = (f"给{name}打开了{label}" if body.get("on") is True else f"关掉了{name}上的{label}"
                    if body.get("on") is False else f"改了谁能用{name}上的{label}")  # fmt: skip
        else:
            what = f"改了{name}"
        was = dict(house.piece(pid))
        piece = change(what, storage.by_owner, house, house.edit_piece, pid, body)
        moved = owner_moves.record(db, house, was, piece)  # out of someone's room: she is told what became of it
        if moved and piece.get("taken_from") and piece["taken_from"] != moved["from"]:
            piece["taken_from"] = moved["from"]  # dragged through another room on the way: where it started
            house.save()
        return piece

    @app.delete("/api/house/pieces/{pid}")
    def remove_piece(pid: str) -> dict:
        name = named(pid)
        was = dict(house.piece(pid))
        change(f"搬走了{house.room(house.piece(pid)['room'])['name']}的{name}", house.remove, pid)
        owner_moves.record(db, house, was, None)
        return {"removed": pid}

    @app.delete("/api/house/left/{thing_id}")
    def clear_left(thing_id: int) -> dict:
        """The owner takes away a small thing someone left lying about."""
        if belongings.clear(db, house, thing_id) is None:
            raise problem(404, "not_there", "这样东西已经不在那儿了")
        left = belongings.view(db, house)
        hub.publish({"type": "left", "left": left})
        return {"left": left}

    @app.post("/api/house/rooms")
    def add_room(body: dict) -> dict:
        kind = str(body.get("kind") or "room")
        name = str(body.get("name") or "").strip()
        if body.get("unnamed") and body.get("at") is not None:  # drawn on the ground, not named yet
            name = ""
        # Drawn as something from the start (a garden): the room and what it is for are one change, undone as one.
        purpose = str(body.get("purpose") or "")
        if purpose and (purpose not in PURPOSES or purpose == "bedroom" or kind == "hall"):
            raise HTTPException(400, "没有这种用途")

        def make() -> dict:
            room = house.add_room(name, body.get("size") or "small", body.get("at"), kind, int(body.get("level") or 0))
            if purpose:
                house.dress_room(room["id"], {"purpose": purpose})
            return house.room(room["id"])

        what = "加了一段走廊" if kind == "hall" else f"加了房间「{name}」" if name else "画了一间新房间"
        if purpose and not name:
            what = "画了一片花园" if purpose == "garden" else f"画了一间{PURPOSES[purpose][0]}"
        return change(what, make)

    @app.put("/api/house/rooms/{rid}")
    def change_room(rid: str, body: dict) -> dict:
        try:
            room = house.room(rid)
        except PlacementError as e:
            raise HTTPException(404, str(e)) from None

        def apply() -> dict:
            if "at" in body or "size" in body:
                house.reshape_room(rid, body.get("at"), body.get("size"))
            if "name" in body:
                house.rename_room(rid, body["name"])
            looks = {k: body[k] for k in ("palette", "floor", "walls", "purpose", "about", "windows") if k in body}
            if looks:
                house.dress_room(rid, looks)
            return house.room(rid)

        if "at" in body or "size" in body:
            what = f"挪了{room['name']}" if "size" not in body else f"改了{room['name']}的大小"
        elif "name" in body:
            what = f"把{room['name']}改名叫「{str(body['name']).strip()}」"
        elif "purpose" in body:  # what the room is for (lively.md, 31)
            word = PURPOSES.get(str(body["purpose"] or ""), ("",))[0]
            what = f"把{room['name']}定成了{word}" if word else f"不再说{room['name']}是做什么的"
        elif "about" in body:
            what = f"写了{room['name']}是做什么的"
        elif "windows" in body:  # lively.md, 59
            what = f"让{room['name']}的窗户照原样摆" if body["windows"] is None else f"改了{room['name']}的窗户"
        else:
            what = f"给{room['name']}换了样子"
        return change(what, apply)

    @app.delete("/api/house/rooms/{rid}")
    def remove_room(rid: str) -> dict:
        try:
            name = house.room(rid)["name"]
        except PlacementError as e:
            raise HTTPException(404, str(e)) from None
        change(f"拆了{name}", house.delete_room, rid)
        return {"removed": rid}

    @app.post("/api/house/doors")
    def add_door(body: dict) -> dict:
        outside = bool(body.get("outside"))

        def what(door: dict) -> str:  # a door to the outside is its own; the front door moves only when asked
            if door["id"] == floorplan.FRONT:
                return "把大门挪了地方"
            if not door.get("outside"):
                return "开了一扇门"
            sides = floorplan.door_sides(door, house.rooms)
            garden = sides and outdoors(house.room(sides[0]))
            return "给花园开了一扇栅栏门" if garden else "开了一扇通往屋外的门"

        return change(
            what,
            house.add_door,
            str(body.get("line")),
            body.get("at"),
            outside=outside,
            level=int(body.get("level") or 0),
            front=bool(body.get("front")),
        )

    @app.put("/api/house/doors/{did}")
    def change_door(did: str, body: dict) -> dict:
        """``{"front": true}``: this door to the outside is the front door now; the old one stays a door."""
        if not body.get("front"):
            raise HTTPException(400, "要说把这扇门改成什么")
        return change("换了大门", house.make_front, did)

    @app.delete("/api/house/doors/{did}")
    def remove_door(did: str) -> dict:
        change("封了一扇门", house.remove_door, did)
        return {"removed": did}

    @app.post("/api/house/floors")
    def add_floor(body: dict) -> dict:
        return change("加了一层楼", house.add_floor, str(body.get("name") or ""))

    @app.put("/api/house/floors/{level}")
    def rename_floor(level: int, body: dict) -> dict:
        return change(
            f"给楼层改名叫「{str(body.get('name') or '').strip()}」",
            house.rename_floor,
            level,
            str(body.get("name") or ""),
        )

    @app.delete("/api/house/floors/{level}")
    def remove_floor(level: int) -> dict:
        change("拆了最上面一层", house.delete_floor, level)
        return {"removed": level}

    @app.get("/api/house/history")
    def house_history() -> dict:
        """家里的变化: what was changed, latest first; the latest can be undone."""
        return {"changes": house.history()}

    @app.post("/api/house/undo")
    def undo() -> dict:
        what = house.undo()
        if what is None:
            raise HTTPException(400, "没有可以撤销的了")
        things.sync(db, house)
        hub.publish({"type": "house", "revision": house.revision})
        return {"undone": what}

    # Whole layouts (lively.md, 108): kept and put back, sent as a file and brought in, the first one again.
    def layouts_view() -> dict:
        return {"layouts": layouts.kept(db)}

    def layout_named(lid: str) -> dict:
        found = layouts.get(db, lid)
        if found is None:
            raise HTTPException(404, "没有这套布局")
        return found

    def with_models(doc: dict) -> dict:
        """A layout with only those of the owner's own kinds whose model this home has (the rest left out)."""
        doc = {**doc, "kinds": dict(doc.get("kinds") or {})}
        for kid, kind in list(doc["kinds"].items()):
            if kid not in house.kinds and not model_bytes(kind):
                del doc["kinds"][kid]
        return doc

    def model_bytes(kind: dict) -> bytes | None:
        model = kind.get("model") or {}
        if model.get("kit") == "glb" and re.fullmatch(r"[0-9a-f]{10}\.glb", str(model.get("file") or "")):
            path = kinds_dir / model["file"]
        elif model.get("kit") == "lib" and model.get("path"):
            path = library.file(data_dir, str(model["path"]), library.chosen(db, data_dir))
        else:
            return None
        return path.read_bytes() if path and path.is_file() else None

    def take(what: str, doc: dict, fresh_ids: bool = False) -> dict:
        try:
            came = change(what, house.take_layout, with_models(doc), members.all_(db), fresh_ids)
        except PlacementError as e:
            raise HTTPException(400, str(e)) from None
        things.sync(db, house)
        hub.publish({"type": "house", "revision": house.revision})
        return {"took": came, **layouts_view()}

    def layout_file(doc: dict, name: str) -> Response:
        from urllib.parse import quote

        data, left = layouts.pack(layouts.for_file(doc, members.all_(db)), name, model_bytes)
        file = f"{layouts.clean_name(name) or 'layout'}.zip"
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f"attachment; filename=\"layout.zip\"; filename*=UTF-8''{quote(file)}",
            "X-Left-Out": quote("、".join(left)),
        })  # fmt: skip

    async def layout_upload(request: Request) -> tuple[dict, dict[str, bytes]]:
        if int(request.headers.get("content-length") or 0) > layouts.FILE_MOST:
            raise HTTPException(413, f"布局文件太大了（最多 {layouts.FILE_MOST // 1024 // 1024} MB）")
        try:
            return layouts.unpack(await request.body())
        except layouts.BadLayout as e:
            raise HTTPException(400, str(e)) from None

    @app.get("/api/layouts")
    def read_layouts() -> dict:
        return layouts_view()

    @app.post("/api/layouts")
    def keep_layout(body: dict) -> dict:
        """The house as it stands, kept under a name."""
        try:
            kept = layouts.keep(db, str(body.get("name") or ""), house.layout())
        except layouts.BadLayout as e:
            raise HTTPException(400, str(e)) from None
        return {"kept": kept, **layouts_view()}

    @app.patch("/api/layouts/{lid}")
    def rename_layout(lid: str, body: dict) -> dict:
        try:
            layouts.rename(db, lid, str(body.get("name") or ""))
        except layouts.BadLayout as e:
            raise HTTPException(400, str(e)) from None
        return layouts_view()

    @app.delete("/api/layouts/{lid}")
    def remove_layout(lid: str) -> dict:
        try:
            layouts.remove(db, lid)
        except layouts.BadLayout as e:
            raise HTTPException(404, str(e)) from None
        return layouts_view()

    @app.post("/api/layouts/{lid}/take")
    def take_layout(lid: str) -> dict:
        """The house put in the shape of a kept layout: one change in 家里的变化, undone like any other."""
        found = layout_named(lid)
        return take(f"换上了布局「{found['name']}」", found["doc"], bool(found["doc"].get("from_file")))

    @app.post("/api/layout/first")
    def take_first_layout() -> dict:
        """Back to the house a new home starts with."""
        return take("换回了新家的默认布局", first_layout(members.all_(db)))

    @app.get("/api/layout/file")
    def current_layout_file() -> Response:
        return layout_file(house.layout(), "现在的布局")

    @app.get("/api/layouts/{lid}/file")
    def kept_layout_file(lid: str) -> Response:
        found = layout_named(lid)
        return layout_file(found["doc"], found["name"])

    @app.post("/api/layouts/look")
    async def look_at_layout(request: Request) -> dict:
        """What a layout file would bring, before anything is done with it."""
        doc, files = await layout_upload(request)
        shown = layouts.preview(doc, members.all_(db), house.all_kinds())
        shown["models_missing"] = sorted(
            k.get("name") or kid for kid, k in (doc.get("kinds") or {}).items()
            if kid not in house.kinds and k.get("model", {}).get("file") not in files
        )  # fmt: skip
        return shown

    @app.post("/api/layouts/bring")
    async def bring_layout(request: Request, then: str = "keep") -> dict:
        """A layout file brought in: its models put with the owner's own furniture, then the layout kept
        (``then=keep``) or the house put in its shape at once (``then=take``)."""
        doc, files = await layout_upload(request)
        kinds, renamed = {}, {}
        for kid, kind in (doc.get("kinds") or {}).items():
            if kid in house.kinds:
                kinds[kid] = house.kinds[kid]  # already here: this home's own
                continue
            file = str((kind.get("model") or {}).get("file") or "")
            if file not in files:
                continue  # its model did not come: the furniture of it is left out
            try:
                data = avatars.prepare_model(files[file])
            except avatars.BadModel as e:
                raise HTTPException(400, f"布局里的模型「{kind.get('name') or kid}」不对：{e}") from None
            if (kinds_dir / file).exists() and (kinds_dir / file).read_bytes() != data:
                file = f"{secrets.token_hex(5)}.glb"
            kinds_dir.mkdir(exist_ok=True)
            (kinds_dir / file).write_bytes(data)
            new = f"own/{file[:-4]}"
            kinds[new] = {**kind, "id": new, "model": {**kind["model"], "kit": "glb", "file": file}}
            renamed[kid] = new
        for piece in doc.get("pieces") or []:
            if isinstance(piece, dict):
                piece["type"] = renamed.get(piece.get("type"), piece.get("type"))
        name = doc.pop("name")
        body = {k: doc.get(k) for k in ("rooms", "doors", "floors", "pieces")} | {"kinds": kinds, "from_file": True}
        if then == "take":
            return take(f"换上了带进来的布局「{name}」", body, True)
        try:
            house._checked_layout(body)
            kept = layouts.keep(db, name, body)
        except (layouts.BadLayout, PlacementError) as e:
            raise HTTPException(400, str(e)) from None
        return {"kept": kept, **layouts_view()}

    # The actions the whole family shares: a library of batches (actions.md, 2).
    @app.get("/api/actions")
    def read_actions() -> dict:
        return avatars.library_view(data_dir)

    @app.post("/api/actions/look")
    async def look_at_actions(request: Request) -> dict:
        """What a .glb would bring, before it is added: its actions, and which would replace ones there."""
        try:
            return avatars.look(data_dir, await upload(request))
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/actions")
    async def add_actions(request: Request, name: str = "") -> dict:
        """A batch of actions: a .glb on a Mixamo skeleton (its body is left behind); one action is enough."""
        try:
            avatars.add_batch(data_dir, await upload(request), name.strip())
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return avatars.library_view(data_dir)

    @app.delete("/api/actions/{bid}")
    def remove_actions(bid: str) -> dict:
        try:
            avatars.remove_batch(data_dir, bid)
        except avatars.BadModel as e:
            raise HTTPException(404, str(e)) from None
        hub.publish(people_event())
        return avatars.library_view(data_dir)

    @app.put("/api/actions/uses")
    def change_action_use(body: dict) -> dict:
        """What one use plays (actions.md, 4 and 5): ``clips`` the actions, or ``null`` for what its name finds."""
        clips = body.get("clips")
        try:
            avatars.set_use(data_dir, str(body.get("use") or ""), None if clips is None else list(clips))
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return avatars.library_view(data_dir)

    @app.put("/api/actions/who")
    def change_action_who(body: dict) -> dict:
        """Who does one action: ``members`` the ids, or ``null`` for the whole family (avatars.set_who)."""
        given = body.get("members")
        if given is not None:
            known = {m["id"] for m in members.all_(db)}
            if not isinstance(given, list) or any(str(m) not in known for m in given):
                raise HTTPException(400, "家里没有这位")
        try:
            avatars.set_who(data_dir, str(body.get("clip") or ""), given)
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        hub.publish(people_event())
        return avatars.library_view(data_dir)

    @app.get("/api/actions/files/{file}")
    def get_actions_file(file: str) -> FileResponse:
        path = avatars.library_dir(data_dir) / file
        if not avatars.BATCH_FILE.match(file) or not path.is_file():
            raise HTTPException(404, "没有这一批动作")
        return FileResponse(path, media_type="model/gltf-binary")

    # How much the home may do on its own.
    @app.get("/api/budget")
    def read_budget() -> dict:
        """The run mode, the budgets, and today's spending against them."""
        return budget.status(db, present=present())

    @app.put("/api/budget")
    def change_budget(body: dict) -> dict:
        try:
            budget.change(db, body, {m["id"] for m in members.all_(db)})
        except budget.BadBudget as e:
            raise HTTPException(400, str(e)) from None
        return read_budget()

    # 杀戮尖塔 (n4g-spire.md, 3): how it is going, starting a session for someone, saving and pausing.
    playing: set[asyncio.Task] = set()

    def spire_view() -> dict:
        svc = spire.service(db)
        names = {m["id"]: m["name"] for m in members.all_(db)}
        return {
            "on": "spire" in plugins.enabled(db),
            "running": svc.running,
            "running_name": names.get(svc.running, ""),
            "latest": svc.latest,
            "receipts": [
                {**r, "name": names.get(r["member"], r["member"]), "summary": spire_game.summary(r)}
                for r in svc.receipts(limit=10)
            ],  # fmt: skip
            "idle": round(spire_game.idle_seconds()),
        }

    @app.get("/api/games/spire")
    def spire_status() -> dict:
        return spire_view()

    @app.post("/api/games/spire/start")
    async def spire_start(body: dict) -> dict:
        """The owner has someone play now: no waiting for the computer to be idle."""
        if "spire" not in plugins.enabled(db):
            raise HTTPException(400, "先在「扩展 → 插件」里打开杀戮尖塔")
        m = members.get(db, str(body.get("member") or ""))
        if m is None:
            raise HTTPException(404, "家里没有这个人")
        s = spire.settings(db)
        if m["id"] not in s["members"]:
            raise HTTPException(400, f"先在设置里允许{m['name']}玩")
        if not spire.installed(s["install_dir"]):
            raise HTTPException(400, "还没设好杀戮尖塔装在哪")
        if spire.service(db).running:
            raise HTTPException(400, "另一局游戏正在进行")
        task = asyncio.get_running_loop().create_task(doing.do(m, "spire", trigger="主人让她玩"))
        playing.add(task)
        task.add_done_callback(playing.discard)
        await asyncio.sleep(0.05)  # so the status shows her as playing
        return spire_view()

    @app.post("/api/games/spire/stop")
    def spire_stop() -> dict:
        spire.service(db).stop()
        return spire_view()

    # 扩展 → 引擎 (plug-points.md, 5): which way each swappable step is done.
    @app.get("/api/engines")
    def engines_view() -> dict:
        return {"kinds": engines.view(db)}

    @app.put("/api/engines")
    def engines_choose(body: dict) -> dict:
        try:
            engines.choose(db, str(body.get("kind") or ""), str(body.get("engine") or ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {"kinds": engines.view(db)}

    @app.post("/api/engines/replay")
    async def engines_replay(body: dict) -> dict:
        """Replay (plug-points.md, 6): what a recall engine would have had them remember, beside the home's."""
        try:
            return await replay.recall(db, str(body.get("engine") or ""), int(body.get("limit") or 50))
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None

    @app.put("/api/engines/replay/vote")
    def engines_replay_vote(body: dict) -> dict:
        try:
            return replay.vote(db, str(body.get("engine") or ""), int(body.get("message") or 0), str(body.get("pick")))
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/plugins/vectors/try")
    async def vectors_try() -> dict:
        try:
            return await vectors.try_out(db)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @app.post("/api/plugins/hindsight/try")
    async def hindsight_try() -> dict:
        plugin_settings("hindsight")
        try:
            return await hindsight.try_out(db)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    # 谁来处理 (hindsight/relay.py): Hindsight's service asks the home's chosen connection, with the relay's key.
    def relay_checked(request: Request) -> None:
        if not hindsight_relay.allowed(db, request.headers.get("authorization", "")):
            raise HTTPException(401, "转接口的 key 不对")
        if "hindsight" not in plugins.enabled(db):
            raise HTTPException(503, "Hindsight 插件没开")

    @app.get(RELAY + "v1/models")
    def hindsight_relay_models(request: Request) -> dict:
        relay_checked(request)
        return {"object": "list", "data": [{"id": hindsight_relay.MODEL, "object": "model", "owned_by": "nookling"}]}

    @app.post(RELAY + "v1/chat/completions")
    async def hindsight_relay_chat(request: Request) -> JSONResponse:
        relay_checked(request)
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "要 JSON") from None
        worker = hindsight.settings(db).get("worker")
        try:
            return JSONResponse(await hindsight_relay.complete(db, worker, body if isinstance(body, dict) else {}))
        except hindsight_relay.RelayError as e:
            return JSONResponse({"error": {"message": str(e), "type": "nookling_relay"}}, status_code=e.status)

    # 帮手 (plug-points.md, 4): the owner has someone ask the helper now; what helpers handed back, and their steps.
    @app.post("/api/helpers/start")
    async def helpers_start(body: dict) -> dict:
        if "helpers" not in plugins.enabled(db):
            raise HTTPException(400, "先在「扩展 → 插件」里打开帮手")
        m = members.get(db, str(body.get("member") or ""))
        if m is None:
            raise HTTPException(404, "家里没有这个人")
        if not helpers.can_ask(db, m["id"]):
            raise HTTPException(400, f"{m['name']}现在请不了帮手：要在设置里允许她、选好帮手用的连接，今天也还没用完")
        if m["id"] in doing.active:
            raise HTTPException(400, f"{m['name']}正在忙别的")
        topic = " ".join(str(body.get("topic") or "").split())[:300]
        task = asyncio.get_running_loop().create_task(
            doing.do(m, "helper", trigger="主人让她请帮手", details={"topic": topic} if topic else {})
        )
        playing.add(task)
        task.add_done_callback(playing.discard)
        return {"started": True}

    @app.get("/api/work/{path:path}")
    def work_file(path: str):
        try:
            found = helpers.work_file(db, path)
        except ValueError:
            raise HTTPException(404, "没有这个文件") from None
        if not found.is_file():
            raise HTTPException(404, "没有这个文件")
        kind = "application/json" if found.suffix == ".json" else "text/plain"
        return FileResponse(found, media_type=f"{kind}; charset=utf-8", headers={"Content-Disposition": "inline"})

    # 画画 (n4h-drawing.md, 3): the owner has someone draw one now, of her own idea.
    @app.post("/api/drawings/start")
    async def drawing_start(body: dict) -> dict:
        if "drawing" not in plugins.enabled(db):
            raise HTTPException(400, "先在「扩展 → 插件」里打开画画")
        m = members.get(db, str(body.get("member") or ""))
        if m is None:
            raise HTTPException(404, "家里没有这个人")
        topic = " ".join(str(body.get("topic") or "").split())[:200]
        if body.get("hand"):  # with the 画笔, by her own hand (lively.md, 129)
            if m["id"] not in drawing.painters(db):
                raise HTTPException(400, f"先在设置里允许{m['name']}拿画笔画画")
            if drawing.hand_left(db, m["id"]) <= 0:
                raise HTTPException(400, f"{m['name']}今天手绘画满了")
            if m["id"] in doing.active:
                raise HTTPException(400, f"{m['name']}正在忙别的")
            task = asyncio.get_running_loop().create_task(
                doing.do(m, "paint", trigger="主人让她拿画笔画一张", details={"topic": topic} if topic else {})
            )
            playing.add(task)
            task.add_done_callback(playing.discard)
            return {"started": True}
        if not drawing.can_draw(db, m["id"]):
            raise HTTPException(400, f"先在设置里允许{m['name']}画画，并且要有画笔")
        if drawing.left_today(db, m["id"]) <= 0:
            raise HTTPException(400, f"{m['name']}今天画满了")
        if m["id"] in doing.active:
            raise HTTPException(400, f"{m['name']}正在忙别的")
        task = asyncio.get_running_loop().create_task(
            doing.do(m, "draw", trigger="主人让她画一张", details={"topic": topic} if topic else {})
        )
        playing.add(task)
        task.add_done_callback(playing.discard)
        return {"started": True}

    # 画笔 (lively.md, 129): how one painted by hand was painted, stroke by stroke, to be shown again.
    @app.get("/api/drawings/strokes/{file}")
    def drawing_strokes(file: str) -> dict:
        found = drawing.hand.strokes_of(db.path.parent / "images", file)
        if found is None:
            raise HTTPException(404, "这张不是拿画笔画的")
        row = db.one("SELECT member, label FROM drawings WHERE file = ?", (file,))
        m = members.get(db, row["member"]) if row else None
        return {**found, "title": row["label"] if row else "", "name": m["name"] if m else ""}

    # 画画 (n4h-drawing.md, 4): a drawing into the sticker library, when the owner says so.
    @app.post("/api/drawings/sticker")
    def drawing_sticker(body: dict) -> dict:
        found = drawing.drawing_of(db, str(body.get("file") or ""))
        if found is None:
            raise HTTPException(404, "这不是家里画的画")
        try:
            sticker = drawing.make_sticker(db, found["id"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return {"sticker": sticker["id"], "label": sticker["label"]}

    # 动态 and the activity record.
    def feed_seen() -> int:
        row = db.one("SELECT value FROM home WHERE key = ?", (FEED_SEEN,))
        return int(row["value"]) if row else 0

    @app.get("/api/feed")
    def feed(before: int = 0, limit: int = 30) -> dict:
        """What the family did that is worth telling: notes, private chats, what they said, the budget running out."""
        shown = (*life.FEED, *sorted(plugins.activity_words()))  # with what plugins let them do
        marks = ",".join("?" * len(shown))
        rows = db.all(
            f"SELECT * FROM activities WHERE action IN ({marks}) AND status IN ('done', 'stopped') "
            "AND (? = 0 OR id < ?) ORDER BY id DESC LIMIT ?",
            (*shown, before, before, min(100, max(1, limit))),
        )
        return {
            "items": [{**doing.view(r), "image": drawing.picture_of(db, r["ref"])} for r in rows],
            "seen": feed_seen(),
        }

    @app.post("/api/feed/seen")
    def saw_feed(body: dict) -> dict:
        seen = max(feed_seen(), int(body.get("id") or 0))
        db.execute(
            "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (FEED_SEEN, str(seen)),
        )
        return {"seen": seen}

    @app.post("/api/feed/{aid}/saw")
    def owner_saw(aid: int) -> dict:
        """The owner saw this of hers and says so: she hears it the next time she stops to think (seen.py)."""
        row = seen.owner_saw(db, aid)
        if row is None:
            raise HTTPException(404, "没有这件事")
        return {"id": row["id"], "owner_saw": row["owner_saw"]}

    @app.get("/api/activities")
    def activities(limit: int = 100) -> dict:
        """Everything the family did on its own, including what didn't happen and why; latest first."""
        rows = db.all("SELECT * FROM activities ORDER BY id DESC LIMIT ?", (min(500, max(1, limit)),))
        return {"activities": [doing.view(r) for r in rows]}

    # 心愿: what members would like to have, or changed in the shared rooms. ``suggest``: the kind of furniture
    # her words most likely mean, for the owner to put in the storage room.
    def wishes_view() -> list[dict]:
        names = {m["id"]: m for m in members.all_(db)}
        rows = db.all("SELECT * FROM wishes ORDER BY status NOT IN ('open', 'granting'), id DESC LIMIT 30")
        return [
            {
                **w,
                "suggest": storage.guess(house, w["what"]) if w["status"] == "open" else "",
                "name": names[w["member"]]["name"] if w["member"] in names else "已离开的家人",
                "color": names[w["member"]]["color"] if w["member"] in names else "#8a7d72",
            }
            for w in rows
        ]

    def repairs_view() -> list[dict]:
        names = {m["id"]: m["name"] for m in members.all_(db)}
        rows = db.all("SELECT * FROM repairs ORDER BY status != 'open', id DESC LIMIT 100")
        return [{**r, "names": [names.get(w, "已离开的家人") for w in json.loads(r["who"])]} for r in rows]

    @app.get("/api/wishes")
    def list_wishes() -> dict:
        return {"wishes": wishes_view()}

    @app.get("/api/proposals")
    def list_proposals() -> dict:
        """商量: what the family is talking over about the shared rooms, and how each came out. Only to look at:
        it is between them."""
        return {"proposals": proposals.view(db, house)}

    @app.get("/api/repairs")
    def list_repairs() -> dict:
        repairs.sync(db)
        return {"repairs": repairs_view()}

    @app.post("/api/repairs/{rid}")
    def answer_repair(rid: int, body: dict) -> dict:
        """The owner's answer: fixed lets the tool try again, won't leaves it as it is. Everyone gets to know."""
        try:
            repairs.answer(db, rid, body.get("answer") == "fixed", str(body.get("note") or "").strip()[:200])
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        hub.publish({"type": "wishes"})
        return {"repairs": repairs_view()}

    @app.get("/api/happenings")
    def list_happenings() -> dict:
        """事件 (lively.md, 66): the home's happenings, each with its switch, whether it can happen here, what is
        going on now, and what has happened lately."""
        return happenings.view(db, house)

    def happened() -> dict:
        hub.publish({"type": "happenings"})
        return happenings.view(db, house)

    @app.post("/api/happenings")
    def add_happening(body: dict) -> dict:
        """The owner adds an event (lively.md, 73, 77): ``kind`` rain or snow (``minutes`` it falls; ``auto``: from
        now on it also comes by itself), or cat (``model``: one of the models kept ahead of time; ``look``;
        ``text``: the words it comes with). A cat is a new one each time: ``added`` says which."""
        said = {k: body.get(k) for k in ("minutes", "auto", "model", "look", "text")}
        before = set(happenings.store.cats(db))
        try:
            happenings.add(db, house, str(body.get("kind") or ""), **said)
        except KeyError:
            raise HTTPException(404, "没有这件事") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        added = next((cid for cid in happenings.store.cats(db) if cid not in before), None)
        return {**happened(), **({"added": added} if added else {})}

    # The cats' models and the cats' actions, kept ahead of time. These come before the routes by a happening's
    # id: "cats" and "cat-actions" are not happenings.
    @app.post("/api/happenings/cats")
    async def add_cat_model(request: Request, name: str = "", look: str = "") -> dict:
        """A .glb of a cat (the request body), best with its actions inside, into the library."""
        raw = await upload(request)
        try:
            made = happenings.catmodels.add(db, data_dir, raw, name, look)
        except (avatars.BadModel, happenings.catmodels.BadCat) as e:
            raise HTTPException(400, str(e)) from None
        return {**happened(), "added": made["id"]}

    @app.patch("/api/happenings/cats/{model_id}")
    def change_cat_model(model_id: str, body: dict) -> dict:
        """What the page calls this one (``name``), and the line of how it looks (``look``)."""
        try:
            happenings.catmodels.change(db, model_id, {k: body[k] for k in ("name", "look") if k in body})
        except happenings.catmodels.BadCat as e:
            raise HTTPException(404, str(e)) from None
        return happened()

    @app.delete("/api/happenings/cats/{model_id}")
    def remove_cat_model(model_id: str) -> dict:
        in_use = any(happenings.state(db, cid).get("model") == model_id for cid in happenings.store.cats(db))
        try:
            happenings.catmodels.remove(db, data_dir, model_id, in_use)
        except happenings.catmodels.BadCat as e:
            raise HTTPException(400 if in_use else 404, str(e)) from None
        return happened()

    @app.get("/api/happenings/cats/{model_id}/file")
    def cat_model_file(model_id: str) -> FileResponse:
        path = happenings.catmodels.path(data_dir, model_id)
        if happenings.catmodels.get(db, model_id) is None or not path.is_file():
            raise HTTPException(404, "没有这只猫的模型")
        return FileResponse(
            path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=31536000, immutable"}
        )

    @app.post("/api/happenings/cat-actions")
    async def add_cat_actions(request: Request, name: str = "") -> dict:
        """A .glb of a cat's actions (the request body), shared by every cat model whose bones match."""
        raw = await upload(request)
        try:
            made = happenings.catmodels.add_actions(db, data_dir, raw, name)
        except avatars.BadModel as e:
            raise HTTPException(400, str(e)) from None
        return {**happened(), "added": made["id"]}

    @app.delete("/api/happenings/cat-actions/{batch_id}")
    def remove_cat_actions(batch_id: str) -> dict:
        try:
            happenings.catmodels.remove_actions(db, data_dir, batch_id)
        except happenings.catmodels.BadCat as e:
            raise HTTPException(404, str(e)) from None
        return happened()

    @app.get("/api/happenings/cat-actions/{batch_id}/file")
    def cat_actions_file(batch_id: str) -> FileResponse:
        path = happenings.catmodels.actions_path(data_dir, batch_id)
        if not any(b["id"] == batch_id for b in happenings.catmodels.actions(db)) or not path.is_file():
            raise HTTPException(404, "没有这批动作")
        return FileResponse(
            path, media_type="model/gltf-binary", headers={"Cache-Control": "private, max-age=31536000, immutable"}
        )

    # One cat's own (by its id: "cat", "cat-…"): its model, the line of how it looks, living here or not, and
    # sending it away for good.
    def a_cat(cid: str) -> str:
        if not happenings.store.is_cat(cid) or cid not in happenings.store.cats(db):
            raise HTTPException(404, "没有这只猫")
        return cid

    @app.post("/api/happenings/{cid}/model")
    def give_cat_model(cid: str, body: dict) -> dict:
        """``model``: one of the library's (how it looks follows it), or nothing: it is in words only."""
        try:
            happenings.cat.take_model(db, body.get("model") or None, a_cat(cid))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return happened()

    @app.post("/api/happenings/{cid}/look")
    def set_cat_look(cid: str, body: dict) -> dict:
        try:
            happenings.cat.set_look(db, body.get("look"), a_cat(cid))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return happened()

    @app.post("/api/happenings/{cid}/lives")
    def cat_lives(cid: str, body: dict) -> dict:
        """The owner lets it live in the home (``on``), or has it be a stray again."""
        if happenings.store.is_cat(cid) and not happenings.store.cats(db):
            raise HTTPException(400, "家里还没有猫")
        try:
            happenings.lives(db, house, bool(body.get("on")), cid=a_cat(cid))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        hub.publish({"type": "house", "revision": house.revision})  # its bowl and its bed may have been put in
        return happened()

    @app.delete("/api/happenings/{cid}")
    def dismiss_cat(cid: str) -> dict:
        """It does not come any more, and the home keeps nothing of it."""
        happenings.dismiss(db, house, cid=a_cat(cid))
        return happened()

    @app.post("/api/happenings/{hid}")
    def switch_happening(hid: str, body: dict) -> dict:
        """The owner's switch: a kind of weather comes by itself or not. Switched off while it falls, it stops."""
        try:
            happenings.switch(db, hid, bool(body.get("on")), house)
        except KeyError:
            raise HTTPException(404, "没有这件事") from None
        return happened()

    @app.post("/api/happenings/{hid}/now")
    def happen_now(hid: str) -> dict:
        """The owner lets one happen now: no model is asked, the family finds out as they would have."""
        try:
            happenings.start(db, house, hid)
        except KeyError:
            raise HTTPException(404, "没有这件事") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return happened()

    @app.post("/api/happenings/{hid}/stop")
    def stop_happening(hid: str) -> dict:
        """What is going on now ends; whether it comes by itself is left as it was."""
        try:
            happenings.stop(db, house, hid)
        except KeyError:
            raise HTTPException(404, "没有这件事") from None
        return happened()

    @app.post("/api/wishes/{wid}")
    async def answer_wish(wid: int, body: dict) -> dict:
        """The owner's answer: yes (she says how, and it is done), no, or ``stock`` with a ``kind``: one of that
        kind goes into the storage room for her, and she carries it to where she wants it herself. A note goes
        to her either way."""
        wish = db.one("SELECT * FROM wishes WHERE id = ?", (wid,))
        if wish is None or wish["status"] != "open":
            raise HTTPException(400, "这条心愿已经回过了")
        note = str(body.get("note") or "").strip()[:200]
        if body.get("answer") == "book":  # she asked for something to read: a book of the folder is hers to open
            book = next((b for b in volumes.scan(db) if b["id"] == str(body.get("book") or "")), None)
            if book is None:
                raise HTTPException(400, "先选一本书；书要先放进书的文件夹")
            db.execute(
                "UPDATE wishes SET status = 'done', note = ?, answered = ?, result = ?, told = 0 WHERE id = ?",
                (note, time.time(), f"《{book['title']}》放到书架上了，想读就选 book", wid),
            )
            hub.publish({"type": "wishes"})
            return {"wishes": wishes_view()}
        if body.get("answer") == "stock":
            kind = house.all_kinds().get(str(body.get("kind") or ""))
            if kind is None:
                raise HTTPException(400, "先选一样要放进储物间的东西")
            asker = members.get(db, wish["member"])
            whose = f"，给{asker['name']}的" if asker else ""
            store = storage.room(house)
            change(
                f"把{kind['name']}放进了{store['name'] if store else '储物间'}{whose}",
                storage.stock,
                house,
                kind["id"],
                wish["member"],
                wid,
            )
            db.execute(
                "UPDATE wishes SET status = 'stocked', note = ?, answered = ?, result = ? WHERE id = ?",
                (note, time.time(), f"{kind['name']}放进{store['name']}了", wid),
            )
            hub.publish({"type": "wishes"})
            return {"wishes": wishes_view()}
        yes = body.get("answer") == "yes"
        db.execute(
            "UPDATE wishes SET status = ?, note = ?, answered = ? WHERE id = ?",
            ("granting" if yes else "declined", note, time.time(), wid),
        )
        if yes:
            task = asyncio.get_running_loop().create_task(doing.grant(wid))
            scheduler.tasks.add(task)
            task.add_done_callback(scheduler.tasks.discard)
        hub.publish({"type": "wishes"})
        return {"wishes": wishes_view()}

    # 记忆: what the family remembers; the owner looks, corrects, adds, exports.
    def memory_view(rows: list[dict]) -> list[dict]:
        names = {m["id"]: m for m in members.all_(db)}
        # Merged ones: what they became; merging ones: how many they took in.
        into = {
            r["id"]: r["text"]
            for r in db.all(
                "SELECT id, text FROM memories "
                "WHERE id IN (SELECT replaced_by FROM memories WHERE replaced_by IS NOT NULL)"
            )
        }
        took = {
            r["replaced_by"]: r["n"]
            for r in db.all(
                "SELECT replaced_by, count(*) AS n FROM memories WHERE replaced_by IS NOT NULL GROUP BY replaced_by"
            )
        }
        return [
            {
                **m,
                "name": names[m["member"]]["name"]
                if m["member"] in names
                else (
                    "已离开的家人"
                    if m["member"]
                    else "你的喜好"
                    if m["stance"]
                    else "你写的"
                    if m["source"] == "owner"
                    else "整理出来的"
                ),
                "color": names[m["member"]]["color"] if m["member"] in names else "#8a7d72",
                "source_words": memory.source_words(m),
                "merged_into": into.get(m["replaced_by"], "") if m["replaced_by"] else "",
                "took_in": took.get(m["id"], 0),
            }
            for m in rows
        ]

    @app.get("/api/memories")
    def list_memories(
        member: str = "",
        layer: str = "",
        scope: str = "",
        status: str = "active",
        felt: bool = False,
        faded: bool = False,
    ) -> dict:
        chosen = {"member": member or None, "layer": layer, "scope": scope, "status": status}
        return {
            "memories": memory_view(memory.listing(db, **chosen, felt=felt, faded=faded)),
            "marked": memory.marked(db, **chosen),  # how many carry a feeling / have faded, of all that was chosen
        }

    @app.post("/api/memories")
    def add_memory(body: dict) -> dict:
        """The owner writes something down for one member (hers alone) or for the whole family."""
        who = str(body.get("member") or "")
        if who and members.get(db, who) is None:
            raise HTTPException(400, "没有这位家人")
        layer = str(body.get("layer") or "knowledge")
        try:
            row = memory.add(
                db,
                who,
                layer,
                str(body.get("text") or ""),
                scope="private" if who else "family",
                source="owner",
                about="owner" if layer == "knowledge" else "",
                importance=3 if body.get("pinned") else 2,
                pinned=bool(body.get("pinned")),
            )
        except memory.BadMemory as e:
            raise HTTPException(400, str(e)) from None
        return memory_view([row])[0]

    @app.put("/api/memories/{mid}")
    def change_memory(mid: int, body: dict) -> dict:
        try:
            return memory_view([memory.change(db, mid, body)])[0]
        except (memory.BadMemory, ValueError) as e:
            raise HTTPException(400, str(e)) from None

    @app.delete("/api/memories/{mid}")
    def remove_memory(mid: int) -> dict:
        memory.remove(db, mid)
        return {"removed": mid}

    @app.get("/api/memories/export")
    def export_memories() -> JSONResponse:
        day = homeclock.at(db, time.time()).strftime("%Y-%m-%d")
        return JSONResponse(
            memory.export(db),
            headers={"Content-Disposition": f'attachment; filename="nookling-memories-{day}.json"'},
        )

    def tidy_view() -> dict:
        conn = tidy.runs_on(db)
        return {
            **tidy.settings(db),
            "uses": {"name": conn["name"], "model": conn["model"]} if conn else None,
            "connections": [{"id": c["id"], "name": c["name"], "model": c["model"]} for c in connections.all_(db)],
            "last": tidy.state(db)["last"],
        }

    @app.get("/api/tidy")
    def read_tidy() -> dict:
        return tidy_view()

    @app.put("/api/tidy")
    def change_tidy(body: dict) -> dict:
        try:
            tidy.change(db, body)
        except (tidy.BadTidy, ValueError) as e:
            raise HTTPException(400, str(e)) from None
        return tidy_view()

    @app.post("/api/tidy/now")
    async def tidy_now() -> dict:
        """The owner's 现在整理: whatever is waiting, without waiting for the chat to go quiet."""
        await tidier.step(now_please=True)
        return tidy_view()

    @app.get("/api/notes/{nid}/cover")
    def note_cover(nid: int) -> dict:
        """Enough to ask before opening it."""
        row = db.one("SELECT id, title, owner_read FROM notes WHERE id = ?", (nid,))
        if row is None:
            raise HTTPException(404, "没有这篇笔记")
        return {"id": row["id"], "title": row["title"], "read": bool(row["owner_read"])}

    # 设置 → 环境 (lively.md, 111): what this computer has of what some parts of the home need.
    envcheck.apply_speech(db, data_dir)

    @app.get("/api/environment")
    def read_environment() -> dict:
        links = {"speech_link": envcheck.SPEECH_LINK, "vad_link": envcheck.VAD_LINK}
        return {"checks": envcheck.checks(db, data_dir), **links}

    @app.put("/api/environment/speech")
    def keep_speech_folder(body: dict) -> dict:
        try:
            envcheck.keep_speech(db, data_dir, str(body.get("folder") or ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return read_environment()

    @app.get("/api/letter")
    def read_letter() -> dict:
        return {"letter": owner.letter(db)}

    @app.put("/api/letter")
    def write_letter(body: dict) -> dict:
        """What the owner says to the family, in their own words: with them whenever they think or talk."""
        owner.set_letter(db, str(body.get("letter") or ""))
        return read_letter()

    @app.post("/api/notes/{nid}/open")
    def open_note(nid: int) -> dict:
        """The only way to a note's text from the page: everyone gets to know she has read it."""
        row = notes.opened(db, nid)
        if row is None:
            raise HTTPException(404, "没有这篇笔记")
        return doing.view(row)

    @app.get("/api/pieces/{pid}/notes")
    def piece_notes(pid: str) -> dict:
        """What was written at this piece, as titles. ``writes`` False: it is not for writing at."""
        piece = next((p for p in house.pieces if p["id"] == pid), None)
        kinds = house.all_kinds()
        if piece is None or "write" not in kinds.get(piece["type"], {}).get("interactions", []):
            return {"writes": False}
        family = {m["id"]: m for m in members.all_(db)}
        rows = notes.on_piece(db, house, piece)
        room = house.room(piece["room"])
        return {
            "writes": True,
            "name": kinds[piece["type"]].get("name", ""),
            "room": room.get("name", ""),
            "owner": family.get(room.get("owner"), {}).get("name", ""),  # a bedroom's: the book is hers
            "notes": [
                {
                    "id": r["id"],
                    "when": homeclock.world_at(db, r["at"]).strftime("%Y-%m-%dT%H:%M"),
                    "title": r["title"],
                    "read": bool(r["owner_read"]),
                    "name": family.get(r["member"], {}).get("name", "已离开的家人"),
                    "color": family.get(r["member"], {}).get("color", ""),
                }
                for r in rows
            ],
        }

    @app.get("/api/talks/{tid}")
    def read_talk(tid: int) -> dict:
        row = db.one("SELECT * FROM talks WHERE id = ?", (tid,))
        if row is None:
            raise HTTPException(404, "没有这段私聊")
        names = {m["id"]: m for m in members.all_(db)}
        gone = {"name": "已离开的家人", "color": "#8a7d72"}
        table = {"name": "桌上", "color": "#8a7d72"}  # the home at the table, keeping a game's score (lively.md, 96)
        lines = [
            {
                **x,
                "name": names.get(x["member"], gone if x["member"] else table)["name"],
                "color": names[x["member"]]["color"] if x["member"] in names else "#8a7d72",
            }
            for x in json.loads(row["messages"])
        ]
        return {**row, "members": json.loads(row["members"]), "messages": lines}

    # The reading list: feeds the owner adds; the family reads from them.
    @app.get("/api/reading")
    def read_list() -> dict:
        items = db.all(
            "SELECT i.id, i.title, i.url, i.published, f.title AS feed_title FROM items i "
            "JOIN feeds f ON f.id = i.feed ORDER BY i.published DESC LIMIT 15"
        )
        return {"feeds": reading.feeds(db), "items": items}

    @app.post("/api/reading")
    async def add_feed(body: dict) -> dict:
        try:
            await reading.add(db, str(body.get("url") or ""))
        except reading.Unreadable as e:
            raise HTTPException(400, str(e)) from None
        return read_list()

    @app.delete("/api/reading/{fid}")
    def remove_feed(fid: int) -> dict:
        reading.remove(db, fid)
        return read_list()

    @app.post("/api/reading/refresh")
    async def refresh_feeds() -> dict:
        new = await reading.refresh_all(db)
        return {**read_list(), "new": new}

    @app.get("/api/ledger")
    def spending() -> dict:
        return ledger.summary(db)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/house", include_in_schema=False)
    def old_house_page() -> RedirectResponse:
        return RedirectResponse("/")  # the house is the home page now

    @app.websocket("/api/ws")
    async def live(socket: WebSocket) -> None:
        """Everything that changes, as it happens: first the whole picture, then each change."""
        if not owner.session_ok(db, socket.cookies.get(cookie)):
            await socket.close(code=4401)
            return
        await socket.accept()
        pet = socket.query_params.get("pet") == "1"  # the small one on the desktop, open all day (lively.md, 117)
        if not pet:
            door.open_up(db)  # a signed-in page: the owner is home
        queue = hub.join(watching=not pet)

        async def listen() -> None:  # the page says nothing; this only notices when it has gone
            while True:
                await socket.receive_text()

        listening = asyncio.ensure_future(listen())
        try:
            await socket.send_json(
                {
                    **people_event(),
                    "type": "hello",
                    "clock": homeclock.view(db),
                    "chat": chat_view(),
                    "revision": house.revision,
                    "budget": budget.status(db, present=True),
                    "feed": feed(limit=30),
                    "wishes": db.one("SELECT count(*) AS n FROM wishes WHERE status = 'open'")["n"],
                    "repairs": repairs.waiting(db),
                }
            )
            while True:
                getting = asyncio.ensure_future(queue.get())
                done, _ = await asyncio.wait([getting, listening], return_when=asyncio.FIRST_COMPLETED)
                if listening in done:
                    getting.cancel()
                    break
                await socket.send_json(getting.result())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            listening.cancel()
            hub.leave(queue)

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app

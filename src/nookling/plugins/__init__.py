"""Plugins (n4-takeover.md, 1): what the core does not know about, each in its own subpackage here, off until
the owner turns it on in 扩展 → 插件. Plugins others wrote come in the same way (outside.py), loaded only once
the owner has turned one on, knowing it is someone else's code.

A plugin is a module with a ``PLUGIN``. It can bring

    kinds     kinds of model connection (the CLI subscriptions), beside the built-in OpenAI-compatible and Claude
    bridge    the family chat in another app too (Telegram): started while the plugin is on, told of everything
              said and done in the chat, and able to speak in it for the owner
    settings  its own part of 设置 (``view(db)``, ``change(db, body)``)
    chat      a say in the family chat: something to add to what a member reads before she answers
              (``prompt(db, member)``), and a look at her answer (``reply(db, member, text)`` -> the text, and
              more messages to post after it, each {"text", "image"}: a sticker; or something she took on
              that an activity does, {"do": word, "details", "notice"}: a drawing); and, if it has one, what a
              picture it put in the chat shows (``picture(db, file)`` -> words for those who can't see it)
    activities  things a member can choose to do on her own (n4g-spire.md, 1): a line in her "what would you
              like to do now" when she can do it, and how it is done (playing a game, drawing)
    turn      what she does with a plain turn instead of deciding (``turn(db, member, now)`` -> {"word", "trigger",
              "details"}: one of its activities, or None to let her decide)
    engines   another way to do one step the home does its own way (plug-points.md, 5): recalling, drawing,
              reading a page, looking at a picture; the owner picks which in 扩展 → 引擎 (engines.py)
    things    kinds of things that change by themselves on a kind of furniture (living-things.md, 2): a plant
              in its pot grows when it is watered; worked out by time (things.py), no model

and, as later steps need them, additions to the chat (stickers), activities (a game, drawing) and tools. What it
brings counts only while it is on. How to write one: docs/plugins.md.
"""

from __future__ import annotations

import importlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Protocol

from ..db import Database
from . import outside
from .outside import PluginError

KEY = "plugins"  # in the home table: {name: true} for the plugins that are on
BUILT_IN = (
    "cli", "telegram", "stickers", "spire", "drawing", "vectors", "helpers", "plants", "notebook", "hindsight",
    "frames", "books", "hearth", "happenings", "games",
)  # fmt: skip


@dataclass(frozen=True)
class Kind:
    """A kind of model connection a plugin adds."""

    label: str
    adapter: object  # complete(conn, system, messages, max_tokens, *, db, member) -> Answer; list_models(conn)
    hint: str = ""  # shown under the form: what it needs
    model_hint: str = ""  # an example model, or how to leave it to the program's own default
    command: bool = False  # it runs a program on this computer: asks for the program, not an address or key
    options: Any = None  # its own settings: options(given) -> what to keep (ValueError: what is wrong)
    form: tuple = ()  # how the page asks for them: {"key", "label", "hint", "type": "lines", "choices"}
    risky: bool = False  # its program's own tools can't be made sure to be off: the owner confirms, and it shows
    subscription: bool = False  # paid for by a subscription the owner signed in to, not per token: not charged


@dataclass
class Home:
    """What a plugin's bridge gets to work with."""

    db: Database
    chat: Any  # the family chat (conversation.Conversation)
    house: Any
    data_dir: Path
    tell: Callable[[dict], None]  # pages that are open


class Bridge(Protocol):
    async def run(self) -> None: ...  # until cancelled

    def heard(self, event: dict) -> None: ...  # a chat event: message, thinking, notice

    def changed(self) -> None: ...  # its settings changed

    def status(self) -> dict: ...


@dataclass(frozen=True)
class Activity:
    """Something a member can choose to do in her own time, brought by a plugin (life.py does the rest: the
    record, the 动态, what it cost)."""

    label: str  # how the 动态 says it ("玩《杀戮尖塔》")
    line: Callable[[Database, dict], str | None]  # her menu line, or None while she can't do it now
    run: Callable[..., Any]  # async run(life, member, decision) -> (summary, ref); raise ValueError: why not
    records: str = ""  # kept and shown as this action of the home's own, when that is what it is ("note")


@dataclass(frozen=True)
class Act:
    """Something the owner can do to a thing from the page (浇水): only the state changes, no model."""

    label: str
    can: Callable[[dict, float], str | None]  # (state, now) -> None if it can be done now, else why not
    do: Callable[[dict, float], dict]  # (state, now) -> the state after


@dataclass(frozen=True)
class Thing:
    """A kind of thing that changes by itself, on a kind of furniture (living-things.md, 2): a plant in its pot.
    Every function is rules only, no model; ``now`` is passed in, so the same times give the same answer."""

    label: str  # "盆栽"
    on: tuple[str, ...]  # the categories of furniture it lives on ("plant",)
    start: Callable[[], dict]  # the state on a piece that has just come into the house
    grow: Callable[[dict, float, float], dict]  # (state, since, now) -> the state now
    say: Callable[[dict, float], str]  # (state, now) -> in words, for her and the owner
    look: Callable[[dict, float], dict]  # (state, now) -> for the page: {"icon", "scale"} (no icon: nothing shown)
    acts: dict[str, Act] = field(default_factory=dict)  # what the owner can do to it, by word


@dataclass(frozen=True)
class Engine:
    """Another way to do one step of the home's (plug-points.md, 5). ``run`` by kind:

    recall  [async] run(db, member_id, about, memories) -> the ids of those to remember now, most fitting first
    brush   async run(db, prompt, *, member, by_owner) -> the picture (a Path)
    read    async run(url) -> {"url", "title", "text", "read"}
    look    async run(db, image, prompt, *, member) -> what is in the picture
    """

    kind: str  # recall, brush, read, look
    label: str
    about: str
    run: Callable[..., Any]
    where: Any = "本机"  # where what it is given goes: "本机", or "会上传到 …"; or where(db) -> that
    # Stateful memory providers build/update their own derived store from the authorized snapshot.
    # sync and run receive namespace='live' or 'replay'; both run under the same per-member lock.
    sync: Callable[..., Any] | None = None
    status: Callable[[Database], dict] | None = None


@dataclass(frozen=True)
class Plugin:
    name: str
    title: str
    about: str
    tagline: str = ""  # one short line for its card (pages.md, 5); none: the first sentence of ``about``
    i18n: dict[str, dict[str, str]] = field(default_factory=dict)  # {"en": {"title", "about", "tagline"}}
    kinds: dict[str, Kind] = field(default_factory=dict)
    bridge: Callable[[Home], Bridge] | None = None
    settings: Any = None  # view(db) -> dict, change(db, body) -> dict (ValueError: what is wrong)
    chat: Any = None  # prompt(db, member) -> str; reply(db, member, text) -> (text, [{"text", "image"}])
    activities: dict[str, Activity] = field(default_factory=dict)  # by the word she chooses it with
    engines: dict[str, Engine] = field(default_factory=dict)  # by an id of its own, unique among plugins
    things: dict[str, Thing] = field(default_factory=dict)  # kinds of things that change by themselves, by id
    turn: Any = None  # turn(db, member, now) -> {"word", "trigger", "details"}, instead of deciding; or None


_outside: dict[str, Plugin] = {}  # plugins others wrote, imported (turned on)
_trouble: dict[str, str] = {}  # name -> why it could not be loaded


@cache
def built_in() -> dict[str, Plugin]:
    """Every plugin that comes with Nookling, on or not."""
    return {name: importlib.import_module(f"{__name__}.{name}").PLUGIN for name in BUILT_IN}


def available() -> dict[str, Plugin]:
    """The plugins that can work: those that come with Nookling, and those others wrote that are loaded."""
    return {**built_in(), **_outside}


def _saved(db: Database) -> dict[str, bool]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    return json.loads(row["value"]) if row else {}


def enabled(db: Database) -> set[str]:
    return {name for name, on in _saved(db).items() if on and name in available()}


def _load(db: Database, name: str) -> Plugin:
    try:
        plugin = outside.load(db.path.parent, name, BUILT_IN)
    except PluginError as e:
        _trouble[name] = str(e)
        raise
    _trouble.pop(name, None)
    _outside[name] = plugin
    return plugin


def load_outside(db: Database) -> None:
    """At the start: load the plugins others wrote that the owner had turned on (one that fails stays off,
    and says why)."""
    for name, on in _saved(db).items():
        if on and name not in built_in() and name not in _outside:
            try:
                _load(db, name)
            except PluginError:
                logging.getLogger(__name__).warning("plugin %s could not be loaded: %s", name, _trouble.get(name))


def switch(db: Database, name: str, on: bool, trusted: bool = False) -> None:
    """Turn a plugin on or off. One others wrote is loaded when it is turned on, and only when the owner has
    said they trust it (``trusted``)."""
    if name not in built_in():
        if name not in outside.found(db.path.parent, BUILT_IN) and name not in _outside:
            raise KeyError(name)
        if on and name not in _outside:
            if not trusted:
                raise PluginError("这是别人写的插件：确认信得过才能开")
            _load(db, name)
    now = {n: True for n in enabled(db)}
    now[name] = bool(on)
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps({n: v for n, v in now.items() if v})),
    )


def kind(name: str) -> tuple[Plugin, Kind] | None:
    """The plugin a connection kind comes from, whether it is on or not."""
    for plugin in available().values():
        if name in plugin.kinds:
            return plugin, plugin.kinds[name]
    return None


def kinds(db: Database) -> dict[str, Kind]:
    """The connection kinds the plugins that are on add."""
    on = enabled(db)
    return {k: v for p in available().values() if p.name in on for k, v in p.kinds.items()}


def activities(db: Database) -> dict[str, Activity]:
    """The activities the plugins that are on bring."""
    on = enabled(db)
    return {k: a for p in available().values() if p.name in on for k, a in p.activities.items()}


def turn(db: Database, member: dict, now: float) -> dict | None:
    """What a plugin that is on has her do with a plain turn, instead of deciding; None: she decides."""
    on = enabled(db)
    for p in available().values():
        if p.name in on and p.turn is not None:
            try:
                got = p.turn(db, member, now)
            except Exception:  # noqa: BLE001 - a plugin's trouble must never stop her turn
                logging.getLogger(__name__).exception("plugin %s failed to say what she does now", p.name)
                continue
            if got:
                return got
    return None


def engines(db: Database) -> dict[str, tuple[Plugin, Engine]]:
    """The engines the plugins that are on bring, by id."""
    on = enabled(db)
    return {eid: (p, e) for p in available().values() if p.name in on for eid, e in p.engines.items()}


def things(db: Database) -> dict[str, Thing]:
    """The kinds of things that change by themselves the plugins that are on bring, by id."""
    on = enabled(db)
    return {k: t for p in available().values() if p.name in on for k, t in p.things.items()}


def activity_words() -> set[str]:
    """Every plugin activity's word, on or not (what she did before still shows in the 动态)."""
    return {k for p in available().values() for k in p.activities}


def chat_prompt(db: Database, member: dict) -> str:
    """What the plugins that are on add to what she reads before answering in the chat."""
    on = enabled(db)
    parts = []
    for p in available().values():
        if p.chat is not None and p.name in on:
            try:
                parts.append(p.chat.prompt(db, member))
            except Exception:  # noqa: BLE001 - one plugin's trouble must never stop the chat
                logging.getLogger(__name__).exception("plugin %s failed to add to the chat", p.name)
    return "\n\n".join(x for x in parts if x)


def chat_reply(db: Database, member: dict, text: str) -> tuple[str, list[dict]]:
    """Her answer after the plugins that are on have had a look: the text, and messages to post after it."""
    extra: list[dict] = []
    on = enabled(db)
    for p in available().values():
        if p.chat is not None and p.name in on:
            try:
                text, more = p.chat.reply(db, member, text)
            except Exception:  # noqa: BLE001 - one plugin's trouble must never stop the chat
                logging.getLogger(__name__).exception("plugin %s failed to look at an answer", p.name)
                continue
            extra += more
    return text, extra


def chat_picture(db: Database, file: str) -> str:
    """What a picture in the chat shows, in words, from the plugin it came from ('' if none says)."""
    on = enabled(db)
    for p in available().values():
        if p.name in on and p.chat is not None and hasattr(p.chat, "picture"):
            try:
                said = p.chat.picture(db, file)
            except Exception:  # noqa: BLE001 - one plugin's trouble must never stop the chat
                logging.getLogger(__name__).exception("plugin %s failed to say what a picture shows", p.name)
                continue
            if said:
                return said
    return ""


def view(db: Database) -> list[dict]:
    """For 扩展 → 插件: those that come with Nookling, then those others wrote that are here (loaded or not)."""
    on = enabled(db)
    shown = [
        {
            "name": p.name,
            "title": p.title,
            "about": p.about,
            "tagline": p.tagline or first_sentence(p.about),
            "i18n": p.i18n,
            "on": p.name in on,
            "kinds": [k.label for k in p.kinds.values()],
            "brings": brings(p),
            "settings": p.settings is not None,
            "outside": p.name not in built_in(),
            "source": "" if p.name in built_in() else outside_source(db, p.name),
            "trouble": "",
        }
        for p in available().values()
    ]
    for name, info in outside.found(db.path.parent, BUILT_IN).items():
        if name not in _outside:
            shown.append({"name": name, "title": info["title"], "about": info["about"],
                          "tagline": info.get("tagline") or first_sentence(info["about"]), "i18n": info.get("i18n", {}),
                          "on": False, "kinds": [], "brings": [], "settings": False, "outside": True,
                          "source": info["source"], "trouble": _trouble.get(name, "")})  # fmt: skip
    return shown


def first_sentence(text: str) -> str:
    """The start of a description, up to its first full stop (or colon), for a card that has no tagline."""
    for i, ch in enumerate(text):
        if ch in "。：:！!？?" or (ch == "." and (i + 1 == len(text) or text[i + 1] == " ")):
            return text[:i]
    return text


def brings(p: Plugin) -> list[dict]:
    """What a plugin adds to the home, each as {"what", "label"} (the page shows a sign for each ``what``)."""
    out = [{"what": "connection", "label": k.label} for k in p.kinds.values()]
    out += [{"what": "bridge", "label": p.title}] if p.bridge else []
    out += [{"what": "chat", "label": p.title}] if p.chat else []
    out += [{"what": "activity", "label": a.label} for a in p.activities.values()]
    out += [{"what": "thing", "label": t.label} for t in p.things.values()]
    out += [{"what": "engine", "label": e.label} for e in p.engines.values()]
    return out


def outside_source(db: Database, name: str) -> str:
    info = outside.found(db.path.parent, BUILT_IN).get(name)
    return info["source"] if info else ""

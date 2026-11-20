"""家里会发生的事 (lively.md, 66): things that happen in the home by themselves, and leave it changed.

Nothing ever happened here that nobody did. The things of the house were all something she could choose, and what
got used was what had something calling for her: a plant short of water, a lamp that had just arrived. With the
outside switched off they sat about. So the home has happenings: each is a small state of its own that moves with
time and with what they do about it, costs no model call to move, and is known to whoever is there to see it, not
announced to all four at once. A happening that is answered goes on (the next thing in its chain); one that is
ignored goes away.

Each happening is one entry in ``ALL``: its name for the page, whether it can happen in this home, how it moves
(``step``), how the owner makes it happen now (``start``), and what it tells whom (``told``, ``in_room``, ``turn``).
The owner switches each on or off on a page of its own, sees what is going on now and what has happened, and can
let one happen now. The first of them is a stray cat that comes to the garden (cat.py); rain and snow are two
that are all said in a few fields (simple.py; lively.md, 67). Happenings the owner writes themself are to be
further such entries; that is not here yet.
"""

from __future__ import annotations

import copy
import logging
import random
import time
from pathlib import Path

from ... import homeclock
from ...db import Database
from ...house import House
from .. import Activity, Plugin
from . import cat, catmodels, simple, store
from .store import NAME, on, state, switched_on

ALL = {cat.ID: cat, **{h.ID: h for h in simple.BUILT_IN}}  # the kinds there are, by the word for each
# The groups the owner's page shows them in (lively.md, 77): one big card each; more groups as more kinds come.
GROUPS = {"animal": ("动物事件", "🐾", (cat.ID,)), "weather": ("天气事件", "🌦️", tuple(h.ID for h in simple.BUILT_IN))}
log = logging.getLogger(__name__)
rng = random.Random()  # its own dice: the scheduler's are not thrown for it


MINUTES = (5, 360)  # how long weather the owner adds may be asked to fall
TITLE_MAX = 30  # characters of the words a cat is let come with


def _kind(hid: str):
    """What a happening is, by its id: one of the cats is a cat; rain is rain. None: there is no such."""
    return cat if store.is_cat(hid) else ALL.get(hid)


def group_of(hid: str) -> str:
    return next(g for g, (_, _, kinds) in GROUPS.items() if (cat.ID if store.is_cat(hid) else hid) in kinds)


def _alive(db: Database, hid: str) -> bool:
    """It is moved on and told of: it comes by itself (or, a cat, is one of this home's), or it is going on (or
    lately was) because the owner added it this once."""
    h = _kind(hid)
    return switched_on(db, hid) or (hasattr(h, "alive") and h.alive(state(db, hid)))


def _going(db: Database) -> list[tuple[str, object]]:
    """Each happening there is now, with what it is: the weather that is alive, and every cat."""
    if not on(db):
        return []
    weather = [(h.ID, h) for h in simple.BUILT_IN if _alive(db, h.ID)]
    return weather + [(cid, cat) for cid in store.cats(db)]


def settle(db: Database, data_dir: Path) -> None:
    """Once, as the home starts: a home from before events were added by the owner (lively.md, 73) keeps what
    it had. There every happening was on until switched off, so each that was never switched is written down as
    on; and the one model its cat had goes into the library of models, still the cat's."""
    catmodels.refresh(db, data_dir)  # each time: what the page plays of a model's actions may have grown
    if store.read(db, store.SETTLED, 0) >= 1:
        return
    before = bool(store.read(db, store.LOG, [])) or any(state(db, hid) for hid in ALL)
    if before:
        saved = store.read(db, store.KEY, {})
        for hid in ALL:
            if "on" not in saved.get(hid, {}):
                store.switch(db, hid, True)
    st = state(db, cat.ID)
    if isinstance(st.get("model"), dict):
        old = data_dir / "happenings" / "cat.glb"
        try:
            made = catmodels.add(db, data_dir, old.read_bytes(), st["model"].get("name", ""), st.get("look", ""))
            st["model"] = made["id"]
            old.unlink(missing_ok=True)
        except (OSError, ValueError):
            st.pop("model")
        store.keep(db, cat.ID, st)
    store.write(db, store.SETTLED, 1)


def switch(db: Database, hid: str, value: bool, house: House | None = None, now: float | None = None) -> None:
    """The owner's switch. Switched off while it is going on, it ends there and then (``house`` given): left
    as it stood, rain switched off went on holding the sky in its state."""
    h = _kind(hid)
    if h is None:
        raise KeyError(hid)
    if not value and house is not None and on(db) and switched_on(db, hid):
        now = time.time() if now is None else now
        after = state(db, hid)
        what = h.stop(db, house, after, now, rng)
        if what:
            store.keep(db, hid, after)
            store.note(db, hid, what, now)
    store.switch(db, hid, value)


def step(db: Database, house: House, now: float | None = None) -> bool:
    """Each happening there is moves on by the clock. Returns whether anything happened. No model."""
    now = time.time() if now is None else now
    happened = False
    for hid, h in _going(db):
        try:
            before = state(db, hid)
            after = copy.deepcopy(before)
            said = h.step(db, house, after, now, rng)
            if after != before:
                store.keep(db, hid, after)
            for what in said:
                if not what.startswith("~"):  # something the page is to draw, not something for the record
                    store.note(db, hid, what, now)
            happened = happened or bool(said)
        except Exception:  # noqa: BLE001 - one of them going wrong must not stop the home's clock
            log.exception("happening %s failed to move on", hid)
    return happened


def start(db: Database, house: House, hid: str, now: float | None = None, lasts: float | None = None) -> str:
    """The owner lets one happen now (``lasts``: for this many seconds, where it is weather). Returns what
    happened, in words; raises ValueError with why it cannot."""
    now = time.time() if now is None else now
    h = _kind(hid)
    if h is None or store.is_cat(hid) and hid not in store.cats(db) and hid != cat.ID:
        raise KeyError(hid)
    if not on(db):
        raise ValueError("「家里会发生的事」这个扩展还没有打开")
    cannot = h.can(db, house)
    if cannot:
        raise ValueError(cannot)
    after = state(db, hid)
    what = h.start(db, house, after, now, rng, lasts)
    store.keep(db, hid, after)
    store.note(db, hid, what, now)
    return what


def stop(db: Database, house: House, hid: str, now: float | None = None) -> None:
    """The owner ends what is going on now, and nothing else: whether it comes by itself is left as it was."""
    now = time.time() if now is None else now
    h = _kind(hid)
    if h is None:
        raise KeyError(hid)
    after = state(db, hid)
    what = h.stop(db, house, after, now, rng)
    if what:
        store.keep(db, hid, after)
        store.note(db, hid, what, now)


def default_title(model: dict | None) -> str:
    """The words a cat is let come with when the owner writes none: by what they call its model."""
    name = (model or {}).get("name", "")
    called = name.rsplit(".", 1)[0] if name.lower().endswith(".glb") else name
    if called and any("一" <= ch <= "鿿" for ch in called):
        return f"{called if called.startswith('一只') else '一只' + called}来到了花园"
    return "一只猫来到了花园"


def add(db: Database, house: House, kind: str, now: float | None = None, **said) -> str:
    """The owner adds an event (lively.md, 73, 77). Weather (``minutes``: how long it falls; ``auto``: from now on
    it also comes by itself): it falls now, and whatever else was falling stops for it. A cat (``model``: one of
    the models kept ahead of time; ``look``: the line of how it looks; ``text``: the words it comes with): a cat
    nobody here has met comes to the garden now, besides any there are, and from then on comes and goes by its
    own rules. Returns what happened, in words; raises ValueError with why it cannot, KeyError for a kind there
    is none of."""
    now = time.time() if now is None else now
    if kind not in ALL:
        raise KeyError(kind)
    if not on(db):
        raise ValueError("「家里会发生的事」这个扩展还没有打开")
    if kind == cat.ID:
        cannot = cat.can(db, house)
        if cannot:
            raise ValueError(cannot)
        model = catmodels.get(db, said.get("model")) if said.get("model") else None
        if said.get("model") and model is None:
            raise ValueError("没有这只猫的模型")
        look = catmodels.clean_look(said.get("look")) or (model or {}).get("look")
        title = " ".join(str(said.get("text") or "").split())[:TITLE_MAX] or default_title(model)
        cid = store.new_cat(db)
        fresh = {**({"model": model["id"]} if model else {}), **({"look": look} if look else {})}
        store.keep(db, cid, {**fresh, "title": title, "opening": title})  # nobody here has met it
        store.switch(db, cid, True)
        return start(db, house, cid, now)
    h = ALL[kind]
    if state(db, kind).get("on"):
        raise ValueError(f"现在就{h.spec['going']}")
    other = h._slot_taken(db)
    if other:
        stop(db, house, other.ID, now)
    try:
        minutes = float(said.get("minutes") or 60)
    except (TypeError, ValueError):
        minutes = 60.0
    what = start(db, house, kind, now, lasts=min(max(minutes, MINUTES[0]), MINUTES[1]) * 60)
    if said.get("auto"):
        store.switch(db, kind, True)
    return what


def _a_cat(db: Database, cid: str) -> dict:
    if not (on(db) and cid in store.cats(db)):
        raise ValueError("家里还没有猫" if cid == cat.ID and not store.cats(db) else "没有这只猫")
    return state(db, cid)


def lives(db: Database, house: House, value: bool, now: float | None = None, cid: str = cat.ID) -> None:
    """The owner lets a cat live in the home, or has it be a stray again (lively.md, 75). Raises ValueError
    when there is no such cat, or nothing to change."""
    now = time.time() if now is None else now
    st = _a_cat(db, cid)
    if cat.lives(st) == bool(value):
        raise ValueError("它已经住在家里了" if value else "它本来就不住在家里")
    what = cat.move_in(db, house, st, None, now, rng) if value else cat.move_out(db, house, st, now, rng)
    store.keep(db, cid, st)
    store.note(db, cid, what, now)


def dismiss(db: Database, house: House, now: float | None = None, cid: str = cat.ID) -> None:
    """The owner has a cat not come any more: it is gone, and so is everything the home kept of it. What they
    remember of it is theirs and stays."""
    now = time.time() if now is None else now
    st = state(db, cid)
    who = cat.called(st)
    store.keep(db, cid, {})
    store.switch(db, cid, False)
    store.note(db, cid, f"{who}不再来了", now)


def _each(db: Database, ask) -> list[str]:
    """What each happening there is says, keeping whatever it marked (she has now seen it)."""
    out = []
    for hid, h in _going(db):
        before = state(db, hid)
        after = copy.deepcopy(before)
        out += ask(h, after)
        if after != before:
            store.keep(db, hid, after)
    return out


def told(db: Database, house: House, member_id: str, now: float | None = None) -> list[str]:
    """For her whenever she thinks or talks: what of them she is there to see, or already knows of."""
    now = time.time() if now is None else now
    alike = cat.alike(db, house, member_id) if on(db) else []  # two that look the same (lively.md, 99)
    return alike + _each(db, lambda h, st: h.told(db, house, st, member_id, now))


def in_room(db: Database, house: House, room_id: str, member_id: str, now: float | None = None) -> list[str]:
    """For someone looking round a room: what of them is going on there."""
    now = time.time() if now is None else now
    return _each(db, lambda h, st: h.in_room(db, house, st, room_id, member_id, now))


def turn(db: Database, house: House, member_id: str, last: float, now: float) -> str:
    """What made it her turn, if one of them reached her since she last did anything; '' otherwise."""
    for hid, h in _going(db):
        why = h.turn(db, house, state(db, hid), member_id, last, now)
        if why:
            return why
    return ""


def runs_from(db: Database, house: House, member_id: str, why: str):
    """When what made it her turn is something coming down on her that one runs from (rain): that happening
    and the room she was caught in; else None."""
    for hid, h in _going(db):
        room = h.runs_from(db, house, state(db, hid), member_id, why) if hasattr(h, "runs_from") else None
        if room:
            return h, room
    return None


def toward_cat(db: Database, house: House, member_id: str, doing: str) -> bool:
    """She stays to watch a cat in the room she is in: by it, facing it (cat.toward). Whether she moved."""
    return on(db) and cat.toward(db, house, member_id, doing)


def with_cat(life, member: dict, doing: str) -> str | None:
    """She stays with a cat, and what she says she does to it is done (cat.with_stay, lively.md 97): words for her
    record of what came of it; None when it is not about a cat."""
    return cat.with_stay(life, member, doing) if on(life.db) else None


def cat_named(db: Database, said: str) -> str | None:
    """The cat she means by what she said: by its name, or 「猫」 (the one that is here, if any): its id."""
    said = str(said or "").strip().strip("「」《》")
    if not said or not on(db):
        return None
    ids = store.cats(db)
    named = next((cid for cid in ids if (n := state(db, cid).get("name")) and (n in said or said in n)), None)
    if named:
        return named
    if said in ("猫", "小猫", "那只猫", "cat", "猫咪"):
        return next((cid for cid in ids if state(db, cid).get("there")), ids[0] if ids else None)
    return None


def look_hint(db: Database, member_id: str) -> list[str]:
    """The cats she knows of that nobody has seen clearly and written down yet: that she may look at how one
    looks (lively.md, 104). They had the way, and nothing told them of it where they heard of the cats."""
    names = []
    for cid in store.cats(db) if on(db) else []:
        st = state(db, cid)
        if (member_id in (st.get("known") or {}) or cat.lives(st)) and cat.needs_look(st):
            names.append(cat.called(st))
    if not names:
        return []
    said = f"[猫长什么样] {'、'.join(names)}长什么样，还没人看清写下来："
    return [said + "想看清，可以看样子（写它的名字），或者走过去看看它。"]


def in_picture(db: Database, room_id: str) -> str:
    """For a picture of a room: the cats in it, where, and that in a picture of the whole room a cat is small
    (lively.md, 103). '' when there is none."""
    said = []
    for cid in store.cats(db) if on(db) else []:
        st = state(db, cid)
        there = st.get("there") or {}
        if there.get("room") == room_id:
            look = cat.look_of(st)
            said.append(f"{cat.called(st)}在{there.get('spot') or '屋里'}" + (f"（{look}）" if look else ""))
    if not said:
        return ""
    return (
        f"这间屋里还有猫：{'；'.join(said)}。猫很小，整间屋的图里只有一点点，可能看不清；"
        "想看清它，可以看样子（写它的名字）。"
    )


def bodies(db: Database) -> dict:
    """The cats she may go over to by name (body.py, lively.md 98): {name: (room, (x, z), what it is called)};
    「猫」 for the first one there is."""
    out: dict = {}
    for cid in store.cats(db) if on(db) else []:
        st = state(db, cid)
        there = st.get("there")
        if not there or not there.get("at"):
            continue
        found = (there["room"], tuple(there["at"]), cat.called(st))
        out.setdefault("猫", found)
        if st.get("name"):
            out[st["name"]] = found
    return out


def drawn(db: Database, now: float | None = None, cid: str | None = None) -> dict | None:
    """For the page that draws the house: a cat the home has a model of (lively.md, 70); the first of them when
    none is named. None: no such cat, or it has no model."""
    now = time.time() if now is None else now
    ids = store.cats(db) if on(db) else []
    cid = cid if cid is not None else (ids[0] if ids else None)
    if cid not in ids:
        return None
    st = state(db, cid)
    shown = cat.drawn(st, now, catmodels.for_page(db, catmodels.get(db, st.get("model"))))
    return {**shown, "id": cid} if shown else None


def drawn_all(db: Database, now: float | None = None) -> list[dict]:
    """...every cat the home has a model of (lively.md, 77)."""
    now = time.time() if now is None else now
    return [shown for cid in (store.cats(db) if on(db) else []) if (shown := drawn(db, now, cid))]


def _card(db: Database, house: House, hid: str, h, now: float) -> dict:
    st = state(db, hid)
    words = h.now_words(db, house, st, now) if on(db) and _alive(db, hid) else ""
    one = store.is_cat(hid)
    return {
        "id": hid,
        "kind": cat.ID if one else hid,
        "group": group_of(hid),
        "title": (cat.called(st) if st.get("name") else st.get("title") or cat.TITLE) if one else h.TITLE,
        "about": h.ABOUT,
        "icon": h.ICON,
        "on": switched_on(db, hid),
        "cannot": h.can(db, house),
        "now": words,
        "going": bool(words),
        # A card on the page: each cat of this home; weather that comes by itself, or is falling now.
        "shows": switched_on(db, hid) or bool(words),
        "weather": not one,
        "facts": h.facts(db, st, now),
        **(h.card(db, st, now) if hasattr(h, "card") else {}),
    }


def view(db: Database, house: House, now: float | None = None) -> dict:
    """For the owner's page (lively.md, 77): the groups, each with the kinds that may be added to it and a card
    for each of its happenings (every cat; the rain and the snow); what has happened lately, the latest first,
    each with its group; the cats' models and actions."""
    now = time.time() if now is None else now
    cards = [_card(db, house, cid, cat, now) for cid in (store.cats(db) if on(db) else [])]
    cards += [_card(db, house, h.ID, h, now) for h in simple.BUILT_IN]
    kinds = [
        {"id": hid, "group": group_of(hid), "title": h.TITLE, "icon": h.ICON, "about": h.ABOUT,
         "cannot": h.can(db, house), "going": bool(not store.is_cat(hid) and state(db, hid).get("on"))}
        for hid, h in ALL.items()
    ]  # fmt: skip
    titles = {c["id"]: c["title"] for c in cards}
    seen = [
        {**row, "title": titles.get(row["id"], row["id"]), "group": group_of(row["id"]) if _kind(row["id"]) else ""}
        for row in reversed(store.read(db, store.LOG, []))
    ]
    first = drawn(db, now)
    return {
        "enabled": on(db),
        "groups": [{"id": g, "title": t, "icon": i} for g, (t, i, _) in GROUPS.items()],
        "kinds": kinds,
        "happenings": cards,
        "log": seen,
        "sky": simple.falling(db),  # what the page draws falling: rain, snow, or nothing
        "cats": drawn_all(db, now),  # every cat the page draws
        "cat": first,  # the first of them, for what reads one
        "models": catmodels.view(db),  # the cats' models kept ahead of time
        "actions": catmodels.actions_view(db),  # ...and the cats' actions
        "action_uses": catmodels.uses_view(),  # what each action name is played for (lively.md, 106)
        "minutes": list(MINUTES),
        "now": now,
        "offset": homeclock.offset(db),
    }


PLUGIN = Plugin(
    name=NAME,
    title="家里会发生的事",
    tagline="家里自己会发生些事：野猫来了花园，下雨，下雪",
    i18n={
        "en": {
            "title": "Things that happen",
            "tagline": "Things happen in the home by themselves: a stray cat in the garden, rain, snow",
            "about": (
                "The home has happenings of its own: each is a small state that moves with time and with what the "
                "family does about it, with no model call to move it. Whoever is there sees it; the others hear of "
                "it from her. One that is answered goes on, one that is ignored goes away. The first is a stray "
                "cat that comes to the garden: it can be fed and named, and comes back to those who fed it. Each "
                "is switched on or off on the Happenings page, where the owner can also let one happen now."
            ),
        }
    },
    about=(
        "家里自己会发生些事：每一件是一小份会随时间、随家人怎么对它而变的状态，变的时候不调模型。在场的人看得到，"
        "别人要听她说才知道；有人理就接着往下发生，没人理就过去了。第一件是一只来花园的野猫：可以喂、可以起名，"
        "喂过它的人它还会来找。每一件在「事件」页单独开关，也可以在那儿让它现在就发生一次。"
    ),
    activities={"cat": Activity(label="看猫", line=cat.line, run=cat.run)},
)

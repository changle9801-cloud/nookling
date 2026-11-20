"""Where the happenings keep what they keep (lively.md, 66): the owner's switches, each one's state, and the record
of what has happened. All in the home table; nothing here moves anything."""

from __future__ import annotations

import json
import secrets

from ...db import Database
from .. import enabled

NAME = "happenings"  # the plugin
KEY = "happenings"  # in the home table: {id: {"on": bool}}, the owner's switches
SETTLED = "happenings_settled"  # ...and how far a home from before has been brought up to date (__init__.settle)
STATE = "happening:"  # ...and under this and its id, each one's state
LOG = "happenings_log"  # ...and what has happened, the latest last: [{"at", "id", "what"}]
LOG_KEPT = 40


def on(db: Database) -> bool:
    return NAME in enabled(db)


def read(db: Database, key: str, otherwise):
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    try:
        found = json.loads(row["value"]) if row else otherwise
    except ValueError:
        return otherwise
    return found if isinstance(found, type(otherwise)) else otherwise


def write(db: Database, key: str, value) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def switched_on(db: Database, hid: str) -> bool:
    """The owner's switch for one of them: a kind of weather comes by itself, the cat has been let come.
    Off until the owner says so (lively.md, 73): nothing happens in a home that nobody added it to."""
    return bool(read(db, KEY, {}).get(hid, {}).get("on", False))


def going(db: Database, hid: str) -> bool:
    """It may happen: the plugin is on, and so is its own switch."""
    return on(db) and switched_on(db, hid)


def is_cat(hid: str) -> bool:
    """One of the cats (lively.md, 77): the first is "cat", any after it "cat-" and a few letters."""
    return hid == "cat" or hid.startswith("cat-")


def cats(db: Database) -> list[str]:
    """The cats there are, in the order they first came: each one's switch is on while it is a cat of this
    home (coming by, or living here); sent away for good, it is off."""
    return [hid for hid, s in read(db, KEY, {}).items() if is_cat(hid) and s.get("on")]


def new_cat(db: Database) -> str:
    """An id for a cat that has just been added: "cat" while that is free, else a new one."""
    if not switched_on(db, "cat"):
        return "cat"
    while True:
        hid = f"cat-{secrets.token_hex(3)}"
        if hid not in read(db, KEY, {}):
            return hid


def switch(db: Database, hid: str, value: bool) -> None:
    saved = read(db, KEY, {})
    saved[hid] = {**saved.get(hid, {}), "on": bool(value)}
    write(db, KEY, saved)


def state(db: Database, hid: str) -> dict:
    return read(db, STATE + hid, {})


def keep(db: Database, hid: str, value: dict) -> None:
    write(db, STATE + hid, value)


def note(db: Database, hid: str, what: str, now: float) -> None:
    """Into the record of what has happened, for the owner's page."""
    kept = read(db, LOG, [])
    write(db, LOG, [*kept, {"at": now, "id": hid, "what": what}][-LOG_KEPT:])

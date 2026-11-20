"""The front door. Started with the computer, the home waits for its owner: everything is up and nothing goes out, no
model is asked and nobody does anything, until the owner opens a signed-in page or says something. Waiting is free.

Started by hand it is open from the start, as it always was. Once open it stays open until the home starts again.
"""

from __future__ import annotations

import logging

from .db import Database

KEY = "door_shut"
WHY = "家门还没开，等主人回来"
log = logging.getLogger(__name__)


def start(db: Database, shut: bool) -> None:
    """Each time the home starts: a home that stopped with its door shut doesn't stay that way by itself."""
    db.execute("DELETE FROM home WHERE key = ?", (KEY,))
    if shut:
        db.execute("INSERT INTO home (key, value) VALUES (?, '1')", (KEY,))
        log.info("the door is shut until the owner comes home")


def shut(db: Database) -> bool:
    return db.one("SELECT 1 FROM home WHERE key = ?", (KEY,)) is not None


def open_up(db: Database) -> bool:
    """The owner is home. True if that opened it."""
    if not shut(db):
        return False
    db.execute("DELETE FROM home WHERE key = ?", (KEY,))
    log.info("the owner is home: the door is open")
    return True

"""Notes as the owner sees them (lively.md, 13): the list on a piece of furniture shows only titles. Opening one is
what counts, and everyone gets to know, so the page asks first.
"""

from __future__ import annotations

import time

from .db import Database
from .house import House

LISTED = 500


def on_piece(db: Database, house: House, piece: dict) -> list[dict]:
    """On a desk in her bedroom, everything she has written; on a shared one, what was written there."""
    owner = house.room(piece["room"]).get("owner")
    where, value = ("member = ?", owner) if owner else ("piece = ?", piece["id"])
    return db.all(
        f"SELECT id, at, member, title, kind, owner_read FROM notes WHERE {where} AND kind != 'viewing' "
        "ORDER BY id DESC LIMIT ?",
        (value, LISTED),
    )


def opened(db: Database, note_id: int, now: float | None = None) -> dict | None:
    """The owner opens it. The first time is the one she is told about."""
    db.execute(
        "UPDATE notes SET owner_read = ? WHERE id = ? AND owner_read IS NULL",
        (time.time() if now is None else now, note_id),
    )
    return db.one("SELECT * FROM notes WHERE id = ?", (note_id,))

"""Chat messages: what was said, by whom, and whom it addressed."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

from .db import Database

OWNER = "owner"
HOME = "home"
OWN = "own"  # the via of a line a member said of her own accord: something she brought up, not an answer
DESK = "desk"  # said on the desktop (lively.md, 127): hers, to the owner, from the corner of their screen; or theirs
GO_GAP = 120  # seconds between two lines of one go


@dataclass(frozen=True)
class Message:
    id: int  # its row in the messages table
    speaker_id: str  # OWNER, or a member's id
    speaker_name: str
    text: str
    mentions: tuple[str, ...] = ()  # member ids it addressed, in the order they appear
    ts: float = 0.0
    via: str = ""  # where the owner said it: "" at home, or a bridge ("telegram"); a member's own: OWN
    image: str = ""  # a picture with it: a file name under the data folder's images/

    @property
    def from_owner(self) -> bool:
        return self.speaker_id == OWNER

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "speaker": self.speaker_id,
            "name": self.speaker_name,
            "text": self.text,
            "mentions": list(self.mentions),
            "at": self.ts,
            "via": self.via,
            "image": self.image,
        }


def label(m: Message, me: str = "") -> str:
    """How a speaker is shown to the members: by name, oneself as （你自己）."""
    return f"{m.speaker_name}（你自己）" if me and m.speaker_id == me else m.speaker_name


def find_mentions(text: str, members: Sequence[dict], *, from_owner: bool) -> list[str]:
    """Ids of the members addressed in ``text``.

    The owner addresses a member by @name or just by her name; members must use @name, since they often
    mention each other's names in passing ("I agree with Codex").
    """
    lower = text.lower()
    hits: list[tuple[int, str]] = []
    for m in members:
        positions = []
        for name in (m["name"], *m.get("aliases", ())):
            if not name:
                continue
            name = name.lower()
            found = re.search("@" + re.escape(name), lower)
            if found:
                positions.append(found.start())
            if from_owner:
                i = lower.find(name)
                if i >= 0:
                    positions.append(i)
        if positions:
            hits.append((min(positions), m["id"]))
    return [mid for _, mid in sorted(hits)]


def load(db: Database, limit: int, chat: str = HOME) -> list[Message]:
    rows = db.all("SELECT * FROM messages WHERE chat = ? ORDER BY id DESC LIMIT ?", (chat, limit))
    return [_message(r) for r in reversed(rows)]


def after(db: Database, last_id: int, chat: str = HOME, limit: int = 200) -> list[Message]:
    rows = db.all("SELECT * FROM messages WHERE chat = ? AND id > ? ORDER BY id LIMIT ?", (chat, last_id, limit))
    return [_message(r) for r in rows]


def brought_up(db: Database, member_id: str, since: float, most: int, chat: str = HOME) -> list[list[Message]]:
    """What she brought up herself since ``since``, one go (the lines of one post) each, the latest ``most``."""
    rows = db.all(
        "SELECT * FROM messages WHERE chat = ? AND speaker = ? AND via = ? AND at >= ? ORDER BY id",
        (chat, member_id, OWN, since),
    )
    goes: list[list[Message]] = []
    for m in map(_message, rows):
        if goes and m.ts - goes[-1][-1].ts <= GO_GAP:
            goes[-1].append(m)
        else:
            goes.append([m])
    return goes[-most:]


def save(
    db: Database,
    speaker_id: str,
    name: str,
    text: str,
    mentions: Sequence[str],
    ts: float,
    chat: str = HOME,
    *,
    via: str = "",
    image: str = "",
) -> Message:
    mid = db.execute(
        "INSERT INTO messages (chat, at, speaker, name, text, mentions, via, image) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (chat, ts, speaker_id, name, text, json.dumps(list(mentions)), via, image),
    ).lastrowid
    return Message(mid, speaker_id, name, text, tuple(mentions), ts, via, image)


def _message(row: dict) -> Message:
    return Message(
        row["id"],
        row["speaker"],
        row["name"],
        row["text"],
        tuple(json.loads(row["mentions"])),
        row["at"],
        row.get("via") or "",
        row.get("image") or "",
    )

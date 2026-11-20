"""What came back on 小黑盒, fetched by the home itself (phone.md). She posted and was told to go back and look; going
back cost her a turn, a model call and the tablet for a minute, and mostly there was nothing. Now, every few hours,
while nobody has the tablet and something of theirs is out there waiting, the home opens the messages itself: no
model, only the recipe (``phone_xhh.Xhh.inbox``). A reply goes the way one she wrote down herself would: heard, her
memory, and what she was waiting on closed (``repairs.sync``, ``cares.heard``).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from . import tools
from .db import Database

log = logging.getLogger(__name__)

EVERY = 3 * 3600  # seconds between looks
WAITING_WITHIN = 7 * 86400  # something posted this recently may still get an answer
HOLDER = "(家里)"  # who has the tablet while the home looks: no member, so nobody's memory


def _server(db: Database) -> dict | None:
    return next(
        (
            s
            for s in tools.servers(db)
            if s.get("builtin") == "phone" and s.get("enabled") and s.get("env", {}).get("PHONE_LEASE")
        ),
        None,
    )


def worth_it(server: dict, now: float) -> bool:
    """Nobody is holding the tablet, and something they posted could still be answered."""
    lease = Path(server["env"]["PHONE_LEASE"])
    try:
        held = json.loads(lease.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = {}
    if held.get("until", 0) > now:
        return False
    try:
        lines = lease.with_name("posted.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        try:
            if now - json.loads(line).get("at", 0) < WAITING_WITHIN:
                return True
        except ValueError:
            continue
    return False


def look(server: dict) -> str:
    """The recipe, on this thread; what it found, or why it couldn't."""
    from .mcp_servers.phone import Phone, PhoneError
    from .mcp_servers.phone_xhh import Xhh

    env = server.get("env", {})
    phone = Phone(
        adb=env.get("PHONE_ADB", ""),
        serial=env.get("PHONE_SERIAL", ""),
        lease=env["PHONE_LEASE"],
        member=HOLDER,
        pictures=env.get("PHONE_PICTURES", ""),
        env={k: v for k, v in env.items() if k.startswith("ANDROID_")},
    )
    try:
        return Xhh(phone).inbox()
    except PhoneError as e:
        return f"没看成：{e}"
    finally:
        phone.put_down()


class Watcher:
    """Started from the scheduler's step: at most one look at a time, and not again for a few hours."""

    def __init__(self, db: Database, now=time.time, start=None):
        self.db = db
        self.now = now
        self.last = 0.0
        self.running: threading.Thread | None = None
        self.start = start or self._thread

    def _thread(self, server: dict) -> None:
        def run():
            try:
                log.info("tablet inbox: %s", look(server).splitlines()[0])
            except Exception:  # noqa: BLE001 - a look that failed is tried again next time
                log.exception("tablet inbox failed")

        self.running = threading.Thread(target=run, name="tablet-inbox", daemon=True)
        self.running.start()

    def step(self) -> bool:
        """Look now if it's time; True if a look was started."""
        now = self.now()
        if now - self.last < EVERY or (self.running is not None and self.running.is_alive()):
            return False
        server = _server(self.db)
        if server is None or not worth_it(server, now):
            return False
        self.last = now
        self.start(server)
        return True

"""News for open pages: what changed in the house and the chat, pushed over a WebSocket as it happens.

    {"type": "message", "message": {...}}    someone said something
    {"type": "thinking", "thinking": [...]}  who is thinking of a reply now
    {"type": "notice", "notice": {...}}      something went wrong in the chat
    {"type": "people", "where": {...}, "people": [...]}  who is home, and where everyone is
    {"type": "house", "revision": n}         the house itself changed: read it again

Events may come from the chat (on the event loop) or from a request handled in a thread; either way each
open page gets them in order. A page that falls too far behind is told to start over (``"resync"``).
"""

from __future__ import annotations

import asyncio

QUEUE = 500


class Hub:
    def __init__(self) -> None:
        self.queues: set[asyncio.Queue] = set()
        self.quiet: set[asyncio.Queue] = set()  # pages that follow the home without the owner being there: the pet
        self.loop: asyncio.AbstractEventLoop | None = None

    def join(self, watching: bool = True) -> asyncio.Queue:
        """``watching``: an open page of the house means the owner is home; the small one on the desktop
        (lively.md, 117) is open all day and does not."""
        self.loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(QUEUE)
        self.queues.add(queue)
        if not watching:
            self.quiet.add(queue)
        return queue

    def leave(self, queue: asyncio.Queue) -> None:
        self.queues.discard(queue)
        self.quiet.discard(queue)

    @property
    def watched(self) -> bool:
        """Whether any page is open on the house now."""
        return bool(self.queues - self.quiet)

    def publish(self, event: dict, only: set[asyncio.Queue] | None = None) -> None:
        """To every open page, or to ``only`` those."""
        if not self.queues or self.loop is None or self.loop.is_closed():
            return
        try:
            here = asyncio.get_running_loop() is self.loop
        except RuntimeError:
            here = False
        if here:
            self._deliver(event, only)
        else:
            self.loop.call_soon_threadsafe(self._deliver, event, only)

    def tell_quiet(self, event: dict) -> None:
        """To the pages on the desktop only (lively.md, 119): close, show someone else."""
        if self.quiet:
            self.publish(event, set(self.quiet))

    def _deliver(self, event: dict, only: set[asyncio.Queue] | None = None) -> None:
        for queue in list(self.queues if only is None else self.queues & only):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:  # that page stopped reading: it starts over when it catches up
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait({"type": "resync"})

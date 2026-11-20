"""Sleep (n2-alive.md, 1). Where she goes and what she does are hers to decide (lively.md, 3): nothing here moves her
anywhere else. At the hours on her role card she lies in her bed, and in the morning she gets up in her room.

The other times: her plan has run out, so she can't decide anything; or her day's energy is spent (lively.md,
93). She lies in her bed until she can, or until she has slept.
"""

from __future__ import annotations

import time

from . import budget, homeclock
from . import members as members_mod
from .house import House

clock = time.time


class Ambient:
    def __init__(self, house: House):
        self.house = house

    def tick(self, family: list[dict], *, busy: set[str], now: float | None = None) -> bool:
        """One look at everyone. ``busy``: members in the chat or doing something now, left alone.
        Returns whether anyone lay down or got up."""
        now = clock() if now is None else now
        minute = homeclock.world_at(self.house.db, now)
        minute = minute.hour * 60 + minute.minute
        moved = False
        for m in family:
            mid = m["id"]
            w = self.house.where.get(mid)
            if not m["at_home"] or w is None or w["pose"] == "out" or mid in busy:
                continue
            if budget.out_of_plan(self.house.db, budget.connection_of(self.house.db, mid)):
                if w.get("why") != "offline":
                    moved |= self.house.lie_down(mid, "offline")
            elif members_mod.asleep(m, minute):
                if w.get("why") != "sleep":
                    moved |= self.house.lie_down(mid)
            elif budget.worn_out(self.house.db, m, now):  # spent for the day: she rests in her room (lively.md, 93)
                if w.get("why") != "tired":
                    moved |= self.house.lie_down(mid, "tired")
            elif w.get("why") in House.ASLEEP:  # morning, including a sleeper whose room has no bed
                self.house.send_home([mid])
                moved = True
        return moved

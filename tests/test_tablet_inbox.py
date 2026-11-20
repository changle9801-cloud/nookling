"""The home looks at what came back on 小黑盒 by itself, with no model: only when something is waiting, nobody
has the tablet, and not too often (tablet_inbox.py)."""

import json
from pathlib import Path

import pytest

from nookling import owner, tablet_inbox, tools
from nookling.db import Database
from nookling.mcp_servers import phone_xhh

HOUR, DAY = 3600.0, 86400.0


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    tools.change(d, {"add": {"id": "phone", "preset": "phone"}})
    yield d
    d.close()


def beside(db, name) -> Path:
    path = Path(tools.get(db, "phone")["env"]["PHONE_LEASE"]).with_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def posted(db, at):
    beside(db, "posted.jsonl").write_text(json.dumps({"who": "m-a", "at": at, "where": "小黑盒", "what": "好"}) + "\n")


def test_it_looks_only_when_something_is_waiting_and_nobody_has_the_tablet(db):
    server = tools.get(db, "phone")
    assert not tablet_inbox.worth_it(server, 10 * DAY)  # nothing out there
    posted(db, 2 * DAY)
    assert tablet_inbox.worth_it(server, 3 * DAY)
    assert not tablet_inbox.worth_it(server, 10 * DAY)  # too long ago to be answered now
    beside(db, "lease.json").write_text(json.dumps({"who": "m-b", "until": 3 * DAY + 60}))
    assert not tablet_inbox.worth_it(server, 3 * DAY)  # someone has it


def test_not_more_often_than_every_few_hours_and_one_at_a_time(db):
    clock = [3 * DAY]
    started = []
    watcher = tablet_inbox.Watcher(db, now=lambda: clock[0], start=started.append)
    assert not watcher.step()  # nothing posted
    posted(db, 2 * DAY)
    assert watcher.step() and len(started) == 1
    clock[0] += HOUR
    assert not watcher.step()
    clock[0] += tablet_inbox.EVERY
    assert watcher.step() and len(started) == 2


def test_a_look_runs_the_recipe_and_puts_the_tablet_down(db, monkeypatch):
    seen = []

    def inbox(self):
        self.p.take()
        seen.append(self.p.member)
        return "消息里没有新的回复、点赞或 @。没人理也正常。"

    monkeypatch.setattr(phone_xhh.Xhh, "inbox", inbox)
    assert tablet_inbox.look(tools.get(db, "phone")).startswith("消息里没有新的")
    assert seen == [tablet_inbox.HOLDER]  # no member: nobody's memory but what a reply is to
    assert not beside(db, "lease.json").exists()  # free for them again

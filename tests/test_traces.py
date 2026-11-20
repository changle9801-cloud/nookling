"""地方记得事: what happened in a room stays with it, for whoever comes in next (traces.py)."""

import pytest

from nookling import traces
from nookling.db import Database
from nookling.owner import set_up

NAMES = {"a": "大阪", "b": "阿紫"}


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    set_up(d, "小林", "a long password")
    yield d
    d.close()


def test_a_room_keeps_what_was_done_in_it_but_not_what_was_private():
    assert traces.of_activity("use", "在客厅的沙发用B站，看了《猫》") == "在客厅的沙发用B站，看了《猫》"
    assert traces.of_activity("note", "写了《今天的心事》") == "在这儿写了点东西"
    assert traces.of_activity("chat", "和阿紫聊了「她怕什么」（2 句）") == "和阿紫在这儿私下聊了一会儿"
    assert all(traces.of_activity(x, "s") == "" for x in ("stay", "share", "look", "tool"))
    assert traces.of_activity("use", "") == ""


def test_whoever_comes_in_next_comes_across_it_once(db):
    traces.leave(db, "a", "living", "在沙发上看了猫", now=1000.0)
    traces.leave(db, "a", "living", "这沙发该换了", kind="left", now=1001.0)
    traces.leave(db, "a", "study", "别的屋的事", now=1002.0)
    assert traces.come_into(db, "a", "living", NAMES, now=2000.0) == []  # her own
    shown = traces.come_into(db, "b", "living", NAMES, now=2000.0)
    assert "留了句话：「这沙发该换了」" in shown[1] and "大阪" in shown[1]  # a line left comes first
    assert "在沙发上看了猫" in shown[2] and not any("别的屋" in x for x in shown)
    assert traces.come_into(db, "b", "living", NAMES, now=2001.0) == []  # once
    assert traces.come_into(db, "b", None, NAMES, now=2001.0) == []
    assert traces.come_into(db, "b", "study", NAMES, now=2000.0)  # another room has its own


def test_it_fades_and_the_room_keeps_only_the_latest(db):
    traces.leave(db, "a", "living", "很久以前", now=1000.0)
    assert traces.come_into(db, "b", "living", NAMES, now=1000.0 + traces.WITHIN + 1) == []
    for i in range(traces.KEPT + 5):
        traces.leave(db, "a", "study", f"第{i}件", now=2000.0 + i)
    assert db.one("SELECT count(*) AS n FROM traces WHERE room = 'study'")["n"] == traces.KEPT
    assert traces.leave(db, "a", "study", f"第{traces.KEPT + 4}件", now=9000.0) is None  # the same again: nothing new


def test_looking_around_she_takes_in_more_and_her_own_part_too(db):
    traces.leave(db, "a", "living", "看了猫", now=1000.0)
    traces.leave(db, "b", "living", "浇了水", now=1001.0)
    shown = traces.remembered(db, "a", "living", NAMES, now=2000.0)
    assert shown[0].startswith("- 阿紫") and shown[1].startswith("- 你")

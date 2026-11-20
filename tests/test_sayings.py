"""听来的说法: a line a stranger wrote, kept by whoever read it, shown to the whole family before speaking; abuse never
kept and never shown (sayings.py)."""

import random

import pytest

from nookling import sayings, tools
from nookling.db import Database
from nookling.mcp_servers.phone import Phone, PhoneError
from nookling.owner import set_up


def devices(args, timeout=30):
    return b"List of devices attached\nABC123\tdevice\n" if args == ["devices"] else b""


def test_a_line_she_found_well_said_is_kept_for_the_family_and_shown_to_whoever_picks_up_the_tablet(tmp_path):
    lease = tmp_path / "lease.json"
    a = Phone(run=devices, sleep=lambda _: None, lease=str(lease), member="m-a", clock=lambda: 1000.0)
    told = a.saying("  可不可以加MOD，我要把角色换成我最喜欢的战队选手 ", "想要的东西直接说")
    assert "记进" in told and a.saying("可不可以加MOD，我要把角色换成我最喜欢的战队选手").startswith("这句已经")
    kept = sayings.read(sayings.path_for(lease))
    line = "可不可以加MOD，我要把角色换成我最喜欢的战队选手"
    assert kept == [{"text": line, "why": "想要的东西直接说", "who": "m-a", "at": 1000.0}]
    b = Phone(run=devices, sleep=lambda _: None, lease=str(lease), member="m-b", clock=lambda: 2000.0)
    knows = b.what_she_should_know(2000.0)
    assert "[评论区听来的说法]" in knows and "最喜欢的战队选手（想要的东西直接说）" in knows


@pytest.mark.parametrize("line", ["这都看不懂，傻逼吧", "河南人都这样", "nmsl", "你个弱智", "黑鬼"])
def test_abuse_and_slurs_are_never_kept(tmp_path, line):
    a = Phone(run=devices, sleep=lambda _: None, lease=str(tmp_path / "lease.json"), member="m-a")
    with pytest.raises(PhoneError, match="不记"):
        a.saying(line)
    assert sayings.read(sayings.path_for(tmp_path / "lease.json")) == []


def test_ordinary_words_are_not_taken_for_abuse():
    assert not any(sayings.rough(x) for x in ("先别急着下结论", "absorb", "上海人做的游戏挺多", "妈妈做的饭"))


def test_a_few_at_a_time_never_old_ones_and_never_one_that_slipped_in():
    now = 100 * 86400.0
    kept = [{"text": f"第{i}句", "at": now - i} for i in range(10)]
    kept += [{"text": "很久以前的", "at": now - 40 * 86400}, {"text": "去死吧", "at": now}]
    shown = sayings.lines(kept, random.Random(1), now)
    assert len(shown) == 1 + sayings.SHOWN and "学那个劲儿" in shown[0]
    assert all("很久以前" not in x and "去死" not in x for x in shown)
    assert sayings.lines([], now=now) == []


def test_the_home_finds_the_notebook_beside_its_tablet(tmp_path):
    db = Database.open(tmp_path)
    set_up(db, "小林", "a long password")
    assert sayings.words(db) == []
    tools.change(db, {"add": {"id": "phone", "preset": "phone"}})
    lease = tools.get(db, "phone")["env"]["PHONE_LEASE"]
    sayings.keep(sayings.path_for(lease), "听见你说", "", "m-a", 1000.0)
    assert sayings.words(db, now=2000.0)[1] == "- 听见你说"

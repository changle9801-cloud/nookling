"""What she can see of the home right now (lively.md, 2)."""

import random

import pytest

from nookling import budget, connections, homeclock, house_now, ledger, members, notes, owner
from nookling.db import Database
from nookling.house import House
from nookling.ledger import Usage


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()


def setup(db):
    made = [members.add(db, {"name": n}) for n in ("大阪", "阿紫", "小满")]
    family = members.all_(db)
    house = House(db, rng=random.Random(3))
    house.ensure(family)
    return house, family, made


def test_she_sees_who_is_where_and_only_those_with_her_closely(db):
    house, family, (a, b, c) = setup(db)
    house.gather([a["id"], b["id"]], "living")
    house.gather([c["id"]], "study")
    said = house_now.see(db, house, next(m for m in family if m["id"] == a["id"]), family, set(), now=1000.0)
    lines = said.splitlines()
    assert said.startswith("[现在的家]") and lines[1].startswith("- 你：在客厅")
    assert next(x for x in lines if x.startswith("- 阿紫：")).startswith("- 阿紫：在客厅，")  # beside her
    assert next(x for x in lines if x.startswith("- 小满：")) == "- 小满：在书房"  # only the room


def test_she_knows_what_is_in_the_house_who_is_busy_and_when_he_last_spoke(db):
    house, family, (a, b, _) = setup(db)
    me = next(m for m in family if m["id"] == a["id"])
    said = house_now.see(db, house, me, family, {b["id"]}, 1000.0 - 600, now=1000.0)
    assert "[家里有什么]" in said and "- 客厅：" in said
    assert next(x for x in said.splitlines() if x.startswith("- 阿紫：")).endswith("，在忙")
    assert "- 小林：10 分钟前在群里说过话" in said
    assert "主人" not in said
    assert "- 小林：最近没在群里说话" in house_now.see(db, house, me, family, set(), now=1000.0)


def test_she_sees_how_her_own_room_and_the_one_she_is_in_are_laid_out(db):
    house, family, (a, *_) = setup(db)
    me = next(m for m in family if m["id"] == a["id"])
    house.gather([a["id"]], "study")
    lines = house_now.see(db, house, me, family, set(), now=1000.0).splitlines()
    at = lines.index("[眼前怎么摆的]")
    assert lines[at + 1].startswith("- 书房，") or lines[at + 2].startswith("- 书房，")
    mine = next(x for x in lines[at:] if x.startswith("- 大阪的卧室，"))
    assert "单人床（靠" in mine and "门在" in mine and "p-" not in mine
    assert not any(x.startswith("- 客厅，") for x in lines)  # a room she isn't in: only what is there


def out_of_plan(db, member_id, error="API error (status 402 Payment Required): Grok Build usage balance exhausted"):
    conn = connections.add(db, {"name": "套餐", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.change(db, member_id, {**members.get(db, member_id), "aliases": [], "connection_id": conn["id"]})
    ledger.record(db, conn, "m", Usage(), purpose="chat", by_owner=False, ms=1, member=member_id, error=error)
    return conn


def test_the_family_knows_when_someones_plan_has_run_out(db):
    house, family, (a, b, _) = setup(db)
    conn = out_of_plan(db, b["id"])
    me = next(m for m in family if m["id"] == a["id"])

    def line():
        said = house_now.see(db, house, me, family, set(), now=1000.0)
        return next(x for x in said.splitlines() if x.startswith("- 阿紫："))

    assert "她的额度用完了，这阵子说不了话" in line() and "要到" not in line()
    budget.set_back_on(db, b["id"], " 11 月 6 日")
    assert "（小林说要到 11 月 6 日）" in line()
    ledger.record(db, conn, "m", Usage(), purpose="chat", by_owner=False, ms=1, member=b["id"])  # it filled up again
    assert "额度用完了" not in line()


def test_she_is_not_asked_again_at_once_when_her_plan_has_run_out_but_is_later(db):
    _, _, (_, b, _) = setup(db)
    conn = out_of_plan(db, b["id"])
    at = budget.out_of_plan(db, conn)
    assert at and "额度用完了" in budget.connection_ok(db, conn, now=at + 60)
    assert budget.connection_ok(db, conn, now=at + budget.PLAN_TRY_AGAIN + 1) is None  # has it filled up?


def test_anthropic_saying_the_credit_is_too_low_is_her_plan_run_out(db):
    _, _, (_, b, _) = setup(db)
    said = "请求被拒绝：Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing."
    conn = out_of_plan(db, b["id"], error=said)
    at = budget.out_of_plan(db, conn)
    assert at and "额度用完了" in budget.connection_ok(db, conn, now=at + 60)  # not asked again every turn


def test_a_failure_of_another_kind_is_not_taken_for_the_plan(db):
    _, _, (_, b, _) = setup(db)
    conn = out_of_plan(db, b["id"], error="连不上 Anthropic：Connection error.")
    assert not budget.out_of_plan(db, conn) and budget.connection_ok(db, conn) is None


def test_what_someone_just_did_is_seen_for_a_while(db):
    house, family, (a, b, _) = setup(db)
    db.execute(
        "INSERT INTO activities (at, ended, member, action, status, summary, trigger) "
        "VALUES (?, ?, ?, 'read', 'done', '读了一篇讲木星的文章', '')",
        (1000, 1000, b["id"]),
    )
    me = next(m for m in family if m["id"] == a["id"])
    seen = house_now.see(db, house, me, family, set(), now=1600.0)
    assert "阿紫" in seen and "读了一篇讲木星的文章" in seen
    assert "讲木星" not in house_now.see(db, house, me, family, set(), now=1000.0 + house_now.DID_LATELY + 1)


def test_changes_to_the_house_are_told_and_fade(db):
    house, family, (a, *_) = setup(db)
    at = 100000
    db.execute("INSERT INTO house_history (at, what, doc) VALUES (?, '阿紫挪了矮柜', '{}')", (at,))
    me = next(m for m in family if m["id"] == a["id"])
    seen = house_now.see(db, house, me, family, set(), now=at + 60)
    assert "[家里最近的变化]" in seen and "阿紫挪了矮柜" in seen
    assert "阿紫挪了矮柜" not in house_now.see(db, house, me, family, set(), now=at + house_now.CHANGES_WITHIN + 1)


def test_everyone_knows_which_notes_the_owner_has_read(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    a, b = (members.add(db, {"name": n}) for n in ("大阪", "千代"))
    house = House(db)
    house.ensure(members.all_(db))
    family = [a, b]
    nid = db.execute(
        "INSERT INTO notes (at, member, kind, title, text) VALUES (1, ?, 'note', '雨', '下雨了')", (a["id"],)
    ).lastrowid
    assert "看过的笔记" not in house_now.see(db, house, a, family, set(), now=1000.0)  # written, not read
    notes.opened(db, nid, now=1000.0)
    assert "小林 10 分钟前看了你的笔记《雨》" in house_now.see(db, house, a, family, set(), now=1600.0)
    assert "小林 10 分钟前看了大阪的笔记《雨》" in house_now.see(db, house, b, family, set(), now=1600.0)
    assert "看过的笔记" not in house_now.see(db, house, a, family, set(), now=1000.0 + 3 * 86400 + 1)

"""Environmental attention follows changes and her own ideas, never a decorating timer."""

import json
import random

import pytest

from nookling import environment, members, owner, plugins, things
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.plugins import plants


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    a, b = [members.add(db, {"name": name}) for name in ("大阪", "阿紫")]
    house = House(db, rng=random.Random(3))
    house.ensure([a, b])
    house.gather([a["id"]], "living")
    yield db, house, a, b
    db.close()


def test_unfamiliar_room_is_offered_once_not_claimed_as_visually_seen(home):
    db, house, a, _ = home
    assert "还没有仔细看过" in environment.pending(db, house, a, 1000)
    said = environment.context(db, house, a, 1000)
    assert "没有要求你改造" in said
    assert environment.pending(db, house, a, 1000) == ""
    assert "[眼前的环境]" not in environment.context(db, house, a, 1000 + 365 * 86400)
    saved = json.loads(db.one("SELECT value FROM home WHERE key = ?", (environment.KEY + a["id"],))["value"])
    assert "observed" not in saved["rooms"]["living"]


def test_movement_and_other_rooms_do_not_create_new_cues_but_redecorating_does(home):
    db, house, a, b = home
    environment.remember_observation(db, house, a, "living", "沙发靠墙", now=1000)
    original = environment.fingerprint(db, house, "living", 1000)
    house.gather([b["id"]], "living")
    house.settle(a["id"], "坐一会", 5000, "")
    house.dress_room(bedroom(b["id"]), {"palette": "B"})
    assert environment.fingerprint(db, house, "living", 1001) == original
    assert environment.pending(db, house, a, 1001) == ""
    house.dress_room("living", {"palette": "B"})
    assert "有了变化" in environment.pending(db, house, a, 1001)
    environment.context(db, house, a, 1001)
    assert environment.pending(db, house, a, 1002) == ""


def test_an_intention_is_hers_persists_and_resurfaces_on_return_not_every_turn(home):
    db, house, a, _ = home
    environment.context(db, house, a, 1000)
    environment.remember_observation(
        db,
        house,
        a,
        "living",
        "桌旁有空位",
        "想在桌旁养薄荷",
        "坐着就能看到",
        now=1001,
        viewed=False,
    )
    first = environment.context(db, house, a, 1002)
    assert "根据当时的环境信息想到" in first and "想在桌旁养薄荷" in first and "坐着就能看到" in first
    assert "[你自己还想做的" not in environment.context(db, house, a, 1003)
    # The same output doesn't create another reminder.
    environment.remember_observation(db, house, a, "living", want="想在桌旁养薄荷", why="坐着就能看到", viewed=False)
    assert "[你自己还想做的" not in environment.context(db, house, a, 1004)
    house.gather([a["id"]], "study")
    assert "想在桌旁养薄荷" not in environment.context(db, house, a, 1005)
    house.gather([a["id"]], "living")
    assert "想在桌旁养薄荷" in environment.context(db, house, a, 1006)
    assert environment.resolve(db, a["id"], "living", "想了想不养了", 1007)
    assert "想在桌旁养薄荷" not in environment.context(db, house, a, 1008)
    assert not environment.resolve(db, a["id"], "living", now=1009)


def test_observations_do_not_create_wants_and_blank_want_does_not_erase_existing_one(home):
    db, house, a, _ = home
    environment.remember_observation(db, house, a, "living", "有一张桌子", now=1000)
    assert "[你自己还想做的" not in environment.context(db, house, a, 1001)
    environment.remember_observation(db, house, a, "living", want="想把灯挪到桌旁", now=1002)
    environment.remember_observation(db, house, a, "living", "灯还在原处", now=1003)
    assert "想把灯挪到桌旁" in environment.context(db, house, a, 1004)


def test_finishing_an_earlier_idea_does_not_erase_a_new_one_from_the_result(home):
    db, house, a, _ = home
    environment.remember_observation(db, house, a, "living", want="想养一盆花", now=1000)
    original = environment.intention(db, a["id"], "living")
    environment.remember_observation(db, house, a, "living", want="想把椅子挪到花盆旁边", now=1001)
    assert not environment.resolve(db, a["id"], "living", "种好了", 1002, expected_want=original)
    assert environment.intention(db, a["id"], "living") == "想把椅子挪到花盆旁边"


def test_other_members_and_private_rooms_are_not_shared(home):
    db, house, a, b = home
    environment.remember_observation(db, house, a, "living", want="想留个自己的角落", now=1000)
    assert "自己的角落" not in environment.context(db, house, b, 1001)
    environment.remember_observation(db, house, a, bedroom(b["id"]), "阿紫的秘密", want="想动她的床", now=1002)
    house.where[a["id"]]["room"] = bedroom(b["id"])
    assert environment.pending(db, house, a, 1003) == ""
    assert "阿紫的秘密" not in environment.context(db, house, a, 1003)
    assert not environment.resolve(db, a["id"], bedroom(b["id"]), now=1004)


def test_an_observation_keeps_its_captured_version_when_someone_changes_room_during_model_call(home):
    db, house, a, _ = home
    captured = environment.fingerprint(db, house, "living", 1000)
    house.dress_room("living", {"palette": "B"})
    environment.remember_observation(db, house, a, "living", "原来的配色", now=1001, seen_fingerprint=captured)
    assert "有了变化" in environment.pending(db, house, a, 1002)


def test_failed_decision_releases_only_its_own_unseen_offer(home):
    db, house, a, _ = home
    signature = environment.fingerprint(db, house, "living", 1000)
    environment.context(db, house, a, 1000)
    environment.release_offer(db, a, "living", signature)
    assert environment.pending(db, house, a, 1001)
    environment.remember_observation(db, house, a, "living", "看过了", now=1001)
    environment.release_offer(db, a, "living", signature)
    assert environment.pending(db, house, a, 1002) == ""
    house.rename_room("living", "新客厅")
    environment.context(db, house, a, 1003)
    environment.release_offer(db, a, "living", signature)
    assert environment.pending(db, house, a, 1004) == ""  # old failure cannot undo a newer offered version


def test_meaningful_plant_changes_count_but_timestamps_do_not(home):
    db, house, a, _ = home
    plugins.switch(db, "plants", True)
    things.sync(db, house, 1000)
    plant = next(t for t in things.all_(db, 1000) if t["room"] == "living")
    things.put(db, plant, plants.planted("薄荷", 1000, a["id"]), 1000, owner=a["id"], name="小绿")
    before = environment.fingerprint(db, house, "living", 1000)
    assert environment.fingerprint(db, house, "living", 1001) == before
    things.put(db, plant, plants.planted("薄荷", 1001, a["id"]), 1001, owner=a["id"], name="小绿")
    assert environment.fingerprint(db, house, "living", 1001) == before
    assert environment.fingerprint(db, house, "living", 1001 + 30 * 86400) != before

"""A real-image decision slot is causal, and her ideas survive unsuccessful changes."""

import asyncio
import json
import random

import pytest
from PIL import Image

from nookling import budget, connections, environment, gateway, homeclock, members, owner, photos, proposals
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House, bedroom
from nookling.life import Life
from nookling.scheduler import Scheduler

NOW = 1_800_000_000.0


class Eyes:
    def __init__(self, folder):
        self.folder = folder
        self.captures = []
        self.prompts = []
        self.decision = {"action": "stay", "doing": "坐一会儿", "minutes": 20}
        self.plan = {"changes": [{"do": "palette", "palette": "B"}], "why": "喜欢柔和一些的配色"}
        self.after = {"noticed": "配色换好了", "want": "", "why": ""}
        self.broken = False

    async def capture(self, folder, member, room):
        self.captures.append(room)
        if self.broken:
            raise photos.BadPhoto("浏览器没启动")
        path = self.folder / f"capture-{len(self.captures)}.png"
        Image.new("RGB", (4, 4), "white").save(path)
        return path

    async def ask(self, member, system, prompt):
        self.prompts.append(prompt)
        if "现在想做什么" in prompt:
            value = self.decision
        elif "刚才实际做成了" in prompt:
            value = self.after
        else:
            value = self.plan
        return json.dumps(value, ensure_ascii=False)

    async def ask_image(self, member, system, prompt, picture):
        assert picture.is_file()
        return await self.ask(member, system, prompt)


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "test", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a, b = [members.add(db, {"name": name, "connection_id": conn["id"]}) for name in ("大阪", "阿紫")]
    house = House(db, rng=random.Random(3), now=lambda: NOW)
    house.ensure([a, b])
    house.gather([a["id"]], "living")
    eyes = Eyes(tmp_path)
    life = Life(
        db,
        house,
        Conversation(db, ask=eyes.ask),
        ask=eyes.ask,
        capture=eyes.capture,
        ask_image=eyes.ask_image,
        now=lambda: NOW,
    )
    yield db, house, a, b, life, eyes
    db.close()


def nobody_minds(home):
    """A shared room is changed after the others have had their say (proposals.py): here they already have."""
    db, house, a, b, _, _ = home
    put = proposals.propose(db, house, a["id"], "living", "换一套柔和点的配色", now=NOW)
    assert proposals.answer(db, house, b["id"], put["id"], "ok", now=NOW)["status"] == "agreed"


def run(life, member):
    result = asyncio.run(life.run(member))
    return result


def test_images_on_first_visit_and_actual_changes_but_not_each_decision(home):
    _, house, a, b, life, eyes = home
    assert run(life, a)["status"] == "done"
    assert eyes.captures == ["living"]
    assert "房间实景" in eyes.prompts[0]
    assert not list(eyes.folder.glob("capture-*.png"))  # consumed image files are cleaned up
    house.gather([b["id"]], "living")
    assert run(life, a)["status"] == "done"
    assert eyes.captures == ["living"]
    house.rename_room("living", "大家的客厅")
    assert run(life, a)["status"] == "done"
    assert eyes.captures == ["living", "living"]


def test_environment_change_does_not_start_a_turn_before_her_own_pause(home):
    db, house, a, _, life, eyes = home
    environment.context(db, house, a, NOW)
    house.rename_room("living", "变了的客厅")
    scheduler = Scheduler(db, life, present=lambda: True, now=lambda: NOW)
    scheduler.next_at[a["id"]] = NOW + 1200
    assert a["id"] not in [member["id"] for member, _ in scheduler.due()]
    assert not eyes.captures


def test_unavailable_picture_is_explicit_and_does_not_fake_visual_observation(home):
    db, _, a, _, life, eyes = home
    eyes.broken = True
    eyes.decision.update(env_noticed="文字说明这里有沙发")
    assert run(life, a)["status"] == "done"
    assert "画面暂不可用" in eyes.prompts[0]
    saved = json.loads(db.one("SELECT value FROM home WHERE key = ?", (environment.KEY + a["id"],))["value"])
    assert not saved["rooms"]["living"]["viewed"]
    assert "observed" not in saved["rooms"]["living"]


@pytest.mark.parametrize("changes", [[], [{"do": "add", "kind": "does-not-exist"}]])
def test_unchanged_or_failed_room_adjustment_keeps_the_idea(home, changes):
    db, _, a, _, life, eyes = home
    nobody_minds(home)
    eyes.decision = {
        "action": "home",
        "room": "living",
        "env_room": "living",
        "env_want": "想换一套配色",
        "env_resolve": "done",
        "reason": "喜欢柔和一点",
        "minutes": 20,
    }
    eyes.plan = {"changes": changes, "why": "先保持原样"}
    result = run(life, a)
    assert result["status"] == ("done" if not changes else "failed")
    assert environment.intention(db, a["id"], "living") == "想换一套配色"


def test_success_can_close_original_idea_but_preserves_a_new_one_seen_afterward(home):
    db, _, a, _, life, eyes = home
    nobody_minds(home)
    eyes.decision = {
        "action": "home",
        "room": "living",
        "env_room": "living",
        "env_want": "想换一套配色",
        "env_resolve": "done",
        "reason": "喜欢柔和一点",
        "minutes": 20,
    }
    eyes.after = {"noticed": "新配色很合意", "want": "想在桌旁添一盆花", "why": "那里留出了空位"}
    assert run(life, a)["status"] == "done"
    assert environment.intention(db, a["id"], "living") == "想在桌旁添一盆花"


def test_a_completed_adjustment_closes_the_matching_original_idea(home):
    db, house, a, _, life, eyes = home
    nobody_minds(home)
    eyes.decision = {
        "action": "home",
        "room": "living",
        "env_room": "living",
        "env_want": "想换一套配色",
        "env_resolve": "done",
        "reason": "喜欢柔和一点",
        "minutes": 20,
    }
    eyes.plan = {**eyes.plan, "felt": "顺眼多了。早该换"}
    assert run(life, a)["status"] == "done"
    assert house.room("living")["palette"] == "B"
    assert environment.intention(db, a["id"], "living") == ""
    # How it felt to her goes with her memory of having changed the room, asked as an extra she may leave out.
    kept = db.one("SELECT felt FROM memories WHERE member = ? AND text LIKE '动了%'", (a["id"],))
    assert kept["felt"] == "顺眼多了" and any('可以多写一项 "felt"' in p for p in eyes.prompts)


def test_a_change_during_the_model_reply_remains_available_to_notice(home):
    db, house, a, _, life, eyes = home
    original = eyes.ask_image

    async def changing(member, system, prompt, picture):
        house.rename_room("living", "后来变的客厅")
        return await original(member, system, prompt, picture)

    life.ask_image = changing
    assert run(life, a)["status"] == "done"
    assert "有了变化" in environment.pending(db, house, a, NOW)


def test_success_does_not_close_an_intention_for_another_room(home):
    db, _, a, _, life, eyes = home
    nobody_minds(home)
    own = bedroom(a["id"])
    eyes.decision = {
        "action": "home",
        "room": "living",
        "env_room": own,
        "env_want": "卧室想换一套配色",
        "env_resolve": "done",
        "reason": "先调整客厅",
        "minutes": 20,
    }
    assert run(life, a)["status"] == "done"
    assert environment.intention(db, a["id"], own) == "卧室想换一套配色"


def test_another_bedroom_cannot_be_inspected_as_a_redecorating_target(home):
    _, house, a, b, life, eyes = home
    other = bedroom(b["id"])
    old = dict(house.room(other))
    eyes.decision = {"action": "home", "room": other, "reason": "想换配色"}
    assert run(life, a)["status"] == "failed"
    assert other not in eyes.captures
    assert house.room(other) == old


def test_home_idea_defaults_to_the_actual_bedroom_target(home):
    db, house, a, _, life, eyes = home
    own = bedroom(a["id"])
    eyes.decision = {"action": "home", "env_want": "想给自己的房间换配色", "env_resolve": "done"}
    eyes.plan = {"changes": [{"do": "palette", "palette": "B" if house.room(own)["palette"] != "B" else "C"}]}
    assert run(life, a)["status"] == "done"
    assert environment.intention(db, a["id"], "living") == ""
    assert environment.intention(db, a["id"], own) == ""
    state = json.loads(db.one("SELECT value FROM home WHERE key = ?", (environment.KEY + a["id"],))["value"])
    assert state["rooms"][own]["intent"]["want"] == "想给自己的房间换配色"


def test_text_only_member_uses_factual_vision_helper_then_makes_her_own_decision(home, monkeypatch):
    db, _, a, b, life, eyes = home
    own = {"id": "own", "kind": "grok_cli", "model": "text"}
    helper = {"id": "helper", "kind": "anthropic", "model": "vision"}
    monkeypatch.setattr(members, "runs_on", lambda d, m: own if m["id"] == a["id"] else helper)
    monkeypatch.setattr(budget, "connection_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(budget, "background_ok", lambda *args, **kwargs: None)
    calls = []

    async def describe(d, connection, system, messages, **options):
        calls.append((connection, system, messages, options))
        return gateway.Answer("画面左侧有一张沙发，旁边有矮桌。", "vision")

    monkeypatch.setattr(gateway, "ask", describe)
    picture = eyes.folder / "helper-test.png"
    Image.new("RGB", (4, 4), "white").save(picture)
    reply = asyncio.run(life._ask_image(a, "她自己的角色", "现在想做什么，附图是房间", picture))
    assert json.loads(reply)["action"] == "stay"
    assert len(calls) == 1 and calls[0][0] == helper
    assert calls[0][3]["member"] == a["id"] and not calls[0][3].get("with_tools")
    assert "不评价也不替住户决定改造" in calls[0][2][0]["content"][-1]["text"]
    assert "没有直接看到图片" in eyes.prompts[0] and "画面左侧有一张沙发" in eyes.prompts[0]
    # A picture off the wall is described as a picture, not as the room she stands in (lively.md, 58).
    asyncio.run(life._ask_image(a, "她自己的角色", "看了看挂着的那张\n[框里的画] 附图是挂在画框里的那张原图", picture))
    asked = calls[1][2][0]["content"][-1]["text"]
    assert asked.startswith("客观描述这张图：是照片还是画") and "手里有没有拿东西" in asked and "改造" not in asked


def test_when_one_describer_fails_the_next_one_describes(home, monkeypatch):
    """(lively.md, 105) Claude's login ran out, and Grok, who sees through her, went without pictures for hours."""
    db, _, a, b, life, eyes = home
    third = {"id": "m-third", "connection_id": "c3"}
    conns = {
        a["id"]: {"id": "own", "kind": "grok_cli", "model": "text"},
        b["id"]: {"id": "expired", "kind": "claude_cli", "model": "sonnet"},
        "m-third": {"id": "works", "kind": "codex_cli", "model": ""},
    }
    monkeypatch.setattr(members, "all_", lambda d: [a, b, third])
    monkeypatch.setattr(members, "runs_on", lambda d, m: conns[m["id"]])
    monkeypatch.setattr(budget, "connection_ok", lambda *args, **kwargs: None)
    monkeypatch.setattr(budget, "background_ok", lambda *args, **kwargs: None)
    tried = []

    async def describe(d, connection, system, messages, **options):
        tried.append(connection["id"])
        if connection["id"] == "expired":
            raise gateway.ModelError("Failed to authenticate: OAuth session expired")
        return gateway.Answer("画面左侧有一张沙发。", "vision")

    monkeypatch.setattr(gateway, "ask", describe)
    picture = eyes.folder / "helper-next.png"
    Image.new("RGB", (4, 4), "white").save(picture)
    asyncio.run(life._ask_image(a, "她自己的角色", "现在想做什么，附图是房间", picture))
    assert tried == ["expired", "works"] and "画面左侧有一张沙发" in eyes.prompts[-1]
    conns["m-third"] = conns[b["id"]]  # nobody left who can: she hears why
    with pytest.raises(gateway.ModelError, match="OAuth session expired"):
        asyncio.run(life._ask_image(a, "她自己的角色", "现在想做什么，附图是房间", picture))


def test_failed_model_turn_can_retry_its_unreceived_observation_at_next_pause(home):
    db, house, a, _, life, eyes = home

    async def unavailable(*args):
        raise gateway.ModelError("连接暂时不可用")

    life.ask = unavailable
    life.ask_image = unavailable
    assert run(life, a)["status"] == "failed"
    assert environment.pending(db, house, a, NOW)
    life.ask, life.ask_image = eyes.ask, eyes.ask_image
    assert run(life, a)["status"] == "done"
    assert len(eyes.captures) == 2

"""杀戮尖塔 (n4g-spire.md, G1): what she sees and may do, a session with its record and receipt, stopping, the
activity in her own time, starting it by hand, and the old game data coming over. The game is a small fake that
answers like CommunicationMod does."""

import asyncio
import json
import random

import pytest

from nookling import connections, homeclock, members, oldhome, owner, plugins
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import spire
from nookling.plugins.spire import game

PNG = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10])  # a PNG file's first bytes


class FakeGame:
    """A tiny Spire: the menu, one fight against a louse (two Strikes), the reward screen, then the map."""

    made: list = []

    def __init__(self, root, install, member, run_dir):
        self.state, self.hp, self.n, self.closed, self.run_dir = "menu", 10, 0, None, run_dir
        FakeGame.made.append(self)

    async def capture(self, observation):
        shot = self.run_dir / "screenshots" / f"frame-{observation['sequence']}.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        shot.write_bytes(PNG + b"pixels")
        return shot

    def observe(self):
        self.n += 1
        base = {"floor": 1, "act": 1, "current_hp": 80, "max_hp": 80, "gold": 99, "class": "IRONCLAD", "seed": 42}
        if self.state == "menu":
            payload = {"in_game": False, "available_commands": ["start"], "game_state": {}}
        elif self.state == "fight":
            payload = {"in_game": True, "available_commands": ["play", "end"], "game_state": {**base,
                "screen_type": "NONE", "room_phase": "COMBAT", "deck": [{"name": "Strike"}, {"name": "Defend"}],
                "combat_state": {"hand": [{"name": "Strike", "is_playable": True, "has_target": True, "type": "ATTACK"},
                                          {"name": "Defend", "is_playable": True, "has_target": False, "type": "SKILL"}],
                                 "draw_pile": [{"name": "Bash"}], "monsters": [{"name": "Louse", "current_hp": self.hp, "move_id": 3}]}}}  # fmt: skip
        elif self.state == "reward":
            payload = {"in_game": True, "available_commands": ["proceed"], "game_state": {**base,
                "screen_type": "COMBAT_REWARD", "room_phase": "COMPLETE", "gold": 110, "deck": [{"name": "Strike"}, {"name": "Defend"}]}}  # fmt: skip
        else:
            payload = {"in_game": True, "available_commands": ["choose"], "game_state": {**base, "floor": 2,
                "screen_type": "MAP", "room_phase": "COMPLETE", "choice_list": ["x=0", "x=1"], "gold": 110}}  # fmt: skip
        return {"sequence": self.n, "payload": {"ready_for_command": True, **payload}}

    async def start(self):
        return self.observe()

    async def act(self, observation, command):
        if command.startswith("start"):
            self.state = "fight"
        elif command.startswith("play 1"):
            self.hp -= 6
            if self.hp <= 0:
                self.state = "reward"
        elif command == "proceed":
            self.state = "map"
        return self.observe()

    async def close(self):
        self.closed = True
        return True


def chooser(*picks):
    """A fake model: the given actions in turn, then the first legal one each time."""
    picks = list(picks)
    asked = []

    async def decide(member, prompt):
        asked.append(prompt)
        if picks:
            return json.dumps({"action": picks.pop(0), "reason": "试试"})
        state = prompt.splitlines()[-1]  # the game state is the prompt's last line
        legal = json.loads(state)["legal_actions"] if "legal_actions" in state else []
        return '想了想：{"action": "%s", "reason": "就这个"}' % (legal[0]["id"] if legal else "end")

    decide.asked = asked
    return decide


SETTINGS = {"install_dir": "G:/Spire", "minutes": 20, "decisions": 10, "idle_minutes": 5}


def play(svc, **kw):
    return asyncio.run(
        svc.play("m-osaka", {**SETTINGS, **kw.pop("settings", {})}, automatic=kw.pop("automatic", True), **kw)
    )


def test_she_sees_the_game_but_not_what_it_hides():
    state = FakeGame(None, None, "m", None)
    state.state = "fight"
    payload = state.observe()["payload"]
    assert [a["id"] for a in game.legal_actions(payload)] == ["play 1 0", "play 2", "end"]
    seen = game.visible_state(payload)["game"]
    assert (
        "seed" not in seen and "draw_pile" not in seen["combat_state"] and seen["combat_state"]["draw_pile_count"] == 1
    )
    assert "move_id" not in seen["combat_state"]["monsters"][0]
    assert game.legal_actions({"ready_for_command": False, "available_commands": ["end"]}) == []
    assert game.parse_decision('好的```json\n{"action": "end"}\n```') == {"action": "end"}


def test_a_session_is_played_written_down_and_checked(tmp_path):
    svc = game.GameService(
        tmp_path, chooser("start ironclad 0", "play 9", "play 1 0"), process=FakeGame, idle=lambda: 9999
    )
    receipt = play(svc, settings={"decisions": 5})
    assert (receipt["status"], receipt["stopped_because"], receipt["actions"]) == ("paused", "decision_limit", 5)
    assert receipt["battles_won"] == [1] and receipt["checkpoint_available"] and FakeGame.made[-1].closed
    assert receipt["first"]["floor"] == 1 and receipt["last"]["floor"] == 2
    events = svc.events(receipt)  # the record checks out against its hash
    assert [e["command"] for e in events] == ["start ironclad 0", "play 1 0", "play 1 0", "proceed", "choose 0"]
    assert "不在这一步的可选动作里" in svc.decide.asked[2]  # "play 9" wasn't on offer: asked again
    assert "[你这次刚做过的]" in svc.decide.asked[-1] and "Strike → Louse" in svc.decide.asked[-1]
    assert "seed" not in json.dumps(events)
    assert "打赢 1 场" in game.summary(receipt) and "第 2 层" in game.summary(receipt)
    trace = tmp_path / "runs" / receipt["id"] / "actions.jsonl"
    trace.write_text(trace.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")  # changed afterwards
    with pytest.raises(game.GameError, match="对不上"):
        svc.events(receipt)


def test_she_stops_when_the_owner_comes_back_or_the_budget_runs_out(tmp_path):
    idle = iter([9999, 9999, 3])  # the owner touches the mouse before her second step
    svc = game.GameService(tmp_path, chooser(), process=FakeGame, idle=lambda: next(idle, 3))
    assert play(svc)["stopped_because"] == "owner_returned"
    svc = game.GameService(tmp_path, chooser(), process=FakeGame, idle=lambda: 3)
    assert play(svc, automatic=False)["actions"] == 10  # started by the owner: no waiting for idle
    svc = game.GameService(tmp_path, chooser(), process=FakeGame, idle=lambda: 9999)
    assert play(svc, budget_ok=lambda: "今天的后台调用已经用完了")["stopped_because"].startswith("budget")
    svc = game.GameService(
        tmp_path, chooser("end", "nonsense", "nonsense", "nonsense"), process=FakeGame, idle=lambda: 9999
    )
    stuck = play(svc)
    assert stuck["status"] == "error" and "没有的动作" in stuck["stopped_because"] and stuck["checkpoint_available"]


# ---- as something she does in her own time ----


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    homeclock.set_zone(d, "Asia/Shanghai")
    yield d
    d.close()
    spire._services.clear()


def household(db, monkeypatch, decide):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    house = House(db, rng=random.Random(1))
    house.ensure(members.all_(db))
    svc = game.GameService(spire.root(db), decide, process=FakeGame, idle=lambda: 9999)
    svc.state = {"by_owner": False}
    spire._services[spire.root(db)] = svc
    monkeypatch.setattr(spire, "installed", lambda path: bool(path))
    monkeypatch.setattr(game, "idle_seconds", lambda: 9999)
    plugins.switch(db, "spire", True)

    async def ask(member, system, prompt):
        ask.prompts.append(prompt)
        return json.dumps({"action": "spire", "reason": "想打一局"} if "现在想做什么" in prompt else {})

    ask.prompts = []
    chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001))
    life = Life(db, house, chat, ask=ask)
    return life, a, ask


def test_settings_say_who_may_play_and_for_how_long(db, monkeypatch):
    life, a, _ = household(db, monkeypatch, chooser())
    view = spire.Settings.change(db, {"members": [a["id"]], "install_dir": "G:/Spire", "minutes": 15})
    assert (view["members"], view["minutes"], view["installed"]) == ([a["id"]], 15, True)
    for bad in ({"members": ["m-nobody"]}, {"minutes": 99}, {"decisions": "lots"}):
        with pytest.raises(ValueError):
            spire.Settings.change(db, bad)
    monkeypatch.setattr(spire, "installed", lambda path: False)
    with pytest.raises(ValueError, match="没找到"):
        spire.Settings.change(db, {"install_dir": "C:/nothing"})


def test_she_chooses_to_play_and_does_it_at_a_computer(db, monkeypatch):
    life, a, ask = household(db, monkeypatch, chooser())
    spire.Settings.change(db, {"members": [a["id"]], "install_dir": "G:/Spire", "decisions": 3, "autoplay": True})
    done = asyncio.run(life.run(members.get(db, a["id"])))
    assert (done["status"], done["action"], done["label"]) == ("done", "spire", "玩《杀戮尖塔》")
    assert done["summary"].startswith("玩了一会儿《杀戮尖塔》（3 步）") and done["ref"].startswith("game:")
    assert "- spire：玩一会儿《杀戮尖塔》" in ask.prompts[0]
    seat = life.house.where[a["id"]]
    kind = life.house.all_kinds()[next(p for p in life.house.pieces if p["id"] == seat["piece"])["type"]]
    assert kind["category"] == "computer" and seat["does"] == "play"
    monkeypatch.setattr(game, "idle_seconds", lambda: 30)  # someone at the computer: not offered
    assert "spire" not in life.plugin_menu(members.get(db, a["id"]))
    spire.Settings.change(db, {"autoplay": False})
    monkeypatch.setattr(game, "idle_seconds", lambda: 9999)
    assert "spire" not in life.plugin_menu(members.get(db, a["id"]))


def test_the_owner_starts_a_session_for_her(db, monkeypatch):
    life, a, _ = household(db, monkeypatch, chooser())
    spire.Settings.change(db, {"members": [a["id"]], "install_dir": "G:/Spire", "decisions": 2})
    done = asyncio.run(life.do(members.get(db, a["id"]), "spire", trigger="主人让她玩"))
    assert done["status"] == "done" and done["reason"] == "主人让她玩"
    receipt = spire.service(db).receipts()[0]
    assert receipt["automatic"] is False and receipt["actions"] == 2
    spire.Settings.change(db, {"members": []})
    refused = asyncio.run(life.do(members.get(db, a["id"]), "spire", trigger="主人让她玩"))
    assert refused["status"] == "failed" and "没有被允许" in refused["reason"]


def test_the_old_game_data_comes_over(tmp_path, monkeypatch):
    old = tmp_path / "old"
    (old / "games" / "slay-the-spire" / "runtime" / "jre").mkdir(parents=True)
    (old / "games" / "slay-the-spire" / "runtime" / "desktop-1.0.jar").write_bytes(b"jar")
    (old / "games" / "slay-the-spire" / "setup").mkdir()
    (old / "games" / "slay-the-spire" / "setup" / "asset-manifest.json").write_text("{}", encoding="utf-8")
    save = old / "games" / "slay-the-spire" / "profiles" / "osaka"
    (save / "saves").mkdir(parents=True)
    (save / "saves" / "IRONCLAD.autosave").write_text("floor 3", encoding="utf-8")
    (save / "jre").mkdir()  # linked runtime: not copied, made again
    (old / "games" / "permissions.json").write_text(json.dumps({"enabled": True, "members": ["osaka", "gone"],
        "install_dir": "G:/Spire", "minutes": 20, "decisions": 500, "autoplay": True, "idle_minutes": 5}), encoding="utf-8")  # fmt: skip
    (old / "settings.json").write_text(
        json.dumps({"participants": [{"id": "osaka", "name": "大阪", "kind": "none"}]}), encoding="utf-8"
    )
    home = tmp_path / "home"
    home.mkdir()
    db = Database.open(home)
    try:
        report = oldhome.run(db, old, write=True)
        osaka = members.all_(db)[0]["id"]
        new = spire.root(db)
        assert (new / "runtime" / "desktop-1.0.jar").read_bytes() == b"jar"
        assert (new / "setup" / "asset-manifest.json").is_file()
        assert (new / "profiles" / osaka / "saves" / "IRONCLAD.autosave").read_text(encoding="utf-8") == "floor 3"
        assert not (new / "profiles" / osaka / "jre").exists()
        s = spire.settings(db)
        assert (s["members"], s["decisions"], s["autoplay"]) == ([osaka], 150, True)  # 500 steps: the most allowed
        assert "spire" in plugins.enabled(db) and any("杀戮尖塔" in t for t in report.todo)
        assert report.counts["杀戮尖塔的存档"] == 1
    finally:
        db.close()


# ---- remembering a climb (G2) ----

DECK = [{"id": c, "name": c} for c in ("Strike", "Body Slam", "Shrug It Off", "Power Through")]


def fight(floor, monster, hp_before, hp_after, died=False):
    """One recorded step: a card played in a fight on this floor, and how it ended."""
    side = {"floor": floor, "act": 1, "max_hp": 80, "class": "IRONCLAD", "deck": DECK}
    before = {**side, "current_hp": hp_before, "room_phase": "COMBAT", "screen_type": "NONE",
              "combat_state": {"hand": [{"id": "Body Slam", "name": "Body Slam"}], "monsters": [{"name": monster, "current_hp": 30, "max_hp": 30}]}}  # fmt: skip
    after = {**side, "current_hp": 0 if died else hp_after, "room_phase": "COMPLETE",
             "screen_type": "GAME_OVER" if died else "COMBAT_REWARD"}  # fmt: skip
    return {"command": "play 1 0", "reason": "格挡流的关键牌", "before": {"in_game": True, "game": before},
            "after": {"in_game": True, "game": after}, "error": None}  # fmt: skip


def session(root, rid, member, events, *, first_floor, over=False, at=1000.0):
    import hashlib

    run = root / "runs" / rid
    run.mkdir(parents=True)
    raw = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events).encode("utf-8")
    (run / "actions.jsonl").write_bytes(raw)
    receipt = {"id": rid, "member": member, "started_at": at, "actions": len(events), "first": {"floor": first_floor},
               "status": "finished" if over else "paused", "stopped_because": "game_over" if over else "time_limit",
               "game_over": {"victory": False} if over else {}, "trace_sha256": hashlib.sha256(raw).hexdigest()}  # fmt: skip
    (run / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    return receipt


def test_a_finished_climb_becomes_what_she_remembers(db):
    from nookling import memory
    from nookling.plugins.spire import memories

    m = members.add(db, {"name": "大阪", "persona": "好胜"})["id"]
    svc = game.GameService(spire.root(db), None)
    session(svc.root, "r1", m, [fight(0, "Cultist", 80, 70)], first_floor=0, at=1.0)  # played before climbs were kept
    last = session(svc.root, "r2", m, [fight(9, "Jaw Worm", 50, 40), fight(10, "Jaw Worm", 40, 0, died=True)],
                   first_floor=9, over=True, at=2.0)  # fmt: skip

    async def write(member, prompt):
        assert "Jaw Worm" in prompt and "大阪" in prompt
        return json.dumps([
            {"kind": "遭遇", "subject": "Jaw Worm", "feeling": "不服", "intensity": 0.6, "story": "第 10 层被 Jaw Worm 磨死了"},
            {"kind": "时刻", "subject": "Lagavulin", "feeling": "后怕", "intensity": 0.9, "story": "差点被 Lagavulin 打死"},  # never met
        ], ensure_ascii=False)  # fmt: skip

    kept = asyncio.run(memories.after_session(db, svc, last, write, lambda mid: ("大阪", "好胜")))
    assert [b["story"] for b in kept] == ["第 10 层被 Jaw Worm 磨死了"]
    climbs = memories.Climbs(svc.root)
    ((cid, climb),) = climbs.climbs.items()
    assert climb["receipts"] == ["r1", "r2"] and climb["ended"] and climb["remembered"]  # the older one joined it
    row = db.one("SELECT * FROM memories WHERE member = ? AND layer = 'experience'", (m,))
    assert row["text"] == "玩《杀戮尖塔》：第 10 层被 Jaw Worm 磨死了（不服）" and row["source"] == f"杀戮尖塔：{cid}"
    assert (
        climbs.opinions[m]["builds"]["格挡"]["tries"] == 1
        and climbs.opinions[m]["monsters"]["Jaw Worm"]["killed_me"] == 1
    )

    # the same monster again, and her model unreachable: plain words, and now a grudge in her views
    again = session(svc.root, "r3", m, [fight(0, "Jaw Worm", 80, 0, died=True)], first_floor=0, over=True, at=3.0)

    async def down(member, prompt):
        raise RuntimeError("连不上")

    kept = asyncio.run(memories.after_session(db, svc, again, down, lambda mid: ("大阪", "好胜")))
    assert kept[0]["story"] == "第 0 层死在 Jaw Worm 手里" and kept[0]["feeling"] == "记仇"
    views = {
        r["topic"]: r["text"] for r in db.all("SELECT * FROM memories WHERE member = ? AND layer = 'knowledge'", (m,))
    }
    assert "跟 Jaw Worm 有仇（被它打死过 2 次）" in views["Jaw Worm"] and "最喜欢格挡流" in views["格挡流"]
    assert "跟 Jaw Worm 有仇" in memories.Climbs(svc.root).profile(m)  # it goes with her next game
    assert asyncio.run(memories.after_session(db, svc, again, down, lambda mid: ("大阪", ""))) == []  # once
    assert (
        len(memory.listing(db, member=m, layer="experience")) == 3
    )  # the first climb's, and two plain ones (death, build)


def test_a_story_must_hold_up_against_the_record():
    from nookling.plugins.spire import memories, story

    sig = story.signals([fight(9, "Jaw Worm", 50, 40), fight(10, "Jaw Worm", 40, 0, died=True)], {"victory": False})
    assert sig["died"] and sig["killer"] == ["Jaw Worm"] and sig["build"]["name"] == "格挡" and sig["build"]["formed"]
    assert memories.checked("第 10 层被 Jaw Worm 磨死了", sig)
    assert not memories.checked("第 11 层被 Jaw Worm 磨死了", sig)  # no such floor
    assert not memories.parse("not json", sig) and story.worth_remembering(sig)


def test_a_climb_she_was_in_the_middle_of_comes_over(tmp_path):
    from nookling.plugins.spire import memories

    old = tmp_path / "old"
    root = old / "games" / "slay-the-spire"
    (root / "runtime").mkdir(parents=True)
    session(root, "old-r1", "osaka", [fight(5, "Cultist", 80, 60)], first_floor=0)
    (old / "game_memories.json").write_text(json.dumps({"climbs": {"c_old-r1": {"member": "osaka", "receipts": ["old-r1"],
        "ended": False, "started_at": 1.0}}, "opinions": {"osaka": {"builds": {}, "monsters": {}, "wanted": {}, "best_floor": 12, "climbs": 2}}}), encoding="utf-8")  # fmt: skip
    (old / "settings.json").write_text(
        json.dumps({"participants": [{"id": "osaka", "name": "大阪", "kind": "none"}]}), encoding="utf-8"
    )
    (tmp_path / "home").mkdir()
    db = Database.open(tmp_path / "home")
    try:
        oldhome.run(db, old, write=True)
        osaka = members.all_(db)[0]["id"]
        new = spire.root(db)
        climbs = memories.Climbs(new)
        assert climbs.climbs["c_old-r1"]["member"] == osaka and climbs.opinions[osaka]["best_floor"] == 12
        receipt = json.loads((new / "runs" / "old-r1" / "receipt.json").read_text(encoding="utf-8"))
        assert receipt["member"] == osaka
        assert len(game.GameService(new, None).events(receipt)) == 1  # its record still checks out
    finally:
        db.close()


# ---- playing together (G3) ----


class Company:
    """What playing together can do, for a test: who is there, what each says (scripted), what was posted."""

    def __init__(self, answers):
        self.names = {"m-osaka": "大阪", "m-azi": "阿紫", "m-out": "小蓝"}
        self.answers, self.asked, self.bubbles, self.posted, self.lines = answers, [], [], [], []
        self.here, self.chat = set(), []

    async def ask(self, member, prompt):
        self.asked.append((member, prompt))
        queue = self.answers[member]
        return json.dumps(queue.pop(0) if queue else {}, ensure_ascii=False)

    def present(self, member, watching=False):
        return member != "m-out"

    def came(self, peer):
        self.here.add(peer)

    def left(self, peer):
        self.here.discard(peer)

    def said(self, member, text):
        self.bubbles.append((member, text))

    def kept(self, player, peer, subject, lines, talk_id):
        self.lines = list(lines)
        return talk_id or 1

    def can_share(self, member):
        return True

    def post(self, member, text, shot):
        self.posted.append((member, text, shot.read_bytes()[:4]))
        self.chat.append({"name": "阿紫", "text": "哈哈这虱子好小"})
        return {"id": 1}

    def heard(self, since):
        return self.chat

    async def wait_chat(self):
        return None


def test_she_invites_someone_to_watch_talks_and_shares_a_moment(tmp_path):
    from nookling.plugins.spire import social

    company = Company({
        "m-osaka": [{"peer": "阿紫", "message": "来看我打虱子！"}],
        "m-azi": [{"message": "好呀，先用 Strike 打它", "stay": True}, {"message": "打得好", "stay": True}],
    })  # fmt: skip
    svc = game.GameService(
        tmp_path, chooser("start ironclad 0", "play 1 0", "share", "pause"), process=FakeGame, idle=lambda: 9999
    )
    svc.decide.share = True
    orig = svc.decide

    async def decide(member, prompt):  # the share comes with her own words
        raw = await orig(member, prompt)
        return (
            raw.replace('"action": "share"', '"action": "share", "message": "看这只虱子"') if '"share"' in raw else raw
        )

    svc.decide = decide
    receipt = play(svc, social=lambda m, run_dir: social.Together(m, run_dir, company))
    assert receipt["stopped_because"] == "chose_to_stop" and "她自己不想玩了" in game.summary(receipt)
    assert receipt["companions"] == ["m-azi"] and receipt["shared_moments"] == 1 and receipt["social_sha256"]
    assert [(line["name"], line["text"]) for line in company.lines][:2] == [
        ("大阪", "来看我打虱子！"),
        ("阿紫", "好呀，先用 Strike 打它"),
    ]
    assert company.posted == [("m-osaka", "看这只虱子", PNG[:4])] and not company.here  # she went home at the end
    assert "小蓝" not in company.asked[0][1]  # not at home: not someone to ask
    assert "哈哈这虱子好小" in orig.asked[-1]  # what the family said came back to her, in her next decision
    assert receipt["actions"] == 2  # talking and sharing aren't game moves


def test_playing_together_in_the_house(db, monkeypatch):
    from nookling import memory

    life, a, _ = household(db, monkeypatch, chooser("start ironclad 0", "share", "pause"))
    b = members.add(db, {"name": "阿紫", "connection_id": members.get(db, a["id"])["connection_id"]})
    life.house.ensure(members.all_(db))
    svc = spire.service(db)
    answers = {a["id"]: [{"peer": "阿紫", "message": "来陪我玩一局？"}], b["id"]: [{"message": "来了", "stay": True}]}

    async def write(member, prompt):
        queue = answers.get(member, [])
        return json.dumps(queue.pop(0) if queue else {"message": ""}, ensure_ascii=False)

    svc.write = write
    orig = svc.decide

    async def decide(member, prompt):
        raw = await orig(member, prompt)
        return (
            raw.replace('"action": "share"', '"action": "share", "message": "看我的开局"') if '"share"' in raw else raw
        )

    svc.decide = decide
    spire.Settings.change(db, {"members": [a["id"]], "install_dir": "G:/Spire"})
    seen = []
    life.tell = seen.append

    async def go():
        done = await life.do(members.get(db, a["id"]), "spire", trigger="主人让她玩")
        await life.chat.wait_idle()
        return done

    done = asyncio.run(go())
    assert done["status"] == "done"
    talk = db.one("SELECT * FROM talks ORDER BY id DESC LIMIT 1")
    assert json.loads(talk["members"]) == [a["id"], b["id"]] and "一起玩杀戮尖塔" in talk["subject"]
    assert [m["text"] for m in json.loads(talk["messages"])] == ["来陪我玩一局？", "来了"]
    assert any(e["type"] == "say" and e["text"] == "来了" for e in seen)  # bubbles in the house
    shared = db.one("SELECT * FROM messages WHERE speaker = ? AND image LIKE 'spire-%'", (a["id"],))
    assert shared["text"] == "看我的开局" and (db.path.parent / "images" / shared["image"]).is_file()
    for who in (a["id"], b["id"]):
        assert any("一起玩《杀戮尖塔》" in m["text"] for m in memory.listing(db, member=who, layer="experience"))
    assert b["id"] not in life.active and life.house.where[b["id"]].get("why") != "activity"  # free again

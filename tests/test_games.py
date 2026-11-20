"""The game table: 猜词 and 五子棋, the home keeping the rules (lively.md, 96)."""

import asyncio
import json
import random

import pytest

from nookling import budget, connections, homeclock, ledger, members, owner, plugins
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.house import House
from nookling.life import Life
from nookling.plugins import games
from nookling.plugins.games import rules

NOW = 1_800_000_000.0


class Model:
    """Each of them answers by what she is asked: whether she comes, what she says of a word, a guess, a move."""

    def __init__(self, db, conn):
        self.db, self.conn = db, conn
        self.decides = {"action": "rest", "reason": "累了"}
        self.comes = {}  # name -> True / False
        self.clues = {}  # name -> [what she says of the word, in turn]
        self.guesses = {}  # name -> [guess, in turn]
        self.moves = {}  # name -> [move, in turn]
        self.asked = []  # (name, which kind of question)

    async def __call__(self, member, system, prompt):
        name = member["name"]
        ledger.record(self.db, self.conn, "m", ledger.Usage(output_tokens=10), purpose="life", by_owner=False,
                      member=member["id"], ms=1)  # fmt: skip
        if "现在想做什么" in prompt:
            return json.dumps(self.decides, ensure_ascii=False)
        if "叫你去" in prompt:
            self.asked.append((name, "invite"))
            return json.dumps({"come": self.comes.get(name, True), "message": "好呀" if self.comes.get(name, True)
                               else "我这会儿想看会儿书"}, ensure_ascii=False)  # fmt: skip
        if "这一轮你出题" in prompt:
            self.asked.append((name, "clue"))
            said = self.clues.get(name) or ["放在厨房里，冷冰冰的，开门会亮灯"]
            return json.dumps({"clue": said.pop(0) if len(said) > 1 else said[0], "say": ""}, ensure_ascii=False)
        if "猜猜是什么" in prompt:
            self.asked.append((name, "guess"))
            said = self.guesses.get(name) or ["冰箱"]
            return json.dumps({"guess": said.pop(0) if len(said) > 1 else said[0], "say": ""}, ensure_ascii=False)
        if "下一步下在哪" in prompt:
            self.asked.append((name, "move"))
            self.boards = [*getattr(self, "boards", []), prompt]
            return json.dumps({"move": self.moves[name].pop(0), "say": "到你了" if name == "大阪" else ""},
                              ensure_ascii=False)  # fmt: skip
        return "{}"


@pytest.fixture
def home(tmp_path, monkeypatch):
    clock = lambda: NOW  # noqa: E731
    monkeypatch.setattr(budget, "clock", clock)
    monkeypatch.setattr(ledger, "clock", clock)
    monkeypatch.setattr(games.things, "clock", clock)
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    plugins.switch(db, "games", True)
    conn = connections.add(
        db,
        {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m", "price_in": 1, "price_out": 1},
    )
    made = [members.add(db, {"name": n, "connection_id": conn["id"]}) for n in ("大阪", "阿紫", "小满")]
    house = House(db, now=clock, rng=random.Random(1))
    house.ensure(members.all_(db))
    model = Model(db, conn)
    chat = Conversation(db, ask=model, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
    life = Life(db, house, chat, ask=model, tell=lambda event: None, now=clock, rng=random.Random(3))
    yield db, life, *made, model
    db.close()


def decide(life, member, **decision):
    life.ask.decides = decision

    async def go():
        done = await life.run(members.get(life.db, member["id"]))
        await life.chat.wait_idle()
        return done

    return asyncio.run(go())


def memories(db, member):
    return [r["text"] for r in db.all("SELECT text FROM memories WHERE member = ? ORDER BY id", (member["id"],))]


def talk(db, ref):
    return json.loads(db.one("SELECT messages FROM talks WHERE id = ?", (int(ref.split(":")[1]),))["messages"])


def test_the_rules():
    assert rules.right(("冰箱",), "冰箱") and rules.right(("冰箱",), "是冰箱吧！") and rules.right(("下雪", "雪"), "雪")
    assert not rules.right(("下雪", "雪"), "雪人") and not rules.right(("冰箱",), "")
    assert not rules.right(("冰箱",), "柜子")
    assert rules.leaks(("冰箱",), "冰 箱里很冷") and not rules.leaks(("面条", "面"), "面粉做的，长长的")
    board = rules.Board()
    assert board.parse("e5") == (4, 4) and board.parse("5E") == (4, 4) and board.parse("Z9") is None
    assert board.place("E5", rules.BLACK) == "E5"
    with pytest.raises(ValueError, match="已经有子了"):
        board.place("E5", rules.WHITE)
    for move in ("E6", "E7", "E8"):
        board.place(move, rules.BLACK)
    assert not board.five(rules.BLACK)
    board.place("E9", rules.BLACK)
    assert board.five(rules.BLACK) and board.text().splitlines()[0] == "   A B C D E F G H I"
    assert games.which("五子棋") == games.GOMOKU and games.which("猜词") == games.GUESS
    assert games.which("下棋") == games.GOMOKU and games.which("跳棋") == games.which("") == ""


def test_gomoku_she_asks_one_who_comes_and_the_home_says_who_won(home):
    db, life, a, b, c, model = home
    model.moves = {"大阪": ["E5", "E6", "E7", "E8", "E9"], "阿紫": ["E5", "A1", "A2", "A3", "A4"]}
    done = decide(life, a, action="game", reason="想下棋", game="五子棋", peer="阿紫")
    assert (done["status"], done["action"]) == ("done", "game")
    assert done["summary"] == "叫阿紫来玩五子棋，大阪连成五个，赢了"
    assert ("小满", "invite") not in model.asked  # 五子棋 is for two: only the one she named
    assert "你刚才写的不行：E5 已经有子了" in model.boards[2]  # 阿紫 tried a point that was taken, and was asked again
    lines = talk(db, done["ref"])
    assert [x["text"] for x in lines if x.get("kind") == "move"][:3] == ["【落子】E5", "【落子】A1", "【落子】E6"]
    (board,) = [x for x in lines if x.get("kind") == "board"]
    assert board["member"] == "" and board["text"].splitlines()[5].startswith(" 5 ")
    assert lines[-1]["text"] == "这局大阪连成五个，赢了（9 手）"
    assert memories(db, a)[-1].startswith("和阿紫在客厅玩五子棋，大阪连成五个，赢了；你赢了")
    assert memories(db, b)[-1].startswith("和大阪在客厅玩五子棋，大阪连成五个，赢了；你输了")
    assert memories(db, c) == []
    assert b["id"] not in life.active and life.house.where[a["id"]]["room"] == life.house.where[b["id"]]["room"]


def test_guessing_words_round_the_table(home, monkeypatch):
    db, life, a, b, c, model = home
    monkeypatch.setattr(rules, "pick", lambda rng, used: ("冰箱",))
    model.clues = {"大阪": ["就是冰箱", "放在厨房里，冷冰冰的"]}  # said the word: asked again
    model.guesses = {"阿紫": ["柜子"], "小满": ["冰箱"]}
    done = decide(life, a, action="game", reason="无聊", game="猜词")
    assert done["status"] == "done" and done["summary"].startswith("叫阿紫、小满来玩猜词，")
    lines = talk(db, done["ref"])
    texts = [x["text"] for x in lines]
    assert "【提示】就是冰箱" not in texts and "【提示】放在厨房里，冷冰冰的" in texts
    assert "小满猜中了「冰箱」，小满和大阪各得一分" in texts
    assert [n for n, kind in model.asked if kind == "clue"] == ["大阪", "大阪", "阿紫", "小满"]  # each in turn
    assert texts[-1] == "这局大阪赢了（大阪 3，阿紫 1，小满 2）"  # she guessed both of the others' too
    assert "你出的「冰箱」小满猜中了" in memories(db, a)[-1]


def test_one_who_would_rather_not_says_so_and_nobody_plays(home):
    db, life, a, b, c, model = home
    model.comes = {"阿紫": False}
    done = decide(life, a, action="game", reason="想下棋", game="五子棋", peer="阿紫")
    assert done["status"] == "done"
    assert done["summary"] == "想叫阿紫来玩五子棋，阿紫说「我这会儿想看会儿书」，没玩成"
    assert memories(db, b) == ["大阪叫我去玩五子棋，我这回没去"] and b["id"] not in life.active


def test_nobody_free_is_not_asked(home):
    db, life, a, b, c, model = home
    life.house.lie_down(b["id"])
    done = decide(life, a, action="game", reason="想下棋", game="五子棋", peer="阿紫")
    assert done["status"] == "failed" and done["reason"] == "想叫人来玩五子棋，可这会儿没有能来的（阿紫在睡觉）"
    assert ("阿紫", "invite") not in model.asked
    done = decide(life, a, action="game", reason="想玩", game="跳棋")
    assert done["status"] == "failed" and "猜词还是五子棋" in done["reason"]


def test_her_menu_offers_it_until_she_has_asked_three_times(home):
    db, life, a, b, c, model = home
    assert "今天还能叫 3 回" in games._line(db, a)
    for _ in range(games.PER_DAY):
        model.moves = {"大阪": ["认输"], "阿紫": []}
        assert decide(life, a, action="game", reason="下棋", game="五子棋", peer="阿紫")["summary"].endswith(
            "大阪认输，阿紫赢了"
        )
    assert games._line(db, a) is None

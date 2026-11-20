"""游戏桌 (lively.md, 96): games two or more of them play together, the home keeping the rules.

Each of them could play 《杀戮尖塔》 by herself, and nothing with the others. Now one of them asks the others who
are free to come and play; each is asked where she is and may say not this time. They sit down together where the
family gathers and take turns, each turn one answer of hers, with a word to the table if she likes (it shows over
her head). The rules, the score and who won are the home's (rules.py), so nobody has to take anyone's word for it.
What was said and played is kept like a private talk, for the owner to open in the 动态; each remembers the game.

The games so far: 猜词 (one says what a word is without saying it, the others guess) and 五子棋 (two of them on a
nine by nine board).
"""

from __future__ import annotations

import json
import random
import re

from ... import budget, homeclock, members, things
from ...db import Database
from ...house import House
from .. import Activity, Plugin
from . import rules

PER_DAY = 3  # games she starts in a day, at most: each turn is one answer of hers, and her day's energy pays for it
MOST_PLAYERS = 4  # at the table for 猜词, her included
ROUNDS = 3  # 猜词: each of them says a word in turn, this many rounds at most
CLUES = 2  # 猜词: what she says of the word, then one more if nobody has it
TRIES = 2  # an answer that breaks the rules is asked for again, once

GUESS, GOMOKU = "guess", "gomoku"
NAMES = {GUESS: "猜词", GOMOKU: "五子棋"}
ABOUT = {
    GUESS: "猜词：轮流出题，家里悄悄给出题的人一个词，她用话描述、不能说出这个词，别人来猜；"
    "先猜中的人和出题的人各得一分。",
    GOMOKU: f"五子棋：两个人，9×9 的小棋盘，黑先白后，谁先连成五个（横竖斜都算）谁赢；"
    f"下满 {rules.MOST_MOVES} 子还没分出来就算平局。",
}

INVITED = """\
{who}叫你去{room}一起玩{game}{others}。{doing}
{about}
想去就 come 写 true；这会儿不想玩、想接着做自己的事，就写 false，没关系。message 写你回她的一句话，短短的。
只输出一个 JSON 对象：{{"come": true, "message": ""}}"""

DESCRIBE = """\
你们在{room}玩猜词，这一轮你出题。家里悄悄给你的词是「{word}」，只有你知道。
{table}
用一两句话描述它（{most} 字以内）让大家猜：可以说它长什么样、在哪儿见到、拿来干什么、你和它的什么事，
就是不能说出「{word}」。{more}
想顺口跟大家说句话，写在 say 里，短短的，不说也行。
只输出一个 JSON 对象：{{"clue": "", "say": ""}}"""

GUESSING = """\
你们在{room}玩猜词，这一轮是{who}出题。
{table}
{who}说：
{clues}
{tried}猜猜是什么，guess 写一个词（{most} 字以内）。想顺口说句话写在 say 里，短短的，不说也行。
只输出一个 JSON 对象：{{"guess": "", "say": ""}}"""

MOVE = """\
你在{room}和{other}下五子棋，你执{color}。9×9 的棋盘，谁先连成五个（横竖斜都算）谁赢。
现在的棋盘（● 黑，○ 白，· 空；列 A 到 I，行 1 到 9）：
{board}
{last}{wrong}
下一步下在哪，move 写一个空着的点，比如 E5；不想下了就写「认输」。想顺口跟{other}说句话写在 say 里，短短的，不说也行。
只输出一个 JSON 对象：{{"move": "", "say": ""}}"""

TABLE = "桌上"  # who says what the home says at the table, in the record
_SPLIT = re.compile(r"[、,，和跟与及\s]+")
_GIVE_UP = re.compile(r"认输|投降|不下了")


def which(said) -> str:
    """The game she means, by its name or its word; '' if none of them."""
    text = str(said or "").strip().lower()
    for word, name in NAMES.items():
        if text in (word, name) or name in text:
            return word
    return GOMOKU if text in ("下棋", "棋") else GUESS if "猜" in text else ""  # not 跳棋, not 象棋


def _started_today(db: Database, mid: str, now: float) -> int:
    row = db.one(
        "SELECT count(*) AS n FROM activities WHERE member = ? AND action = 'game' AND status = 'done' AND at >= ?",
        (mid, homeclock.start_of_day(db, now)),
    )
    return row["n"]


def _line(db: Database, member: dict) -> str | None:
    left = PER_DAY - _started_today(db, member["id"], things.clock())
    if left <= 0:
        return None
    return (
        "叫有空的家人来一起玩桌上的游戏：猜词（两到四个人，轮流出题，用话描述一个词让别人猜）、"
        f'五子棋（两个人）。加 "game": "猜词" 或 "五子棋"，"peer" 写想叫谁（几个人用顿号隔开，不写就叫有空的）。'
        f"她们可能在忙、睡了，也可能这回不想玩。家里管规则和输赢。今天还能叫 {left} 回。"
    )


def _free(life, m: dict) -> str:
    """Why she can't come to the table just now; '' if she can."""
    w = life.house.where.get(m["id"])
    if not w or w.get("pose") == "out" or not m.get("at_home"):
        return "不在家"
    if w.get("pose") == "lie" or w.get("why") in House.ASLEEP:
        return "在睡觉"
    if m["id"] in life.active or m["id"] in life.chat.thinking:
        return "在忙"
    if not m.get("connection_id") or budget.background_ok(life.db, m["id"], present=True):
        return "这会儿歇着"
    return ""


def _whom(life, member: dict, game: str, said) -> tuple[list[dict], list[str]]:
    """Whom she asks to the table, and why the others she named can't come."""
    everyone = [m for m in members.all_(life.db) if m["id"] != member["id"]]
    names = [n for n in _SPLIT.split(str(said or "")) if n and n not in ("大家", "她们", "有空的")]
    named = [m for m in everyone if any(n == m["name"] or n in m["name"] for n in names)]
    cannot = [f"{m['name']}{why}" for m in named if (why := _free(life, m))]
    pool = [m for m in (named or everyone) if not _free(life, m)]
    return pool[: 1 if game == GOMOKU else MOST_PLAYERS - 1], cannot


async def _invite(life, member: dict, guest: dict, game: str, room: str, others: list[dict], family) -> dict:
    """She is asked where she is, and says whether she comes."""
    w = life.house.where.get(guest["id"], {})
    busy = w.get("doing") and life.now() < w.get("until", 0)
    with_ = [m["name"] for m in others if m["id"] != guest["id"]]
    prompt = INVITED.format(
        who=member["name"],
        room=life.house.room(room).get("name") or "客厅",
        game=NAMES[game],
        others=f"，还叫了{'、'.join(with_)}" if with_ else "",
        doing=f"你正在{w['doing'].removeprefix('在')}。" if busy else "",
        about=ABOUT[game],
    )
    from ...life import Failed

    try:
        said = await life._json(guest, family, prompt)
    except Failed:
        said = {}
    come = said.get("come")
    return {
        "come": come is True or str(come).strip().lower() in ("true", "yes", "1"),
        "message": _words(said.get("message"), 80),
    }


def _words(value, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


class Table:
    """One game at the table: who plays, what is said, the record kept as a talk."""

    def __init__(self, life, players: list[dict], room: str, game: str):
        self.life, self.players, self.room, self.game = life, players, room, game
        self.room_name = life.house.room(room).get("name") or "客厅"
        self.family = [m for m in members.all_(life.db) if m["at_home"]]
        self.lines: list[dict] = []

    def said(self, who: dict | None, text: str, **more) -> None:
        if not text:
            return
        self.lines.append({"member": who["id"] if who else "", "text": text, "at": self.life.now(), **more})
        if who is not None:
            self.life.tell({"type": "say", "member": who["id"], "text": text})

    async def ask(self, who: dict, prompt: str) -> dict:
        from ...life import Failed

        try:
            return await self.life._json(who, self.family, prompt)
        except Failed:
            return {}

    def keep(self) -> int:
        ids = [m["id"] for m in self.players]
        return self.life.db.execute(
            "INSERT INTO talks (at, members, subject, messages) VALUES (?, ?, ?, ?)",
            (
                self.lines[0]["at"] if self.lines else self.life.now(),
                json.dumps(ids),
                f"玩{NAMES[self.game]}",
                json.dumps(self.lines, ensure_ascii=False),
            ),
        ).lastrowid


async def _guess(table: Table, rng: random.Random) -> tuple[str, dict[str, str]]:
    """猜词. Returns how it ended, and what each one remembers of it."""
    players = table.players
    score = {m["id"]: 0 for m in players}
    used: set[str] = set()
    mine: dict[str, list[str]] = {m["id"]: [] for m in players}

    def standing() -> str:
        return (
            "一起玩的有："
            + "、".join(m["name"] for m in players)
            + "。现在的分数："
            + "，".join(f"{m['name']} {score[m['id']]}" for m in players)
        )

    for describer in players[: min(ROUNDS, len(players))]:
        word = rules.pick(rng, used)
        used.add(word[0])
        guessers = [m for m in players if m is not describer]
        table.said(None, f"{describer['name']}出题（词是「{word[0]}」）")
        clues: list[str] = []
        tried: list[str] = []
        winner = None
        for n in range(CLUES):
            clue, more = (
                "",
                (
                    ""
                    if not n
                    else f"大家刚才没猜中（猜了：{'、'.join(tried) or '没人猜'}）。再补一句提示，换个角度说。"
                ),
            )
            for _ in range(TRIES):
                got = await table.ask(
                    describer,
                    DESCRIBE.format(
                        room=table.room_name, word=word[0], table=standing(), most=rules.CLUE_LEN, more=more
                    ),
                )
                clue = _words(got.get("clue"), rules.CLUE_LEN)
                if clue and not rules.leaks(word, clue):
                    table.said(describer, _words(got.get("say"), 60))
                    break
                more = "你刚才说的里面带了这个词，换个说法。" if clue else "这回要说点什么让大家猜。"
                clue = ""
            if not clue:
                table.said(None, f"{describer['name']}没说出能用的提示，这一轮跳过")
                break
            clues.append(clue)
            table.said(describer, f"【提示】{clue}", kind="clue")
            for guesser in guessers:
                got = await table.ask(
                    guesser,
                    GUESSING.format(
                        room=table.room_name,
                        who=describer["name"],
                        table=standing(),
                        clues="\n".join(f"- {c}" for c in clues),
                        tried=f"已经有人猜过、不对的：{'、'.join(tried)}\n" if tried else "",
                        most=rules.GUESS_LEN,
                    ),
                )
                guess = _words(got.get("guess"), rules.GUESS_LEN)
                table.said(guesser, _words(got.get("say"), 60))
                if not guess:
                    continue
                if rules.right(word, guess):
                    winner = guesser
                    table.said(guesser, f"【猜】{guess}", kind="guess")
                    break
                tried.append(guess)
                table.said(guesser, f"【猜】{guess}", kind="guess")
            if winner:
                break
        if winner:
            score[winner["id"]] += 1
            score[describer["id"]] += 1
            table.said(None, f"{winner['name']}猜中了「{word[0]}」，{winner['name']}和{describer['name']}各得一分")
            mine[describer["id"]].append(f"你出的「{word[0]}」{winner['name']}猜中了")
            mine[winner["id"]].append(f"你猜中了{describer['name']}出的「{word[0]}」")
        elif clues:
            table.said(None, f"没人猜中，是「{word[0]}」")
            mine[describer["id"]].append(f"你出的「{word[0]}」没人猜中")
    top = max(score.values()) if score else 0
    best = [m["name"] for m in players if score[m["id"]] == top]
    tally = "，".join(f"{m['name']} {score[m['id']]}" for m in players)
    ended = f"{'、'.join(best)}赢了（{tally}）" if top and len(best) == 1 else f"打平了（{tally}）"
    table.said(None, f"这局{ended}")
    return ended, {mid: "；".join(said) for mid, said in mine.items()}


async def _gomoku(table: Table) -> tuple[str, dict[str, str]]:
    """五子棋: the one who asked is black and goes first."""
    board = rules.Board()
    black, white = table.players
    stones = {black["id"]: rules.BLACK, white["id"]: rules.WHITE}
    color = {black["id"]: "黑（●），先下", white["id"]: "白（○）"}
    turn, other, last, ended = black, white, "", ""
    loser = None
    while not ended:
        wrong, placed = "", ""
        for _ in range(TRIES):
            got = await table.ask(
                turn,
                MOVE.format(
                    room=table.room_name,
                    other=other["name"],
                    color=color[turn["id"]],
                    board=board.text(),
                    last=f"{other['name']}刚下在 {last}。" if last else "你先下。",
                    wrong=f"\n你刚才写的不行：{wrong}。再写一次。" if wrong else "",
                ),
            )
            move = _words(got.get("move"), 12)
            if _GIVE_UP.search(move):
                placed = "认输"
                break
            try:
                placed = board.place(move, stones[turn["id"]])
            except ValueError as e:
                wrong = str(e)
                continue
            table.said(turn, _words(got.get("say"), 60))
            table.said(turn, f"【落子】{placed}", kind="move")
            break
        if placed == "认输":
            table.said(turn, "我认输了", kind="move")
            loser, ended = turn, f"{turn['name']}认输，{other['name']}赢了"
        elif not placed:
            ended = f"{turn['name']}没落下子，这局没下完"
        elif board.five(stones[turn["id"]]):
            loser, ended = other, f"{turn['name']}连成五个，赢了"
        elif board.over():
            ended = f"下满 {rules.MOST_MOVES} 子没分出胜负，平局"
        last = placed
        turn, other = other, turn
    table.said(None, board.text(), kind="board")
    table.said(None, f"这局{ended}（{len(board.moves)} 手）")
    words = {
        m["id"]: ("你输了" if m is loser else "你赢了" if loser else "") + f"（你执{'黑' if m is black else '白'}）"
        for m in table.players
    }
    return ended, words


async def _play(life, member: dict, decision: dict) -> tuple[str, str]:
    """She asks the others who are free to the table; those who come play one game with her there."""
    db, mid = life.db, member["id"]
    game = which(decision.get("game") or decision.get("topic"))
    if not game:
        raise ValueError("想玩桌上的游戏，但没说玩哪个：猜词还是五子棋")
    if _started_today(db, mid, life.now()) >= PER_DAY:
        raise ValueError(f"今天已经叫大家玩过 {PER_DAY} 回了")
    guests, cannot = _whom(life, member, game, decision.get("peer") or decision.get("with"))
    if not guests:
        why = f"（{'、'.join(cannot)}）" if cannot else ""
        raise ValueError(f"想叫人来玩{NAMES[game]}，可这会儿没有能来的{why}")
    room = life.house.gathering_room()
    family = [m for m in members.all_(db) if m["at_home"]]
    for g in guests:
        life.active.add(g["id"])
    came: list[dict] = []
    try:
        no: list[str] = []
        for g in guests:
            answer = await _invite(life, member, g, game, room, guests, family)
            if answer["message"]:
                life.tell({"type": "say", "member": g["id"], "text": answer["message"]})
            if answer["come"]:
                came.append(g)
            else:
                no.append(f"{g['name']}说「{answer['message']}」" if answer["message"] else f"{g['name']}这回不玩")
                life._remember(g["id"], f"{member['name']}叫我去玩{NAMES[game]}，我这回没去", "activity")
                life.active.discard(g["id"])
        if not came:
            return f"想叫{'、'.join(g['name'] for g in guests)}来玩{NAMES[game]}，{'；'.join(no)}，没玩成", ""
        players = [member, *came]
        ids = [m["id"] for m in players]
        life.house.gather(ids, room, why="activity")
        life.tell({"type": "moved"})
        for m in players:
            others = "、".join(x["name"] for x in players if x is not m)
            life._doing(m["id"], f"🎲 在和{others}{'下五子棋' if game == GOMOKU else '玩猜词'}")
        table = Table(life, players, room, game)
        table.said(None, f"{member['name']}叫大家来玩{NAMES[game]}：{'、'.join(m['name'] for m in players)}")
        ended, each = await (_gomoku(table) if game == GOMOKU else _guess(table, life.rng))
        talk = table.keep()
    finally:
        for g in guests:
            life.active.discard(g["id"])
        for g in came:
            life.house.release(g["id"], "activity")
            life.chat.free(g["id"])
    for m in players:
        others = "、".join(x["name"] for x in players if x is not m)
        mine = each.get(m["id"], "")
        life._remember(
            m["id"],
            f"和{others}在{table.room_name}玩{NAMES[game]}，{ended}" + (f"；{mine}" if mine else ""),
            f"talk:{talk}",
        )
    life.tell({"type": "moved"})
    return f"叫{'、'.join(m['name'] for m in came)}来玩{NAMES[game]}，{ended}", f"talk:{talk}"


PLUGIN = Plugin(
    name="games",
    title="游戏桌",
    tagline="叫上家人一起玩猜词、下五子棋",
    i18n={
        "en": {
            "title": "Game table",
            "tagline": "Word guessing and gomoku with the family",
            "about": (
                "A member asks the others who are free to come and play: word guessing (one describes a word "
                "without saying it, the others guess) or gomoku on a 9×9 board. Each may say not this time. The "
                "home keeps the rules and the score; every turn is one answer of a player's, so a game costs a "
                "few calls of each one's day. The game is kept like a private talk, to open in the feed."
            ),
        }
    },
    about="家人可以叫有空的家人来一起玩：猜词（一个人描述一个词、不能说出来，别人猜）或者五子棋（9×9 的小棋盘）。"
    "被叫的人可以说这回不玩。规则和输赢由家里判定；每走一步、每猜一次是那个人的一次调用，算她当天的精力。"
    "玩过的一局像私聊一样记下来，在动态里能打开看。",
    activities={"game": Activity(label="玩桌游", line=_line, run=_play)},
)

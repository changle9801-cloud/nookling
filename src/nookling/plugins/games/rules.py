"""The rules of the games on the table (lively.md, 96): who wins, what may be said, where a stone may go. Rules only,
no model: the home is the one who keeps score, so that nobody has to take anyone's word for it.

猜词: one of them is given a word and says what it is without saying it; the others guess. 五子棋: two of them on a
small board, black first, five in a row wins.
"""

from __future__ import annotations

import random
import re

# Words to describe: things of a home and of a day, that anyone can say something about. A few say the same
# thing two ways (the second and on are taken as right too).
WORDS: tuple[tuple[str, ...], ...] = (
    ("冰箱",), ("沙发",), ("台灯", "灯"), ("雨伞", "伞"), ("枕头",), ("闹钟",), ("拖鞋",), ("窗帘",), ("镜子",),
    ("书架",), ("钥匙",), ("毛巾",), ("牙刷",), ("被子",), ("杯子", "水杯"), ("筷子",), ("锅",), ("微波炉",),
    ("洗衣机",), ("遥控器",), ("耳机",), ("手电筒",), ("蜡烛",), ("风筝",), ("气球",), ("积木",), ("拼图",),
    ("围巾",), ("手套",), ("帽子",), ("眼镜",), ("口罩",), ("扇子",), ("花瓶",), ("相框",), ("日历",),
    ("猫",), ("狗",), ("兔子",), ("金鱼",), ("鹦鹉",), ("熊猫",), ("企鹅",), ("长颈鹿",), ("蜗牛",), ("蝴蝶",),
    ("萤火虫",), ("刺猬",), ("仓鼠",), ("章鱼",), ("海豚",), ("乌龟",),
    ("饺子",), ("火锅",), ("西瓜",), ("草莓",), ("冰淇淋", "冰激凌"), ("蛋糕",), ("包子",), ("月饼",), ("汤圆",),
    ("爆米花",), ("棉花糖",), ("奶茶",), ("煎饼",), ("橘子", "桔子"), ("柠檬",), ("巧克力",), ("面条", "面"),
    ("彩虹",), ("下雪", "雪"), ("打雷", "雷"), ("月亮",), ("星星",), ("日出",), ("台风",), ("雾",),
    ("生日",), ("过年", "春节"), ("搬家",), ("野餐",), ("露营",), ("钓鱼",), ("放烟花", "烟花"), ("堆雪人", "雪人"),
    ("捉迷藏",), ("做梦", "梦"), ("打哈欠", "哈欠"), ("发呆",), ("迷路",), ("排队",), ("午睡",),
    ("钢琴",), ("吉他",), ("口琴",), ("望远镜",), ("地图",), ("指南针",), ("沙漏",), ("灯塔",), ("摩天轮",),
    ("秋千",), ("滑梯",), ("火车",), ("热气球",), ("潜水艇",), ("邮筒",), ("信",), ("纸飞机",), ("雪花",),
)  # fmt: skip
CLUE_LEN = 80  # characters of one thing said about the word, at most
GUESS_LEN = 12  # characters of one guess

_PLAIN = re.compile(r"[\s，。！？、,.!?：:；;「」『』“”\"'（）()…~～-]+")


def plain(text: str) -> str:
    return _PLAIN.sub("", str(text or "")).lower()


def pick(rng: random.Random, used: set[str]) -> tuple[str, ...]:
    """A word nobody at this table has had yet."""
    left = [w for w in WORDS if w[0] not in used] or list(WORDS)
    return rng.choice(left)


def leaks(word: tuple[str, ...], clue: str) -> bool:
    """She said the word itself (or what counts as it) in what she said about it."""
    said = plain(clue)  # a one-character other way of saying it (面 for 面条) is too common to forbid
    return any(plain(w) in said for w in word if w == word[0] or len(w) > 1)


def right(word: tuple[str, ...], guess: str) -> bool:
    """A guess is right when it is the word or another way of saying it, or the word with a little round it
    (「是冰箱吧」). Only the word itself counts inside a longer guess: 雪人 is not 下雪 for having 雪 in it."""
    said, main = plain(guess), plain(word[0])
    if not said:
        return False
    return any(plain(w) == said for w in word) or (main in said and len(said) <= len(main) + 3)


# ---- 五子棋 ----

SIZE = 9
COLUMNS = "ABCDEFGHI"
MOST_MOVES = 40  # stones on the board, both together, before it is called even: a game is an evening's, not a day's
BLACK, WHITE, EMPTY = "●", "○", "·"
_MOVE = re.compile(r"([A-Ia-i])\s*([1-9])|([1-9])\s*([A-Ia-i])")


class Board:
    def __init__(self) -> None:
        self.cells = [[EMPTY] * SIZE for _ in range(SIZE)]
        self.moves: list[str] = []

    @staticmethod
    def parse(said: str) -> tuple[int, int] | None:
        """「E5」「e5」「5E」: (row, column), rows counted from 1 at the top. None: not a point on the board."""
        found = _MOVE.search(str(said or ""))
        if not found:
            return None
        letter = (found[1] or found[4]).upper()
        number = int(found[2] or found[3])
        return number - 1, COLUMNS.index(letter)

    @staticmethod
    def name(row: int, col: int) -> str:
        return f"{COLUMNS[col]}{row + 1}"

    def place(self, said: str, stone: str) -> str:
        """Her stone where she said. Returns the point's name; raises ValueError with why not, in her words."""
        at = self.parse(said)
        if at is None:
            raise ValueError(f"「{str(said)[:12]}」不是棋盘上的点，要写成字母加数字，比如 E5")
        row, col = at
        if self.cells[row][col] != EMPTY:
            raise ValueError(f"{self.name(row, col)} 已经有子了")
        self.cells[row][col] = stone
        self.moves.append(self.name(row, col))
        return self.name(row, col)

    def five(self, stone: str) -> bool:
        for r in range(SIZE):
            for c in range(SIZE):
                if self.cells[r][c] != stone:
                    continue
                for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                    if all(
                        0 <= r + dr * k < SIZE
                        and 0 <= c + dc * k < SIZE
                        and self.cells[r + dr * k][c + dc * k] == stone
                        for k in range(5)
                    ):
                        return True
        return False

    def over(self) -> bool:
        return len(self.moves) >= MOST_MOVES

    def text(self) -> str:
        """The board as she is shown it: columns A to I across the top, rows 1 to 9 down the side."""
        head = "   " + " ".join(COLUMNS)
        rows = [f"{r + 1:>2} " + " ".join(self.cells[r]) for r in range(SIZE)]
        return "\n".join([head, *rows])

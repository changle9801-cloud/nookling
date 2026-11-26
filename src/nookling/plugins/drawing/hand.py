"""画笔 (lively.md, 129): she paints with her own hand, stroke by stroke, on a sheet of paper.

Not the brush that draws a picture from words (codex.py): she says where each stroke goes, with which brush, in what
colour, and the home lays it down. Brushes, the sheet and how a stroke is laid down are here; web/paintview.js lays
them down the same way to show her painting it. A painting is a few passes (sketch, colour, shape, details), each a
list of strokes; it is kept as the picture, ``images/dr-h<hex>.png``, and the strokes beside it, ``.json``.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 512  # the sheet, in the units she paints in
SCALE = 2  # ...laid down at this many pixels each
PAPER = "#fbf8f1"
STROKES_PER_PASS = 90
POINTS = 160  # of one stroke
TOTAL = 450  # strokes in one painting
# What each brush is: its width and opacity unless she says, whether its ends thin out, whether its edge is soft.
TOOLS = {
    "pencil": {"w": 2, "o": 0.9, "taper": True, "say": "铅笔：细线，起稿、勾细节（默认粗 2）"},
    "pen": {"w": 4, "o": 1.0, "taper": True, "say": "钢笔：实心的线，勾轮廓（默认粗 4）"},
    "brush": {"w": 14, "o": 0.9, "taper": True, "say": "油画笔：宽一点的实色笔触，涂色、塑形（默认粗 14）"},
    "watercolor": {
        "w": 28,
        "o": 0.35,
        "soft": True,
        "say": "水彩：半透明、边缘柔和，叠几层会变深，铺色、晕染、阴影（默认粗 28）",
    },
    "spray": {"w": 20, "o": 0.6, "say": "喷枪：一片细点，雾、光晕、质感（默认范围 20）"},
    "eraser": {"w": 12, "o": 1.0, "say": "橡皮：擦回纸的颜色（默认粗 12）"},
    "bucket": {"say": "油漆桶：p 只写一个点 [x,y]，把这个点所在、被线围住的一片涂满"},
}
COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")
FILE = re.compile(r"dr-h[0-9a-f]{10}\.png")

GUIDE = """\
[画布和画笔]
画布是一张 512×512 的纸（底色米白），左上角是 (0,0)，x 往右、y 往下，正中是 (256,256)。
每一笔写成一个对象：{{"t": 笔, "c": "#颜色", "w": 粗细, "o": 不透明度, "p": [x1,y1, x2,y2, ...]}}
- p 是笔依次经过的点，点之间自动连成顺滑的曲线，几个点就能画一道弧。一笔 2 到 40 个点。
- 加 "fill": true，就把这些点围成的形状整个涂满：天空、地面、一张脸、一片叶子，都这么画。圆用 8 到 12 个点围一圈。
- 加 "straight": true，点和点之间就连直线、拐角是尖的：房子、窗户、桌子、画框这种有棱角的东西用它。
- w（1 到 80）、o（0.05 到 1）可以不写，用笔的默认。
笔（t 写英文名）：
{tools}
怎么画得好：
- 先大后小：先铺背景和大色块，再画主体的形，再画暗部和亮部，最后勾线、细节、高光。
- 同一个东西用深浅两三种颜色，暗部用更深或偏冷的同色，亮部更浅更暖。
- 人、猫、东西都是简单形状拼起来的，不用画得像照片；画你自己想画的样子。
- 一遍最多 {most} 笔。"""

FIRST = """\
你决定拿画笔画一张画：{topic}
这是第 1 遍（最多 {passes} 遍）。先想好画什么、怎么构图（主体在哪、背景是什么、主色调），然后起稿、铺大色块。
{guide}
只输出一个 JSON 对象：
{{"title": "暂定的名字", "plan": "想画什么、怎么构图", "note": "这一遍画了什么、各画在哪儿（给你下一遍看）",
 "strokes": [...]}}"""

NEXT = """\
你在画「{title}」。你想的是：{plan}
已经画了 {done} 遍：
{notes}
{seen}
这是第 {n} 遍（最多 {passes} 遍）。{step}
{guide}
{ending}"""
SEEN = "附图是这张画现在的样子，看看哪里要改、接下来画什么。"
BLIND = "（你看不到画布，只能凭记得的每一遍接着画。）"
STEPS = {2: "接着画主体的形和颜色，加上暗部。", 3: "画细节：轮廓、亮部、小东西，把画面收拾清楚。"}
LAST_STEP = "收尾：最后修几笔，签个名（小小的，画在角落）。"
GOING = (
    '只输出一个 JSON 对象：{"note": "这一遍画了什么、各画在哪儿", "strokes": [...], "done": false}\n'
    "要是觉得已经画完了，done 写 true，并且照最后一遍的样子把 title、description、text、share、message 也写上。"
)
ENDING = """\
这是最后一遍。画完写上：
- title：这张画的名字（2 到 8 个字）；description：画面里画了什么（客观地说，100 字以内）；
- text：用你自己的口吻配几句话，像一篇小笔记：为什么画它、画的时候在想什么（100 字以内）；
- share：想给家人们看就写 true，message 写发到群里时说的一句话；只想自己留着写 false。{share_note}
只输出一个 JSON 对象：
{{"note": "这一遍画了什么", "strokes": [...], "done": true, "title": "", "description": "", "text": "",
 "share": false, "message": ""}}"""


def guide() -> str:
    tools = "\n".join(f"- {name}：{t['say']}" for name, t in TOOLS.items())
    return GUIDE.format(tools=tools, most=STROKES_PER_PASS)


# ---- what she wrote, made into strokes ----


def _number(value, low: float, high: float, default: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(n) else max(low, min(high, n))


def _points(raw) -> list[tuple[float, float]]:
    """[x1, y1, x2, y2, ...] or [[x1, y1], ...], on the sheet; what is not a number is left out."""
    if not isinstance(raw, list):
        return []
    flat: list = []
    for p in raw:
        flat.extend(p[:2] if isinstance(p, (list, tuple)) else [p])
    out = []
    for x, y in zip(flat[0::2], flat[1::2], strict=False):
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
            out.append((max(0.0, min(SIZE, float(x))), max(0.0, min(SIZE, float(y)))))
    return out[:POINTS]


def stroke(raw) -> dict | None:
    """One stroke as she wrote it, cleaned: {t, c, w, o, p, fill}; None if there is nothing to lay down."""
    if not isinstance(raw, dict):
        return None
    tool = str(raw.get("t") or raw.get("tool") or "pen").strip().lower()
    tool = tool if tool in TOOLS else "pen"
    p = _points(raw.get("p", raw.get("points")))
    if not p:
        return None
    color = str(raw.get("c") or raw.get("color") or "#333333").strip()
    color = color if COLOR.fullmatch(color) else "#333333"
    if len(color) == 4:
        color = "#" + "".join(ch * 2 for ch in color[1:])
    t = TOOLS[tool]
    out = {"t": tool, "c": color.lower(), "p": [round(v, 1) for xy in p for v in xy]}
    if tool == "bucket":
        out["p"] = out["p"][:2]
        return out
    out["w"] = round(_number(raw.get("w", raw.get("size")), 1, 80, t["w"]), 1)
    out["o"] = round(_number(raw.get("o", raw.get("opacity")), 0.05, 1, t["o"]), 2)
    if raw.get("fill") is True and len(p) >= 3 and tool != "spray":
        out["fill"] = True
    if raw.get("straight") is True:
        out["straight"] = True
    return out


def strokes(raw, room: int = STROKES_PER_PASS) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = [s for s in (stroke(r) for r in raw[: STROKES_PER_PASS * 2]) if s]
    return out[: max(0, min(room, STROKES_PER_PASS))]


# ---- laying them down (web/paintview.js does the same) ----


def mulberry32(seed: int):
    """The spray's dots, the same here as on the page."""
    a = seed & 0xFFFFFFFF

    def imul(x: int, y: int) -> int:
        return (x * y) & 0xFFFFFFFF

    def next_() -> float:
        nonlocal a
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = imul(a ^ (a >> 15), 1 | a)
        t = ((t + imul(t ^ (t >> 7), 61 | t)) & 0xFFFFFFFF) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296

    return next_


def _straight(p: list[tuple[float, float]], closed: bool) -> list[tuple[float, float]]:
    ends = [*p, p[0]] if closed and len(p) > 2 else p
    out = []
    for a, b in zip(ends, ends[1:], strict=False):
        steps = max(1, math.ceil(math.dist(a, b) / 3))
        out += [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps) for i in range(steps)]
    return [*out, ends[-1]]


def smooth(p: list[tuple[float, float]], closed: bool = False, straight: bool = False) -> list[tuple[float, float]]:
    """Through the points she gave, a curve (Catmull-Rom), about a point every 3 units; or straight from one to the
    next, its corners sharp."""
    n = len(p)
    if straight or (n == 2 and not closed):
        return _straight(p, closed)
    if n < 3 and not closed:
        return list(p)
    out = []
    last = n if closed else n - 1
    for i in range(last):
        p0 = p[(i - 1) % n] if closed else p[max(0, i - 1)]
        p1, p2 = p[i], p[(i + 1) % n]
        p3 = p[(i + 2) % n] if closed else p[min(n - 1, i + 2)]
        steps = max(1, math.ceil(math.dist(p1, p2) / 3))
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(
                0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                       + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in (0, 1)
            ))  # fmt: skip
    out.append(p[0] if closed else p[-1])
    return out


def _width(i: int, n: int, w: float, taper: bool) -> float:
    if not taper or n < 4:
        return w
    t = i / (n - 1)
    return w * max(0.3, min(1.0, t / 0.2, (1 - t) / 0.2))


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


def lay(img: Image.Image, s: dict, seed: int) -> None:
    """One stroke onto the sheet (``img``, SIZE * SCALE square)."""
    p = list(zip(s["p"][0::2], s["p"][1::2], strict=False))
    if s["t"] == "bucket":
        x, y = (min(SIZE * SCALE - 1, int(v * SCALE)) for v in p[0])
        ImageDraw.floodfill(img, (x, y), _rgb(s["c"]), thresh=48)
        return
    tool = TOOLS[s["t"]]
    w = s["w"]
    path = smooth(p, closed=bool(s.get("fill")), straight=bool(s.get("straight")))
    margin = w + 4
    xs, ys = [q[0] for q in path], [q[1] for q in path]
    left, top = max(0, int((min(xs) - margin) * SCALE)), max(0, int((min(ys) - margin) * SCALE))
    right = min(SIZE * SCALE, int((max(xs) + margin) * SCALE) + 1)
    bottom = min(SIZE * SCALE, int((max(ys) + margin) * SCALE) + 1)
    if right <= left or bottom <= top:
        return
    mask = Image.new("L", (right - left, bottom - top), 0)
    d = ImageDraw.Draw(mask)

    def at(q):
        return (q[0] * SCALE - left, q[1] * SCALE - top)

    if s.get("fill"):
        d.polygon([at(q) for q in path], fill=255)
    if s["t"] == "spray":
        rnd = mulberry32(seed)
        for q in path[::2]:
            for _ in range(5):
                angle, r = rnd() * 2 * math.pi, math.sqrt(rnd()) * w
                cx, cy = at((q[0] + math.cos(angle) * r, q[1] + math.sin(angle) * r))
                d.ellipse((cx - SCALE * 0.7, cy - SCALE * 0.7, cx + SCALE * 0.7, cy + SCALE * 0.7), fill=255)
    elif not s.get("fill") or s["t"] != "watercolor":
        n = len(path)
        taper = bool(tool.get("taper")) and not s.get("fill")
        width = 2 if s.get("fill") else None  # a filled shape keeps a thin edge of its own colour
        for i, q in enumerate(path):
            r = (width or _width(i, n, w, taper)) * SCALE / 2
            x, y = at(q)
            d.ellipse((x - r, y - r, x + r, y + r), fill=255)
            if i:
                d.line([at(path[i - 1]), (x, y)], fill=255, width=max(1, round(r * 2)))
    if tool.get("soft"):
        mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, w * SCALE * 0.12)))
    color = PAPER if s["t"] == "eraser" else s["c"]
    alpha = mask.point(lambda v, o=s["o"]: round(v * o))
    img.paste(Image.new("RGB", mask.size, _rgb(color)), (left, top), alpha)


def render(passes: list[list[dict]]) -> Image.Image:
    img = Image.new("RGB", (SIZE * SCALE, SIZE * SCALE), _rgb(PAPER))
    k = 0
    for strokes_ in passes:
        for s in strokes_:
            lay(img, s, k + 1)
            k += 1
    return img


# ---- kept ----


def new_file() -> str:
    return f"dr-h{uuid.uuid4().hex[:10]}.png"


def keep(folder: Path, file: str, passes: list[dict]) -> Path:
    """The picture as it stands and its strokes, under ``file`` (dr-h….png) and beside it (….json)."""
    folder.mkdir(parents=True, exist_ok=True)
    picture = folder / file
    render([p["strokes"] for p in passes]).save(picture, optimize=True)
    data = {"size": SIZE, "paper": PAPER, "passes": passes}
    picture.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return picture


def strokes_of(folder: Path, file: str) -> dict | None:
    """How a painting was painted, for the page to show it again; None if it is not one painted by hand."""
    if not FILE.fullmatch(file or ""):
        return None
    path = (folder / file).with_suffix(".json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

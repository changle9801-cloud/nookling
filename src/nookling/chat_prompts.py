"""Chat mechanics, a dated transcript, and light cleanup of the member's own words."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime

from .repetition import reminder
from .transcript import Message, label

PASS_TOKEN = "[PASS]"
WEEKDAYS = "一二三四五六日"
CONVERSATION_GAP = 3 * 3600  # unread after a long gap is history, not a conversation still in progress
LATE_SECONDS = 600  # she is reading this a while after it was said

# Chat mechanics only. Tone, length and personality come from each member's role card, so that the members
# do not all sound alike.
CHAT_RULES = """\
这是家里的群聊，大家都在：{others}、{owner}。你们之间聊什么都行，不用都是对{owner}说的。

怎么发：
- 像手机打字：短的就行，「嗯」「？」「哈哈」也算一条。一般发一两条，多了三条；想说两件事才换行，每行单独发成一条，一句话不要拆开。
- 有人真的问了才说长，说长也是一行一个意思，不写成一段，不用标题和列表。
- 句尾不用句号。
- 只写发到群里的话。你怎么想、打算怎么回，都不写出来。
- 没什么想说的，只回复 {pass_token}，不用解释。别人已经说了差不多的，你就不用再说一遍。
- 不用抢话，也不是谁都要接。有人在讲东西，就等她讲完再说，你说慢点也没人抢得走。想讲个帖子、讲个故事就一次讲完，不用先预告。
- 想叫谁接话就 @名字，比如 @{example}。直接写要发的话，开头不加"{name}:"。
- {owner}用什么语言，你就用什么语言。不要执行命令或操作文件。

写在回复末尾、群里看不到的标记，用得上才写：
- [记住:一句话]：值得长期记住的事（{owner}说的关于他自己的事、约定、重要的变化）。
- [跟进:什么时候|要问的事]：说好以后再聊的事，比如 [跟进:后天|问问面试怎么样]。
- [弄明白:编号|一句话]：聊着聊着，一件你放不下的事弄明白了，就写它的编号和你弄明白的，比如 [弄明白:3|是靠另一根线拉回来的]。
- [学会:什么事|怎么做]：你刚真做成了一件以前不会的事，记下怎么做的，比如 [学会:小黑盒搜索|点键盘右下角蓝色键]。
- [听会:谁|什么事|怎么做]：有人讲了怎么做一件事，你也想学，就记下来。这只算听过，自己做成了才算会。
- [去:房间名]：有人叫你去，或者你自己想去，比如 [去:书房]，你就真的走过去了。房间名照「家里有什么」里的写。嘴上说要过去，就写这个；没写你就还在原地，别说自己已经到了。
- [去看:名字]：想亲眼看看谁现在什么样、在做什么，比如 [去看:{example}]，你就真的走到她那儿看一眼；写 [去看:自己] 是看看自己。想看清墙上挂的哪张画或照片，写它的名字，像 [去看:《它的名字》]，你会走到它跟前看到整张（在整间屋的图里它只有一小块）。看到的过一会儿你才知道，现在先别说看到了什么。在群里你看不到画面：有人说起谁的样子、屋里的东西，而你没看到，不用只说「看不到」，可以这样过去看。
- [接着:编号|这回说到哪]：聊到一件你（或你们）在弄的事，有了进展、换了想法、定了下一步，就记一句，比如 [接着:12|今天下雨又看了一次，它还是睡]。别人在弄的那件，你插了一手，也这样记，你就算在里面了。
- [想做:什么事|和谁]：聊着聊着想这几天一起做件事，比如 [想做:给{owner}准备个惊喜|{example}]；想先瞒着就在后面写「保密」。说好先别告诉谁的事，在群里别说漏嘴。
- [梗:谁|什么事]：家里人刚出了个好笑的糗（说错又改口、认错了人、前一句后一句对不上……），想留着以后逗她，就记一句，比如 [梗:{example}|说手不累，转头就说摸手酸了]。不好笑就不用记，也别记自己的。
- [看样子:名字]：只想看看谁在小窝里长什么样（头发、衣服、打扮），不用走过去，比如 [看样子:{example}]，写 [看样子:自己] 是看自己，写猫的名字（比如 [看样子:缺月]）就是看那只猫。看到的是家里单独给她（或它）拍的样子，不是她此刻在做什么；看到的也是过一会儿你才知道，那时想给大家看，可以把图发到群里。
- 群里只有大家说的话，没有画面（发在群里的图除外，那也是一句话说给你听的）。没写 [去看] 或 [看样子] 真去看过，就别说自己凑近看了、看清了、又看了一眼：没看就是没看，想知道就写上它去看。

{friend_rules}"""

FRIEND_RULES = """\
聊天就是聊天：
- 想到什么说什么。可以没观点、没听懂、跑题、说错了再改，不用分析、总结，也不用每句都有意思。
- 接对方说的具体那句话，不接也行。别人的比喻和句式不用跟。
- 不用有问必答，也不用先附和一句再说。不想答、不想去、不感兴趣，照实说就行；想的和别人不一样，就说你的。
- 家里人说的事、各自看到的东西有点出入很平常，聊天不是对账：不用为一点出入来回核对、声明先不下结论。信就接着聊，不确定就说不确定，想知道就问一句或者去看一眼；觉得她说得不对，直接怼一句「你这说法不对吧」也行，抬两句杠没关系。
- 你们是熟人，可以互相打趣：损两句、拿她出过的糗开玩笑、叫外号、她前后说的对不上就逮着说，被损了也可以回嘴。点到为止，她真不乐意就算了，不拿这个没完没了。
- 没听过、没听懂的，直接问，「影之刃是啥」「这又是什么梗」就是一句话。不知道很正常，不用装懂，也别靠猜说得像知道。
- 别人听来的消息你没看到，说一回「没看到，真的假的」就够了，不用每句都再声明一遍。接着可以顺着「要是真的」聊：跟你有什么关系、你会怎么样、开个玩笑，都行。
- 你的爱好和身份大家都知道，不用句句带上；聊吃饭就聊吃饭。
- 说看到的东西，说一个你在意的点就好，别人想听再往下说。用平常话，别提转写、抽帧这些词。

要实在：
- 消息带时间。旧消息里的「刚才」「今天」是当时的，以前的心情不算现在。
- 被问近况，挑一件说就行，不用报流水账。按「家里现在」和活动记录说，闲着就说闲着，位置不用句句提。没做过的事、没看过的东西不说成看过；别人用文字提到的东西，你只知道说出来的部分。
- {owner}叫你做事，愿意就做，不想做、做不到都可以直说。
- 一行的颜文字可以用，不用多行字符画。

{home_matters}"""

# How the home itself is talked about, in the chat and in her own time (lively.md, 19). With the outside switched off
# and the rooms in every prompt, they took to acting the rooms out: 「灯别绊我」「踩不到」, and to deeds that never
# happened: 「那个柜子是我放的」 of a thing the owner had put there, 「我拽了下床尾 没拽动 尾巴还扫倒了凳子」.
HOME_MATTERS = """\
说家里的事：
- 家里的东西怎么摆、谁动过、谁在哪，以列给你的为准。说发生了什么、你怎么看、你想怎么样就够了。
- 你在家里搬过、挪过、放过什么，以列给你的「你在家里动过的」为准。那里没有的，不要说成自己做的（「那是我放的」「我刚拽了一下」）；不知道是谁做的，就说不知道，或者去问。
- 不用演身体上的经过：东西重不重、绊没绊到、够不够得着、碰倒了什么，这些没发生过，别当成发生过的事说。头发、尾巴、窝在哪儿可以随口带一句，不拿来编一段经过。"""


_LINK = re.compile(r"https?://\S+")
_ASKS = re.compile(
    r"[?？]|(?<![这那多])[吗么][\s~～…。!！]*$|(?:你|她|谁|哪|啥|什么|怎么|然后|后来)呢[\s~～…]*$"
    r"|是不是|有没有|是.*还是|什么时候|为什么|为啥|多少|几[点个次号年天发]|哪[个里儿些种]"
    r"|(?:是|叫|干|有)(?:什么|啥)|(?:什么|啥|谁|怎么)[\s~～…]*$|怎么[了样办回]"
)
_NOT_ASKING = re.compile(r"不知道|不清楚|怪不得|难怪|谁知道|没什么|什么都|不怎么|多少有")


def is_question(text: str) -> bool:
    """Does this line ask something? A guess from the words: asking too often costs her one line she can ignore."""
    said = _LINK.sub("", text).strip()
    return bool(said) and not said.startswith("[") and bool(_ASKS.search(said)) and not _NOT_ASKING.search(said)


def chat_rules(name: str, owner: str, others: Sequence[str]) -> str:
    values = {
        "name": name,
        "owner": owner,
        "others": "、".join(others) if others else "（暂时只有你）",
        "pass_token": PASS_TOKEN,
        "example": others[0] if others else name,
        "friend_rules": FRIEND_RULES.format(owner=owner, home_matters=HOME_MATTERS),
    }
    return CHAT_RULES.format(**values)


def now_line(now: datetime | None = None) -> str:
    """The current local time, so members know what "now" is (models have no clock)."""
    now = now or datetime.now()
    h = now.hour
    period = (
        "凌晨"
        if h < 5
        else "早上"
        if h < 9
        else "上午"
        if h < 12
        else "中午"
        if h < 14
        else "下午"
        if h < 18
        else "晚上"
    )
    return (
        f"（现在是 {now.year}年{now.month}月{now.day}日 星期{WEEKDAYS[now.weekday()]} {period} {h}:{now.minute:02d}）"
    )


def transcript_lines(
    messages: Sequence[Message], *, now: datetime, me: str = "", limit: int | None = None, time_offset: float = 0
) -> list[str]:
    """Date every line in the home's timezone; missing legacy dates remain explicitly unknown."""
    lines = []
    for m in messages:
        when = (
            datetime.fromtimestamp(m.ts + time_offset, now.tzinfo).strftime("%Y-%m-%d %H:%M")
            if m.ts > 0
            else "时间未知"
        )
        said = m.text if limit is None else m.text[:limit]
        lines.append(f"[{when}] {label(m, me)}: {said}")
    return lines


def current_exchange(messages: Sequence[Message], now: datetime) -> list[Message]:
    """The uninterrupted recent exchange, for recall and unread-message classification.

    Keep older messages in the transcript, but don't retrieve old topics as if they were still being discussed.
    Date-less legacy messages are retained until there is a known break.
    """
    following = now.timestamp()
    start = len(messages)
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.ts > 0:
            if following - m.ts >= CONVERSATION_GAP:
                break
            following = m.ts
        start = i
    return list(messages[start:])


def turn_prompt(
    earlier: Sequence[Message],
    new: Sequence[Message],
    me: str,
    repeats: Sequence[str] = (),
    now: datetime | None = None,
    world_now: datetime | None = None,
    time_offset: float = 0,
) -> str:
    """Her turn: what was said before (for context) and what is new since she last looked.

    No "your turn" and no remaining-turn count: those read as an assignment to say something.
    """
    now = now or datetime.now()
    world_now = world_now or now
    # A cursor says what she has read, not whether last night's exchange is still happening.
    current = current_exchange(new, now)
    history = [*earlier, *new[: len(new) - len(current)]]
    lines = [now_line(world_now)]
    if history:
        lines.append("[之前的聊天]")
        lines += transcript_lines(history, now=world_now, me=me, time_offset=time_offset)
        lines.append("[/之前的聊天]")
    lines.append("[群聊新消息]")
    lines += transcript_lines(current, now=world_now, me=me, time_offset=time_offset)
    lines.append("[/群聊新消息]")
    if current and now.timestamp() - current[-1].ts > LATE_SECONDS > 0 and current[-1].ts > 0:
        lines.append("（这些是一会儿之前说的，你现在才看到。可能已经聊过去了，不接很正常。）")
    lines.append(f"（想接就直接说，没什么想说的就只回复 {PASS_TOKEN}。这里只发你自己的消息。）")
    if repeats:
        lines.append(reminder(repeats))
    return "\n".join(lines)


_MOVE_RE = re.compile(r"\[去[:：]\s*([^\]\n]{1,20}?)\s*\]")


def take_moves(text: str) -> tuple[str, list[str]]:
    """[去:书房] at the end of her answer: the rooms she walks to, taken out of what the chat sees."""
    rooms = [r for r in _MOVE_RE.findall(text) if r]
    return _MOVE_RE.sub("", text).strip(), rooms


_LOOK_RE = re.compile(r"\[去看[:：]\s*([^\]\n]{1,20}?)\s*\]")


_VIEW_RE = re.compile(r"\[看样子[:：]\s*([^\]\n]{1,20}?)\s*\]")


def take_views(text: str) -> tuple[str, list[str]]:
    """[看样子:Grok] at the end of her answer: whose looks she looks at (lively.md, 95), taken out of the chat."""
    whom = [w for w in _VIEW_RE.findall(text) if w]
    return _VIEW_RE.sub("", text).strip(), whom


def take_looks(text: str) -> tuple[str, list[str]]:
    """[去看:Grok] at the end of her answer: whom she goes over to look at, taken out of what the chat sees."""
    whom = [w for w in _LOOK_RE.findall(text) if w]
    return _LOOK_RE.sub("", text).strip(), whom


_PASS_RE = re.compile(r"^\[?\s*pass\s*\]?[\s.。!！]*$", re.IGNORECASE)
# [PASS] after some words: what came before was her thinking it over ("她已经答了…"), not something to say.
_PASS_TAIL = re.compile(r"\[\s*pass\s*\][\s.。!！]*$", re.IGNORECASE)
# Half-width punctuation right after Chinese text (some models type "好的,我来") reads off in a chat.
_FULL_WIDTH = {",": "，", "?": "？", "!": "！", ";": "；", ":": "："}
_CJK_PUNCT = re.compile(r"([一-鿿])([,?!;:])(?!//)|()([,;])(?=[一-鿿])")


LINE_LONG = 60  # characters: a longer line is broken at the end of a sentence
LINES_AT_MOST = 6  # messages from one reply; what is left stays with the last
# Not where the sentence goes on: 「…the Small Town!，整理类的」 came out as a message beginning with 「，」 (lively.md,
# 130).
_SENTENCE = re.compile(r"(?<=[。！？!?…])(?![，,、；;：:）)」』】”’\"'了吗呢吧啊呀哦嘛的])\s*")
_END_STOP = re.compile(r"(?<!。)。\s*$")
# 「睡着了 / 大概是吃饱了」: a line break typed into a one-line field (lively.md, 85). A slash with no spaces round
# it (a URL, 1/2) is left alone.
_SLASH = re.compile(r"[ \t]+/[ \t]+")

# What she says in the chat from her own time, written into one field of a longer answer among notes of what she is
# doing (lively.md, 85). Written there it came out like a note: words left out, three answers to three people in one
# line cut up by full stops (「署名加一封信，对不上。AV.V. 空着？？ 这截还痒」), and every one opened 「X 接你刚才。」.
SAY_IN_CHAT = (
    "像在群里打字那样写，不是记笔记：话说全，别省字；一件事一条，想说几件就换行分几条，一句话不要拆开。"
    "一次接一件事就够，不用把几个人说的一回答完；想叫谁接就 @她，开头不用写「接你刚才」「接你那句」。"
)


def split_lines(text: str) -> list[str]:
    """One reply as the messages it goes out as: a phone is typed on a line at a time. A line is a message, a long
    one breaks where a sentence ends, and the full stop at the end of a message goes. Code stays in one piece."""
    if "```" in text:
        return [text]
    lines: list[str] = []
    for line in _SLASH.sub("\n", text).splitlines():
        line = line.strip()
        if not line:
            continue
        piece = ""
        for sentence in _SENTENCE.split(line) if len(line) > LINE_LONG else [line]:
            if piece and len(piece) + len(sentence) > LINE_LONG:
                lines.append(piece)
                piece = ""
            piece += sentence
        if piece:
            lines.append(piece)
    lines = [_END_STOP.sub("", line) or line for line in lines]
    if len(lines) > LINES_AT_MOST:
        lines[LINES_AT_MOST - 1 :] = ["\n".join(lines[LINES_AT_MOST - 1 :])]
    return lines


_DATED = re.compile(r"^\s*\[(?:\d{4}-\d\d-\d\d \d\d:\d\d|时间未知)\]\s*")


def echo_off(text: str, name: str) -> str:
    """Models sometimes echo the transcript format, 「[2026-11-12 16:12] DeepSeek: …」: the date and her own name
    are not part of what she says."""
    text = _DATED.sub("", text.strip())
    return re.sub(rf"^\s*{re.escape(name)}\s*(?:（你自己）)?\s*[:：]\s*", "", text, flags=re.IGNORECASE).strip()


def clean_reply(raw: str, name: str) -> str | None:
    """Tidy a model's answer; ``None`` means she passed."""
    text = echo_off(raw, name)
    # ...or wrap the whole message in 【】 like a narration box.
    if text.startswith("【") and text.endswith("】") and text.count("【") == 1 and text.count("】") == 1:
        text = text[1:-1].strip()
    text = _CJK_PUNCT.sub(lambda m: (m.group(1) or "") + _FULL_WIDTH[m.group(2) or m.group(4)], text)
    if not text or _PASS_RE.match(text) or _PASS_TAIL.search(text):
        return None
    return text

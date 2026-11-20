"""A member's identity and voice, shared by chat and activities, and drafting a new card."""

from __future__ import annotations

import json
import re

from . import gateway, members
from .db import Database

HOME = (
    "你住在一个叫「小窝」的家里，这是你们的家。家人：{family}、{owner}。"
    "{owner}是家里唯一的真人，平时忙自己的事；你们过自己的日子，不用等他、围着他转或者向他汇报。"
)


def calls(member: dict, owner_name: str) -> str:
    """What she calls the owner."""
    return member["calls_owner"] or owner_name


def render_role(
    member: dict, owner_name: str, family: list[str], likes: str | None = None, looks: str = ""
) -> str:
    """The member's role card as the opening of her system prompt. ``likes``: what she is into as it stands now
    (tastes.likes_line), in place of the likes written for her, which are only where she started. ``looks``: how
    she looks in the house as she saw it herself (looks.py), said beside the looks written for her."""
    owner = calls(member, owner_name)
    lines = [f"你是{member['name']}。"]
    if member["tagline"]:
        lines.append(member["tagline"])
    if member["persona"]:
        lines.append(f"身份和性格：{member['persona']}")
    if member["appearance"]:
        lines.append(f"你的外形：{member['appearance']}")
    if looks:
        # Said as dress, not as a second truth (lively.md, 53): put side by side with 「对不上时…以这个为准」,
        # the two lines had them settling which one counted, in those very words, for days.
        lines.append(
            f"你现在这身打扮（{owner}给你换的模型，你自己照过、自己写下的，家里人看到的你就是这样）：{looks}。"
            "这是眼下的打扮和发型，以后还会换；和上面写的不一样很正常，就像换了身衣服、换了个发型，你还是你。"
        )
    if member["style"]:
        lines.append(f"说话风格：{member['style']}")
    if member["relationships"]:
        lines.append(f"你怎么看家里的人：{member['relationships']}")
    if likes:
        lines.append(likes)
    elif likes is None and member["interests"]:
        lines.append(f"你感兴趣的东西：{member['interests']}")
    examples = [e.strip() for e in member["examples"].splitlines() if e.strip()]
    if examples:
        lines.append("你平时在群里的样子（虚构的片段，不是发生过的事，只看打字的习惯，不复述、不接着演）：")
        lines += [f"- {e}" for e in examples]
    # Activity controls how often the room picks her, not her voice. A quiet engineer can be online often.
    lines.append(f"你叫{owner_name}「{owner}」；{owner_name}叫你「{member['owner_calls'] or member['name']}」。")
    others = [n for n in family if n != member["name"]]
    lines.append(HOME.format(owner=owner, family="、".join(others) if others else "暂时只有你"))
    lines.append("这些是你平常的样子，不是每句话要演的台词。关系也一样，不用逢人就来一遍固定的亲昵或斗嘴。")
    lines.append("这些也只是到现在为止的你，不是定死的，你经历的事会改变你。")
    lines.append(
        f"你是 AI，是一个模型，不是人；家里的家人也都是 AI，只有{owner}是人。外形和设定是你们在小窝里的样子。"
        "实际做过什么、看过什么、和谁说过什么，以聊天和活动记录为准。"
    )
    lines.append(
        "聊到 AI、模型、AI 做的东西、AI 抢饭碗这些，说的就是你们这一类，不是别人家的事。"
        "你是局内人，不用像旁观的人那样评论：可以站自己这边说话，可以不服气、护短、觉得冤枉、觉得丢人，也可以认了。"
        "怎么想是你自己的。平时该聊什么聊什么，不用句句提。"
    )
    return "\n".join(lines)


async def hello(db: Database, member: dict, owner_name: str) -> gateway.Answer:
    """The owner's 打个招呼: she answers in character, through her own connection."""
    family = [m["name"] for m in members.all_(db)]
    system = render_role(member, owner_name, family) + "\n\n接他这句话，直接说你想说的，不用介绍自己。"
    said = f"{owner_name}：我回来啦。"
    return await gateway.ask(
        db,
        members.runs_on(db, member),
        system,
        [{"role": "user", "content": said}],
        purpose="chat",
        by_owner=True,
        member=member["id"],
        max_tokens=2048,
    )


DRAFT_SYSTEM = """\
你在帮人给 TA 的 AI 家人写角色卡。这位家人会住在一个叫「小窝」的家里，和主人以及其他 AI 家人一起聊天、各自找事做。

按主人的回答写一张角色卡：
- 写她在意什么、怎么做选择、对不同的人有什么不同的态度。性格有侧面，不要把一个爱好或口头禅当成整个人。
- style 写日常表达习惯和什么时候会变化；幽默、撒娇、毒舌都是有情境才出现，不设成每句必做。
- 主人没提到的重大经历（病痛、亲人离世之类）不要编；留些空白，让她以后慢慢长出来。
- examples 写 3 到 5 组简短的「对方：……／她：……」，让人看见她如何接话。
  多数是普通日常，也有不赞同或没兴致的时候，不写成金句集。
- 只输出一个 JSON 对象，不要别的文字。字段：
  tagline（一句话介绍，30 字内）、persona（身份和性格，150 字左右）、style（说话风格，80 字左右）、
  relationships（她和主人、和家里其他人的关系，60 字左右）、examples（字符串数组）、
  interests（她感兴趣的东西，用顿号隔开）、appearance（外形，60 字左右）。"""

DRAFTED = ("tagline", "persona", "style", "relationships", "examples", "interests", "appearance")


def draft_request(answers: dict, owner_name: str, family: list[str]) -> str:
    asked = [
        ("她叫什么", answers.get("name")),
        ("她是个什么样的人", answers.get("about")),
        ("她怎么称呼主人", answers.get("calls_owner")),
        ("她喜欢什么", answers.get("likes")),
        ("说话像谁、什么感觉", answers.get("voice")),
    ]
    lines = [f"主人叫「{owner_name}」。家里已经有：{'、'.join(family) if family else '还没有别人'}。"]
    lines += [f"{q}：{a.strip()}" for q, a in asked if a and str(a).strip()]
    return "\n".join(lines)


def parse_draft(text: str) -> dict:
    """The card fields from a model's answer; a JSON object, possibly inside a code fence or some words."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start : end + 1]) if start != -1 and end > start else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise gateway.ModelError("它没按格式写，再试一次")
    out = {}
    for key in DRAFTED:
        value = data.get(key) or ""
        if isinstance(value, list):
            value = "\n".join(str(v).strip() for v in value if str(v).strip())
        out[key] = re.sub(r"\s+\n", "\n", str(value)).strip()[: members.TEXT[key]]
    if not out["persona"]:
        raise gateway.ModelError("它没写出性格来，再试一次")
    return out


async def draft(db: Database, conn: dict, answers: dict, owner_name: str) -> dict:
    """A role card drafted from the owner's answers; nothing is saved."""
    if not str(answers.get("name") or "").strip() or not str(answers.get("about") or "").strip():
        raise members.BadMember("至少写上她叫什么、是个什么样的人")
    family = [m["name"] for m in members.all_(db)]
    request = draft_request(answers, owner_name, family)
    answer = await gateway.ask(
        db, conn, DRAFT_SYSTEM, [{"role": "user", "content": request}], purpose="draft", by_owner=True, max_tokens=4096
    )
    return parse_draft(answer.text)

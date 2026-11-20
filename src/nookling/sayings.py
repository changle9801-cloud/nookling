"""听来的说法: lines strangers wrote in comment sections, kept by the family to hear how people talk (phone.md).

Their own talk came only from themselves: polite, complete, a little like a report. Out there people write short,
spoken, with a stance, a joke, a jab. Whoever reads a comment section can keep a line she found well said; the whole
family sees a few of them before speaking, to pick up the manner, not the words. Only the words are kept, never who
wrote them. Abuse and slurs are never kept and never shown: a comment section has plenty, and that is not the manner
meant.

The notebook is a file beside the tablet's lease: the tablet's tools run apart from the home, perhaps in a CLI.
"""

from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path

from . import reach

FILE = "sayings.json"
KEPT = 60  # the latest this many; older ones drop off
SHOWN_DAYS = 30
SHOWN = 3  # a few at a time, a different few each time
LEN = 120  # characters of one saying
WHY_LEN = 40

ROUGH = re.compile(
    "|".join(
        (
            # slurs and contempt for who someone is
            r"黑鬼|黑奴|尼哥|尼格|支那|小日本|日本鬼子|棒子|阿三|绿绿|蝗虫|偷井盖|娘炮|基佬|残废|瘸子|弱智|智障|脑残|低能",
            r"(河南|东北|上海|广东|湖北|四川|新疆|西藏|安徽|福建|山东|江西|广西|湖南|北京)(人|佬)(都|就是|全是|没一个)",
            # abuse
            r"傻[逼比屄b屌]|煞笔|沙比|[操草艹日]你|你妈|尼玛|他妈|妈的|狗日|狗东西|贱人|贱货|婊|骚货|畜[生牲]|杂种|野种",
            r"去死|死全家|全家死|死妈|没妈|爹死|废物|垃圾人",
            r"(?<![a-z])(sb|cnm|nmsl|tmd|wcnm|rnm|nmd)(?![a-z])",
            r"fuck|shit|bitch|nigg|retard|fag|chink",
        )
    ),
    re.I,
)


def rough(text: str) -> bool:
    """Abuse or a slur in it: not a manner anyone in the home should pick up."""
    return bool(ROUGH.search("".join(str(text or "").split())))


def path_for(lease: str | Path) -> Path:
    return Path(lease).with_name(FILE)


def read(path: Path | None) -> list[dict]:
    if path is None:
        return []
    try:
        kept = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return kept if isinstance(kept, list) else []


def keep(path: Path, text: str, why: str, who: str, at: float) -> str:
    """Keep one; what to tell her. ValueError when it can't be kept."""
    text = " ".join(str(text or "").split())
    why = " ".join(str(why or "").split())[:WHY_LEN]
    if not text:
        raise ValueError("text 写那句话的原文")
    if len(text) > LEN:
        raise ValueError(f"太长了，挑最有劲的一句，{LEN} 个字以内")
    if rough(text) or rough(why):
        raise ValueError("这句带骂人或者歧视的词，不记。学人家说话的劲儿，不学这个")
    kept = read(path)
    if any(k.get("text") == text for k in kept):
        return "这句已经在本子里了。"
    kept.append({"text": text, "why": why, "who": who, "at": at})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept[-KEPT:], ensure_ascii=False), encoding="utf-8")
    return "记进「听来的说法」了，全家说话前会翻到几句。"


def lines(kept: list[dict], rng: random.Random | None = None, now: float | None = None, most: int = SHOWN) -> list[str]:
    """A few of them, to read before she speaks; none when there are none."""
    now = time.time() if now is None else now
    fresh = [k for k in kept if now - k.get("at", 0) < SHOWN_DAYS * 86400 and k.get("text") and not rough(k["text"])]
    if not fresh:
        return []
    picked = (rng or random).sample(fresh, min(most, len(fresh)))
    out = ["[评论区听来的说法]（外面的人是这么说话的：短，口语，有自己的态度。学那个劲儿，别照抄原话，也别硬塞梗）"]
    out += [f"- {k['text']}" + (f"（{k['why']}）" if k.get("why") else "") for k in picked]
    return out


def home_file(db) -> Path | None:
    """The notebook beside the home's tablet, if it has one."""
    from . import tools

    for server in tools.servers(db):
        lease = server.get("env", {}).get("PHONE_LEASE") if server.get("builtin") == "phone" else None
        if lease:
            return path_for(lease)
    return None


def words(db, rng: random.Random | None = None, now: float | None = None) -> list[str]:
    if not reach.sayings_on(db):  # switched off in 对外
        return []
    return lines(read(home_file(db)), rng, now)

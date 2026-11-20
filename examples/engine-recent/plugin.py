"""最近的事: an example engine (docs/plugins.md, 引擎). A recall engine that doesn't look at what is being said:
she simply remembers the latest few things she knew. Not better than the home's own way; it shows how one is
written, and lets you try switching in 扩展 → 引擎.

Put this folder in <data_dir>/extensions/, turn it on in 扩展 → 插件, then pick it in 扩展 → 引擎 → 想起来.
"""

from nookling.plugins import Engine, Plugin

LATEST = 6


def recall(db, member_id: str, about: str, memories: list[dict]) -> list[int]:
    """``memories``: everything she may remember now (hers and the family's). Hand back ids from among them."""
    return [m["id"] for m in sorted(memories, key=lambda m: m["created"], reverse=True)[:LATEST]]


PLUGIN = Plugin(
    name="engine_recent",
    title="最近的事",
    about="一个「想起来」的引擎：不看在聊什么，只想起最近记下的几件事。写引擎的例子。",
    engines={"latest": Engine("recall", "最近的事", f"最近记下的 {LATEST} 件", recall)},
)

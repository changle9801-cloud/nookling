"""CLI subscriptions (n4-takeover.md, 2): members who think through Claude Code, Codex or Grok, using the
subscription the owner is logged in to on this computer; or through opencode, or any other command-line agent
(plug-points.md, 3), with whatever it is logged in to.

Each turn is one question and one answer (the recent chat is sent every time, as with an API), run in the
member's own folder in the data directory. Nothing of the owner's own CLI setup is used or changed: no
settings, MCP servers, rules or memories, and no tools. A subscription is not billed per token, so a call costs
nothing here, but it counts against the daily number of background calls. Another agent Nookling doesn't know
is the exception: its own tools can't be made sure to be off (``risky``), so the owner confirms it when adding.
"""

from ...plugins import Kind, Plugin
from . import claude, codex, grok, opencode, other

PLUGIN = Plugin(
    name="cli",
    title="CLI 订阅",
    tagline="用电脑上登录好的 CLI 订阅说话",
    i18n={
        "en": {
            "title": "CLI subscriptions",
            "tagline": "Talk through the CLIs signed in on this computer",
            "about": (
                "Lets the family talk through the Claude Code, Codex and Grok subscriptions signed in on this "
                "computer, or opencode and other command-line agents."
            ),
        }
    },
    about="让家人用这台电脑上登录好的 Claude Code、Codex、Grok 订阅说话，也可以用 opencode 或别的命令行 agent。"
    "不动你自己的 CLI 设置，不给她们任何工具。",
    kinds={
        "claude_cli": Kind(
            "Claude Code（订阅）",
            claude,
            "要先装好 claude 并登录",
            "不填就用它的默认；也可以写 opus、sonnet",
            True,
            subscription=True,
        ),
        "codex_cli": Kind("Codex（订阅）", codex, "要先装好 codex 并登录", "不填就用它的默认", True, subscription=True),
        "grok_cli": Kind("Grok（订阅）", grok, "要先装好 grok 并登录", "不填就用它的默认", True, subscription=True),
        "opencode_cli": Kind(
            "opencode",
            opencode,
            "要先装好 opencode 并登录（opencode auth login）；它的工具用它自己的权限设置全部拒绝。"
            "你如果有 opencode 的全局设置或 AGENTS.md，它还是会读到",
            "provider/模型，比如 deepseek/deepseek-chat；不填就用它的默认",
            True,
        ),
        "other_cli": Kind(
            "其他命令行 agent",
            other,
            "填启动的程序、参数、提示词怎么给、回答怎么读。小窝不认识它，没法确认它自己的工具关了",
            "会替换参数里的 {model}；不用就空着",
            True,
            options=other.options,
            form=other.FORM,
            risky=True,
        ),
    },
)

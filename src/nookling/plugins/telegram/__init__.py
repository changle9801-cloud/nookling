"""The Telegram bridge (n4-takeover.md, 4): the family chat also in a Telegram group, as in the old project."""

from ...plugins import Plugin
from . import settings
from .bridge import TelegramBridge

PLUGIN = Plugin(
    name="telegram",
    title="Telegram 桥",
    tagline="家里的群聊也在 Telegram 群里",
    i18n={
        "en": {
            "title": "Telegram bridge",
            "tagline": "The family chat in a Telegram group too",
            "about": (
                "The family chat is also a Telegram group: you talk there, they answer with their own bots, and what "
                "is said at home shows there too."
            ),
        }
    },
    about="家里的群聊同时在一个 Telegram 群里：你在群里说话家人们接，她们用各自的 bot 回；在家里说的话群里也看得到。",
    bridge=TelegramBridge,
    settings=settings,
)

"""Stickers, memes and kaomoji (n4-takeover.md, 6): what makes the family chat sound like the family."""

from ...plugins import Plugin
from . import library

PLUGIN = Plugin(
    name="stickers",
    title="表情包",
    tagline="群聊里发表情包",
    i18n={
        "en": {
            "title": "Stickers",
            "tagline": "Stickers in the family chat",
            "about": (
                "The family can send stickers, kaomoji and the home's running jokes in the chat; stickers show both "
                "at home and in Telegram."
            ),
        }
    },
    about="家人们在群聊里可以发表情包、带颜文字、接家里的梗；表情包在家里的页面和 Telegram 群里都看得到。",
    settings=library,
    chat=library,
)

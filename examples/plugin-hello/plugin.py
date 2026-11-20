"""每日一句: an example plugin (docs/plugins.md). The owner writes one line in its settings; while it is on,
every member reads that line before she answers in the family chat.

Put this folder in <data_dir>/extensions/, then turn it on in 扩展 → 插件.
"""

import json

from nookling.plugins import Plugin

KEY = "plugin.hello"  # its settings, in the home table


def _read(db) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    return {"line": "", **(json.loads(row["value"]) if row else {})}


class Settings:
    @staticmethod
    def view(db) -> dict:
        return _read(db)

    @staticmethod
    def change(db, body: dict) -> dict:
        line = str(body.get("line", "")).strip()
        if len(line) > 200:
            raise ValueError("一句话就好，200 个字以内")
        db.execute(
            "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (KEY, json.dumps({"line": line}, ensure_ascii=False)),
        )
        return _read(db)


class Chat:
    @staticmethod
    def prompt(db, member: dict) -> str:
        line = _read(db)["line"]
        return f"（主人今天想让大家记着：{line}）" if line else ""

    @staticmethod
    def reply(db, member: dict, text: str):
        return text, []


PLUGIN = Plugin(
    name="hello",
    title="每日一句",
    about="在设置里写一句话，家人们说话前都会看到它。写插件的例子。",
    settings=Settings,
    chat=Chat,
)

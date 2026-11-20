"""Stickers, memes and kaomoji (n4-takeover.md, 6). Names are made up."""

import asyncio
import base64
import json
import random

import pytest
from test_telegram import CONTROLLER, GROUP, OSAKA_BOT, bridge_for, group_msg, home, tg  # noqa: F401 - fixtures

from nookling import connections, members, oldhome, owner, plugins
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.plugins.stickers import library

GIF = b"GIF89a fake"


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def family(db):
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
    plugins.switch(db, "stickers", True)
    return a, b


def test_she_is_offered_her_stickers_her_kaomoji_and_the_memes(db):
    a, b = family(db)
    library.add_sticker(db, "pat.gif", GIF, "摸摸头", "安慰人的时候")
    library.add_sticker(db, "mine.png", b"png", "大阪专属", members_=[a["id"]])
    library.change(db, {"kaomoji": {"text": "(๑•̀ㅂ•́)و✧", "mood": "加油", "members": [b["id"]]}})
    library.change(db, {"meme": {"text": "大阪总把木星认成金星"}})
    mine, hers = library.prompt(db, a), library.prompt(db, b)
    assert "摸摸头（安慰人的时候）" in mine and "大阪专属" in mine and "大阪专属" not in hers
    assert "(๑•̀ㅂ•́)و✧（加油）" in hers and "(๑•̀ㅂ•́)و✧" not in mine
    assert "大阪总把木星认成金星" in mine and "[梗:" in mine
    assert "(≧▽≦)（开心）" in mine  # a new home starts with a few faces everyone may use


def test_tags_become_stickers_and_memes(db):
    a, b = family(db)
    pat = library.add_sticker(db, "pat.gif", GIF, "摸摸头")
    library.add_sticker(db, "mine.png", b"png", "大阪专属", members_=[a["id"]])
    text, after = library.reply(
        db, b, "别难过 [表情:摸摸头][表情:摸摸头] [表情:大阪专属][梗:阿紫的电影清单永远看不完|https://x.test/m]"
    )
    assert text == "别难过" and after == [{"text": "[表情:摸摸头]", "image": pat["file"]}]  # one per message
    (meme,) = library.load(db)["memes"]
    assert (meme["text"], meme["url"], meme["added_by"]) == ("阿紫的电影清单永远看不完", "https://x.test/m", b["id"])
    library.reply(db, a, "[梗:阿紫的电影清单永远看不完]")
    assert len(library.load(db)["memes"]) == 1  # not twice


def test_in_the_chat_a_sticker_follows_her_words(db):
    a, _ = family(db)
    pat = library.add_sticker(db, "pat.gif", GIF, "摸摸头")
    prompts = []

    async def ask(member, system, prompt):
        prompts.append(prompt)
        return "抱抱 [表情:摸摸头]" if member["name"] == "大阪" else "[PASS]"

    async def go():
        chat = Conversation(db, ask=ask, config=RoundConfig(follow_up_chance=0.001), rng=random.Random(1))
        chat.say("@大阪 今天好累")
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    hers = [(m.text, m.image) for m in chat.messages if m.speaker_id == a["id"]]
    assert hers == [("抱抱", ""), ("[表情:摸摸头]", pat["file"])]
    assert "表情包：" in prompts[0]
    plugins.switch(db, "stickers", False)
    assert plugins.chat_reply(db, a, "x [表情:摸摸头]") == ("x [表情:摸摸头]", [])


def test_the_page_adds_changes_and_deletes(db):
    a, _ = family(db)
    data = base64.b64encode(GIF).decode()
    view = library.change(
        db, {"add_sticker": {"name": "wave.gif", "data": data, "label": "挥手", "members": [a["id"], "nobody"]}}
    )
    (s,) = view["stickers"]
    assert s["members"] == [a["id"]] and view["kinds"][s["id"]] == "animation"
    assert (db.path.parent / "images" / s["file"]).read_bytes() == GIF
    library.change(db, {"sticker": {"id": s["id"], "label": "挥挥手", "enabled": False}})
    assert library.load(db)["stickers"][0]["label"] == "挥挥手" and not library.load(db)["stickers"][0]["enabled"]
    with pytest.raises(library.BadSticker):
        library.change(db, {"add_sticker": {"name": "x.exe", "data": data, "label": "坏"}})
    with pytest.raises(library.BadSticker):
        library.change(db, {"add_sticker": {"name": "x.gif", "data": data, "label": " "}})
    library.change(db, {"delete_sticker": s["id"]})
    assert library.load(db)["stickers"] == [] and not (db.path.parent / "images" / s["file"]).exists()
    m = library.change(db, {"meme": {"text": "老梗", "url": ""}})["memes"][0]
    library.change(db, {"meme": {"id": m["id"], "enabled": False}})
    assert library.load(db)["memes"][0]["enabled"] is False
    library.change(db, {"delete_meme": m["id"]})
    assert library.change(db, {"per_message": 9})["per_message"] == 3


def test_telegram_sends_them_knows_them_and_collects_them(home, tg):  # noqa: F811
    h, osaka, _ = home
    plugins.switch(h.db, "stickers", True)
    pat = library.add_sticker(h.db, "pat.gif", GIF, "摸摸头", "安慰人")
    b = bridge_for(h, osaka)
    asyncio.run(
        b._post(
            {"id": 5, "speaker": osaka["id"], "name": "大阪", "text": "[表情:摸摸头]", "image": pat["file"], "via": ""}
        )
    )
    (sent,) = [(who, m) for who, m, f in tg.sent if m.startswith("send") and m != "sendChatAction"]
    assert sent == ("osaka", "sendAnimation")
    unique = library.load(h.db)["stickers"][0]["tg_ids"][0]
    asyncio.run(b._message(group_msg(mid=40, animation={"file_id": "x", "file_unique_id": unique})))
    (said,) = h.chat.said
    assert said.text == "[发了表情：摸摸头（安慰人）]" and said.image == pat["file"]
    sticker = {"file_id": "S1", "file_unique_id": "US1", "emoji": "😺"}
    asyncio.run(b._message(group_msg("/收藏 小猫 | 撒娇的时候", mid=41, reply_to_message={"sticker": sticker})))
    added = library.load(h.db)["stickers"][-1]
    assert (added["label"], added["description"], added["tg_ids"], added["file"].endswith(".webp")) == (
        "小猫",
        "撒娇的时候",
        ["US1"],
        True,
    )
    assert "收藏好了：小猫" in tg.said()[-1][1]


def test_the_old_library_comes_over(tmp_path):
    old = tmp_path / "old"
    (old / "stickers").mkdir(parents=True)
    (old / "stickers" / "a1.gif").write_bytes(GIF)
    (old / "settings.json").write_text(json.dumps({"participants": [{"id": "osaka", "name": "大阪", "kind": "none"}],
                                                   "stickers": {"max_per_message": 2}}), encoding="utf-8")  # fmt: skip
    (old / "stickers.json").write_text(json.dumps({"stickers": [
        {"id": "a1", "file": "a1.gif", "label": "摸摸头", "description": "", "enabled": True, "members": ["osaka"], "tg_ids": ["T1"]},
        {"id": "a2", "file": "gone.png", "label": "不见了", "enabled": True, "members": [], "tg_ids": []}]}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
    (old / "memes.json").write_text(json.dumps({"memes": [{"id": "m1", "text": "老梗", "url": "", "added_by": "osaka", "ts": 1, "enabled": True}]}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
    (old / "kaomoji.json").write_text(json.dumps({"kaomoji": [{"id": "k1", "text": "(≧▽≦)", "mood": "开心", "members": ["osaka"], "enabled": True}]}, ensure_ascii=False), encoding="utf-8")  # fmt: skip
    (tmp_path / "new").mkdir()
    db = Database.open(tmp_path / "new")
    report = oldhome.run(db, old, write=False)
    assert report.counts["表情包"] == 1 and not (tmp_path / "new" / "images").exists()  # a look copies nothing
    report = oldhome.run(db, old, write=True)
    osaka = members.all_(db)[0]
    lib = library.load(db)
    (s,) = lib["stickers"]
    assert (s["file"], s["members"], s["tg_ids"]) == ("st-a1.gif", [osaka["id"]], ["T1"])
    assert (tmp_path / "new" / "images" / "st-a1.gif").read_bytes() == GIF
    assert lib["memes"][0]["added_by"] == osaka["id"] and lib["kaomoji"][0]["members"] == [osaka["id"]]
    assert lib["per_message"] == 2 and "stickers" in plugins.enabled(db)
    assert any("1 个表情包" in x for x in report.skipped)
    db.close()

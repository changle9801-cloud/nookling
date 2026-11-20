"""Going to someone who is busy: left for now, kept if it matters, and she hears who came by (lively.md, 24)."""

import asyncio
import json
import random

import pytest

from nookling import came_by, cares, connections, homeclock, members, owner
from nookling.conversation import Conversation
from nookling.db import Database
from nookling.house import House
from nookling.house_now import see
from nookling.life import Life

NOON = 1_800_000_000.0


class Home:
    def __init__(self, db):
        self.db, self.clock = db, [NOON]
        conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
        self.a = members.add(db, {"name": "大阪", "connection_id": conn["id"]})
        self.b = members.add(db, {"name": "阿紫", "connection_id": conn["id"]})
        self.house = House(db, now=self.now, rng=random.Random(1))
        self.house.ensure(members.all_(db))
        self.next = {}
        self.later = ""  # what whoever is approached says when she would rather not talk just now
        self.prompts = []
        self.life = Life(db, self.house, Conversation(db, ask=self.ask), ask=self.ask, now=self.now)

    def now(self):
        return self.clock[0]

    async def ask(self, member, system, prompt):
        self.prompts.append((member["name"], prompt))
        if "现在想做什么" in prompt:
            return json.dumps(self.next[member["name"]], ensure_ascii=False)
        if "来找你私聊" in prompt and self.later:
            return json.dumps({"message": self.later, "later": True}, ensure_ascii=False)
        said = sum(1 for line in prompt.splitlines() if line.startswith(("大阪：", "阿紫：")))
        return json.dumps({"message": f"第{said + 1}句", "done": said >= 2}, ensure_ascii=False)

    def run(self, member, **decision):
        self.next[member["name"]] = decision
        self.clock[0] += 60
        return asyncio.run(self.life.run(members.get(self.db, member["id"])))

    def told(self, member):
        return see(
            self.db, self.house, members.get(self.db, member["id"]), members.all_(self.db), set(), now=self.now()
        )


@pytest.fixture
def h(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    yield Home(db)
    db.close()


TALK = {"action": "chat", "peer": "阿紫", "topic": "80分口碑到底够不够", "message": "阿紫，想跟你说个事"}


def test_she_is_busy_so_it_waits_and_both_of_them_know(h):
    a, b, db = h.a, h.b, h.db
    h.life.active.add(b["id"])  # in the middle of something of her own
    done = h.run(a, **TALK, hold=True)
    # Not a failure, and nothing was said: no talk, nothing for the room to remember of one.
    assert done["status"] == "done" and done["action"] == "chat"
    assert done["summary"] == "想找阿紫聊「80分口碑到底够不够」，她在忙，先没说，这件事还记着"
    assert db.one("SELECT count(*) AS n FROM talks")["n"] == 0 and db.one("SELECT count(*) AS n FROM traces")["n"] == 0
    # She was offered the choice in so many words.
    chat_line = next(line for line in h.prompts[0][1].splitlines() if "- chat：" in line)
    assert "她要是正忙或者睡了，这回就先不说" in chat_line and '"hold": false' in h.prompts[0][1]
    # It stays on her mind, and comes first among what she cannot put down.
    [kept] = cares.open_(db, a["id"], h.now(), "tell")
    assert (kept["text"], kept["source"]) == ("想跟阿紫说：80分口碑到底够不够", f"tell:{b['id']}")
    hers = cares.words(db, a["id"], h.now() + 300)
    assert "想跟阿紫说：80分口碑到底够不够，她那会儿没空，还没说上。想说就再去找她（chat）" in hers[1]
    # Twenty minutes on it pulls hard enough to give her a turn of its own, with this for the reason.
    later = h.now() + 20 * 60
    assert cares.strongest(db, a["id"], later)["pull"] >= cares.URGE
    assert cares.what_pulls(cares.strongest(db, a["id"], later)) == "想跟阿紫说：80分口碑到底够不够，还没说上"
    # The other hears who came by and about what, for a few hours: something to know, not a summons at the top.
    theirs = h.told(b)
    assert "[有人找过你]（知道就行。想聊可以去找她，选 chat；你有自己的事就先忙自己的）" in theirs
    assert not theirs.startswith("[有人找过你]")
    assert "- 大阪 1 分钟前来找过你，想跟你说「80分口碑到底够不够」，你那会儿在忙。" in theirs
    assert "有人找过你" not in h.told(a)
    assert came_by.told(db, b["id"], {a["id"]: "大阪"}, h.now() + came_by.NEWS + 1) == []


def test_only_what_matters_to_her_is_kept(h):
    a, b, db = h.a, h.b, h.db
    h.life.active.add(b["id"])
    passing = h.run(a, **{**TALK, "topic": "今天真安静"})  # a word in passing: she did not say it should wait
    assert passing["summary"] == "想找阿紫聊「今天真安静」，她在忙，先没说"
    assert cares.open_(db, a["id"], h.now(), "tell") == []
    assert "想跟你说「今天真安静」" in h.told(b)  # the other still hears she came by
    # Sent by something she already cannot put down, it is kept without her saying so.
    wonder = cares.add(db, a["id"], "80分口碑、86%好评，还是不够。那到底要卖多少才算够？", "read", h.now())
    h.run(a, **TALK, care=wonder)
    assert [r["text"] for r in cares.open_(db, a["id"], h.now(), "tell")] == ["想跟阿紫说：80分口碑到底够不够"]
    assert len(cares.open_(db, a["id"], h.now(), "wonder")) == 1  # what she wonders about is still hers to find out
    # Asleep is the same as busy.
    h.life.active.discard(b["id"])
    h.house.lie_down(b["id"])
    asleep = h.run(a, **{**TALK, "topic": "明天一起浇花"}, hold="true")
    assert asleep["summary"] == "想找阿紫聊「明天一起浇花」，她在睡觉，先没说，这件事还记着"
    assert "你那会儿在睡觉" in h.told(b)


def test_once_they_have_talked_it_is_said(h):
    a, b, db = h.a, h.b, h.db
    h.life.active.add(b["id"])
    h.run(a, **TALK, hold=True)
    h.life.active.discard(b["id"])
    talked = h.run(a, **TALK)
    assert talked["summary"].startswith("和阿紫聊了「80分口碑到底够不够」")
    assert cares.open_(db, a["id"], h.now(), "tell") == []
    row = db.one("SELECT status, answer FROM cares WHERE kind = 'tell'")
    assert (row["status"], row["answer"]) == ("settled", cares.SAID)
    assert "有人找过你" not in h.told(b)


def test_the_one_she_wanted_comes_to_her_instead(h):
    a, b, db = h.a, h.b, h.db
    h.life.active.add(b["id"])
    h.run(a, **TALK, hold=True)
    h.life.active.discard(b["id"])
    # She was told someone came by; going to her settles it from both sides.
    back = h.run(b, action="chat", peer="大阪", topic="你刚才找我", message="你刚才找我？")
    assert back["summary"].startswith("和大阪聊了「你刚才找我」")
    assert cares.open_(db, a["id"], h.now(), "tell") == [] and "有人找过你" not in h.told(b)


def test_she_need_not_drop_what_she_is_doing_for_whoever_comes(h):
    a, b, db = h.a, h.b, h.db
    was = dict(h.house.where[b["id"]])
    h.house.settle(b["id"], "窝在床上翻那本书", h.now() + 1500)  # at something of her own, for a while yet
    h.later = "等我把这段看完，晚点找你"
    said = []
    h.life.tell = said.append
    done = h.run(a, **TALK, hold=True)
    # She was asked where she was, with what she was doing, and it was hers to say not now.
    asked = next(p for name, p in h.prompts if name == "阿紫")
    assert asked.startswith("大阪来找你私聊") and "你正在窝在床上翻那本书，本来打算再待 2" in asked
    assert "你不用迁就她" in asked and "大阪：阿紫，想跟你说个事" in asked
    # Nobody went anywhere and no talk was had; each said her line, and each goes on with her own.
    assert done["status"] == "done" and done["summary"] == (
        "想找阿紫聊「80分口碑到底够不够」，她说「等我把这段看完，晚点找你」，这回先没聊，这件事还记着"
    )
    assert h.house.where[b["id"]]["room"] == was["room"] and h.house.where[b["id"]]["doing"] == "窝在床上翻那本书"
    assert db.one("SELECT count(*) AS n FROM talks")["n"] == 0
    lines = [(e["member"], e["text"]) for e in said if e["type"] == "say"]
    assert lines == [(a["id"], "阿紫，想跟你说个事"), (b["id"], "等我把这段看完，晚点找你")]
    # It stays with the one who came, and the one who said later knows she did.
    assert [r["text"] for r in cares.open_(db, a["id"], h.now(), "tell")] == ["想跟阿紫说：80分口碑到底够不够"]
    assert "- 大阪 1 分钟前来找过你，想跟你说「80分口碑到底够不够」，你那会儿说晚点再聊。" in h.told(b)
    # Later she does feel like it: then they talk, and it is said.
    h.later = ""
    assert h.run(a, **TALK)["summary"].startswith("和阿紫聊了「80分口碑到底够不够」")
    assert cares.open_(db, a["id"], h.now(), "tell") == []


def test_kept_in_the_table_like_the_rest(h):
    db, a = h.db, h.a
    made = cares.to_tell(db, a["id"], h.b["id"], "阿紫", "  明天\n一起浇花  ", NOON)
    assert db.one("SELECT kind, text FROM cares WHERE id = ?", (made,))["text"] == "想跟阿紫说：明天 一起浇花"
    assert cares.to_tell(db, a["id"], h.b["id"], "阿紫", "明天 一起浇花", NOON + 5) == made  # the same thing is not two
    assert cares.settle(db, a["id"], made, "想明白了") is None  # said by saying it to her, not by thinking it over
    assert cares.let_go(db, a["id"], made, NOON + 10)["id"] == made  # but she may let it go

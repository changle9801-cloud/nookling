"""The family chat: who answers, in what order, and what each member is shown. Models are scripted fakes."""

import asyncio
import random
import time
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest

from nookling import chat_prompts, connections, gateway, members, owner, transcript
from nookling.app import HOME_CHAT
from nookling.chat_prompts import clean_reply
from nookling.conversation import Conversation, RoundConfig
from nookling.db import Database
from nookling.transcript import OWNER, Message

# Hardly anyone wants to speak unless owed (the dice almost never say yes), so the guaranteed answer shows;
# not zero, so who would most like to answer still ranks first.
QUIET = RoundConfig(follow_up_chance=0.001)
LIVELY = RoundConfig(follow_up_chance=1.0, follow_up_decay=1.0)  # everyone always wants to, until out of turns


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


def family(db, *names, **fields):
    conn = connections.add(db, {"name": "假的", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    made = {}
    for name in names:
        made[name] = members.add(db, {"name": name, "connection_id": conn["id"], **fields.get(name, {})})
    return made


class Script:
    """A fake model per member: answers from a list (or a function of the prompt), and keeps every call."""

    def __init__(self, **answers):
        self.answers = answers
        self.calls: list[tuple[str, str, str]] = []

    async def __call__(self, member, system, prompt):
        self.calls.append((member["name"], system, prompt))
        answer = self.answers.get(member["name"], "嗯嗯")
        if callable(answer):
            answer = answer(prompt)
        elif isinstance(answer, list):
            answer = answer.pop(0) if answer else "[PASS]"
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, tuple):  # (seconds to think, answer)
            await asyncio.sleep(answer[0])
            answer = answer[1]
        return answer

    @property
    def who(self) -> list[str]:
        return [name for name, _, _ in self.calls]


def run(db, script, *said, config=QUIET, seed=1):
    async def go():
        chat = Conversation(db, ask=script, config=config, rng=random.Random(seed))
        for text in said:
            chat.say(text)
            await chat.wait_idle()
        return chat

    return asyncio.run(go())


def lines(chat):
    return [(m.speaker_name, m.text) for m in chat.messages]


def test_what_nobody_was_called_for_may_go_unanswered(db):
    family(db, "大阪", "小满", "阿青")
    chat = run(db, Script(), "今天好冷")
    assert "保底" not in [d["what"] for g in chat.decision_report() for d in g["steps"]]  # nobody is made to


def test_she_who_is_busy_answers_when_she_is_free(db):
    family(db, "大阪", "小满")
    osaka = next(m for m in members.all_(db) if m["name"] == "大阪")
    script = Script(大阪="刚才在忙", 小满="[PASS]")
    busy = {osaka["id"]}

    async def go():
        chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
        chat.busy_now = lambda: busy
        chat.say("@大阪 在吗")
        await chat.wait_idle()
        assert not any(m.speaker_name == "大阪" for m in chat.messages)  # in the middle of something
        busy.clear()
        chat.free(osaka["id"])
        await chat.wait_idle()
        return chat

    assert ("大阪", "刚才在忙") in [(m.speaker_name, m.text) for m in asyncio.run(go()).messages]


def test_looking_up_with_nothing_new_is_nothing(db):
    family(db, "大阪")

    async def go():
        chat = Conversation(db, ask=Script(大阪="不该说"), config=QUIET, rng=random.Random(1))
        chat.free(members.all_(db)[0]["id"])
        await chat.wait_idle()
        return chat

    assert asyncio.run(go()).messages == []


def test_said_to_all_of_them_someone_answers(db):
    family(db, "大阪", "小满", "阿青")
    chat = run(db, Script(), "你们今天好冷吗")
    assert len(chat.messages) == 2 and chat.messages[1].speaker_name in {"大阪", "小满", "阿青"}
    opening = next(g for g in chat.decision_report() if g["for"].startswith("小林"))
    assert [d["what"] for d in opening["steps"]].count("保底") == 1


def test_in_the_chat_a_tool_can_take_her_to_its_furniture(db, monkeypatch):
    family(db, "大阪")
    chat = Conversation(db, config=QUIET, rng=random.Random(1))
    chat.house, chat.tell = "the house", "the page"
    seen = {}

    async def ask(*args, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(text="好")

    monkeypatch.setattr(gateway, "ask", ask)
    member = members.all_(db)[0]
    assert asyncio.run(chat._ask_model(member, "sys", "你好")) == "好"
    assert seen["with_tools"] and (seen["house"], seen["tell"]) == ("the house", "the page")


def test_a_reply_of_several_lines_is_several_messages_and_all_it_called_are_owed(db):
    family(db, "大阪", "阿紫")
    config = RoundConfig(follow_up_chance=0.001, line_pause=(0, 0))
    chat = run(db, Script(大阪="哈哈\n@阿紫 你看。", 阿紫="看了"), "@大阪 在吗", config=config)
    said = [(m.speaker_name, m.text) for m in chat.messages]
    assert ("大阪", "哈哈") in said and ("大阪", "@阿紫 你看") in said
    assert ("阿紫", "看了") in said


def test_whoever_is_called_answers(db):
    family(db, "大阪", "小满", "阿青")
    for said, who in [("@小满 在吗", "小满"), ("阿青你吃饭没", "阿青")]:
        script = Script()
        run(db, script, said)
        assert script.who[0] == who


def test_passing_says_nothing(db):
    family(db, "大阪", "小满")
    script = Script(大阪="[PASS]", 小满="pass。")
    chat = run(db, script, "@大阪 嗯")
    assert lines(chat) == [("小林", "@大阪 嗯")] and len(script.calls) >= 1


def test_a_member_calls_another_who_answers(db):
    family(db, "大阪", "小满", "阿青")
    script = Script(大阪=["@阿青 你怎么看", "[PASS]"], 小满="[PASS]", 阿青=["我觉得行", "[PASS]"])
    chat = run(db, script, "@大阪 周末去爬山吗")
    assert lines(chat)[:3] == [("小林", "@大阪 周末去爬山吗"), ("大阪", "@阿青 你怎么看"), ("阿青", "我觉得行")]
    assert chat.messages[1].mentions == (members.all_(db)[2]["id"],)


def test_turns_run_out(db):
    family(db, "大阪", "小满")
    script = Script(大阪=lambda p: "大阪又说一句", 小满=lambda p: "小满又说一句")
    chat = run(db, script, "大家聊聊", config=LIVELY)
    said = [name for name, _ in lines(chat)[1:]]
    assert said.count("大阪") == 3 and said.count("小满") == 3  # max_turns each, then the round ends


def test_a_failure_is_noticed_and_the_others_carry_on(db):
    family(db, "大阪", "小满")
    script = Script(大阪=gateway.ModelError("key 不对"), 小满="我在")
    chat = run(db, script, "@大阪 @小满 在吗")
    assert ("小满", "我在") in lines(chat)
    assert chat.view()["notices"][0]["text"] == "大阪没说成：key 不对"


def test_who_is_away_or_unconnected_stays_quiet(db):
    made = family(db, "大阪", "小满", 小满={"at_home": False})
    members.add(db, {"name": "阿青"})  # no connection
    script = Script()
    run(db, script, "@小满 @阿青 @大阪 都在吗")
    assert set(script.who) == {"大阪"}
    assert made["小满"]["at_home"] == 0


def test_a_new_message_starts_the_round_over(db):
    family(db, "大阪", "小满")

    async def go():
        script = Script(大阪=[(0.2, "先说个别的"), "[PASS]"], 小满=["我也来", "[PASS]"])
        chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
        chat.say("@大阪 第一件事")
        await asyncio.sleep(0.05)
        chat.say("@小满 等等，换个话题")
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    said = lines(chat)
    assert ("小满", "我也来") in said  # the second message was answered by whom it called
    assert said.index(("小林", "@小满 等等，换个话题")) < said.index(("小满", "我也来"))


def test_a_slow_model_does_not_hold_up_the_others(db):
    family(db, "大阪", "小满")

    async def go():
        script = Script(大阪=[(0.4, "我想了很久")], 小满=["我先说"])
        chat = Conversation(
            db, ask=script, config=RoundConfig(follow_up_chance=0.001, slow_after=0.05), rng=random.Random(1)
        )
        chat.say("@大阪 @小满 你们俩")
        await asyncio.sleep(0.2)
        thinking = [t["name"] for t in chat.view()["thinking"]]
        await chat.wait_idle()
        return chat, thinking

    chat, thinking = asyncio.run(go())
    assert thinking == ["大阪"]  # 小满 already answered while 大阪 was still thinking
    assert [n for n, _ in lines(chat)] == ["小林", "小满", "大阪"]


def test_what_she_is_shown(db):
    family(db, "大阪", "小满", 大阪={"persona": "爱操心", "calls_owner": "林林"})
    script = Script(大阪=["第一句", "[PASS]"], 小满="[PASS]")
    run(db, script, "@大阪 早", "@大阪 今天干嘛")
    name, system, prompt = [c for c in script.calls if c[0] == "大阪"][-1]
    assert system.startswith("你是大阪。") and "爱操心" in system and "大家都在：小满、林林" in system
    assert "主人" not in system and "[PASS]" in system
    earlier, new = prompt.split("[群聊新消息]")
    assert "小林: @大阪 早" in earlier and "大阪（你自己）: 第一句" in earlier
    assert "小林: @大阪 今天干嘛" in new and "第一句" not in new


def test_after_a_restart_old_messages_are_not_answered_again(db):
    family(db, "大阪")
    run(db, Script(), "@大阪 早")
    script = Script()

    async def go():
        chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
        assert [m.speaker_id for m in chat.messages] == [OWNER, members.all_(db)[0]["id"]]
        assert chat.view()["messages"][0]["text"] == "@大阪 早"  # the page sees what was said before
        chat.say("@大阪 我回来了")
        await chat.wait_idle()

    asyncio.run(go())
    assert len(script.calls) == 1 and "@大阪 早" in script.calls[0][2].split("[群聊新消息]")[0]


def test_recall_uses_the_current_exchange_not_old_unread_topics(db, monkeypatch):
    import time

    from nookling import memory, transcript

    family(db, "大阪")
    queries = []

    async def remember(db, member, query, **kw):
        queries.append(query)
        return []

    monkeypatch.setattr(memory, "remember", remember)
    script = Script(大阪="我在")

    async def go():
        chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
        # Arrived since her cursor, but a day ago: unread doesn't mean it is still happening.
        old = transcript.save(db, OWNER, "小林", "那颗冰球的窗口", (), time.time() - 86400)
        chat.messages.append(old)
        chat.say("@大阪 今天想看什么")
        await chat.wait_idle()

    asyncio.run(go())
    assert queries == ["@大阪 今天想看什么"]
    history, new = script.calls[0][2].split("[群聊新消息]")
    assert "那颗冰球" in history and "那颗冰球" not in new


def test_the_owner_keeps_talking_to_whoever_just_answered(db):
    family(db, "大阪", "小满", "阿青")
    script = Script(大阪=["在的", "我也觉得", "[PASS]"], 小满="[PASS]", 阿青="[PASS]")
    chat = run(db, script, "@大阪 在吗", "你觉得今天会下雨吗")
    assert lines(chat)[3] == ("大阪", "我也觉得")


def test_called_by_name_it_stays_her_while_only_the_two_of_them_talk(db):
    # The owner @-ed DeepSeek, she answered twice, and the owner's next line (no @) went to the dice: nobody spoke.
    made = family(db, "大阪", "小满", "阿青")
    script = Script(大阪=["睡着呢", "它跟我还生", "好，明天喂它", "[PASS]"], 小满="[PASS]", 阿青="[PASS]")
    chat = run(db, script, "@大阪 你怎么不去摸摸它", "你不和它玩，它肯定跟你不熟", "那你明天喂喂它吧")
    assert lines(chat)[-1] == ("大阪", "好，明天喂它")
    # Once someone else has spoken in between, it is as before: answered first twice running, the floor is open.
    now = time.time()
    chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
    for who, name, text, mentions in [
        (OWNER, "小林", "@大阪 在吗", [made["大阪"]["id"]]),
        (made["大阪"]["id"], "大阪", "在", []),
        (made["小满"]["id"], "小满", "我也在", []),
        (OWNER, "小林", "今天干嘛", []),
        (made["大阪"]["id"], "大阪", "看书", []),
        (OWNER, "小林", "看什么", []),
        (made["大阪"]["id"], "大阪", "小说", []),
        (OWNER, "小林", "好看吗", []),
    ]:
        chat.messages.append(transcript.save(db, who, name, text, mentions, now))
    assert chat._answering(chat.messages[-1]) is None


@pytest.mark.parametrize(
    "raw, clean",
    [
        ("大阪：好呀", "好呀"),
        ("大阪（你自己）: 好呀", "好呀"),
        ("【好呀】", "好呀"),
        ("好的,我来", "好的，我来"),
        ("[PASS]", None),
        ("pass", None),
        ("小林问的是阿青，她已经答了。\n\n[PASS]", None),  # thinking it over out loud, then passing
        ("没事，我PASS了这关", "没事，我PASS了这关"),
        ("  ", None),
    ],
)
def test_answers_are_tidied(raw, clean):
    assert clean_reply(raw, "大阪") == clean


def test_the_chat_over_http(db, monkeypatch):
    from fastapi.testclient import TestClient

    from nookling.app import create_app

    family(db, "大阪")
    script = Script(大阪="欢迎回来")
    chat = Conversation(db, ask=script, config=QUIET, rng=random.Random(1))
    with TestClient(create_app(db, "123456", chat=chat), client=("127.0.0.1", 50000)) as c:
        c.post("/api/login", json={"password": "a long password"})
        assert c.post("/api/chat", json={"text": "  "}).status_code == 400
        sent = c.post("/api/chat", json={"text": "@大阪 我回来了"}).json()
        assert sent["speaker"] == "owner" and sent["name"] == "小林"
        for _ in range(50):
            got = c.get(f"/api/chat?after={sent['id']}").json()
            if got["messages"]:
                break
            asyncio.run(asyncio.sleep(0.02))
        assert got["messages"][0]["text"] == "欢迎回来" and got["thinking"] == []
        assert c.get("/api/chat/why").json()["messages"][0]["for"].startswith("小林：@大阪 我回来了")


def test_saying_she_goes_somewhere_walks_her_there_and_the_chat_does_not_see_it(db):
    family(db, "大阪")

    async def go():
        chat = Conversation(db, ask=Script(大阪="我去看看 [去:书房]"), config=QUIET, rng=random.Random(1))
        went = []
        chat.goes = lambda member, room: went.append((member["name"], room))
        chat.say("@大阪 去书房看一眼")
        await chat.wait_idle()
        return chat, went

    chat, went = asyncio.run(go())
    assert lines(chat)[-1] == ("大阪", "我去看看") and went == [("大阪", "书房")]


# ---- a question waits for whoever it was put to (lively.md, 13) ----


@pytest.mark.parametrize(
    "line",
    ["那第100发是什么时候", "内脏都换成机关了，那他还要吃饭吗", "对动物来说，人类是不是一种触手怪", "熔岩墙还长眼睛吗",
     "接船文书是什么", "Harajuku 还念错？？", "啊？哪看的，丢个链接过来", "叫啥名字", "这个是真的还是谁做的模组"],
)  # fmt: skip
def test_what_reads_as_a_question(line):
    assert chat_prompts.is_question(line)


@pytest.mark.parametrize(
    "line",
    ["买什么我也纠结半天", "我还在章鱼哥呢", "不知道谁说的", "https://www.youtube.com/watch?v=abc", "[表情:猫猫震惊]",
     "哈哈哈 门一关跟穿进副本了似的", "日记里写了啥这篇没摘", "怪不得有多少人"],
)  # fmt: skip
def test_what_does_not(line):
    assert not chat_prompts.is_question(line)


def asked_of(db, *said, config=QUIET):
    """A chat with these lines in it, (who, text) each."""
    made = family(db, "甲", "乙", "丙")

    async def go():
        chat = Conversation(db, ask=Script(), config=config, rng=random.Random(1))
        for who, text in said:
            chat._append(made[who]["id"], who, text, [])
        return chat

    return asyncio.run(go()), {name: m["id"] for name, m in made.items()}


def test_a_question_right_after_her_line_is_put_to_her(db):
    chat, ids = asked_of(db, ("乙", "这颗彗星的冰是脏的"), ("甲", "那化出来的水能喝吗"))
    words = chat.waiting_words(ids["乙"])
    assert words[1].endswith("甲接着你说的「这颗彗星的冰是脏的」问：那化出来的水能喝吗")
    assert "回不回随你" in words[0]
    assert chat.waiting_words(ids["丙"]) == [] and chat.waiting_words(ids["甲"]) == []


def test_named_in_it_it_is_put_to_her_and_new_lines_do_not_bury_it(db):
    chat, ids = asked_of(db, ("乙", "刚吃了碗面"), ("甲", "丙 你那个游戏叫啥"), ("乙", "我再刷会儿"))
    assert any("你那个游戏叫啥" in x for x in chat.waiting_words(ids["丙"]))  # the latest line is about something else
    assert chat.waiting_words(ids["乙"]) == []


def test_once_she_speaks_it_no_longer_waits(db):
    chat, ids = asked_of(db, ("乙", "刚吃了碗面"), ("甲", "好吃吗"), ("乙", "一般吧"))
    assert chat.waiting_words(ids["乙"]) == []


def test_it_is_not_put_to_anyone_when_it_comes_much_later_or_to_the_owner(db):
    chat, ids = asked_of(db, ("乙", "刚吃了碗面"), ("甲", "小林你吃了吗"))
    assert chat.waiting_words(ids["乙"]) == []
    chat._append(ids["甲"], "甲", "好吃吗", [])
    assert chat.messages[-1].ts - chat.messages[0].ts < 900 and chat.waiting_words(ids["乙"])
    chat.messages[-3] = replace(chat.messages[-3], ts=chat.messages[-1].ts - 901)
    assert chat.waiting_words(ids["乙"]) == []


def test_it_stops_coming_up_after_a_while(db):
    chat, ids = asked_of(db, ("乙", "刚吃了碗面"), ("甲", "好吃吗"))
    later = time.time() + 3600 * 3 + 1
    assert chat.waiting_words(ids["乙"], now=later) == []  # old
    for _ in range(3):
        assert chat.waiting_words(ids["乙"])
    assert chat.waiting_words(ids["乙"]) == []  # told enough


def test_asked_she_wants_to_speak_whatever_the_latest_line_is(db):
    chat, ids = asked_of(db, ("乙", "刚吃了碗面"), ("甲", "好吃吗"), ("丙", "我去刷会儿视频"))
    candidates = chat._family()
    state = chat._new_state(chat.messages[-1])
    said = {p["name"]: u.explain() for p, u, _ in chat._urges(candidates, chat.messages[-1], state)}
    assert "有人问了她还没回" in said["乙"] and "有人问了她还没回" not in said["甲"]


def test_she_looks_up_is_told_what_waits_and_may_let_it_go(db):
    made = family(db, "甲", "乙")
    script = Script(乙="[PASS]")
    a, b = made["甲"]["id"], made["乙"]["id"]
    sure = RoundConfig(follow_up_chance=1.0, follow_up_decay=1.0, slow_after=0.0)

    async def go():
        chat = Conversation(db, ask=script, config=sure, rng=random.Random(1))
        chat.busy_now = lambda: {b}
        chat._append(b, "乙", "刚吃了碗面", [])
        chat.post(a, "好吃吗")
        await chat.wait_idle()
        assert script.calls == []  # she is busy
        chat.busy_now = set
        chat.free(b)
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    assert "[问你的话，你还没回]" in script.calls[0][2] and "甲接着你说的「刚吃了碗面」问：好吃吗" in script.calls[0][2]
    assert chat.waiting_words(b) == []  # she saw it and passed: that's her answer


# ---- someone telling a long story isn't talking to herself (lively.md, 13) ----


def test_a_long_go_does_not_push_those_she_is_telling_out_of_the_exchange(db):
    made = family(db, "甲", "乙", "丙")
    a, b, c = (made[n]["id"] for n in "甲乙丙")

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        chat._append(b, "乙", "讲一个吧", [])
        for i in range(6):
            chat._append(a, "甲", f"第{i}行", [])
        return chat

    chat = asyncio.run(go())
    i = len(chat.messages) - 1
    assert len(chat._go(i)) == 6
    assert chat._speakers_before(i) == {a, b} and c not in chat._speakers_before(i)


def test_lines_long_apart_are_not_one_go(db):
    made = family(db, "甲", "乙")

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        for _ in range(2):
            chat._append(made["甲"]["id"], "甲", "嗯", [])
        chat.messages[0] = replace(chat.messages[0], ts=chat.messages[1].ts - 500)
        return chat

    assert len(asyncio.run(go())._go(1)) == 1


def test_told_at_length_those_who_see_it_want_to_say_something(db):
    made = family(db, "甲", "乙", "丙")
    a = made["甲"]["id"]
    nobody_looking = RoundConfig(follow_up_chance=0.5, sees_member=0.0, sees_owner=0.0, look_later=(100.0, 100.0))

    async def go():
        chat = Conversation(db, ask=Script(), config=nobody_looking, rng=random.Random(1))
        for i in range(3):
            chat._append(a, "甲", f"第{i}行", [])
        state = chat._new_state(chat.messages[-1])
        c = next(p for p in chat._family() if p["name"] == "丙")
        assert not chat._sees(c, chat.messages[-1], state)
        chat.look_at.clear()
        chat._append(a, "甲", "第三行", [])
        state = chat._new_state(chat.messages[-1])
        assert not chat._sees(c, chat.messages[-1], state)  # a long story is not everyone's at once any more
        said = {p["name"]: u.explain() for p, u, _ in chat._urges(chat._family(), chat.messages[-1], state)}
        assert "有人讲了一大段" in said["丙"] and "有人讲了一大段" in said["乙"]

    asyncio.run(go())


def test_she_is_told_she_can_just_ask():
    rules = chat_prompts.chat_rules("甲", "小林", ["乙"])
    assert "没听过、没听懂的，直接问" in rules and "不用装懂" in rules


# ---- they take turns (lively.md, 13) ----


def timed(script):
    """The script, and when each turn started."""
    began = []

    async def ask(member, system, prompt):
        began.append((member["name"], time.monotonic(), prompt))
        return await script(member, system, prompt)

    return ask, began


SURE = {"follow_up_chance": 1.0, "follow_up_decay": 1.0}


def test_whoever_is_called_on_gets_to_finish_before_anyone_else_starts(db):
    family(db, "甲", "乙")
    ask, began = timed(Script(甲=[(0.25, "讲完了")], 乙=["哦"]))
    config = RoundConfig(**SURE, slow_after=0.0, hold_floor=5.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=ask, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await chat.wait_idle()
        return chat

    asyncio.run(go())
    first_other = next(i for i, b in enumerate(began) if b[0] == "乙")
    assert began[0][0] == "甲" and "讲完了" in began[first_other][2]  # she had heard it all


@pytest.mark.parametrize("hold", [0.0, 0.05])
def test_without_it_a_slow_one_does_not_hold_the_others_and_it_does_not_hold_for_ever(db, hold):
    family(db, "甲", "乙")
    ask, began = timed(Script(甲=[(0.25, "讲完了")], 乙=["哦"]))
    config = RoundConfig(**SURE, slow_after=0.0, hold_floor=hold, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=ask, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await chat.wait_idle()

    asyncio.run(go())
    other = next(b for b in began if b[0] == "乙")
    assert "讲完了" not in other[2]  # she went ahead without waiting


def test_the_owner_speaking_again_is_not_kept_waiting(db):
    family(db, "甲", "乙")
    ask, began = timed(Script(甲=[(0.3, "讲完了")], 乙=["在"]))
    config = RoundConfig(**SURE, slow_after=0.0, hold_floor=5.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=ask, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await asyncio.sleep(0.05)
        chat.say("@乙 你在吗")
        await chat.wait_idle()

    asyncio.run(go())
    other = next(b for b in began if b[0] == "乙")
    assert "讲完了" not in other[2]


def test_nobody_answers_before_she_could_have_read_it(db):
    family(db, "甲", "乙")
    ask, began = timed(Script(甲=["讲完了"], 乙=["哦"]))
    config = RoundConfig(**SURE, slow_after=60.0, read_pause=(0.2, 0.2), line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=ask, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await chat.wait_idle()

    asyncio.run(go())
    assert [b[0] for b in began][:2] == ["甲", "乙"] and began[1][1] - began[0][1] >= 0.19


def test_the_longer_it_is_the_longer_reading_takes(db):
    family(db, "甲", "乙")
    ask, began = timed(Script(甲=["字" * 20], 乙=["哦"]))
    config = RoundConfig(**SURE, slow_after=60.0, read_pause=(0.01, 0.01), reading=100.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=ask, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await chat.wait_idle()

    asyncio.run(go())
    assert began[1][1] - began[0][1] >= 0.2


def test_a_long_line_takes_longer_to_type(db, monkeypatch):
    family(db, "甲")
    waited = []
    real = asyncio.sleep

    async def sleep(seconds, *a, **k):
        waited.append(seconds)
        await real(0)

    monkeypatch.setattr("nookling.conversation.asyncio.sleep", sleep)
    config = RoundConfig(follow_up_chance=0.001, line_pause=(0.0, 0.0), typing=10.0)

    async def go():
        said = Script(甲="第一行\n" + "字" * 20 + "\n" + "字" * 500)
        chat = Conversation(db, ask=said, config=config, rng=random.Random(1))
        chat.say("@甲 讲一个")
        await chat.wait_idle()

    asyncio.run(go())
    assert 2.0 in waited and 8.0 in waited  # and no longer than that, however long


def test_the_home_takes_turns_and_she_is_told_there_is_no_hurry():
    from nookling.app import HOME_CHAT

    assert HOME_CHAT.hold_floor and HOME_CHAT.read_pause[1] and HOME_CHAT.typing and HOME_CHAT.slow_after >= 60
    assert "不用抢话" in chat_prompts.chat_rules("甲", "小林", ["乙"])


# ---- not everyone sees every line (lively.md, 13) ----

NOT_LOOKING = RoundConfig(
    follow_up_chance=1.0,
    follow_up_decay=1.0,
    sees_member=0.0,
    sees_owner=0.0,
    look_later=(100.0, 100.0),
    slow_after=0.0,
)


def test_someone_not_looking_misses_it_and_answers_when_she_looks_in(db):
    made = family(db, "甲", "乙")
    script = Script(乙=["刚看到"])

    async def go():
        chat = Conversation(db, ask=script, config=NOT_LOOKING, rng=random.Random(1))
        chat.post(made["甲"]["id"], "这面好咸")
        await chat.wait_idle()
        assert script.calls == []  # nobody was looking
        due = chat.look_at[made["乙"]["id"]]
        assert 90 < due - time.time() < 110
        chat.glance(now=due - 1)
        assert not chat.busy
        chat.glance(now=due + 1)
        await chat.wait_idle()
        assert script.who[0] == "乙" and made["乙"]["id"] not in chat.look_at
        return chat

    assert ("乙", "刚看到") in lines(asyncio.run(go()))


def test_she_looks_in_and_has_nothing_to_say_then_it_counts_as_read(db):
    made = family(db, "甲", "乙")
    quiet = RoundConfig(follow_up_chance=0.0001, sees_member=0.0, sees_owner=0.0, look_later=(100.0, 100.0))

    async def go():
        chat = Conversation(db, ask=Script(), config=quiet, rng=random.Random(1))
        chat.post(made["甲"]["id"], "这面好咸")
        await chat.wait_idle()
        b = made["乙"]["id"]
        assert chat._unseen_by(b)
        chat.glance(now=time.time() + 200)
        await chat.wait_idle()
        assert not chat._unseen_by(b) and b not in chat.look_at and not chat.glancing

    asyncio.run(go())


def test_called_by_name_she_sees_it_even_when_not_looking(db):
    made = family(db, "甲", "乙")
    script = Script(甲=["在"])
    run(db, script, "@甲 在吗", config=NOT_LOOKING)
    assert script.who[0] == "甲" and made["甲"]["id"]


def test_spoken_to_all_everyone_sees_it(db):
    family(db, "甲", "乙")
    script = Script()
    run(db, script, "你们吃了吗", config=NOT_LOOKING)
    assert set(script.who) == {"甲", "乙"}


def test_with_everyone_looking_nothing_changes(db):
    family(db, "甲", "乙")
    script = Script()
    chat = run(db, script, "在吗", config=LIVELY)
    assert set(script.who) == {"甲", "乙"} and chat.look_at == {}


def test_a_line_read_late_she_is_told_it_is_late():
    now = datetime(2026, 11, 2, 21, 30)
    old = Message(id=1, speaker_id="m-b", speaker_name="乙", text="这面好咸", ts=now.timestamp() - 1200)
    assert "你现在才看到" in chat_prompts.turn_prompt([], [old], "m-a", now=now)
    fresh = Message(id=2, speaker_id="m-b", speaker_name="乙", text="这面好咸", ts=now.timestamp() - 30)
    assert "你现在才看到" not in chat_prompts.turn_prompt([], [fresh], "m-a", now=now)


def test_the_owners_letter_is_with_her_in_the_chat(db):
    family(db, "甲")
    script = Script()
    run(db, script, "@甲 在吗")
    assert "写给你们的话" not in script.calls[-1][1]
    owner.set_letter(db, "这个家是我做的。")
    run(db, script, "@甲 在吗")
    assert "小林写给你们的话" in script.calls[-1][1] and "这个家是我做的。" in script.calls[-1][1]
    owner.set_letter(db, "")
    run(db, script, "@甲 在吗")
    assert "这个家是我做的。" not in script.calls[-1][1]


def test_a_new_topic_waits_until_the_last_has_had_its_while_and_carrying_one_on_does_not(db):
    made = family(db, "甲", "乙")
    a, b = made["甲"]["id"], made["乙"]["id"]
    roomy = RoundConfig(follow_up_chance=0.0001, topic_room=600.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=Script(), config=roomy, rng=random.Random(1))
        first = chat.offer(a, "火箭又推迟了")
        await chat.wait_idle()
        assert first.via == transcript.OWN
        assert chat.offer(b, "我看了个讲寿司的") is True  # held: 甲's topic is a minute old
        carried = chat.offer(b, "甲，刚才那个火箭，我查到是天气")  # carries 甲's on: no wait
        await chat.wait_idle()
        assert carried.text.endswith("我查到是天气") and carried.via == ""
        start = first.ts
        chat.glance(now=start + 300)
        assert "我看了个讲寿司的" not in [m.text for m in chat.messages]
        chat.glance(now=start + 601)
        await chat.wait_idle()
        assert chat.messages[-1].text == "我看了个讲寿司的"

    asyncio.run(go())
    assert HOME_CHAT.topic_room == 600


def test_she_is_shown_the_topics_of_the_past_hour_and_where_each_stopped(db):
    made = family(db, "甲", "乙", "丙")
    a, b, c = (made[n]["id"] for n in ("甲", "乙", "丙"))

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        chat._append(a, "甲", "很久以前的话题", [], via=transcript.OWN)
        chat.messages[-1] = replace(chat.messages[-1], ts=chat.messages[-1].ts - 7200)
        chat._append(a, "甲", "火箭又推迟了", [], via=transcript.OWN)
        chat._append(a, "甲", "说是天气", [], via=transcript.OWN)  # the same go
        chat._append(b, "乙", "推迟到哪天了", [])
        chat._append(c, "丙", "我看了个讲寿司的", [], via=transcript.OWN)
        return chat.open_topics(b)

    shown = "\n".join(asyncio.run(go()))
    assert "很久以前" not in shown
    assert "- 甲起的头：「火箭又推迟了」，3 句，停在你：「推迟到哪天了」" in shown
    assert "- 丙起的头：「我看了个讲寿司的」，1 句（" in shown and "接着那个说" in shown


# ---- what she says from her own time, as it goes out (lively.md, 85) ----


def test_the_transcript_format_echoed_back_is_taken_off():
    assert clean_reply("[2026-11-12 16:12] DeepSeek: 糊框看清了也喊我一声", "DeepSeek") == "糊框看清了也喊我一声"
    assert clean_reply("[时间未知] 甲：嗯", "甲") == "嗯"
    assert clean_reply("[那本书] 好看", "甲") == "[那本书] 好看"  # a bracket that is not a date stays


def test_a_slash_typed_for_a_line_break_is_one():
    assert chat_prompts.split_lines("趴下了 蜷成一团睡着了 / 大概是吃饱了") == ["趴下了 蜷成一团睡着了", "大概是吃饱了"]
    assert chat_prompts.split_lines("看 https://a.test/b 和 1/2") == ["看 https://a.test/b 和 1/2"]


def test_her_own_word_goes_out_in_lines_without_the_echo(db):
    made = family(db, "甲", "乙")
    a = made["甲"]["id"]

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        chat.post(a, "[2026-11-12 16:12] 甲: 猫睡着了 / 吃饱了")
        await chat.wait_idle()
        return [m.text for m in chat.messages if m.speaker_id == a]

    assert asyncio.run(go()) == ["猫睡着了", "吃饱了"]


def test_a_held_word_is_dropped_once_she_has_talked_since(db):
    made = family(db, "甲", "乙")
    a, b = made["甲"]["id"], made["乙"]["id"]
    roomy = RoundConfig(follow_up_chance=0.0001, topic_room=600.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=Script(), config=roomy, rng=random.Random(1))
        first = chat.offer(b, "火箭又推迟了")
        await chat.wait_idle()
        assert chat.offer(a, "猫趴下睡着了") is True  # held: 乙's topic is a minute old
        assert chat.offer(b, "天气不好") is True
        chat._append(a, "甲", "猫趴下 睡着了 吃饱了", [])  # and then she said it in a round
        chat._append(b, "乙", "火箭是下周", [])  # 乙 talked too, of something else
        chat.glance(now=first.ts + 601)
        await chat.wait_idle()
        return chat

    chat = asyncio.run(go())
    said = [m.text for m in chat.messages]
    assert "猫趴下睡着了" not in said and "天气不好" in said  # hers was said already; 乙's was not, and went out


def test_her_latest_held_word_stands_in_for_the_one_before(db):
    """lively.md, 130: the same find, looked up again while the first was waiting, went out twice."""
    made = family(db, "甲", "乙")
    a, b = made["甲"]["id"], made["乙"]["id"]

    async def go():
        chat = Conversation(
            db, ask=Script(), config=RoundConfig(follow_up_chance=0.0001, gap=120.0), rng=random.Random(1)
        )
        chat._append(b, "乙", "这面好咸", [])
        assert chat.offer(a, "翻到一个 Brick by Brick") is True
        assert chat.offer(a, "翻到 Brick by Brick 了，一万八千块砖") is True
        assert chat.offer(b, "火箭又推迟了") is not False
        return chat.held

    held = asyncio.run(go())
    assert [(who, text) for who, text, _ in held if who == a] == [(a, "翻到 Brick by Brick 了，一万八千块砖")]


def test_a_held_word_is_dropped_once_she_has_said_its_opening_or_named_its_game(db):
    """lively.md, 130: 「Dirt Town」 talked over at 10:02 went out again at 10:12; 「会，前后摆太大就像在甩手」 said in
    the round she was in went out again a minute later with an @ in front of it."""
    a = family(db, "甲", "乙")["甲"]["id"]

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        chat._append(a, "甲", "还翻出来个 Dirt Town，名字挺土的", [])
        chat._append(a, "甲", "会，前后摆太大就像在甩手。我会先把手肘往外挪一点", [])
        now = chat.messages[-1].ts + 30
        town = "翻 town 翻出来个 Dirt Town，不是放方块那种，是推土：用物理推土机推土、砍树、搬石头、拉碎石，修路出来"
        arm = "@乙 会，前后摆太大就像在甩手。试着在手肘和腰之间留一两个像素的空隙，再播一遍看走得自然不自然"
        other = "Townscaper 又打折了，这回 65% off，到下个月五号"
        return [chat._said_since(a, text, now) for text in (town, arm, other)]

    assert asyncio.run(go()) == [True, True, False]


def test_a_long_line_is_not_broken_where_the_sentence_goes_on():
    """lively.md, 130: 「…the Small Town!，整理类的」 came out as a message beginning with 「，」."""
    long = (
        "翻到一个 Brick by Brick: Tidy Up the Small Town!，整理类的，散着的砖堆一共 18490 块，"
        "一块块分类摆好，小镇就自己长出来了。能一个人弄"
    )
    assert chat_prompts.split_lines(long)[0].startswith("翻到一个 Brick by Brick: Tidy Up the Small Town!，整理类的")
    assert chat_prompts.split_lines(long)[1] == "能一个人弄"


def test_the_topics_carry_no_example_of_how_to_open(db):
    made = family(db, "甲", "乙")
    a, b = made["甲"]["id"], made["乙"]["id"]

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        long = "奥古斯丁那封信只署了名，文里没交代他是不是写忏悔录的那位，AV.V. 也一直空着没人解释，我到现在还惦记"
        chat._append(a, "甲", long, [], via=transcript.OWN)
        return "\n".join(chat.open_topics(b)), long

    shown, long = asyncio.run(go())
    assert f"「{long}」" in shown  # whole, not cut at 40
    assert "刚才那个" not in shown and "@她" in shown


# ---- a topic brought up in the middle of a round (lively.md, 118) ----


def test_a_line_that_turns_to_something_else_mid_round_starts_a_topic(db):
    made = family(db, "甲", "乙", "丙")
    a, b, c = (made[n]["id"] for n in ("甲", "乙", "丙"))

    async def go():
        chat = Conversation(db, ask=Script(), config=QUIET, rng=random.Random(1))
        chat._append(a, "甲", "橘团在书房趴着", [], via=transcript.OWN)
        chat._append(b, "乙", "我这只还在客厅", [])
        chat._append(b, "乙", "对了 刚才看到个标题说那家公司上市了 @丙 你要发财了吗", [b])
        chat._append(c, "丙", "没看到，真的假的", [])
        chat._append(a, "甲", "那只猫另外一边也有", [])  # 「另外」 is not a turn
        return "\n".join(chat.open_topics(c))

    shown = asyncio.run(go())
    assert "- 甲起的头：「橘团在书房趴着」，2 句，停在乙：「我这只还在客厅」" in shown
    assert "- 乙起的头：「对了 刚才看到个标题说那家公司上市了 @丙 你要发财了吗」，3 句，停在甲" in shown


def test_a_topic_brought_up_mid_round_has_its_while_too(db):
    made = family(db, "甲", "乙")
    a, b = made["甲"]["id"], made["乙"]["id"]
    roomy = RoundConfig(follow_up_chance=0.0001, topic_room=600.0, line_pause=(0, 0))

    async def go():
        chat = Conversation(db, ask=Script(), config=roomy, rng=random.Random(1))
        chat._append(b, "乙", "@甲 对了 那家公司上市了", [a])
        chat.messages[-1] = replace(chat.messages[-1], ts=time.time() - 240)
        return chat.offer(a, "看到一款免费的推土机游戏")

    assert asyncio.run(go()) is True  # held: the other topic is four minutes old


def test_heard_news_is_doubted_once_and_then_talked_about():
    assert "说一回「没看到，真的假的」就够了" in chat_prompts.FRIEND_RULES
    assert "要是真的" in chat_prompts.FRIEND_RULES

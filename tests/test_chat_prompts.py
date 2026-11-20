"""Time in the transcript is event time, not the member's unread cursor or the server's timezone."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from nookling import chat_prompts
from nookling.transcript import Message


def message(mid, text, when, speaker="owner"):
    return Message(mid, speaker, "小林" if speaker == "owner" else "小满", text, ts=when.timestamp())


def test_old_unread_messages_are_history_and_keep_their_original_time():
    now = datetime(2026, 11, 1, 21, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    yesterday = message(1, "刚醒没多久", now - timedelta(days=1), "m-1")
    today = message(2, "你现在在干嘛", now)
    prompt = chat_prompts.turn_prompt([], [yesterday, today], "m-1", now=now)
    history, new = prompt.split("[群聊新消息]")
    assert "[2026-10-31 21:00] 小满（你自己）: 刚醒没多久" in history
    assert "刚醒没多久" not in new
    assert "[2026-11-01 21:00] 小林: 你现在在干嘛" in new


def test_a_long_uninterrupted_exchange_is_kept_even_when_its_start_is_old():
    now = datetime(2026, 11, 1, 21, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    messages = [message(i, f"第{i}句", now - timedelta(hours=6 - i)) for i in range(7)]
    assert chat_prompts.current_exchange(messages, now) == messages
    # An entirely stale transcript can still be read as history, but won't become today's recall query.
    assert chat_prompts.current_exchange(messages, now + timedelta(hours=4)) == []


def test_message_times_cross_midnight_in_the_home_timezone():
    now = datetime(2026, 11, 2, 0, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    messages = [message(1, "晚安", now - timedelta(minutes=2)), message(2, "等等", now)]
    prompt = chat_prompts.turn_prompt([], messages, "m-1", now=now)
    assert "[2026-11-01 23:59]" in prompt and "[2026-11-02 00:01]" in prompt
    assert "[之前的聊天]" not in prompt  # midnight alone doesn't interrupt a conversation


def test_clock_change_uses_elapsed_time_instead_of_wall_clock_difference():
    now = datetime(2026, 11, 1, 3, 0, tzinfo=ZoneInfo("America/Chicago"))
    # The repeated hour makes this 3.5 real hours earlier, though the wall clock only differs by 2.5.
    earlier = datetime(2026, 11, 1, 0, 30, tzinfo=now.tzinfo)
    assert chat_prompts.current_exchange([message(1, "刚醒", earlier)], now) == []


def test_undated_legacy_messages_have_no_invented_date():
    now = datetime(2026, 11, 1, 21, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
    old = Message(1, "m-1", "小满", "一段旧话")
    assert chat_prompts.transcript_lines([old], now=now) == ["[时间未知] 小满: 一段旧话"]
    assert chat_prompts.current_exchange([old], now) == [old]


def test_a_reply_goes_out_a_line_at_a_time():
    assert chat_prompts.split_lines("哈哈\n\n真的假的。") == ["哈哈", "真的假的"]
    assert chat_prompts.split_lines("好的。。。") == ["好的。。。"]  # trailing off is not a full stop
    assert chat_prompts.split_lines("写一半，不是句尾。还没完") == ["写一半，不是句尾。还没完"]


def test_a_long_line_breaks_where_a_sentence_ends():
    sentence = "这一句话大概有二十多个字的样子吧。"
    lines = chat_prompts.split_lines(sentence * 6)
    assert len(lines) > 1 and all(len(line) <= chat_prompts.LINE_LONG for line in lines)
    assert "".join(lines).count("这一句话") == 6


def test_a_long_answer_is_never_cut_off_and_code_stays_whole():
    many = "\n".join(f"第{i}条" for i in range(20))
    lines = chat_prompts.split_lines(many)
    assert len(lines) == chat_prompts.LINES_AT_MOST and lines[-1].endswith("第19条")
    code = "看这个\n```\nprint(1)\n```"
    assert chat_prompts.split_lines(code) == [code]

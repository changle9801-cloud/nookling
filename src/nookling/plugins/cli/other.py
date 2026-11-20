"""Any other command-line agent (plug-points.md, 3): the owner says how to start it, how the prompt goes in and
how the answer comes out.

Nookling doesn't know this program, so it can't make sure the program's own tools are off: it may change files
or run commands. Adding one asks the owner to confirm that, the connection says so wherever it is shown, and it
is never handed the furniture's tools. It runs in her own folder in the data directory with the environment
cleaned like the others; her system prompt goes in front of the conversation, since there is no telling whether
the program takes one."""

from __future__ import annotations

import json

from ...db import Database
from ...gateway import Answer, ModelError
from ...ledger import Usage
from . import run

PROMPT_VIA = {"stdin": "从标准输入", "arg": "放在最后一个参数"}
ANSWERS = {"text": "整段输出", "json": "一个 JSON 里的某个字段", "jsonl": "每行一个 JSON，把某个字段连起来"}
ARG_MAX = 30_000  # Windows takes about 32 000 characters on a command line, all of it
FORM = (
    {"key": "args", "label": "参数", "type": "lines", "hint": "每行一个；{model} 会换成上面填的模型"},
    {"key": "prompt_via", "label": "提示词怎么给", "choices": list(PROMPT_VIA.items())},
    {"key": "answer", "label": "回答怎么读", "choices": list(ANSWERS.items())},
    {"key": "field", "label": "字段", "hint": "读 JSON 时用：比如 result、part.text、choices.0.message.content"},
)


def options(given: dict) -> dict:
    """The owner's settings for it, checked (ValueError: what is wrong, for the owner)."""
    args = given.get("args") or []
    if isinstance(args, str):
        args = args.splitlines()
    args = [str(a).strip() for a in args if str(a).strip()]
    if len(args) > 30 or any(len(a) > 300 for a in args):
        raise ValueError("参数最多 30 个，每个最多 300 个字")
    via = given.get("prompt_via") or "stdin"
    answer = given.get("answer") or "text"
    if via not in PROMPT_VIA or answer not in ANSWERS:
        raise ValueError("选一下提示词怎么给、回答怎么读")
    field = str(given.get("field") or "").strip()[:100]
    if answer != "text" and not field:
        raise ValueError("读 JSON 要填是哪个字段")
    return {"args": args, "prompt_via": via, "answer": answer, "field": field}


def _settings(conn: dict) -> dict:
    try:
        return options(json.loads(conn.get("options") or "{}"))
    except ValueError as e:
        raise ModelError(f"这个连接的设置不对：{e}") from None


def build(program: list[str], conn: dict, prompt: str) -> tuple[list[str], str]:
    """The command, and what goes on its stdin."""
    s = _settings(conn)
    model = conn.get("model") or ""
    args = [a.replace("{model}", model) for a in s["args"] if model or "{model}" not in a]
    if s["prompt_via"] == "stdin":
        return [*program, *args], prompt
    if len(prompt) > ARG_MAX:
        raise ModelError("提示词太长，放不进命令行参数：改成从标准输入给")
    return [*program, *args, prompt], ""


def _at(value, path: str):
    for step in path.split("."):
        if isinstance(value, list) and step.isdigit() and int(step) < len(value):
            value = value[int(step)]
        elif isinstance(value, dict) and step in value:
            value = value[step]
        else:
            return None
    return value


def parse(out: str, conn: dict) -> Answer:
    s = _settings(conn)
    if s["answer"] == "text":
        text = out.strip()
    elif s["answer"] == "json":
        try:
            found = _at(json.loads(out), s["field"])
        except ValueError:
            raise ModelError("它的输出不是 JSON：检查「回答怎么读」") from None
        text = found.strip() if isinstance(found, str) else ""
    else:
        parts = []
        for line in out.splitlines():
            try:
                found = _at(json.loads(line), s["field"]) if line.strip().startswith("{") else None
            except ValueError:
                continue
            if isinstance(found, str):
                parts.append(found)
        text = "".join(parts).strip()
    if not text:
        raise ModelError("它没有回话（或者回答不在填的那个字段里）")
    return Answer(text, conn.get("model") or "其他命令行 agent", Usage())


async def complete(
    conn: dict, system: str, messages: list[dict], max_tokens: int, *, db: Database, member=None, servers=()
):
    """``servers`` (the furniture's tools) are never handed to a program whose own tools can't be known off."""
    if run.images_of(messages):
        raise ModelError("这种连接还不能看图")
    command = (conn.get("command") or "").strip()
    if not command:
        raise ModelError("要填程序的位置（或者它在 PATH 里的名字）")
    prompt = f"[你的设定]\n{system}\n[/你的设定]\n\n{run.prompt_of(messages)}"
    cmd, stdin = build(run.command(command), conn, prompt)
    return parse(await run.run(cmd, stdin, run.work_dir(db, member)), conn)


async def list_models(conn: dict) -> list[str]:
    return []

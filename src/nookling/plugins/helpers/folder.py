"""A helper's tools (plug-points.md, 4): files in one folder, and, if the owner allows, reading a web page.

Nookling makes these itself, so it decides where they reach: every path is looked at here and must stay inside
the folder (no absolute paths, no "..", no links out); there is no shell. Sizes are capped so a helper can't
fill the disk.
"""

from __future__ import annotations

from pathlib import Path

from ... import reading

FILE_MAX = 200_000  # bytes a file may have
FILES_MAX = 50
FOLDER_MAX = 2_000_000
READ_MAX = 20_000  # characters handed back of a file
SUFFIXES = (".md", ".txt", ".csv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml", ".py", ".js", ".css")


class Refused(ValueError):
    """What a tool won't do, said back to the helper."""


def specs(web: bool) -> list[dict]:
    out = [
        {"name": "list_files", "description": "列出工作文件夹里的文件（名字和大小）。",
         "input_schema": {"type": "object", "properties": {}}},
        {"name": "read_file", "description": "读工作文件夹里的一个文本文件。",
         "input_schema": {"type": "object", "properties": {"path": {"type": "string", "description": "文件夹里的相对路径"}},
                          "required": ["path"]}},
        {"name": "write_file", "description": "在工作文件夹里写一个文本文件（已有的会被替换）。只能写在这个文件夹里。",
         "input_schema": {"type": "object", "properties": {"path": {"type": "string", "description": "文件夹里的相对路径，比如 result.md"},
                                                           "content": {"type": "string"}},
                          "required": ["path", "content"]}},
    ]  # fmt: skip
    if web:
        out.append({"name": "read_page", "description": "读一个公开网页的标题和正文（不能读本机和局域网里的地址）。",
                    "input_schema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}})  # fmt: skip
    return out


def inside(root: Path, given: str) -> Path:
    """The file a relative path names, if it is inside the folder."""
    given = str(given or "").strip().replace("\\", "/")
    if not given or given.startswith("/") or ":" in given or any(part in ("..", "") for part in given.split("/")):
        raise Refused("只能用工作文件夹里的相对路径（不能有 ..、盘符或开头的 /）")
    base = root.resolve()
    path = (base / given).resolve()
    if not path.is_relative_to(base) or path == base:
        raise Refused("这个路径不在工作文件夹里")
    for parent in [path, *path.parents]:
        if parent == base:
            break
        if parent.is_symlink():
            raise Refused("不能经过链接")
    return path


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.resolve().rglob("*") if p.is_file() and not p.is_symlink())


async def call(root: Path, web: bool, name: str, args: dict) -> str:
    """One tool call; what it gives back (a refusal is said, not raised)."""
    try:
        if name == "list_files":
            files = _files(root)
            return (
                "\n".join(f"{p.relative_to(root.resolve()).as_posix()}（{p.stat().st_size} 字节）" for p in files)
                or "（文件夹是空的）"
            )
        if name == "read_file":
            path = inside(root, args.get("path"))
            if not path.is_file():
                raise Refused("没有这个文件")
            text = path.read_text(encoding="utf-8", errors="replace")
            return text if len(text) <= READ_MAX else text[:READ_MAX] + "\n……（后面的截掉了）"
        if name == "write_file":
            path = inside(root, args.get("path"))
            if path.suffix.lower() not in SUFFIXES:
                raise Refused(f"只能写文本文件：{'、'.join(SUFFIXES)}")
            data = str(args.get("content") or "").encode("utf-8")
            if len(data) > FILE_MAX:
                raise Refused(f"一个文件最多 {FILE_MAX // 1000} KB")
            others = [p for p in _files(root) if p != path]
            if len(others) >= FILES_MAX or sum(p.stat().st_size for p in others) + len(data) > FOLDER_MAX:
                raise Refused("文件夹满了")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            return f"写好了 {path.relative_to(root.resolve()).as_posix()}（{len(data)} 字节）"
        if name == "read_page" and web:
            got = await reading.read(str(args.get("url") or ""))
            return f"《{got['title']}》（{got['read']}）\n{got['text']}"
        raise Refused(f"没有这个工具：{name}")
    except Refused as e:
        return f"不行：{e}"
    except reading.Unreadable as e:
        return f"没读成：{e}"

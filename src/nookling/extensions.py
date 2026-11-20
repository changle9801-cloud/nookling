"""The extensions folder (extensions.md, 2 and 3): ``<data_dir>/extensions/``, where the owner drops what they
downloaded. An MCP server there is recognised by how it is laid out and listed, to be added with one click;
nothing in it is run until it is added (a server) or turned on (a plugin, plugins/outside.py).

How an MCP server is recognised, first match wins:

    nookling.json          {"name", "description", "command", "args", "env"} or {"url", "headers"}; args that
                           start with ./ are taken from the folder
    a .py with a uv header ``# /// script`` (PEP 723), alone or the only one in a folder: uv run --script
    package.json with bin  a Node package: npx --yes <folder>
    pyproject.toml         a Python package with [project.scripts]: uvx --from <folder> <its first script>

A folder with a ``plugin.py`` is a plugin, not a server, and is left to plugins/outside.py.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from . import tools
from .db import Database

UV_HEADER = "# /// script"


def folder(data_dir: Path) -> Path:
    path = data_dir / "extensions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _uv_script(path: Path) -> bool:
    try:
        return UV_HEADER in path.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return False


def _recognise(entry: Path) -> dict:
    """How to start what is at ``entry``: {"how", "command", "args", ...}, or {"unknown": why}."""
    if entry.is_file():
        if entry.suffix == ".py" and _uv_script(entry):
            return {"how": "带依赖说明的 Python 脚本（uv）", "command": "uv", "args": ["run", "--script", str(entry)]}
        return {"unknown": "单个文件只认带 uv 依赖说明（# /// script）的 .py"}
    manifest = entry / "nookling.json"
    if manifest.is_file():
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
        except ValueError:
            return {"unknown": "nookling.json 不是合法的 JSON"}
        if m.get("kind") == "plugin":
            return {"plugin": True}
        if m.get("url"):
            return {"how": "nookling.json 里写的网址", "url": m["url"], "headers": m.get("headers") or {},
                    "name": m.get("name"), "description": m.get("description")}  # fmt: skip
        if m.get("command"):
            args = [
                str(entry / a[2:]) if isinstance(a, str) and a.startswith("./") else str(a) for a in m.get("args") or []
            ]
            return {"how": "nookling.json 里写的命令", "command": m["command"], "args": args, "env": m.get("env") or {},
                    "name": m.get("name"), "description": m.get("description")}  # fmt: skip
        return {"unknown": "nookling.json 里没写 command 或 url"}
    if (entry / "plugin.py").is_file():
        return {"plugin": True}
    package = entry / "package.json"
    if package.is_file():
        try:
            p = json.loads(package.read_text(encoding="utf-8"))
        except ValueError:
            return {"unknown": "package.json 不是合法的 JSON"}
        if not p.get("bin"):
            return {"unknown": "package.json 里没有 bin，不知道启动哪个"}
        return {
            "how": "Node 包（npx）",
            "command": "npx",
            "args": ["--yes", str(entry)],
            "description": p.get("description"),
        }
    project = entry / "pyproject.toml"
    if project.is_file():
        try:
            p = tomllib.loads(project.read_text(encoding="utf-8"))
        except (ValueError, tomllib.TOMLDecodeError):
            return {"unknown": "pyproject.toml 读不出来"}
        scripts = list((p.get("project") or {}).get("scripts") or {})
        if not scripts:
            return {"unknown": "pyproject.toml 里没有 [project.scripts]，不知道启动哪个"}
        return {"how": "Python 包（uvx）", "command": "uvx", "args": ["--from", str(entry), scripts[0]],
                "description": (p.get("project") or {}).get("description")}  # fmt: skip
    scripts = [f for f in entry.glob("*.py") if _uv_script(f)]
    if len(scripts) == 1:
        return {"how": "带依赖说明的 Python 脚本（uv）", "command": "uv", "args": ["run", "--script", str(scripts[0])]}
    return {"unknown": "认不出怎么启动它：可以在文件夹里放一个 nookling.json，写明 command 和 args"}


def scan(db: Database) -> dict:
    """What is in the folder: servers that can be added (and whether they are already), and what wasn't
    recognised, and why. Plugins are listed with the plugins."""
    where = folder(db.path.parent)
    have = tools.servers(db)
    found, unknown = [], []
    for entry in sorted(where.iterdir(), key=lambda p: p.name.lower()):
        if entry.name.startswith("."):
            continue
        seen = _recognise(entry)
        if seen.get("plugin"):
            continue
        if "unknown" in seen:
            unknown.append({"key": entry.name, "why": seen["unknown"]})
            continue
        added = next((s["id"] for s in have if str(entry) in " ".join([*s.get("args", []), s.get("url", "")])), None)
        found.append({
            "key": entry.name, "name": seen.get("name") or entry.stem, "how": seen["how"],
            "description": seen.get("description") or "",
            "start": seen.get("url") or " ".join([seen["command"], *seen["args"]]),
            "added": added,
        })  # fmt: skip
    return {"folder": str(where), "found": found, "unknown": unknown}


def add(db: Database, key: str) -> str:
    """Add the server found at ``key`` in the folder; its new id."""
    entry = folder(db.path.parent) / key
    if "/" in key or "\\" in key or key.startswith(".") or not entry.exists():
        raise tools.ToolError("文件夹里没有这个")
    seen = _recognise(entry)
    if "unknown" in seen or seen.get("plugin"):
        raise tools.ToolError(seen.get("unknown") or "这是插件，在「插件」里开")
    name = str(seen.get("name") or entry.stem)[:30]
    sid = tools._id_for(name, {s["id"] for s in tools.servers(db)})
    given = {"id": sid, "name": name, "description": str(seen.get("description") or "")[:200]}
    if seen.get("url"):
        given |= {"transport": "http", "url": seen["url"], "headers": seen.get("headers") or {}}
    else:
        given |= {"transport": "stdio", "command": seen["command"], "args": seen["args"], "env": seen.get("env") or {}}
    tools.change(db, {"add": given})
    return sid

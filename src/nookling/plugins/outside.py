"""Plugins others wrote (extensions.md, 3): found without running any of their code, imported only once the
owner has turned one on, knowing it is someone else's code that can read the home's data.

Two places they come from:

    <data_dir>/extensions/<folder>/plugin.py   with ``PLUGIN`` in it; a nookling.json beside it may give
                                               {"kind": "plugin", "name", "title", "about"}
    an installed package                       with an entry point in the ``nookling.plugins`` group, pointing
                                               at its ``PLUGIN`` (or at a module that has one)

How to write one: docs/plugins.md.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from importlib.metadata import entry_points
from pathlib import Path

ENTRY = "nookling.plugins"
NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class PluginError(ValueError):
    """Why a plugin could not be loaded; the message is for the owner."""


def _i18n(given) -> dict[str, dict[str, str]]:
    """Its title, about and tagline in other languages (pages.md, 6), as nookling.json gives them; only strings."""
    if not isinstance(given, dict):
        return {}
    keep = {"title": 40, "about": 300, "tagline": 60}
    return {
        str(lang)[:8]: {k: str(v)[: keep[k]] for k, v in words.items() if k in keep and isinstance(v, str)}
        for lang, words in given.items()
        if isinstance(words, dict)
    }


def found(data_dir: Path, taken: tuple[str, ...] = ()) -> dict[str, dict]:
    """Plugins others wrote that are here, by name, with what they say about themselves; nothing imported.
    ``taken``: names already used (the plugins that come with Nookling)."""
    out: dict[str, dict] = {}
    where = data_dir / "extensions"
    for d in sorted(where.iterdir()) if where.is_dir() else []:
        if not (d.is_dir() and (d / "plugin.py").is_file()):
            continue
        meta = {}
        if (d / "nookling.json").is_file():
            try:
                meta = json.loads((d / "nookling.json").read_text(encoding="utf-8"))
            except ValueError:
                meta = {}
        name = str(meta.get("name") or d.name).lower().replace("-", "_")
        if NAME.match(name) and name not in taken:
            out[name] = {"title": str(meta.get("title") or name)[:40], "about": str(meta.get("about") or "")[:300],
                         "tagline": str(meta.get("tagline") or "")[:60], "i18n": _i18n(meta.get("i18n")),
                         "source": f"extensions/{d.name}", "file": d / "plugin.py"}  # fmt: skip
    for ep in entry_points(group=ENTRY):
        if NAME.match(ep.name) and ep.name not in taken and ep.name not in out:
            dist = ep.dist.name if ep.dist else ep.value.split(":")[0]
            out[ep.name] = {
                "title": ep.name,
                "about": f"装好的 Python 包 {dist}",
                "source": f"pip：{dist}",
                "entry": ep,
            }
    return out


def load(data_dir: Path, name: str, taken: tuple[str, ...] = ()):
    """Import one plugin others wrote, and check it is one."""
    from . import Plugin

    info = found(data_dir, taken).get(name)
    if info is None:
        raise PluginError("找不到这个插件了")
    try:
        if "file" in info:
            module_name = f"nookling_plugin_{name}"
            spec = importlib.util.spec_from_file_location(module_name, info["file"])
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            plugin = getattr(module, "PLUGIN", None)
        else:
            loaded = info["entry"].load()
            plugin = loaded if isinstance(loaded, Plugin) else getattr(loaded, "PLUGIN", None)
    except Exception as e:  # noqa: BLE001 - whatever someone else's code raised, say so
        raise PluginError(f"载入时出错：{type(e).__name__}: {e}") from None
    if not isinstance(plugin, Plugin):
        raise PluginError("里面没有 PLUGIN（要是 nookling.plugins.Plugin）")
    if plugin.name != name:
        raise PluginError(f"PLUGIN 的 name 是 {plugin.name}，应该是 {name}")
    return plugin

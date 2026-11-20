"""Where a home keeps its things: the database, pictures and models, backups."""

from __future__ import annotations

import os
from pathlib import Path

ENV = "NOOKLING_HOME"
DEFAULT = Path("~/.nookling")


class DataDirError(Exception):
    """A data directory that cannot be used; the message is for the owner."""


def resolve(explicit: Path | None = None) -> Path:
    """--data-dir, else $NOOKLING_HOME, else ~/.nookling.

    The default is created on first run. A chosen location must already exist: if it is on a drive that is not
    mounted, quietly starting an empty home there would look like everything was lost.
    """
    chosen = explicit or (Path(os.environ[ENV]) if os.environ.get(ENV) else None)
    if chosen is None:
        path = DEFAULT.expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()
    path = chosen.expanduser()
    if not path.is_dir():
        source = "--data-dir" if explicit else f"环境变量 {ENV}"
        raise DataDirError(f"数据目录 {path} 不存在（来自 {source}）。如果是新位置，请先创建这个文件夹。")
    return path.resolve()

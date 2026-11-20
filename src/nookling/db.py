"""The home's SQLite database and its numbered migrations.

One file, ``nookling.db`` in the data directory. Migrations are ``migrations/NNNN_name.sql``, applied in order, each
in its own transaction; the schema version is SQLite's ``user_version``. An existing database is copied to
``backups/`` before it is migrated.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources
from pathlib import Path

FILE = "nookling.db"
BACKUPS = "backups"
REBUILD = "-- rebuild:"  # a migration starting so rebuilds a table that others refer to


class SchemaError(Exception):
    """The database cannot be brought to this version's schema; the message is for the owner."""


def migrations() -> list[tuple[int, str, str]]:
    """(number, name, sql) for every migration this version ships, in order."""
    found = []
    for item in resources.files("nookling.migrations").iterdir():
        m = re.fullmatch(r"(\d{4})_(\w+)\.sql", item.name)
        if m:
            found.append((int(m[1]), m[2], item.read_text(encoding="utf-8")))
    found.sort()
    numbers = [n for n, _, _ in found]
    if numbers != list(range(1, len(found) + 1)):
        raise SchemaError(f"migrations are not numbered 1..n: {numbers}")
    return found


class Database:
    """The one connection the app shares. A single home is small, so every call simply takes a lock."""

    def __init__(self, path: Path):
        self.path = path
        # isolation_level=None: no implicit transactions; transaction() and migrations say BEGIN themselves.
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()

    @classmethod
    def open(cls, data_dir: Path) -> Database:
        db = cls(data_dir / FILE)
        try:
            db.migrate(data_dir / BACKUPS)
        except BaseException:
            db.close()
            raise
        return db

    @property
    def version(self) -> int:
        with self._lock:
            return self._conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self, backups: Path) -> list[int]:
        """Apply the migrations this database has not had yet; return their numbers."""
        known = migrations()
        current = self.version
        if current > len(known):
            raise SchemaError(
                f"这个数据库来自更新的 Nookling（数据结构 {current}），这个版本只认识到 {len(known)}。请升级。"
            )
        pending = [m for m in known if m[0] > current]
        if pending and current > 0:
            self.backup(backups / f"nookling-v{current}-{time.strftime('%Y%m%d-%H%M%S')}.db")
        with self._lock:
            for number, name, sql in pending:
                # A migration that rebuilds a table others point to runs with foreign keys off (SQLite's own
                # procedure for changing a table): dropping the old one must not empty those references.
                rebuild = sql.lstrip().startswith(REBUILD)
                try:
                    if rebuild:
                        self._conn.execute("PRAGMA foreign_keys = OFF")
                    self._conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};")
                    if rebuild and self._conn.execute("PRAGMA foreign_key_check").fetchone():
                        raise sqlite3.IntegrityError("重建以后有对不上的引用")
                    self._conn.execute("COMMIT")
                except sqlite3.Error as e:
                    if self._conn.in_transaction:
                        self._conn.rollback()
                    raise SchemaError(f"升级数据结构到 {number:04d}_{name} 时出错：{e}") from e
                finally:
                    if rebuild:
                        self._conn.execute("PRAGMA foreign_keys = ON")
        return [n for n, _, _ in pending]

    def backup(self, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        out = sqlite3.connect(target)
        try:
            with self._lock:
                self._conn.backup(out)
        finally:
            out.close()

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def all(self, sql: str, params: tuple | dict = ()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params)]

    def one(self, sql: str, params: tuple | dict = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Several writes that land together or not at all."""
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                yield self._conn
            except BaseException:
                self._conn.rollback()
                raise
            self._conn.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

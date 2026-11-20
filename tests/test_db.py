import sqlite3

import pytest

from nookling import db as dbmod
from nookling.db import BACKUPS, Database, SchemaError, migrations


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    yield d
    d.close()


def with_extra(monkeypatch, *extra):
    """Pretend this version ships more migrations than it does."""
    shipped = migrations()
    monkeypatch.setattr(
        dbmod,
        "migrations",
        lambda: shipped + [(len(shipped) + i + 1, name, sql) for i, (name, sql) in enumerate(extra)],
    )


def test_a_new_home_gets_every_migration(db, tmp_path):
    assert db.version == len(migrations())
    assert db.one("SELECT value FROM home WHERE key = 'created_at'")["value"].endswith("Z")
    assert not (tmp_path / BACKUPS).exists()  # nothing to back up yet


def test_reopening_changes_nothing(tmp_path):
    Database.open(tmp_path).close()
    again = Database.open(tmp_path)
    assert again.migrate(tmp_path / BACKUPS) == []
    assert len(again.all("SELECT * FROM home")) == 1
    again.close()
    assert not (tmp_path / BACKUPS).exists()


def test_an_older_home_is_backed_up_then_migrated(tmp_path, monkeypatch):
    Database.open(tmp_path).close()
    shipped = len(migrations())
    with_extra(monkeypatch, ("rooms", "CREATE TABLE rooms (id TEXT PRIMARY KEY) STRICT;"))
    d = Database.open(tmp_path)
    assert d.version == shipped + 1
    assert d.all("SELECT * FROM rooms") == []
    d.close()
    [backup] = (tmp_path / BACKUPS).iterdir()
    old = sqlite3.connect(backup)
    assert old.execute("PRAGMA user_version").fetchone()[0] == shipped
    assert old.execute("SELECT count(*) FROM home").fetchone()[0] == 1
    old.close()


def test_a_failed_migration_leaves_the_home_as_it_was(tmp_path, monkeypatch):
    Database.open(tmp_path).close()
    before = len(migrations())
    with_extra(monkeypatch, ("half", "CREATE TABLE half (id TEXT) STRICT;\nINSERT INTO nowhere VALUES (1);"))
    with pytest.raises(SchemaError, match="half"):
        Database.open(tmp_path)
    monkeypatch.undo()
    d = Database.open(tmp_path)
    assert d.version == before
    assert d.one("SELECT name FROM sqlite_master WHERE name = 'half'") is None
    d.close()


def test_a_home_from_a_newer_version_is_refused(tmp_path):
    d = Database.open(tmp_path)
    d.execute(f"PRAGMA user_version = {len(migrations()) + 1}")
    d.close()
    with pytest.raises(SchemaError, match="升级"):
        Database.open(tmp_path)


def test_migrations_are_numbered_without_gaps(monkeypatch):
    numbers = [n for n, _, _ in migrations()]
    assert numbers == list(range(1, len(numbers) + 1))


def test_a_transaction_lands_together_or_not_at_all(db):
    with db.transaction() as conn:
        conn.execute("INSERT INTO home VALUES ('name', '小林的家')")
        conn.execute("INSERT INTO home VALUES ('mode', 'semi')")
    with pytest.raises(sqlite3.IntegrityError), db.transaction() as conn:
        conn.execute("INSERT INTO home VALUES ('budget', '0.3')")
        conn.execute("INSERT INTO home VALUES ('name', 'again')")
    assert {r["key"] for r in db.all("SELECT key FROM home")} == {"created_at", "name", "mode"}

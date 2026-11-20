import pytest
from fastapi.testclient import TestClient

from nookling import __version__, owner
from nookling.__main__ import main
from nookling.app import create_app, is_loopback
from nookling.db import Database, migrations


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    with TestClient(create_app(db)) as c:
        yield c
    db.close()


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True, "version": __version__, "schema": len(migrations())}


def test_the_page_and_its_files(client):
    page = client.get("/")
    assert page.status_code == 200 and "Nookling" in page.text
    assert client.head("/").status_code == 200  # what health checks and link previews ask
    for path in (
        "/static/style.css",
        "/static/app.js",
        "/static/ui.js",
        "/static/home.js",
        "/static/family.js",
        "/static/chat.js",
        "/static/icon.svg",
    ):
        assert client.get(path).status_code == 200


def test_a_missing_data_dir_stops_with_a_message(tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--data-dir", str(tmp_path / "missing"), "--no-browser"])
    assert stop.value.code == 2
    assert "不存在" in capsys.readouterr().err


@pytest.mark.parametrize(
    "host, local",
    [
        ("127.0.0.1", True),
        ("localhost", True),
        ("::1", True),
        ("0.0.0.0", False),
        ("192.168.1.5", False),
        ("nookling.test", False),
    ],
)
def test_which_hosts_are_this_machine_only(host, local):
    assert is_loopback(host) is local


def test_a_forgotten_password_is_reset_from_the_command_line(tmp_path, monkeypatch, capsys):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    token = owner.start_session(db)
    db.close()
    answers = iter(["a new long password", "a new long password"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    main(["--data-dir", str(tmp_path), "--reset-password"])
    assert "改好了" in capsys.readouterr().out
    db = Database.open(tmp_path)
    assert owner.password_ok(db, "a new long password") and not owner.session_ok(db, token)
    db.close()


def test_a_mistyped_new_password_changes_nothing(tmp_path, monkeypatch):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    db.close()
    answers = iter(["a new long password", "a new long passwork"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit):
        main(["--data-dir", str(tmp_path), "--reset-password"])
    db = Database.open(tmp_path)
    assert owner.password_ok(db, "a long password")
    db.close()

import pytest

from nookling import datadir


def test_default_is_made_on_first_run(tmp_path, monkeypatch):
    monkeypatch.delenv(datadir.ENV, raising=False)
    monkeypatch.setattr(datadir, "DEFAULT", tmp_path / "home")
    assert datadir.resolve() == (tmp_path / "home").resolve()
    assert (tmp_path / "home").is_dir()


def test_environment_variable(tmp_path, monkeypatch):
    monkeypatch.setenv(datadir.ENV, str(tmp_path))
    assert datadir.resolve() == tmp_path.resolve()


def test_explicit_wins_over_environment(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    monkeypatch.setenv(datadir.ENV, str(tmp_path / "a"))
    assert datadir.resolve(tmp_path / "b") == (tmp_path / "b").resolve()


def test_a_chosen_place_must_exist(tmp_path, monkeypatch):
    monkeypatch.delenv(datadir.ENV, raising=False)
    with pytest.raises(datadir.DataDirError, match="--data-dir"):
        datadir.resolve(tmp_path / "missing")
    monkeypatch.setenv(datadir.ENV, str(tmp_path / "missing"))
    with pytest.raises(datadir.DataDirError, match=datadir.ENV):
        datadir.resolve()
    assert not (tmp_path / "missing").exists()

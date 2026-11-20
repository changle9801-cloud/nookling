"""设置 → 环境 (lively.md, 111): what this computer has of what some parts of the home need, and where the speech
model for watching videos is: the home's own setting, not where another program happened to put it."""

import os

import pytest
from fastapi.testclient import TestClient

from nookling import envcheck
from nookling.app import create_app
from nookling.db import Database


def model_in(folder, vad=True):
    (folder / "sensevoice").mkdir(parents=True, exist_ok=True)
    (folder / "sensevoice" / "model.int8.onnx").write_bytes(b"x")
    (folder / "sensevoice" / "tokens.txt").write_text("a", encoding="utf-8")
    if vad:
        (folder / "silero_vad.onnx").write_bytes(b"x")
    return folder


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(envcheck.Path, "home", staticmethod(lambda: tmp_path / "someone"))
    monkeypatch.setattr(envcheck, "GIVEN", {"SENSEVOICE_DIR": "", "SILERO_VAD": ""})
    for key in ("SENSEVOICE_DIR", "SILERO_VAD"):
        monkeypatch.delenv(key, raising=False)
    data = tmp_path / "data"
    data.mkdir()
    db = Database.open(data)
    yield db, data, tmp_path
    db.close()


def test_the_speech_model_is_looked_for_where_the_home_says(home):
    db, data, tmp = home
    assert envcheck.speech_folder(db, data) == (None, "")
    model_in(tmp / "someone" / ".blurt" / "models")  # another app's download is used, said so
    assert envcheck.speech_folder(db, data) == (tmp / "someone" / ".blurt" / "models", "blurt")
    model_in(data / "speech")  # the home's own folder comes first
    assert envcheck.speech_folder(db, data) == (data / "speech", "home")
    mine = model_in(tmp / "mine")
    envcheck.keep_speech(db, data, str(mine))  # and what the owner set, before both
    assert envcheck.speech_folder(db, data) == (mine, "set")
    assert os.environ["SENSEVOICE_DIR"] == str(mine / "sensevoice")
    assert os.environ["SILERO_VAD"] == str(mine / "silero_vad.onnx")
    with pytest.raises(ValueError, match="没有语音模型"):
        envcheck.keep_speech(db, data, str(tmp / "empty"))
    envcheck.keep_speech(db, data, "")  # not saying any more
    assert envcheck.speech_folder(db, data) == (data / "speech", "home")


def test_what_whoever_started_the_home_gave_is_left_as_it_is(home, monkeypatch):
    db, data, tmp = home
    model_in(data / "speech")
    monkeypatch.setattr(envcheck, "GIVEN", {"SENSEVOICE_DIR": "D:/theirs", "SILERO_VAD": ""})
    monkeypatch.setenv("SENSEVOICE_DIR", "D:/theirs")
    envcheck.apply_speech(db, data)
    assert os.environ["SENSEVOICE_DIR"] == "D:/theirs"
    assert os.environ["SILERO_VAD"] == str(data / "speech" / "silero_vad.onnx")


def test_the_page_lists_each_thing_found_or_not(home, monkeypatch):
    db, data, tmp = home
    monkeypatch.setattr(envcheck.shutil, "which", lambda name: f"/bin/{name}" if name in ("ffmpeg", "uv") else None)
    monkeypatch.delenv("FFMPEG", raising=False)
    from nookling import photos

    monkeypatch.setattr(photos, "_browser", lambda: "")
    model_in(data / "speech", vad=False)
    rows = {r["id"]: r for r in envcheck.checks(db, data)}
    assert rows["ffmpeg"]["found"] and rows["uv"]["where"] == "/bin/uv"
    assert not rows["browser"]["found"] and rows["browser"]["needed"] == "pictures"
    assert not rows["speech"]["found"] and rows["speech"]["missing"] == ["vad"]
    assert not rows["adb"]["found"]
    assert {"cli-claude", "cli-codex", "cli-grok", "cli-opencode"} <= set(rows)
    (data / "android" / "sdk" / "platform-tools").mkdir(parents=True)
    adb = data / "android" / "sdk" / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
    adb.write_bytes(b"x")
    assert envcheck.adb_path(data) == str(adb)  # the home's own, on any system


def test_the_owners_page_reads_it_and_sets_the_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(envcheck, "GIVEN", {"SENSEVOICE_DIR": "", "SILERO_VAD": ""})
    db = Database.open(tmp_path)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    try:
        r = c.get("/api/environment").json()
        assert {"browser", "ffmpeg", "speech", "uv", "adb"} <= {x["id"] for x in r["checks"]} and r["speech_link"]
        bad = c.put("/api/environment/speech", json={"folder": str(tmp_path / "nothing")})
        assert bad.status_code == 400 and "没有语音模型" in bad.json()["detail"]
        mine = model_in(tmp_path / "models")
        ok = c.put("/api/environment/speech", json={"folder": str(mine)}).json()
        speech = next(x for x in ok["checks"] if x["id"] == "speech")
        assert speech["found"] and speech["from"] == "set" and speech["where"] == str(mine)
    finally:
        db.close()

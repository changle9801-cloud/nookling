"""A hidden browser may draw the house and hand the picture back, and nothing else (photos.py)."""

import asyncio
import io
import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nookling import photos
from nookling.app import create_app
from nookling.db import Database


def png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    client = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000), follow_redirects=False)
    client.post("/api/setup", json={"name": "小林", "password": "a long password"})
    client.post("/api/logout")
    client.cookies.clear()
    photos.start(tmp_path, 8790)
    yield client, tmp_path, photos.key(tmp_path)
    db.close()


def test_the_key_gets_a_cookie_and_the_page(home):
    client, _, key = home
    assert client.get("/photo/wrong?member=m&name=ph-1").status_code == 404
    opened = client.get(f"/photo/{key}?member=m&name=ph-1")
    assert opened.status_code == 303 and opened.headers["location"] == "/static/photo.html?member=m&name=ph-1"
    assert client.cookies.get(photos.COOKIE) == key


def test_with_the_cookie_only_what_drawing_takes(home):
    client, _, key = home
    assert client.get("/api/house").status_code == 401
    client.get(f"/photo/{key}")
    assert client.get("/api/house").status_code == 200
    assert client.get("/api/clock").status_code == 200
    assert client.put("/api/clock", json={"mode": "system"}).status_code == 401
    for closed in ("/api/connections", "/api/members", "/api/memories", "/api/settings", "/api/tools"):
        assert client.get(closed).status_code == 401, closed
    assert client.post("/api/house/undo").status_code == 401
    assert client.put("/api/house/pieces/x", json={"at": [0, 0]}).status_code == 401


def test_it_keeps_a_picture_and_refuses_anything_else(home):
    client, data, key = home
    client.get(f"/photo/{key}")
    assert client.put("/api/photos/ph-1-m", content=png()).json() == {"file": "ph-1-m.png"}
    assert (data / "images" / "ph-1-m.png").read_bytes() == png()
    assert client.put("/api/photos/ph-2", content=b"not a picture").status_code == 400
    assert client.put("/api/photos/other", content=png()).status_code == 400  # only its own kind of name
    assert not (data / "images" / "other.png").exists()


def test_a_new_start_means_a_new_key(tmp_path):
    photos.start(tmp_path, 1)
    first = photos.key(tmp_path)
    photos.start(tmp_path, 1)
    assert photos.key(tmp_path) != first and not photos.right(tmp_path, first)
    assert not photos.right(tmp_path, "") and not photos.right(tmp_path, None)


def test_no_key_written_means_no_way_in(tmp_path):
    assert photos.key(tmp_path) == "" and not photos.may(tmp_path, "", "GET", "/api/house")


def test_capture_draws_the_requested_room_and_closes_its_browser(tmp_path, monkeypatch):
    photos.start(tmp_path, 8790)
    monkeypatch.setattr(photos, "_browser", lambda: "browser")
    opened, stopped = [], []

    class Browser:
        def poll(self):
            return None

    def launch(args, **kwargs):
        opened.append(args)
        query = parse_qs(urlsplit(args[-1]).query)
        photos.keep(tmp_path, query["name"][0], png())
        return Browser()

    monkeypatch.setattr(photos.subprocess, "Popen", launch)
    monkeypatch.setattr(photos, "_stop_browser", stopped.append)
    picture = asyncio.run(photos.capture(tmp_path, "m-1", "bed-m-1"))
    query = parse_qs(urlsplit(opened[0][-1]).query)
    assert query["room"] == ["bed-m-1"] and query["member"] == ["m-1"]
    assert "--headless=new" in opened[0] and len(stopped) == 1
    assert picture.read_bytes() == png() and picture.name.startswith("ph-observe-")
    assert not list((tmp_path / "images").glob("*.tmp"))
    picture.unlink()  # the caller owns the short-lived result


def test_cancelled_observation_waits_for_browser_cleanup(tmp_path, monkeypatch):
    photos.start(tmp_path, 8790)
    monkeypatch.setattr(photos, "_browser", lambda: "browser")
    started, stopped = threading.Event(), threading.Event()

    class Browser:
        def poll(self):
            return None

    def launch(*args, **kwargs):
        started.set()
        return Browser()

    monkeypatch.setattr(photos.subprocess, "Popen", launch)
    monkeypatch.setattr(photos, "_stop_browser", lambda _: stopped.set())

    async def cancel():
        task = asyncio.create_task(photos.capture(tmp_path, "m-1", "living"))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()

    asyncio.run(cancel())
    assert not list(tmp_path.glob("images/ph-observe-*"))


def test_capture_timeout_still_closes_browser(tmp_path, monkeypatch):
    photos.start(tmp_path, 8790)
    monkeypatch.setattr(photos, "_browser", lambda: "browser")
    monkeypatch.setattr(photos, "CAPTURE_SECONDS", 0)
    stopped = []
    browser = object()
    monkeypatch.setattr(photos.subprocess, "Popen", lambda *a, **kw: browser)
    monkeypatch.setattr(photos, "_stop_browser", stopped.append)
    with pytest.raises(photos.BadPhoto, match="没拍到房间画面"):
        asyncio.run(photos.capture(tmp_path, "m-1", "living"))
    assert stopped == [browser]


def test_capture_cannot_open_an_external_photo_endpoint(tmp_path, monkeypatch):
    (tmp_path / photos.FILE).write_text('{"url":"https://example.test", "key":"k"}', encoding="utf-8")
    with pytest.raises(photos.BadPhoto, match="拍照入口"):
        asyncio.run(photos.capture(tmp_path, "m-1", "living"))


@pytest.mark.parametrize("member,room", [("m-1", ""), ("", "living")])
def test_room_observation_never_falls_back_to_a_whole_house_photo(tmp_path, member, room):
    with pytest.raises(photos.BadPhoto, match="明确的家人和房间"):
        asyncio.run(photos.capture(tmp_path, member, room))


def test_browser_cleanup_waits_for_the_specific_capture_process(monkeypatch):
    calls = []

    class Browser:
        pid = 123456

        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")

        def wait(self, timeout):
            calls.append("wait")

    monkeypatch.setattr(photos.subprocess, "run", lambda command, **kw: calls.append(command))
    photos._stop_browser(Browser())
    if photos.os.name == "nt":
        assert calls[0] == ["taskkill", "/T", "/F", "/PID", "123456"]
    else:
        assert calls[0] == "terminate"
    assert calls[-1] == "wait"

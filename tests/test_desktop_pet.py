"""The small one on the desktop, opened and closed from 设置 (lively.md, 119; desktop_pet.py)."""

import time

import pytest
from fastapi.testclient import TestClient

from nookling import app as app_module
from nookling import desktop_pet, members, owner
from nookling.app import create_app
from nookling.conversation import Conversation
from nookling.db import Database


@pytest.fixture
def db(tmp_path):
    d = Database.open(tmp_path)
    owner.set_up(d, "小林", "a long password")
    yield d
    d.close()


@pytest.fixture
def started(monkeypatch):
    """The shell is not really started: what it would have been started with is kept."""
    calls = []
    monkeypatch.setattr(desktop_pet, "shell", lambda: desktop_pet.SHELL / "electron.exe")
    monkeypatch.setattr(desktop_pet, "launch", lambda home, cookie, member="": calls.append((home, cookie, member)))
    return calls


def signed_in(db, **kw):
    app = create_app(db, "123456", chat=Conversation(db))
    c = TestClient(app, client=("127.0.0.1", 50000), **kw)
    c.post("/api/login", json={"password": "a long password"})
    return app, c


def test_turned_on_she_is_started_signed_in_and_the_switch_is_kept(db, started):
    a = members.add(db, {"name": "大阪"})
    app, c = signed_in(db)
    shown = c.get("/api/pet").json()
    assert {k: shown[k] for k in ("on", "member", "acts", "available", "running", "here")} == {
        "on": False, "member": "", "acts": ["wave", "pat", "poke"], "available": True, "running": False, "here": True
    }  # fmt: skip
    assert [(i["label"], i["emoji"], i["on"]) for i in shown["items"]] == [
        ("打招呼", "👋", True), ("拍拍头", "✋", True), ("戳一戳", "👉", True),
        ("比个心", "💗", False), ("递杯热茶", "🍵", False),
    ]  # fmt: skip
    assert c.put("/api/pet", json={"member": "m-nobody"}).status_code == 404
    c.put("/api/pet", json={"member": a["id"]})
    shown = c.put("/api/pet", json={"on": True}).json()
    assert shown["on"] and not shown["running"]  # until her page is following the home
    [(home, (name, token), member)] = started
    assert home == "http://127.0.0.1:8790" and member == a["id"]
    # The session she was handed signs a page in, as the owner's own does.
    other = TestClient(app, client=("127.0.0.1", 50001))
    other.cookies.set(name, token)
    assert other.get("/api/session").json()["signed_in"]
    assert desktop_pet.state(db) == {
        "on": True, "member": a["id"], "acts": ["wave", "pat", "poke"], "looks": {}, "custom": []
    }  # fmt: skip


def test_not_installed_the_switch_says_so_and_stays_off(db, monkeypatch):
    monkeypatch.setattr(desktop_pet, "shell", lambda: None)
    app, c = signed_in(db)
    assert c.get("/api/pet").json()["available"] is False
    r = c.put("/api/pet", json={"on": True})
    assert r.status_code == 409 and "npm install" in r.json()["detail"]
    assert desktop_pet.state(db)["on"] is False


def test_her_page_on_the_desktop_is_told_to_close_or_to_show_someone_else(db, started):
    a = members.add(db, {"name": "大阪"})
    app, c = signed_in(db)
    with c, c.websocket_connect("/api/ws?pet=1") as pet:
        pet.receive_json()  # hello
        assert c.get("/api/pet").json()["running"]
        c.put("/api/pet", json={"on": True})
        assert started == []  # she is there already: not started twice
        c.put("/api/pet", json={"member": a["id"]})
        assert pet.receive_json() == {"type": "pet", "member": a["id"]}
        # What shows when she is clicked: in the home's own order, nothing that is not one of them.
        assert c.put("/api/pet", json={"acts": ["tea", "kiss", "wave"]}).json()["acts"] == ["wave", "tea"]
        assert [i["id"] for i in pet.receive_json()["items"]] == ["wave", "tea"]
        c.put("/api/pet", json={"on": False})
        assert pet.receive_json() == {"type": "pet", "quit": True}
    assert desktop_pet.state(db)["on"] is False
    assert desktop_pet.state(db)["acts"] == ["wave", "tea"]
    c.put("/api/pet", json={"acts": []})
    assert desktop_pet.state(db)["acts"] == []  # none ticked: a click does nothing


def test_the_owner_renames_gives_pictures_and_adds_their_own(db, started, tmp_path):
    app, c = signed_in(db)
    png = tmp_path / "moon.png"
    from PIL import Image

    Image.new("RGBA", (16, 16), (250, 220, 90, 255)).save(png)
    icon = c.post("/api/pet/icons", content=png.read_bytes(), headers={"Content-Type": "image/png"}).json()["icon"]
    assert icon.endswith(".png") and c.get(f"/api/pet/icons/{icon}").content == png.read_bytes()
    assert c.post("/api/pet/icons", content=b"not a picture").status_code == 400
    assert c.post("/api/pet/icons", content=b"x" * (desktop_pet.ICON_BYTES + 1)).status_code == 400
    assert c.get("/api/pet/icons/../nookling.db").status_code == 404
    items = c.get("/api/pet").json()["items"]
    items[1].update(label="摸摸头", icon=icon)  # the home's own: another name, a picture
    items[3]["on"] = True
    items += [
        {"label": "晚安", "text": "早点睡哦，明天见", "icon": icon, "on": True},
        {"label": "空的", "text": "  ", "on": True},  # words are what it is: none, and it is not kept
        {"label": "名字太长了真的太长太长太长", "text": "嗨", "icon": "../x.png", "on": False},
    ]
    with c, c.websocket_connect("/api/ws?pet=1") as pet:
        pet.receive_json()
        now = c.put("/api/pet", json={"items": items}).json()["items"]
        shown = pet.receive_json()["items"]
    assert [(i["label"], i["on"]) for i in now] == [
        ("打招呼", True), ("摸摸头", True), ("戳一戳", True), ("比个心", True), ("递杯热茶", False),
        ("晚安", True), ("名字太长了真的太长太长太", False),
    ]  # fmt: skip
    assert now[1]["icon"] == icon and now[6]["icon"] == ""  # only a picture the home keeps
    night = now[5]
    assert night["id"].startswith("c-") and night["text"] == "早点睡哦，明天见" and not night["builtin"]
    assert [i["label"] for i in shown] == ["打招呼", "摸摸头", "戳一戳", "比个心", "晚安"]
    # Changed again, it keeps its id; left out, it is gone.
    now[5]["text"] = "晚安，好梦"
    again = c.put("/api/pet", json={"items": now[:6]}).json()["items"]
    assert again[5]["id"] == night["id"] and again[5]["text"] == "晚安，好梦" and len(again) == 6
    assert desktop_pet.words_of(db, night["id"]) == "晚安，好梦" and desktop_pet.words_of(db, "c-gone") is None


def test_a_page_on_another_device_hears_where_she_shows(db, started):
    app = create_app(db, "123456", chat=Conversation(db))
    c = TestClient(app, client=("192.168.1.20", 50000))
    c.post("/api/login", json={"password": "a long password"})
    assert c.get("/api/pet").json()["here"] is False


def test_left_on_she_is_called_up_when_the_home_starts(db, started, monkeypatch):
    monkeypatch.setattr(app_module, "PET_AFTER", 0)
    desktop_pet.keep(db, on=True, member="")
    app = create_app(db, "123456", chat=Conversation(db))
    app.state.home_url = "http://127.0.0.1:8791"
    with TestClient(app, client=("127.0.0.1", 50000)):
        for _ in range(50):
            if started:
                break
            time.sleep(0.02)
    assert [s[0] for s in started] == ["http://127.0.0.1:8791"]
    desktop_pet.keep(db, on=False)
    started.clear()
    app = create_app(db, "123456", chat=Conversation(db))
    app.state.home_url = "http://127.0.0.1:8791"
    with TestClient(app, client=("127.0.0.1", 50000)):
        time.sleep(0.1)
    assert started == []


def test_the_shell_is_found_where_npm_put_it(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop_pet, "SHELL", tmp_path)
    assert desktop_pet.shell() is None
    package = tmp_path / "node_modules" / "electron"
    (package / "dist").mkdir(parents=True)
    (package / "path.txt").write_text("electron.exe", encoding="utf-8")
    assert desktop_pet.shell() is None  # downloaded only half
    (package / "dist" / "electron.exe").write_bytes(b"")
    assert desktop_pet.shell() == package / "dist" / "electron.exe"

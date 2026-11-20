"""Cover pictures for the cards in 扩展 (tool-cards.md, 5 and 6)."""

import io
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nookling import art, owner, plugins, tools
from nookling.app import create_app
from nookling.db import Database


def picture(fmt="PNG", size=(1200, 600), mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (200, 120, 40, 128) if mode == "RGBA" else (200, 120, 40)).save(out, fmt)
    return out.getvalue()


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    c.data_dir = tmp_path
    yield c
    db.close()
    plugins._outside.clear()


def test_a_picture_is_checked_shrunk_and_kept(tmp_path):
    art.keep(tmp_path, "tool", "echo", picture())
    with Image.open(art.file(tmp_path, "tool", "echo")) as kept:
        assert (kept.format, kept.size) == ("JPEG", (512, 256))
    art.keep(tmp_path, "tool", "echo", picture(mode="RGBA", size=(100, 100)))  # see-through: PNG, not shrunk
    assert art.file(tmp_path, "tool", "echo").suffix == ".png" and len(list((tmp_path / "art").iterdir())) == 1
    for bad, why in ((b"not a picture", "读不出"), (picture("GIF"), "只认"), (b"x" * (art.MAX_BYTES + 1), "太大")):
        with pytest.raises(art.BadArt, match=why):
            art.keep(tmp_path, "tool", "echo", bad)
    art.forget(tmp_path, "tool", "echo")
    assert art.file(tmp_path, "tool", "echo") is None and art.url(tmp_path, "tool", "echo") is None


def test_the_built_in_ones_have_drawn_icons_and_a_plugin_may_bring_its_own(tmp_path):
    assert art.url(tmp_path, "tool", "reader") == "/static/art/reader.svg"
    assert art.url(tmp_path, "plugin", "telegram") == "/static/art/telegram.svg"
    folder = tmp_path / "extensions" / "plugin-hi"
    folder.mkdir(parents=True)
    (folder / "nookling.json").write_text(
        json.dumps({"kind": "plugin", "name": "hi", "icon": "icon.png"}), encoding="utf-8"
    )
    (folder / "icon.png").write_bytes(picture(size=(64, 64)))
    assert art.url(tmp_path, "plugin", "hi").startswith("/api/art/plugin/hi?v=")
    (folder / "nookling.json").write_text(json.dumps({"name": "hi", "icon": "../../secret.png"}), encoding="utf-8")
    assert art.url(tmp_path, "plugin", "hi") is None  # only from its own folder
    (folder / "nookling.json").write_text(json.dumps({"name": "hi", "icon": "icon.svg"}), encoding="utf-8")
    (folder / "icon.svg").write_text("<svg><script>alert(1)</script></svg>", encoding="utf-8")
    assert art.url(tmp_path, "plugin", "hi") is None  # an SVG could carry a script


def test_the_page_puts_a_picture_on_a_card(client):
    tools.change(client.app.state.db, {"add": {"id": "echo", "name": "回声", "command": "uv"}})
    assert client.get("/api/tools").json()["servers"][0]["art"] is None  # the page draws 回
    put = client.put("/api/art/tool/echo", content=picture())
    assert put.status_code == 200 and put.json()["art"].startswith("/api/art/tool/echo?v=")
    assert client.get("/api/tools").json()["servers"][0]["art"] == put.json()["art"]
    got = client.get("/api/art/tool/echo")
    assert got.status_code == 200 and got.headers["content-type"] == "image/jpeg"
    assert client.put("/api/art/tool/nothing", content=picture()).status_code == 404
    assert client.put("/api/art/tool/echo", content=b"no").status_code == 400
    cli = next(p for p in client.get("/api/plugins").json()["plugins"] if p["name"] == "cli")
    assert cli["art"] == "/static/art/cli.svg"
    assert client.put("/api/art/plugin/cli", content=picture()).json()["art"].startswith("/api/art/plugin/cli")
    assert client.delete("/api/art/plugin/cli").json()["art"] == "/static/art/cli.svg"  # back to the drawn one
    assert client.get("/static/art/video.svg").status_code == 200

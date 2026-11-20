"""A folder of models the home looks through, made furniture with a press (lively.md, 36)."""

import json
import struct

import pytest
from fastapi.testclient import TestClient

from nookling import connections, homeclock, library, members, owner
from nookling.app import create_app
from nookling.db import Database


def gltf(lo, hi, *, node=None, skin=False, clips=0):
    """The JSON of a model with one mesh whose bounds are these, under a node with a transform of its own."""
    g = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, **(node or {})}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [{"min": list(lo), "max": list(hi), "count": 8, "type": "VEC3", "componentType": 5126}],
        "buffers": [{"uri": "model.bin", "byteLength": 4}],
    }
    if skin:
        g["skins"] = [{"joints": [0]}]
    if clips:
        g["animations"] = [{}] * clips
    return g


def glb(g):
    body = json.dumps(g).encode()
    body += b" " * (-len(body) % 4)
    return struct.pack("<III", 0x46546C67, 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body


@pytest.fixture
def home(tmp_path):
    db = Database.open(tmp_path)
    owner.set_up(db, "小林", "a long password")
    homeclock.set_zone(db, "Asia/Shanghai")
    conn = connections.add(db, {"name": "x", "kind": "openai", "base_url": "https://llm.test/v1", "model": "m"})
    members.add(db, {"name": "大阪", "connection_id": conn["id"]})
    base = library.root(tmp_path)
    park = base / "Tiny_Treats" / "Pretty Park" / "gltf"
    park.mkdir(parents=True)
    (park / "bench.gltf").write_text(json.dumps(gltf((-1, 0, -0.5), (1, 1.4, 0.5))), encoding="utf-8")
    (park / "bench.bin").write_bytes(b"\0\0\0\0")
    (park / "texture.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (park / "cobble_stones.gltf").write_text(json.dumps(gltf((-0.5, 0, -0.5), (0.5, 0.1, 0.5))), encoding="utf-8")
    farm = base / "Garden"
    farm.mkdir()
    # Made a hundred times too big and shrunk by its node; and one that stays a giant.
    (farm / "Scarecrow.glb").write_bytes(glb(gltf((-50, 0, -20), (50, 170, 20), node={"scale": [0.01, 0.01, 0.01]})))
    (farm / "Hangar.glb").write_bytes(glb(gltf((-40, 0, -40), (40, 30, 40))))
    (base / "someone.glb").write_bytes(glb(gltf((-0.3, 0, -0.2), (0.3, 1.5, 0.2), skin=True, clips=3)))
    (farm / "broken.glb").write_bytes(b"not a model at all")
    (farm / "notes.txt").write_text("read me", encoding="utf-8")
    hidden = base / ".trash"
    hidden.mkdir()
    (hidden / "old.glb").write_bytes(glb(gltf((0, 0, 0), (1, 1, 1))))
    yield db, tmp_path
    db.close()


def test_whatever_is_unpacked_in_the_folder_is_found_and_measured(home):
    db, data = home
    rows = {r["path"]: r for r in library.scan(data)}
    assert set(rows) == {
        "Tiny_Treats/Pretty Park/gltf/bench.gltf",
        "Tiny_Treats/Pretty Park/gltf/cobble_stones.gltf",
        "Garden/Scarecrow.glb",
        "Garden/Hangar.glb",
        "someone.glb",
    }  # what is not a model, cannot be read, or lies in a folder set aside is passed over
    bench = rows["Tiny_Treats/Pretty Park/gltf/bench.gltf"]
    assert (bench["name"], bench["folder"], bench["scale"]) == ("bench", "Tiny_Treats/Pretty Park/gltf", 0.72)
    assert library.size(bench) == [1.44, 1.01, 0.72]  # the KayKit family: a unit is 72 cm
    crow = rows["Garden/Scarecrow.glb"]
    assert crow["scale"] == 1.0 and library.size(crow) == [1.0, 1.7, 0.4]  # through its node's own shrinking
    who = rows["someone.glb"]
    assert (who["figure"], who["clips"], who["folder"]) == (True, 3, "") and not bench["figure"]
    assert len({r["id"] for r in rows.values()}) == 5


def test_looking_again_measures_only_what_changed(home, monkeypatch):
    db, data = home
    first = library.scan(data)
    looked = []
    real = library._look
    monkeypatch.setattr(library, "_look", lambda path, rel: looked.append(rel) or real(path, rel))
    assert library.scan(data) == first and looked == []  # kept by path, size and time
    new = library.root(data) / "Garden" / "Gnome.glb"
    new.write_bytes(glb(gltf((-0.2, 0, -0.2), (0.2, 0.9, 0.2))))
    assert len(library.scan(data)) == len(first) + 1 and looked == ["Garden/Gnome.glb"]
    looked.clear()
    assert len(library.scan(data, fresh=True)) == len(first) + 1 and len(looked) == 7  # everything, the broken one too


def test_only_a_models_own_files_leave_the_folder(home):
    db, data = home
    assert library.file(data, "Tiny_Treats/Pretty Park/gltf/bench.bin").name == "bench.bin"
    assert library.file(data, "Tiny_Treats/Pretty Park/gltf/texture.png") is not None
    for wrong in ("Garden/notes.txt", "../nookling.db", "Garden/../../nookling.db", "Garden/nothing.glb", "Garden"):
        assert library.file(data, wrong) is None, wrong


def test_a_likely_category_from_its_name():
    said = {n: library.likely_category(n) for n in ("couch A", "chair desk B", "bed single A", "Farm bed", "table low")}
    assert said == {
        "couch A": "sofa",
        "chair desk B": "seat",
        "bed single A": "bed",
        "Farm bed": "decor",
        "table low": "table",
    }
    assert library.likely_category("tv stand") == "tv" and library.likely_category("outvote") == "decor"
    assert library.likely_category("Scarecrow") == "decor" and library.likely_category("street lantern") == "lamp"


def test_the_owner_makes_one_furniture_then_a_whole_folder(home):
    db, data = home
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    seen = c.get("/api/library").json()
    assert seen["root"].endswith("models") and len(seen["models"]) == 5
    by = {m["name"]: m for m in seen["models"]}
    assert (
        by["bench"]["size"] == [1.44, 1.01, 0.72] and by["bench"]["kind"] == "" and len(by["bench"]["thumb_key"]) == 16
    )
    # One: it is a kind of the owner's own, drawn from where it lies, and can be put in a room.
    got = c.post("/api/library/add", json={"ids": [by["bench"]["id"]]}).json()
    kid = f"lib/{by['bench']['id']}"
    assert got["added"] == [kid] and got["passed"] == []
    assert next(m for m in got["models"] if m["name"] == "bench")["kind"] == kid
    kind = c.get("/api/house").json()["kinds"][kid]
    assert (kind["name"], kind["category"], kind["size"], kind["height"]) == ("bench", "seat", [3, 2], 1.008)
    assert kind["model"] == {"kit": "lib", "path": by["bench"]["path"], "box": by["bench"]["box"], "scale": 0.72}
    assert kind["tags"] == ["Pretty Park"] and app.state.house.put(kid, "storage")["type"] == kid
    assert c.get("/api/house/history").json()["changes"][0]["what"] == "从模型库加了家具「bench」"
    listed = next(k for k in c.get("/api/interactions").json()["kinds"] if k["id"] == kid)
    assert listed["own"] is True  # renamed, re-sized and removed like any kind of the owner's own
    assert c.put("/api/kinds/own", json={"kind": kid, "name": "公园长椅", "scale": 0.5}).json()["kind"]["height"] == 0.7
    # Its files are read from the folder, by the page and by the hidden camera alike; nothing else is.
    assert c.get("/api/library/files/Tiny_Treats/Pretty%20Park/gltf/bench.gltf").status_code == 200
    assert c.get("/api/library/files/Tiny_Treats/Pretty%20Park/gltf/bench.bin").content == b"\0\0\0\0"
    assert c.get("/api/library/files/Garden/notes.txt").status_code == 404
    # The whole folder: what can be furniture is; a giant is passed over and said why.
    got = c.post("/api/library/add", json={"folder": "Garden"}).json()
    assert (
        len(got["added"]) == 1
        and [p["name"] for p in got["passed"]] == ["Hangar"]
        and "比例要改一改" in got["passed"][0]["why"]
    )
    crow = c.get("/api/house").json()["kinds"][got["added"][0]]
    assert (crow["name"], crow["category"], crow["height"], crow["tags"]) == ("Scarecrow", "decor", 1.7, ["Garden"])
    # Again, and a figure: nothing is added twice, and someone is not something.
    again = c.post("/api/library/add", json={"ids": [by["bench"]["id"], by["someone"]["id"]]}).json()
    assert again["added"] == [] and {p["why"] for p in again["passed"]} == {"已经是家具了", "是带骨骼的人物，不是家具"}
    assert c.post("/api/library/add", json={"ids": ["nothing"]}).status_code == 400
    # A flat thing is walked over, not round.
    stones = c.post("/api/library/add", json={"ids": [by["cobble stones"]["id"]]}).json()["added"][0]
    assert c.get("/api/house").json()["kinds"][stones]["blocks"] is False


def test_the_owner_names_the_folder_on_the_page(home, tmp_path_factory):
    db, data = home
    app = create_app(db, "123456")
    c = TestClient(app, client=("127.0.0.1", 50000))
    c.post("/api/login", json={"password": "a long password"})
    usual = c.get("/api/library").json()
    assert (usual["named"], usual["there"], usual["more"], usual["lost"]) == (False, True, False, [])
    assert usual["root"] == usual["usual"] == str(library.root(data))
    bench = next(m for m in usual["models"] if m["name"] == "bench")
    kid = c.post("/api/library/add", json={"ids": [bench["id"]]}).json()["added"][0]

    # Somewhere else on this machine, with a pack of its own; a folder not there yet is made.
    other = tmp_path_factory.mktemp("elsewhere")
    packs = other / "packs"
    got = c.put("/api/library/folder", json={"folder": f'  "{packs}"  '}).json()  # as pasted from a file manager
    assert packs.is_dir() and (got["root"], got["named"], got["there"]) == (str(packs.resolve()), True, True)
    assert got["usual"] == usual["root"] and got["models"] == []
    assert got["lost"] == ["bench"]  # furniture from the folder before: its model is not here
    assert c.get("/api/library/files/Tiny_Treats/Pretty%20Park/gltf/bench.gltf").status_code == 404
    (packs / "Lamp.glb").write_bytes(glb(gltf((-0.2, 0, -0.2), (0.2, 1.6, 0.2))))
    (other / "outside.glb").write_bytes(glb(gltf((0, 0, 0), (1, 1, 1))))
    seen = c.get("/api/library").json()["models"]
    assert [m["path"] for m in seen] == ["Lamp.glb"]
    assert c.get("/api/library/files/Lamp.glb").status_code == 200
    assert c.get("/api/library/files/../outside.glb").status_code == 404  # still nothing from outside it
    lamp = c.post("/api/library/add", json={"ids": [seen[0]["id"]]}).json()["added"][0]
    assert c.get("/api/house").json()["kinds"][lamp]["category"] == "lamp"
    # It is kept: the home started again still looks there.
    again = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    again.post("/api/login", json={"password": "a long password"})
    assert again.get("/api/library").json()["root"] == str(packs.resolve())

    # What cannot be the folder is refused, and says why; the folder stays where it was.
    (other / "notes.txt").write_text("x", encoding="utf-8")
    for wrong, why in (
        ("models", "完整的路径"),
        (str(other / "notes.txt"), "是一个文件"),
        (str(other / "no" / "such" / "place"), "上一层也不存在"),
        (packs.anchor, "整个盘"),
        ("x" * 500, "太长"),
    ):
        r = c.put("/api/library/folder", json={"folder": wrong})
        assert r.status_code == 400 and why in r.json()["detail"], (wrong, r.text)
    assert c.get("/api/library").json()["root"] == str(packs.resolve())

    # The folder taken away (a drive unplugged): it is still the one, and the page is told it is away.
    (packs / "Lamp.glb").unlink()
    packs.rmdir()
    away = c.get("/api/library").json()
    assert (away["root"], away["there"], away["models"]) == (str(packs.resolve()), False, [])
    assert sorted(away["lost"]) == ["Lamp", "bench"]

    # Nothing named: the usual place again, and what was added from it is found again.
    back = c.put("/api/library/folder", json={"folder": ""}).json()
    assert (back["root"], back["named"], back["lost"]) == (usual["root"], False, ["Lamp"])
    assert next(m for m in back["models"] if m["name"] == "bench")["kind"] == kid
    # Naming the usual place by its path is the same as naming nothing.
    assert c.put("/api/library/folder", json={"folder": usual["root"]}).json()["named"] is False


def test_a_pack_is_known_by_what_its_models_say_wherever_it_is_unpacked(home):
    db, data = home
    plain = library.root(data) / "park"  # one set of a pack, unpacked without the pack's own folder
    plain.mkdir()
    treat = gltf((-1, 0, -0.5), (1, 1.4, 0.5))
    treat["images"] = [{"uri": "tiny_treats_texture_1.png"}]
    treat["materials"] = [{"name": "tiny_treats_1"}]
    (plain / "bench.gltf").write_text(json.dumps(treat), encoding="utf-8")
    kay = gltf((-1, 0, -0.5), (1, 1, 0.5))
    kay["images"] = [{"uri": "furniturebits_texture.png"}]
    (plain / "desk.gltf").write_text(json.dumps(kay), encoding="utf-8")
    (plain / "crate.gltf").write_text(json.dumps(gltf((-1, 0, -0.5), (1, 1, 0.5))), encoding="utf-8")
    rows = {r["path"]: r for r in library.scan(data)}
    assert [rows[f"park/{n}.gltf"]["scale"] for n in ("bench", "desk", "crate")] == [0.72, 0.72, 1.0]
    # What was kept by an older way of measuring is measured again.
    index = data / library.INDEX
    kept = json.loads(index.read_text(encoding="utf-8"))
    kept["v"] = 1
    kept["files"]["park/bench.gltf"]["row"]["scale"] = 1.0
    index.write_text(json.dumps(kept), encoding="utf-8")
    assert {r["path"]: r for r in library.scan(data)}["park/bench.gltf"]["scale"] == 0.72


def test_a_folder_with_too_much_in_it_is_not_looked_through_to_the_end(home, monkeypatch):
    db, data = home
    monkeypatch.setattr(library, "MODELS_AT_MOST", 3)
    rows, more = library.survey(data)
    assert len(rows) <= 3 and more is True
    monkeypatch.setattr(library, "MODELS_AT_MOST", 20_000)
    monkeypatch.setattr(library, "LOOK_AT_MOST", 2)
    assert library.survey(data)[1] is True
    monkeypatch.setattr(library, "LOOK_AT_MOST", 200_000)
    rows, more = library.survey(data)
    assert len(rows) == 5 and more is False


def test_the_page_and_the_camera_know_the_library(home):
    from pathlib import Path

    import nookling
    from nookling import photos

    web = Path(nookling.__file__).parent / "web"
    assert "/api/library/files/" in photos.READS
    page, view = (web / "models.js").read_text(encoding="utf-8"), (web / "house3d.js").read_text(encoding="utf-8")
    assert "/api/library/add" in page and "models.tab.library" in page and 'kit: "lib"' in page
    assert "/api/library/folder" in page and "library.move" in page
    assert "libraryUrl" in view and 'kind.model.kit === "lib"' in view

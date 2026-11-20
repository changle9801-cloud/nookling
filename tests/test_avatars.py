import io
import struct

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from nookling import avatars
from nookling.app import create_app
from nookling.db import Database


def glb(*, skeleton=True, image_px=0, clips=(), extra=None) -> bytes:
    """A small .glb: a mesh, maybe a skeleton (Hips and a spine), maybe a texture, maybe animations."""
    binary = bytearray()
    views, accessors = [], []

    def add(data: bytes, **accessor) -> int:
        binary.extend(b"\0" * (-len(binary) % 4))
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
        binary.extend(data)
        if accessor:
            accessors.append({"bufferView": len(views) - 1, **accessor})
            return len(accessors) - 1
        return len(views) - 1

    position = add(
        struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0),
        componentType=5126,
        count=3,
        type="VEC3",
        min=[0, 0, 0],
        max=[1, 1, 0],
    )
    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0, 1]}],
        "nodes": [
            {"name": "body", "mesh": 0},
            {"name": "mixamorig:Hips" if skeleton else "root", "children": [2], "translation": [0, 1, 0]},
            {"name": "mixamorig:Spine", "translation": [0, 0.2, 0]},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": position}}]}],
    }
    if skeleton:
        gltf["skins"] = [{"joints": [1, 2]}]
        gltf["nodes"][0]["skin"] = 0
    if image_px:
        png = io.BytesIO()
        Image.new("RGB", (image_px, image_px // 2), "#d9822b").save(png, "PNG")
        gltf["images"] = [{"bufferView": add(png.getvalue()), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0}]
    if clips:
        times = add(struct.pack("<2f", 0, 1), componentType=5126, count=2, type="SCALAR", min=[0], max=[1])
        turns = add(struct.pack("<8f", 0, 0, 0, 1, 0, 0.7, 0, 0.7), componentType=5126, count=2, type="VEC4")
        moves = add(struct.pack("<6f", 0, 1, 0, 0, 1.1, 0), componentType=5126, count=2, type="VEC3")
        gltf["animations"] = [
            {
                "name": name,
                "samplers": [
                    {"input": times, "output": turns},
                    {"input": times, "output": moves},
                    {"input": times, "output": moves},
                ],
                "channels": [
                    {"sampler": 0, "target": {"node": 2, "path": "rotation"}},
                    {"sampler": 1, "target": {"node": 1, "path": "translation"}},  # the hips: kept
                    {"sampler": 2, "target": {"node": 2, "path": "translation"}},
                ],
            }  # the spine: dropped
            for name in clips
        ]
    gltf["accessors"], gltf["bufferViews"] = accessors, views
    gltf["buffers"] = [{"byteLength": len(binary)}]
    gltf.update(extra or {})
    return avatars.write_glb(gltf, bytes(binary))


def test_a_model_is_checked_and_its_textures_shrunk():
    out = avatars.prepare_avatar(glb(image_px=2048))
    gltf, binary = avatars.read_glb(out)
    picture = Image.open(io.BytesIO(avatars.view_bytes(gltf, binary, gltf["images"][0]["bufferView"])))
    assert picture.size == (1024, 512)
    assert avatars.view_bytes(gltf, binary, gltf["accessors"][0]["bufferView"])[:12] == struct.pack("<3f", 0, 0, 0)
    small = glb(image_px=256)
    gltf, binary = avatars.read_glb(avatars.prepare_avatar(small))
    assert Image.open(io.BytesIO(avatars.view_bytes(gltf, binary, gltf["images"][0]["bufferView"]))).size == (256, 128)
    with pytest.raises(avatars.BadModel, match="骨骼"):
        avatars.prepare_avatar(glb(skeleton=False))
    with pytest.raises(avatars.BadModel, match="不是 .glb"):
        avatars.prepare_avatar(b"PK\x03\x04 a zip file")
    with pytest.raises(avatars.BadModel, match="压缩"):
        avatars.prepare_avatar(glb(extra={"extensionsRequired": ["KHR_draco_mesh_compression"]}))


def test_the_actions_keep_only_the_skeleton_and_how_it_turns():
    out, names = avatars.prepare_actions(glb(image_px=512, clips=("idle", "walk", "sit", "wave")))
    gltf, binary = avatars.read_glb(out)
    assert names == ["idle", "walk", "sit", "wave"]
    assert not {"meshes", "skins", "images", "textures"} & set(gltf)
    assert all("mesh" not in n and "skin" not in n for n in gltf["nodes"])
    for a in gltf["animations"]:
        assert [(c["target"]["node"], c["target"]["path"]) for c in a["channels"]] == [
            (2, "rotation"),
            (1, "translation"),
        ]
    assert len(gltf["accessors"]) == 3 and len(binary) < 100  # times, turns, the hips' path: no picture, no body
    assert avatars.prepare_actions(glb(clips=("attack",)))[1] == ["attack"]  # one is enough
    with pytest.raises(avatars.BadModel, match="没有动作"):
        avatars.prepare_actions(glb())


def test_the_actions_library_adds_up_newest_first(tmp_path):
    old = avatars.actions_path(tmp_path)  # the one file from before the library
    avatars.keep(old, avatars.prepare_actions(glb(clips=("idle", "walk", "sit", "wave")))[0])
    view = avatars.library_view(tmp_path)
    assert [b["name"] for b in view["batches"]] == ["原来的动作文件"] and not old.exists()
    assert view["missing"] == [] and view["version"]
    seen = avatars.look(tmp_path, glb(clips=("wave", "attack")))
    assert (seen["clips"], seen["replaces"]) == (["wave", "attack"], ["wave"])
    assert avatars.look(tmp_path, glb())["clips"] == []  # a model without actions
    avatars.add_batch(tmp_path, glb(image_px=512, clips=("wave", "attack")), "挥手")
    view = avatars.library_view(tmp_path)
    first, second = view["batches"]
    assert first["replaced"] == ["wave"] and second["replaced"] == [] and second["clips"] == ["wave", "attack"]
    assert avatars.current_clips(avatars.library(tmp_path))["wave"] == second["id"]
    gltf, _ = avatars.read_glb((avatars.library_dir(tmp_path) / second["file"]).read_bytes())
    assert "meshes" not in gltf and "images" not in gltf  # its body and picture left behind
    avatars.remove_batch(tmp_path, first["id"])
    view = avatars.library_view(tmp_path)
    assert view["missing"] == ["站着", "走路", "坐着"] and not (avatars.library_dir(tmp_path) / first["file"]).exists()
    with pytest.raises(avatars.BadModel):
        avatars.remove_batch(tmp_path, first["id"])


@pytest.fixture
def client(tmp_path):
    db = Database.open(tmp_path)
    c = TestClient(create_app(db, "123456"), client=("127.0.0.1", 50000))
    c.post("/api/setup", json={"name": "小林", "password": "a long password"})
    yield c
    db.close()


def test_the_page_uploads_her_model_and_the_familys_actions(client, tmp_path):
    mid = client.post("/api/members", json={"name": "大阪"}).json()["id"]
    house = client.get("/api/house").json()
    assert house["actions"] is None and house["people"][0]["avatar"] is None
    assert house["where"][mid]["room"] == f"bed-{mid}"  # in her room from the start
    bad = client.put(f"/api/members/{mid}/avatar", content=glb(skeleton=False))
    assert bad.status_code == 400 and "骨骼" in bad.json()["detail"]
    ok = client.put(f"/api/members/{mid}/avatar", content=glb(image_px=2048))
    assert ok.status_code == 200 and ok.json()["avatar"]
    assert [f["members"] for f in client.get("/api/figures").json()["figures"]] == [[mid]]
    got = client.get(f"/api/members/{mid}/avatar")
    assert got.status_code == 200 and got.content[:4] == b"glTF"
    added = client.post("/api/actions", params={"name": "动作"}, content=glb(clips=("idle", "walk", "sit")))
    batch = added.json()["batches"][0]
    assert batch["clips"] == ["idle", "walk", "sit"] and added.json()["missing"] == []
    house = client.get("/api/house").json()
    assert house["actions"] == added.json()["version"] and house["people"][0]["avatar"] == ok.json()["avatar"]
    assert client.get(f"/api/actions/files/{batch['file']}").content[:4] == b"glTF"
    assert client.get("/api/actions/files/..%2Fnookling.db").status_code == 404
    assert client.post("/api/actions", content=glb()).status_code == 400  # no actions in it
    seen = client.post("/api/actions/look", content=glb(clips=("sit", "attack"))).json()
    assert seen == {"clips": ["sit", "attack"], "replaces": ["sit"], "used_in": {"sit": ["坐着"], "attack": []}}
    with_actions = client.put(f"/api/members/{mid}/avatar", params={"actions": True}, content=glb(clips=("wave",)))
    assert with_actions.status_code == 200
    batches = client.get("/api/actions").json()["batches"]
    assert [b["name"] for b in batches] == ["动作", "大阪的模型带的动作"]
    assert client.delete(f"/api/actions/{batches[1]['id']}").json()["batches"] == [batches[0] | {"replaced": []}]
    assert client.delete("/api/actions/nothing").status_code == 404
    client.delete(f"/api/members/{mid}/avatar")
    assert client.get(f"/api/members/{mid}/avatar").status_code == 404
    client.put(f"/api/members/{mid}/avatar", content=glb())
    client.delete(f"/api/members/{mid}")
    assert all(not f["members"] for f in client.get("/api/figures").json()["figures"])  # she left; it stays


def test_the_family_comes_to_the_living_room_and_goes_back(client):
    ids = [
        client.post("/api/members", json={"name": n}).json()["id"] for n in ("大阪", "小林二", "阿紫", "小蓝", "豆豆")
    ]
    client.put(f"/api/members/{ids[4]}", json={"name": "豆豆", "at_home": False})
    house = client.post("/api/house/gather", json={}).json()
    where = house["where"]
    assert where[ids[4]]["pose"] == "out"  # away: she stays out of it
    seated = [where[m] for m in ids[:4]]
    assert all(w["room"] == "living" for w in seated)
    pieces = {p["id"]: p["type"] for p in house["pieces"]}
    assert sorted(pieces[w["piece"]] for w in seated if w["piece"]) == [
        "base/armchair",
        "base/computer",
        "base/sofa",
        "base/sofa",
    ]  # the four seats of the living room
    assert len({(w["piece"], w["use"]) for w in seated}) == 4  # one each
    house = client.post("/api/house/home").json()
    assert all(house["where"][m]["room"] == f"bed-{m}" for m in ids[:4])


def test_pages_are_never_half_old_and_models_by_version_are_kept(client):
    assert client.get("/static/house3d.js").headers["cache-control"] == "no-cache"
    assert client.get("/").headers["cache-control"] == "no-cache"
    mid = client.post("/api/members", json={"name": "大阪"}).json()["id"]
    v = client.put(f"/api/members/{mid}/avatar", content=glb()).json()["avatar"]
    assert "immutable" in client.get(f"/api/members/{mid}/avatar?v={v}").headers["cache-control"]


def test_each_use_plays_what_its_name_finds_or_what_the_owner_chose(tmp_path):
    clips = ("idle", "walk", "sit", "sitting", "make_a_call_01", "greet_01", "laugh_02", "agree", "attack")
    avatars.add_batch(tmp_path, glb(clips=clips), "动作")
    view = avatars.library_view(tmp_path)
    uses = {u["id"]: u["clips"] for u in view["uses"]}
    assert uses["sit"] == ["sit"] and uses["call"] == ["make_a_call_01"]  # a name with a number goes too
    assert uses["talk"] == ["greet_01", "agree", "laugh_02"] and uses["play"] == []
    assert view["used_in"]["attack"] == [] and view["used_in"]["sit"] == ["坐着"]
    assert avatars.look(tmp_path, glb(clips=("attack", "wait")))["used_in"] == {"attack": [], "wait": ["发呆"]}
    before = avatars.library_version(tmp_path)
    avatars.set_use(tmp_path, "sit", ["sitting"])  # her file calls it sitting
    avatars.set_use(tmp_path, "talk", ["greet_01", "agree"])  # laugh_02 looked wrong
    avatars.set_use(tmp_path, "play", ["attack"])
    view = avatars.library_view(tmp_path)
    uses = {u["id"]: u for u in view["uses"]}
    assert uses["sit"]["clips"] == ["sitting"] and uses["sit"]["chosen"] and uses["sit"]["auto"] == ["sit"]
    assert uses["talk"]["clips"] == ["greet_01", "agree"] and view["used_in"]["laugh_02"] == []
    assert view["used_in"]["attack"] == ["玩"] and avatars.library_version(tmp_path) != before  # pages reload
    for use, given in (("sit", []), ("sit", ["sit", "sitting"]), ("talk", ["nothing"]), ("dance", ["idle"])):
        with pytest.raises(avatars.BadModel):
            avatars.set_use(tmp_path, use, given)
    avatars.set_use(tmp_path, "sit", None)  # back to its name
    assert {u["id"]: u["clips"] for u in avatars.library_view(tmp_path)["uses"]}["sit"] == ["sit"]
    batch = avatars.library_view(tmp_path)["batches"][0]["id"]
    avatars.add_batch(tmp_path, glb(clips=("idle", "walk", "sit")), "又一批")
    avatars.remove_batch(tmp_path, batch)  # greet_01 and agree went with it: talk has nothing, which is allowed
    uses = {u["id"]: u["clips"] for u in avatars.library_view(tmp_path)["uses"]}
    assert uses["talk"] == [] and uses["sit"] == ["sit"]


def test_the_page_changes_what_a_use_plays(client):
    client.post("/api/actions", content=glb(clips=("idle", "walk", "sit", "sitting")))
    view = client.put("/api/actions/uses", json={"use": "sit", "clips": ["sitting"]}).json()
    assert next(u for u in view["uses"] if u["id"] == "sit")["clips"] == ["sitting"]
    assert client.put("/api/actions/uses", json={"use": "sit", "clips": []}).status_code == 400
    view = client.put("/api/actions/uses", json={"use": "sit", "clips": None}).json()
    assert next(u for u in view["uses"] if u["id"] == "sit")["clips"] == ["sit"]


def test_an_action_can_be_given_to_some_of_the_family(client):
    a = client.post("/api/members", json={"name": "大阪"}).json()["id"]
    b = client.post("/api/members", json={"name": "千代"}).json()["id"]
    first = client.post("/api/actions", content=glb(clips=("idle", "walk", "sit", "wave"))).json()
    assert first["who"] == {}  # everyone's, until the owner says otherwise
    view = client.put("/api/actions/who", json={"clip": "wave", "members": [a]}).json()
    assert view["who"] == {"wave": [a]} and view["version"] != first["version"]  # the house loads them again
    assert client.put("/api/actions/who", json={"clip": "wave", "members": []}).json()["who"] == {"wave": []}
    assert client.put("/api/actions/who", json={"clip": "wave", "members": ["nobody"]}).status_code == 400
    assert client.put("/api/actions/who", json={"clip": "dance", "members": [b]}).status_code == 400
    assert client.put("/api/actions/who", json={"clip": "wave", "members": None}).json()["who"] == {}
    client.put("/api/actions/who", json={"clip": "wave", "members": [b]})
    client.delete(f"/api/actions/{first['batches'][0]['id']}")  # the action went with its batch
    client.post("/api/actions", content=glb(clips=("idle", "walk", "sit")))
    assert client.get("/api/actions").json()["who"] == {}

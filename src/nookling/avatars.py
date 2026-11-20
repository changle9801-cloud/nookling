"""How family members look in the house: each one's own rigged model, and the actions they all share.

    <data_dir>/avatars/<member id>.glb   her model: a .glb with a Mixamo skeleton (Tripo makes these)
    <data_dir>/actions/<id>.glb          the actions everyone shares, one file per batch uploaded (actions.md, 2):
                                         on the same skeleton, no body; library.json lists the batches

Both are checked before they are kept. A model's textures are shrunk to 1024 px, which is plenty for a
figure 1.45 m tall in a house seen from above; an actions batch keeps only the skeleton and the clips, so a
model made with all its actions shrinks from megabytes of body and textures to the motions alone. Batches add up:
a clip in a newer batch takes the place of one with its name in an older one. Neither
goes into the repository: what a model generator made is the owner's to share or not (n1-house.md, 5 and 6).
"""

from __future__ import annotations

import io
import json
import os
import re
import struct
import time
import uuid
from pathlib import Path

from PIL import Image

MAX_BYTES = 40 * 1024 * 1024
TEXTURE = 1024  # px, the longest side
# What the house plays actions for (actions.md, 3): id -> name, when, one action or several (picked at random),
# whether models need it, and the action names it takes by itself (a name, or that name with a number: sit_01).
USES = {
    "idle": {"name": "站着", "when": "没事站着", "many": False, "required": True, "names": ["idle"]},
    "walk": {"name": "走路", "when": "走动", "many": False, "required": True, "names": ["walk"]},
    "sit": {"name": "坐着", "when": "坐下；躺床也用它，往后倒", "many": False, "required": True, "names": ["sit"]},
    "run": {"name": "跑", "when": "急着走：下雨往屋里跑", "many": False, "required": False, "names": ["run"]},
    "play": {"name": "玩", "when": "在电脑、电视前玩", "many": False, "required": False, "names": ["play_video_game"]},
    "call": {"name": "打电话", "when": "坐着打电话", "many": False, "required": False, "names": ["make_a_call"]},
    "use": {"name": "站着用东西", "when": "在冰箱、柜子前", "many": False, "required": False,
            "names": ["standing_relax"]},
    # With the cat in the garden (lively.md, 74): down on her heels by it, and what she does to it from there.
    "crouch": {"name": "蹲着", "when": "蹲在猫旁边看它", "many": False, "required": False, "names": ["crouch_idle"]},
    "pet": {"name": "摸猫", "when": "蹲着伸手摸它", "many": False, "required": False, "names": ["crouch_pet"]},
    "feed": {"name": "喂猫", "when": "蹲下把吃的放到地上，做一遍", "many": False, "required": False,
             "names": ["crouch_feed"]},
    "tease": {"name": "逗猫", "when": "蹲着逗它玩", "many": False, "required": False, "names": ["crouch_play"]},
    "beckon": {"name": "招手", "when": "站着招手叫它过来，做一遍", "many": False, "required": False,
               "names": ["beckon"]},
    "crouch_down": {"name": "蹲下", "when": "从站着到蹲着，做一遍", "many": False, "required": False,
                    "names": ["crouch_down"]},
    "crouch_up": {"name": "起身", "when": "从蹲着到站着，做一遍", "many": False, "required": False,
                  "names": ["crouch_up"]},
    "talk": {"name": "说话", "when": "说话时随机挑一个", "many": True, "required": False,
             "names": ["greet_01", "laugh_01", "agree", "greet_02", "laugh_02"]},
    "idle_extra": {"name": "发呆", "when": "站久了偶尔做一个", "many": True, "required": False,
                   "names": ["look_around", "standing_relax", "wait"]},
}  # fmt: skip
NEEDED_ACTIONS = tuple(u for u, d in USES.items() if d["required"])  # without these, models stay simple figures
BATCH_FILE = re.compile(r"^[0-9a-f]{10}\.glb$")
JSON_CHUNK, BIN_CHUNK = 0x4E4F534A, 0x004E4942


class BadModel(ValueError):
    pass


# ---- reading and writing .glb ----


def read_glb(data: bytes) -> tuple[dict, bytes]:
    if len(data) > MAX_BYTES:
        raise BadModel(f"文件太大了（最多 {MAX_BYTES // 1024 // 1024} MB）")
    if len(data) < 20 or data[:4] != b"glTF":
        raise BadModel("这不是 .glb 文件")
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2 or length > len(data):
        raise BadModel("只认 glTF 2.0 的 .glb")
    gltf, binary, at = None, b"", 12
    while at + 8 <= length:
        size, kind = struct.unpack_from("<II", data, at)
        chunk = data[at + 8 : at + 8 + size]
        if kind == JSON_CHUNK:
            try:
                gltf = json.loads(chunk)
            except ValueError:
                raise BadModel("文件坏了，读不出来") from None
        elif kind == BIN_CHUNK:
            binary = chunk
        at += 8 + size
    if not isinstance(gltf, dict):
        raise BadModel("文件坏了，读不出来")
    if gltf.get("extensionsRequired"):
        raise BadModel(f"用了压缩（{', '.join(gltf['extensionsRequired'])}），导出时请关掉压缩")
    if any("uri" in b for b in gltf.get("buffers", [])) or any("uri" in i for i in gltf.get("images", [])):
        raise BadModel("贴图要打包在 .glb 里面，不能是单独的文件")
    return gltf, binary


def write_glb(gltf: dict, binary: bytes) -> bytes:
    body = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode()
    body += b" " * (-len(body) % 4)
    binary += b"\0" * (-len(binary) % 4)
    chunks = struct.pack("<II", len(body), JSON_CHUNK) + body
    if binary:
        chunks += struct.pack("<II", len(binary), BIN_CHUNK) + binary
    return b"glTF" + struct.pack("<II", 2, 12 + len(chunks)) + chunks


def view_bytes(gltf: dict, binary: bytes, index: int) -> bytes:
    view = gltf["bufferViews"][index]
    start = view.get("byteOffset", 0)
    return binary[start : start + view["byteLength"]]


def rebuild(gltf: dict, binary: bytes, keep: dict[int, bytes | None]) -> tuple[dict, bytes]:
    """A buffer holding only the views in ``keep`` (old index -> new bytes, or None for unchanged), in order;
    accessors and images are pointed at the views' new places."""
    out, views, moved = bytearray(), [], {}
    for old in sorted(keep):
        data = keep[old] if keep[old] is not None else view_bytes(gltf, binary, old)
        out += b"\0" * (-len(out) % 4)
        view = {k: v for k, v in gltf["bufferViews"][old].items() if k not in ("byteOffset", "byteLength")}
        view.update(buffer=0, byteOffset=len(out), byteLength=len(data))
        moved[old] = len(views)
        views.append(view)
        out += data
    for item in [*gltf.get("accessors", []), *gltf.get("images", [])]:
        if "bufferView" in item:
            item["bufferView"] = moved[item["bufferView"]]
    gltf["bufferViews"] = views
    gltf["buffers"] = [{"byteLength": len(out)}] if out else []
    return gltf, bytes(out)


def _is_hips(node: dict) -> bool:
    return str(node.get("name", "")).replace(":", "").endswith("Hips")


def _hips(gltf: dict) -> bool:
    return any(_is_hips(n) for n in gltf.get("nodes", []))


# ---- a member's model ----


def shrink(data: bytes, ext: str) -> bytes:
    """An image no bigger than TEXTURE px either way, in its own format."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:  # noqa: BLE001 - Pillow raises many kinds; any of them means "not an image we can read"
        raise BadModel("有一张贴图读不出来") from None
    if max(img.size) <= TEXTURE:
        return data
    img.thumbnail((TEXTURE, TEXTURE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    if ext == "image/png":
        img.save(out, "PNG", optimize=True)
    else:
        img.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()


def prepare_avatar(data: bytes) -> bytes:
    """A member's model, checked and with its textures shrunk."""
    gltf, binary = read_glb(data)
    if not gltf.get("meshes"):
        raise BadModel("里面没有模型")
    if not gltf.get("skins") or not _hips(gltf):
        raise BadModel("模型要绑好骨骼（Mixamo 那一套，带 Hips），才能走路和坐下")
    keep: dict[int, bytes | None] = {i: None for i in range(len(gltf.get("bufferViews", [])))}
    for image in gltf.get("images", []):
        if "bufferView" in image:
            keep[image["bufferView"]] = shrink(view_bytes(gltf, binary, image["bufferView"]), image.get("mimeType", ""))
    return write_glb(*rebuild(gltf, binary, keep))


def prepare_model(data: bytes) -> bytes:
    """A piece of furniture's model (models.md, 2): checked and with its textures shrunk; no skeleton needed."""
    gltf, binary = read_glb(data)
    if not gltf.get("meshes"):
        raise BadModel("里面没有模型")
    keep: dict[int, bytes | None] = {i: None for i in range(len(gltf.get("bufferViews", [])))}
    for image in gltf.get("images", []):
        if "bufferView" in image:
            keep[image["bufferView"]] = shrink(view_bytes(gltf, binary, image["bufferView"]), image.get("mimeType", ""))
    return write_glb(*rebuild(gltf, binary, keep))


# ---- the actions everyone shares ----


def clip_names(data: bytes) -> list[str]:
    """The actions in a .glb (none: a model without actions)."""
    gltf, _ = read_glb(data)
    return [str(a.get("name", "")) for a in gltf.get("animations", [])]


def prepare_actions(data: bytes) -> tuple[bytes, list[str]]:
    """The skeleton and the clips of a model made with actions, without its body. Returns it and the clip names.
    One action is enough: what the family needs may come in several batches."""
    gltf, binary = read_glb(data)
    names = [str(a.get("name", "")) for a in gltf.get("animations", [])]
    if not names:
        raise BadModel("这个文件里没有动作")
    if len(set(names)) != len(names):
        raise BadModel("文件里有重名的动作")
    if not _hips(gltf):
        raise BadModel("动作要是 Mixamo 那一套骨骼的（带 Hips）")
    # Only each bone's turning and the hips' path are used (the page scales the path to each member's legs);
    # moving or scaling other bones would force one body's proportions on another.
    nodes = gltf.get("nodes", [])
    for a in gltf["animations"]:
        channels = [
            c
            for c in a["channels"]
            if c["target"].get("path") == "rotation"
            or (c["target"].get("path") == "translation" and _is_hips(nodes[c["target"]["node"]]))
        ]
        samplers = sorted({c["sampler"] for c in channels})
        a["samplers"] = [a["samplers"][i] for i in samplers]
        for c in channels:
            c["sampler"] = samplers.index(c["sampler"])
        a["channels"] = channels
    used = sorted({s[k] for a in gltf["animations"] for s in a["samplers"] for k in ("input", "output")})
    renumber = {old: new for new, old in enumerate(used)}
    gltf["accessors"] = [gltf["accessors"][i] for i in used]
    for a in gltf["animations"]:
        for s in a["samplers"]:
            s["input"], s["output"] = renumber[s["input"]], renumber[s["output"]]
    for key in ("meshes", "skins", "materials", "textures", "images", "samplers"):
        gltf.pop(key, None)
    for node in gltf.get("nodes", []):
        node.pop("mesh", None)
        node.pop("skin", None)
    gltf.pop("extensionsUsed", None)
    views = {a["bufferView"]: None for a in gltf["accessors"] if "bufferView" in a}
    return write_glb(*rebuild(gltf, binary, views)), names


# ---- where they are kept ----


def avatar_path(data_dir: Path, member_id: str) -> Path:
    return data_dir / "avatars" / f"{member_id}.glb"


def actions_path(data_dir: Path) -> Path:
    """Where the one actions file was kept before the library (actions.md, 2): it becomes the first batch."""
    return data_dir / "actions.glb"


# ---- the actions library (actions.md, 2) ----


def library_dir(data_dir: Path) -> Path:
    return data_dir / "actions"


def _index(data_dir: Path) -> Path:
    return library_dir(data_dir) / "library.json"


def library(data_dir: Path) -> dict:
    """{"batches": [{"id", "file", "name", "clips", "added"}]}, oldest first. The old single file comes in first."""
    path = _index(data_dir)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    lib = {"batches": []}
    old = actions_path(data_dir)
    if old.is_file():
        try:
            names = clip_names(old.read_bytes())
        except BadModel:
            names = []
        if names:
            lib = _added(data_dir, lib, old.read_bytes(), names, "原来的动作文件")
            old.unlink()
    return lib


def _save_library(data_dir: Path, lib: dict) -> None:
    keep(_index(data_dir), json.dumps(lib, ensure_ascii=False, indent=1).encode("utf-8"))


def _added(data_dir: Path, lib: dict, data: bytes, names: list[str], name: str) -> dict:
    bid = uuid.uuid4().hex[:10]
    keep(library_dir(data_dir) / f"{bid}.glb", data)
    lib["batches"].append({"id": bid, "file": f"{bid}.glb", "name": name[:60], "clips": names, "added": time.time()})
    _save_library(data_dir, lib)
    return lib


def add_batch(data_dir: Path, data: bytes, name: str) -> dict:
    """Add the actions in a .glb (its body left behind) as a new batch."""
    prepared, names = prepare_actions(data)
    return _added(data_dir, library(data_dir), prepared, names, name or "动作")


def remove_batch(data_dir: Path, bid: str) -> dict:
    lib = library(data_dir)
    batch = next((b for b in lib["batches"] if b["id"] == bid), None)
    if batch is None:
        raise BadModel("没有这一批动作")
    lib["batches"].remove(batch)
    _save_library(data_dir, lib)
    forget(library_dir(data_dir) / batch["file"])
    return lib


def current_clips(lib: dict) -> dict[str, str]:
    """Each action's name -> the batch its clip comes from: the newest one that has it."""
    return {name: b["id"] for b in lib["batches"] for name in b["clips"]}


def library_version(data_dir: Path) -> str | None:
    """Changes whenever the library or what each use plays does (the page loads them again); None while empty."""
    lib = library(data_dir)
    if not lib["batches"]:
        return None
    chosen = json.dumps([lib.get("uses") or {}, lib.get("who") or {}], sort_keys=True, ensure_ascii=False)
    return "-".join(b["id"] for b in lib["batches"]) + "-" + uuid.uuid5(uuid.NAMESPACE_URL, chosen).hex[:6]


# ---- what each use plays (actions.md, 3 to 5) ----


def _matches(use: str, name: str) -> bool:
    """Whether an action of this name goes to the use by itself: one of its names, or one with a number added."""
    return any(name == n or re.fullmatch(re.escape(n) + r"_\d+", name) for n in USES[use]["names"])


def auto_uses(names) -> dict[str, list[str]]:
    """Each use with the actions that go to it by name: in the order of its names, the exact one first."""
    out = {}
    for use, d in USES.items():
        found = sorted(
            (n for n in names if _matches(use, n)),
            key=lambda n: (next(i for i, base in enumerate(d["names"]) if n == base or n.startswith(base + "_")), n),
        )
        out[use] = found if d["many"] else found[:1]
    return out


def resolved_uses(lib: dict) -> dict[str, list[str]]:
    """What each use plays now: the owner's choice where they made one (less any action gone with its batch),
    else by name. A needed use left with nothing goes back to what its name finds."""
    names = set(current_clips(lib))
    auto = auto_uses(names)
    out = {}
    for use, d in USES.items():
        chosen = (lib.get("uses") or {}).get(use)
        clips = auto[use] if chosen is None else [n for n in chosen if n in names]
        out[use] = clips if clips or not d["required"] else auto[use]
    return out


def set_use(data_dir: Path, use: str, clips: list[str] | None) -> dict:
    """The owner says what a use plays (``None``: back to what its name finds). One action for a use that takes
    one; a needed use keeps at least one."""
    if use not in USES:
        raise BadModel("没有这个用途")
    lib = library(data_dir)
    choices = lib.setdefault("uses", {})
    if clips is None:
        choices.pop(use, None)
    else:
        clips = list(dict.fromkeys(str(c) for c in clips))
        names = current_clips(lib)
        if any(c not in names for c in clips):
            raise BadModel("动作库里没有这个动作")
        if not USES[use]["many"] and len(clips) > 1:
            raise BadModel(f"「{USES[use]['name']}」只放一个动作")
        if USES[use]["required"] and not clips:
            raise BadModel(f"「{USES[use]['name']}」至少要留一个动作")
        choices[use] = clips
    _save_library(data_dir, lib)
    return lib


# ---- who does each action (2026-11-10) ----
# An action is everyone's unless the owner gives it to some of the family: library.json's "who", action name ->
# member ids. Each member's page leaves out of her uses the actions given to others (people.js, Figure.load);
# standing, walking and sitting left with none for her keep them all, so no one is ever left frozen.


def set_who(data_dir: Path, clip: str, members: list[str] | None) -> dict:
    """Who does one action: ``members`` (any number, none too), or ``None`` for everyone again."""
    lib = library(data_dir)
    if clip not in current_clips(lib):
        raise BadModel("动作库里没有这个动作")
    who = lib.setdefault("who", {})
    if members is None:
        who.pop(clip, None)
    else:
        who[clip] = list(dict.fromkeys(str(m) for m in members))
    _save_library(data_dir, lib)
    return lib


def who_does(lib: dict) -> dict[str, list[str]]:
    """The actions given to some of the family, each with who; an action not here is everyone's."""
    names = current_clips(lib)
    return {c: ids for c, ids in (lib.get("who") or {}).items() if c in names}


def used_in(uses: dict[str, list[str]], names) -> dict[str, list[str]]:
    """Each action -> the uses it plays in (none: it is not used)."""
    return {n: [USES[u]["name"] for u, clips in uses.items() if n in clips] for n in names}


def library_view(data_dir: Path) -> dict:
    lib = library(data_dir)
    current = current_clips(lib)
    uses = resolved_uses(lib)
    auto = auto_uses(current)
    chosen = lib.get("uses") or {}
    return {
        "version": library_version(data_dir),
        "needed": list(NEEDED_ACTIONS),
        "missing": [USES[u]["name"] for u in NEEDED_ACTIONS if not uses[u]],
        "uses": [{"id": u, **d, "clips": uses[u], "auto": auto[u], "chosen": u in chosen} for u, d in USES.items()],
        "used_in": used_in(uses, sorted(current)),
        "who": who_does(lib),
        "batches": [{**b, "replaced": [n for n in b["clips"] if current[n] != b["id"]]} for b in lib["batches"]],
    }


def look(data_dir: Path, data: bytes) -> dict:
    """What a file would bring before it is added: its actions, which would take the place of ones there, and
    the uses each would play in once it is in."""
    names = clip_names(data)
    lib = library(data_dir)
    current = current_clips(lib)
    after = {**lib, "batches": [*lib["batches"], {"id": "new", "clips": names}]}
    return {
        "clips": names,
        "replaces": [n for n in names if n in current],
        "used_in": used_in(resolved_uses(after), names),
    }


def version(path: Path) -> str | None:
    """Changes whenever the file does: the page asks for ?v=<this>, so a new upload is never an old one cached."""
    try:
        return str(path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None


def keep(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".part")
    temp.write_bytes(data)
    os.replace(temp, path)


def forget(path: Path) -> None:
    path.unlink(missing_ok=True)

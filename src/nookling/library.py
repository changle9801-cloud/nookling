"""模型库 (lively.md, 36): a folder of models the home looks through, so the owner unpacks a pack and it is there.

    <the models folder>/<any folders>/<name>.glb | .gltf (+ its .bin and textures beside it)

The folder is ``<data_dir>/models`` until the owner names another on the page (``choose``): a home on another
machine keeps its packs where that owner has room for them, and nothing about the place is written in the code.

Until now a model came in one at a time (a .glb picked on the page), or was written into the catalogue by hand:
with a thousand models in three packs the owner had brought in none. Now whatever is unpacked under ``models/``
is found: where it is, how big it is (its meshes' own bounds, through its nodes' transforms), whether it has a
skeleton (a figure, not furniture). Nothing in a pack is run; a file that cannot be read is passed over.

Found is not yet furniture: a thousand kinds would bury the shelf. The owner adds one model, or a whole folder,
with one press (``as_kind``): it is named after its file, given the scale of its pack and a likely category,
all of which can be changed afterwards like any kind of the owner's own. It is drawn from where it lies; nothing
is copied. Packs keep their licences by staying here, outside the repository.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
from pathlib import Path

from .db import Database

FOLDER = "models"
KEY = "models_folder"  # in the home's own settings: the folder the owner named, when it is not the usual one
INDEX = "models-index.json"  # in the data folder: what was measured, by path, size and time
PATH_MAX = 400
# A folder named by hand may be far bigger than a few packs (a whole drive of other things): looking stops here.
LOOK_AT_MOST = 200_000  # files and folders passed
MODELS_AT_MOST = 20_000
MODELS = (".glb", ".gltf")
SERVED = (*MODELS, ".bin", ".png", ".jpg", ".jpeg", ".webp")  # what a model is made of; nothing else leaves
MAX_JSON = 32 * 1024 * 1024
KAYKIT_SCALE = 0.72  # metres to a unit in the KayKit family; any other pack is taken to be in metres
KAYKIT_FAMILY = ("kaykit", "tiny_treats", "tiny treats", "tinytreats", "furniturebits")
MEASURED = 2  # how a model is measured; what was kept under another number is measured again
ADD_AT_ONCE = 400  # models made into furniture by one press, at most
NAME_MAX = 20
# A likely category from a model's name; everything else is decoration until the owner says otherwise.
LIKELY = (
    ("sofa", ("sofa", "couch")),
    ("seat", ("chair", "stool", "bench", "armchair", "seat")),
    ("bed", ("bed_single", "bed_double", "bunk", "bed")),
    ("desk", ("desk",)),
    ("table", ("table",)),
    ("lamp", ("lamp", "lantern", "light")),
    ("shelf", ("bookcase", "bookshelf", "shelf")),
    ("cabinet", ("cabinet", "drawer", "dresser", "wardrobe", "fridge", "cupboard")),
    ("tv", ("television", "tv")),
    ("rug", ("rug", "carpet", "doormat")),
    ("frame", ("pictureframe", "picture_frame", "photoframe", "photo_frame", "picture frame", "photo frame")),
)
NOT_A_BED = ("farm", "flower", "garden", "raised")  # a bed of earth is not for sleeping in
# Folders a pack keeps its files in, which say nothing of what the models are: the shelf is named after the
# folder above them.
PLAIN_FOLDERS = ("gltf", "glb", "fbx", "obj", "assets", "models", "model", "glb format", "gltf format")


TAGS_KEY = "model_tags"  # in the home's own settings: {path in the folder: [tags]} (lively.md, 43)
TAG_MAX = 8
TAGS_EACH = 12
# Offered first on the page; any other word the owner writes is a tag as good as these.
SUGGESTED_TAGS = ("家具", "植物", "装饰", "人物", "户外", "厨房")


class BadFolder(ValueError):
    """The folder the owner named cannot be the models folder; the message says why, in the owner's words."""


class BadTag(ValueError):
    """Tags that cannot be put on; the message says why, in the owner's words."""


def root(data_dir: Path) -> Path:
    """The usual place, made when it is first looked for."""
    folder = Path(data_dir) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def kept_folder(db: Database, key: str, usual: Path) -> Path:
    """A folder of the home's that the owner may name (``key`` in the home's settings), or its usual place. A named
    folder that cannot be opened just now (a drive not plugged in) is still the one: nothing is found there until
    it is back, rather than the home quietly looking somewhere else."""
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    return Path(row["value"]) if row and row["value"] else usual


def folder_named(db: Database, key: str) -> bool:
    """Whether the owner named a folder of their own for it."""
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    return bool(row and row["value"])


def keep_folder(db: Database, key: str, usual: Path, text: str, example: str = "models") -> Path:
    """Keep the folder the owner named, by its full path on the machine the home runs on; nothing named is the
    usual place again. It is made when only its last part is missing. Raises BadFolder."""
    text = str(text or "").strip().strip('"').strip()
    if not text:
        db.execute("DELETE FROM home WHERE key = ?", (key,))
        return usual
    if len(text) > PATH_MAX or "\0" in text:
        raise BadFolder("这个路径太长了")
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        raise BadFolder(f"要写完整的路径，比如 D:\\{example} 或 /home/me/{example}")
    try:
        path = path.resolve()
        if path.parent == path:
            raise BadFolder("不能是整个盘：小窝会把里面所有文件夹都翻一遍。请指到放东西的那个文件夹")
        if path.exists() and not path.is_dir():
            raise BadFolder("这是一个文件，不是文件夹")
        if not path.exists():
            if not path.parent.is_dir():
                raise BadFolder("没有这个文件夹，它的上一层也不存在")
            path.mkdir()
    except OSError as e:
        raise BadFolder(f"这个文件夹打不开：{e.strerror or e}") from e
    if path == usual.resolve():
        db.execute("DELETE FROM home WHERE key = ?", (key,))
        return usual
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, str(path)),
    )
    return path


def chosen(db: Database, data_dir: Path) -> Path:
    """The models folder of this home: the one the owner named, or the usual place."""
    return kept_folder(db, KEY, root(data_dir))


def named(db: Database) -> bool:
    """Whether the owner named a models folder of their own."""
    return folder_named(db, KEY)


def choose(db: Database, data_dir: Path, text: str) -> Path:
    """Keep the models folder the owner named; nothing named is the usual place again. Raises BadFolder."""
    return keep_folder(db, KEY, root(data_dir), text)


def model_id(rel: str) -> str:
    return hashlib.sha1(rel.encode()).hexdigest()[:12]


# ---- tags the owner puts on models: what each is to them (furniture, a plant, ...), to find them by ----
# Kept by a model's path in the folder, in the home's settings; the models themselves are not touched. A model
# that is away (a drive not plugged in, a pack taken out) keeps its tags for when it is back.


def tags(db: Database) -> dict[str, list[str]]:
    row = db.one("SELECT value FROM home WHERE key = ?", (TAGS_KEY,))
    try:
        kept = json.loads(row["value"]) if row else {}
    except ValueError:
        return {}
    if not isinstance(kept, dict):
        return {}
    return {str(p): [str(t) for t in v if t] for p, v in kept.items() if isinstance(v, list) and v}


def tag_word(text) -> str:
    return " ".join(str(text or "").split())[:TAG_MAX]


def retag(db: Database, paths: list[str], add: list, remove: list) -> dict[str, list[str]]:
    """Put tags on the models at ``paths`` and take others off them. Raises BadTag."""
    put = [w for w in dict.fromkeys(tag_word(t) for t in add or []) if w]
    off = {w for w in (tag_word(t) for t in remove or []) if w}
    if not put and not off:
        raise BadTag("要写一个标签")
    if not paths:
        raise BadTag("没有选中模型")
    kept = tags(db)
    for path in paths:
        now = [t for t in kept.get(path, []) if t not in off]
        now += [t for t in put if t not in now]
        if len(now) > TAGS_EACH:
            raise BadTag(f"一个模型最多 {TAGS_EACH} 个标签")
        if now:
            kept[path] = now
        else:
            kept.pop(path, None)
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (TAGS_KEY, json.dumps(kept, ensure_ascii=False)),
    )
    return kept


# ---- reading a model: only its JSON, never anything it could run ----


def _json(path: Path) -> dict:
    if path.suffix.lower() == ".glb":
        with path.open("rb") as f:
            head = f.read(20)
            if len(head) < 20:
                raise ValueError("too short")
            magic, _version, _length, size, kind = struct.unpack("<IIIII", head)
            if magic != 0x46546C67 or kind != 0x4E4F534A or size > MAX_JSON:
                raise ValueError("not a glb")
            return json.loads(f.read(size).decode("utf-8"))
    if path.stat().st_size > MAX_JSON:
        raise ValueError("too big")
    return json.loads(path.read_text(encoding="utf-8"))


def _matrix(node: dict) -> list[float]:
    """A node's own transform, as 16 numbers in rows."""
    if "matrix" in node:
        m = [float(v) for v in node["matrix"]]  # glTF writes columns
        return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14], m[3], m[7], m[11], m[15]]
    tx, ty, tz = (float(v) for v in node.get("translation", (0, 0, 0)))
    x, y, z, w = (float(v) for v in node.get("rotation", (0, 0, 0, 1)))
    sx, sy, sz = (float(v) for v in node.get("scale", (1, 1, 1)))
    return [
        (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y - z * w) * sy, 2 * (x * z + y * w) * sz, tx,
        2 * (x * y + z * w) * sx, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z - x * w) * sz, ty,
        2 * (x * z - y * w) * sx, 2 * (y * z + x * w) * sy, (1 - 2 * (x * x + y * y)) * sz, tz,
        0.0, 0.0, 0.0, 1.0,
    ]  # fmt: skip


def _times(a: list[float], b: list[float]) -> list[float]:
    return [sum(a[r * 4 + k] * b[k * 4 + c] for k in range(4)) for r in range(4) for c in range(4)]


IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def measure(g: dict) -> list[float] | None:
    """The box a model fills as it would stand in a scene: x0, y0, z0, x1, y1, z1 in its own units. None when
    it has nothing to show (no mesh with bounds)."""
    nodes, meshes, accessors = g.get("nodes") or [], g.get("meshes") or [], g.get("accessors") or []
    scenes = g.get("scenes") or []
    roots = (scenes[g.get("scene", 0)] if scenes else {}).get("nodes")
    if roots is None:
        children = {c for n in nodes for c in n.get("children", ())}
        roots = [i for i in range(len(nodes)) if i not in children]
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    stack = [(i, IDENTITY) for i in roots]
    seen = 0
    while stack and seen < 20_000:
        index, parent = stack.pop()
        seen += 1
        if not isinstance(index, int) or not 0 <= index < len(nodes):
            continue
        node = nodes[index]
        world = _times(parent, _matrix(node))
        mesh = node.get("mesh")
        if isinstance(mesh, int) and 0 <= mesh < len(meshes):
            for prim in meshes[mesh].get("primitives", ()):
                at = (prim.get("attributes") or {}).get("POSITION")
                if not isinstance(at, int) or not 0 <= at < len(accessors):
                    continue
                low, high = accessors[at].get("min"), accessors[at].get("max")
                if not low or not high or len(low) < 3 or len(high) < 3:
                    continue
                for cx in (low[0], high[0]):
                    for cy in (low[1], high[1]):
                        for cz in (low[2], high[2]):
                            for axis in range(3):
                                v = world[axis * 4] * cx + world[axis * 4 + 1] * cy + world[axis * 4 + 2] * cz
                                v += world[axis * 4 + 3]
                                lo[axis], hi[axis] = min(lo[axis], v), max(hi[axis], v)
        stack.extend((c, world) for c in node.get("children", ()))
    if not all(math.isfinite(v) for v in (*lo, *hi)):
        return None
    return [round(v, 4) for v in (*lo, *hi)]


def likely_scale(where: str, g: dict | None = None) -> float:
    """Metres to one unit, from the pack a model is of: the KayKit family draws a desk one unit high. The pack is
    told from what the model calls its own pictures and materials, which stays true wherever it is unpacked and
    whatever the folder is called; and from the path it lies at."""
    own = [i.get("uri") or i.get("name") for i in (g or {}).get("images") or [] if isinstance(i, dict)]
    own += [m.get("name") for m in (g or {}).get("materials") or [] if isinstance(m, dict)]
    said = " ".join([where, *(str(o) for o in own if o)]).lower()
    return KAYKIT_SCALE if any(word in said for word in KAYKIT_FAMILY) else 1.0


def likely_category(name: str) -> str:
    low = name.lower()
    parts = set(re.split(r"[^a-z0-9]+", low))

    def said(word: str) -> bool:  # a short word must stand by itself: "tv", not the middle of another word
        return word in parts if len(word) <= 3 else word in low

    for category, words in LIKELY:
        if any(said(word) for word in words):
            if category == "bed" and any(word in low for word in NOT_A_BED):
                continue
            return category
    return "decor"


def shelf(folder: str) -> str:
    """What the furniture shelf calls the models of a folder: the name of the set they belong to."""
    for part in reversed(folder.split("/")):
        if part and part.lower() not in PLAIN_FOLDERS:
            return part.replace("_", " ")[:16]
    return "模型库"


def _name(stem: str) -> str:
    """A model's file name as a name: 'bed_single_A' -> 'bed single A'."""
    return " ".join(re.sub(r"[_\-.]+", " ", stem).split())[:NAME_MAX] or "模型"


def _look(path: Path, rel: str) -> dict | None:
    try:
        g = _json(path)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(g, dict):
        return None
    box = measure(g)
    if box is None:
        return None
    folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return {
        "id": model_id(rel),
        "path": rel,
        "folder": folder,
        "name": _name(path.stem),
        "box": box,
        "scale": likely_scale(path.as_posix(), g),
        "figure": bool(g.get("skins")),  # it has a skeleton: someone to be, not something to put down
        "clips": len(g.get("animations") or []),
        "bytes": path.stat().st_size,
    }


def _models(base: Path) -> tuple[list[tuple[Path, str]], bool]:
    """Every model file under a folder with its path there, in order; and whether looking stopped early. Folders
    set aside (a name starting with a dot) are not gone into, nor are links to somewhere else."""
    found, passed = [], 0
    for here, folders, files in os.walk(base):
        folders[:] = sorted(f for f in folders if not f.startswith("."))
        passed += len(folders) + len(files)
        for name in sorted(files):
            if name.startswith(".") or not name.lower().endswith(MODELS):
                continue
            path = Path(here) / name
            found.append((path, path.relative_to(base).as_posix()))
        if passed > LOOK_AT_MOST or len(found) > MODELS_AT_MOST:
            return found[:MODELS_AT_MOST], True
    return found, False


def survey(data_dir: Path, *, fresh: bool = False, folder: Path | None = None) -> tuple[list[dict], bool]:
    """Every model under the folder (``folder``, or the usual place), as it is now; and whether there was more
    than the home looks through. What was measured before is kept by path, size and time, so looking again is
    quick; ``fresh`` measures everything anew, and so does a folder that is not the one measured last."""
    base = Path(folder) if folder else root(data_dir)
    index = Path(data_dir) / INDEX
    try:
        kept_before = {} if fresh else json.loads(index.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept_before = {}
    same = isinstance(kept_before, dict) and (kept_before.get("root"), kept_before.get("v")) == (str(base), MEASURED)
    before = kept_before.get("files") if same and isinstance(kept_before.get("files"), dict) else {}
    files, more = _models(base)
    found, kept = [], {}
    for path, rel in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        stamp = [stat.st_size, int(stat.st_mtime)]
        was = before.get(rel)
        row = was["row"] if isinstance(was, dict) and was.get("stamp") == stamp else _look(path, rel)
        kept[rel] = {"stamp": stamp, "row": row}
        if row:
            found.append(row)
    found.sort(key=lambda r: r["path"])
    if (kept != before or not same) and (kept or base.is_dir()):  # a folder that is away keeps what was measured
        part = index.with_suffix(".part")
        kept_now = {"v": MEASURED, "root": str(base), "files": kept}
        part.write_text(json.dumps(kept_now, ensure_ascii=False), encoding="utf-8")
        part.replace(index)
    return found, more


def scan(data_dir: Path, *, fresh: bool = False, folder: Path | None = None) -> list[dict]:
    return survey(data_dir, fresh=fresh, folder=folder)[0]


def file(data_dir: Path, rel: str, folder: Path | None = None) -> Path | None:
    """A file of a model in the folder, by its path there: only what a model is made of, and never anything
    reached by climbing out of the folder."""
    try:
        base = (Path(folder) if folder else root(data_dir)).resolve()
    except OSError:
        return None
    try:
        path = (base / rel).resolve()
    except (OSError, ValueError):
        return None
    if base not in path.parents or path.suffix.lower() not in SERVED or not path.is_file():
        return None
    return path


def size(row: dict, scale: float | None = None) -> list[float]:
    """Metres wide, high and deep at a scale."""
    s = row["scale"] if scale is None else scale
    x0, y0, z0, x1, y1, z1 = row["box"]
    return [round((x1 - x0) * s, 2), round((y1 - y0) * s, 2), round((z1 - z0) * s, 2)]


def as_kind(base: dict, row: dict, scale: float | None = None) -> dict:
    """A model in the folder as a kind of the owner's own: drawn from where it lies. ``base``: an empty kind."""
    s = float(row["scale"] if scale is None else scale)
    flat = (row["box"][4] - row["box"][1]) * s < 0.12  # lies on the floor: walked over, not round
    category = likely_category(row["name"])
    frame = {}
    if category == "frame" and "stand" not in row["name"].lower():  # a frame hangs, or stands on something
        frame = {"mount": "either", "wall_y": 1.2}
    return {
        **base,
        **frame,
        "id": f"lib/{row['id']}",
        "name": row["name"],
        "category": category,
        "blocks": not flat,
        "tags": [shelf(row["folder"])],
        "model": {"kit": "lib", "path": row["path"], "box": row["box"], "scale": s},
    }

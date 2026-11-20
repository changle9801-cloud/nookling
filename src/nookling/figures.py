"""The family's models, kept apart from the family (2026-11-11): a model comes in on its own, with a name, and is
given to someone (or several) later, from either side: the model's own card, or hers on the family page.

    <data_dir>/figures/<id>.glb        a model: a .glb with a Mixamo skeleton, checked as avatars.prepare_avatar does
    <data_dir>/figures/figures.json    {"figures": [{"id", "file", "name", "added", "members": [ids]}]}, oldest first

Each member has at most one model; one model may be several members'. Without one she is the simple figure.
Before this, a model was hers alone (<data_dir>/avatars/<member id>.glb): ``settle`` moves each into the library
once, given to her, so nothing in the house looks different.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
import uuid
from pathlib import Path

from . import avatars

BadModel = avatars.BadModel


def folder(data_dir: Path) -> Path:
    return data_dir / "figures"


def _index(data_dir: Path) -> Path:
    return folder(data_dir) / "figures.json"


def load(data_dir: Path) -> dict:
    path = _index(data_dir)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"figures": []}


def _save(data_dir: Path, lib: dict) -> None:
    avatars.keep(_index(data_dir), json.dumps(lib, ensure_ascii=False, indent=1).encode("utf-8"))


def _new_id() -> str:
    return uuid.uuid4().hex[:10]


def settle(data_dir: Path, names: dict[str, str]) -> None:
    """Each model kept the old way (one per member) moved into the library, still hers. ``names``: id -> name."""
    old = data_dir / "avatars"
    if not old.is_dir():
        return
    lib = load(data_dir)
    moved = False
    order = list(names)

    def place(x: Path) -> tuple[int, str]:  # in the family's order, anyone gone after them
        return (order.index(x.stem) if x.stem in names else len(order), x.stem)

    for path in sorted(old.glob("*.glb"), key=place):
        mid = path.stem
        fid = _new_id()
        folder(data_dir).mkdir(parents=True, exist_ok=True)
        os.replace(path, folder(data_dir) / f"{fid}.glb")
        for f in lib["figures"]:
            f["members"] = [m for m in f["members"] if m != mid]
        name = f"{names[mid]}的模型" if mid in names else "原来的模型"
        lib["figures"].append({"id": fid, "file": f"{fid}.glb", "name": name, "added": time.time(),
                               "members": [mid] if mid in names else []})  # fmt: skip
        moved = True
    if moved:
        _save(data_dir, lib)
    with contextlib.suppress(OSError):  # something else left in it: kept as it is
        old.rmdir()


def _find(lib: dict, fid: str) -> dict:
    f = next((f for f in lib["figures"] if f["id"] == fid), None)
    if f is None:
        raise BadModel("没有这个模型")
    return f


def _clean_name(name: str) -> str:
    name = " ".join(str(name or "").split())[:30]
    if not name:
        raise BadModel("模型要有个名字")
    return name


def add(data_dir: Path, data: bytes, name: str, members: list[str] | None = None) -> dict:
    """A new model, checked and with its textures shrunk; given to ``members`` straight away when named."""
    prepared = avatars.prepare_avatar(data)
    lib = load(data_dir)
    fid = _new_id()
    avatars.keep(folder(data_dir) / f"{fid}.glb", prepared)
    figure = {"id": fid, "file": f"{fid}.glb", "name": _clean_name(name), "added": time.time(), "members": []}
    lib["figures"].append(figure)
    _give(lib, figure, members or [])
    _save(data_dir, lib)
    return figure


def _give(lib: dict, figure: dict, members: list[str]) -> None:
    """``figure`` is now exactly these members'; each of them leaves the model she had."""
    ids = list(dict.fromkeys(str(m) for m in members))
    for f in lib["figures"]:
        f["members"] = [m for m in f["members"] if m not in ids]
    figure["members"] = ids


def change(data_dir: Path, fid: str, body: dict, known: set[str]) -> dict:
    """``name``: called something else. ``members``: whose it is (ids among ``known``)."""
    lib = load(data_dir)
    figure = _find(lib, fid)
    if "name" in body:
        figure["name"] = _clean_name(body["name"])
    if "members" in body:
        given = body["members"]
        if not isinstance(given, list) or any(str(m) not in known for m in given):
            raise BadModel("没有这位家人")
        _give(lib, figure, given)
    _save(data_dir, lib)
    return figure


def give(data_dir: Path, mid: str, fid: str | None) -> None:
    """Her model is now ``fid`` (None: none, the simple figure); whoever else has it keeps it."""
    lib = load(data_dir)
    target = _find(lib, fid) if fid else None
    for f in lib["figures"]:
        f["members"] = [m for m in f["members"] if m != mid]
    if target is not None:
        target["members"].append(mid)
    _save(data_dir, lib)


def remove(data_dir: Path, fid: str) -> list[str]:
    """The model gone; the ones who had it are simple figures again (their ids returned)."""
    lib = load(data_dir)
    figure = _find(lib, fid)
    lib["figures"].remove(figure)
    _save(data_dir, lib)
    avatars.forget(folder(data_dir) / figure["file"])
    return figure["members"]


def forget_member(data_dir: Path, mid: str) -> None:
    """She left the home: her model stays in the library, nobody's (or the others' who have it)."""
    lib = load(data_dir)
    if any(mid in f["members"] for f in lib["figures"]):
        give(data_dir, mid, None)


def of(data_dir: Path, mid: str) -> dict | None:
    return next((f for f in load(data_dir)["figures"] if mid in f["members"]), None)


def path(data_dir: Path, figure: dict) -> Path:
    return folder(data_dir) / figure["file"]


def version(data_dir: Path, figure: dict | None) -> str | None:
    """Changes when she is given another model as well as when the file does (the page's ?v=)."""
    if figure is None:
        return None
    v = avatars.version(path(data_dir, figure))
    return f"{figure['id']}.{v}" if v else None


def member_version(data_dir: Path, mid: str) -> str | None:
    return version(data_dir, of(data_dir, mid))


def view(data_dir: Path) -> dict:
    return {"figures": [{**f, "version": version(data_dir, f)} for f in load(data_dir)["figures"]]}

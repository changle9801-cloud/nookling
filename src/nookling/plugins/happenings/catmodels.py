"""The cats' models, kept ahead of time (lively.md, 73): the owner puts in as many as they like, each a .glb with
its actions inside and a line of how it looks, and picks one when a cat is let come.

    <data_dir>/happenings/cats/<id>.glb     a model, its textures shrunk as any model's are
    home table, ``cat_models``              [{id, name, look, clips, added}], in the order they came

A model's id is cut from what is in it: the same file put in twice is one model, and the page asks for it by that
id, so a model never changes under an address already fetched.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from ... import avatars
from ...db import Database
from . import store

KEY = "cat_models"
ACTIONS = "cat_actions"  # the cats' actions, kept apart from any model: [{id, name, clips, added}]
MOST = 12  # models kept
LOOK_MAX = 40  # characters of the owner's line of how it looks
# What the page has a cat do (lively.md, 70), each with the names that action goes by in a model, the first found
# being the one played; those with words of their own are what the owner is told the model can do.
CLIPS = {
    "sit": ("坐", ("sit_idle",)),
    "lie": ("趴", ("lying_idle1", "lying_idle2")),
    "sleep": ("睡", ("sleep", "sleep2")),
    "lick": ("舔爪子", ("sit_paw_lick",)),
    "eat": ("吃", ("eat",)),
    "walk": ("走", ("walk",)),
    "stand": ("站", ("stand_idle",)),
    "sit_down": ("", ("sit_down",)),
    "stand_up": ("", ("stand_up",)),
    "lie_down": ("", ("lie_down", "lie_down2")),
    "get_up": ("", ("stand_up_lying", "stand_up_lying2")),
    "doze": ("", ("go_to_sleep", "go_to_sleep2")),
    "wake": ("", ("wake_up", "wake_up2")),
    # What it does in answer to one of them (lively.md, 74).
    "play": ("玩", ("play1", "play2")),
    "crouch": ("", ("crouch",)),
    "run": ("", ("run",)),
    "meow": ("", ("stand_meow",)),
}


class BadCat(ValueError):
    """Why a model was not taken in, changed or removed."""


def _found(names) -> dict:
    """For each thing the page has a cat do, the first of its names found among these."""
    names = set(names)
    return {use: next(n for n in options if n in names) for use, (_, options) in CLIPS.items() if names & set(options)}


def folder(data_dir: Path) -> Path:
    return data_dir / "happenings" / "cats"


def path(data_dir: Path, model_id: str) -> Path:
    return folder(data_dir) / f"{model_id}.glb"


def all_(db: Database) -> list[dict]:
    return store.read(db, KEY, [])


def get(db: Database, model_id) -> dict | None:
    return next((m for m in all_(db) if m["id"] == model_id), None) if isinstance(model_id, str) else None


def clean_look(text) -> str:
    return " ".join(str(text or "").split()).strip("。.")[:LOOK_MAX]


def add(db: Database, data_dir: Path, data: bytes, name: str, look: str = "", now: float | None = None) -> dict:
    """A .glb of a cat into the library. Raises avatars.BadModel (not a model), BadCat (no room for more)."""
    prepared = avatars.prepare_model(data)
    model_id = hashlib.sha256(prepared).hexdigest()[:10]
    kept = all_(db)
    known = next((m for m in kept if m["id"] == model_id), None)
    if known:
        return known
    if len(kept) >= MOST:
        raise BadCat(f"最多放 {MOST} 只猫的模型，先拿掉一只")
    own = avatars.clip_names(prepared)
    made = {
        "id": model_id,
        "name": clean_name(name) or "cat.glb",
        "look": clean_look(look),
        "own": own,  # every action the file has in it
        "clips": _found(own),
        "added": time.time() if now is None else now,
    }
    avatars.keep(path(data_dir, model_id), prepared)
    store.write(db, KEY, [*kept, made])
    return made


def refresh(db: Database, data_dir: Path) -> None:
    """As the home starts: which of each model's actions the page plays, found again from the file. What the
    page has a cat do grows (CLIPS); a model put in before knows of the new ones from then on."""
    kept, changed = all_(db), False
    for model in kept:
        try:
            own = avatars.clip_names(path(data_dir, model["id"]).read_bytes())
        except (OSError, ValueError):
            continue
        if _found(own) != model["clips"] or own != model.get("own"):
            model["clips"], model["own"], changed = _found(own), own, True
    if changed:
        store.write(db, KEY, kept)


def clean_name(text) -> str:
    return " ".join(str(text or "").split())[:60]


def change(db: Database, model_id: str, body: dict) -> dict:
    """The owner's words for one of them: ``name`` (what the page calls it: 橘猫) and ``look``."""
    kept = all_(db)
    model = next((m for m in kept if m["id"] == model_id), None)
    if model is None:
        raise BadCat("没有这只猫的模型")
    if "look" in body:
        model["look"] = clean_look(body.get("look"))
    if "name" in body:
        model["name"] = clean_name(body.get("name")) or model["name"]
    store.write(db, KEY, kept)
    return model


def set_look(db: Database, model_id: str, text) -> dict:
    return change(db, model_id, {"look": text})


def remove(db: Database, data_dir: Path, model_id: str, in_use: bool = False) -> None:
    kept = all_(db)
    if not any(m["id"] == model_id for m in kept):
        raise BadCat("没有这只猫的模型")
    if in_use:
        raise BadCat("有猫正用着这个模型：先在它的卡片上换一个，或者让它别再来了")
    store.write(db, KEY, [m for m in kept if m["id"] != model_id])
    avatars.forget(path(data_dir, model_id))


# ---- the cats' actions, kept apart (lively.md, 77): as the family's are, for every cat whose bones match ----


def actions_folder(data_dir: Path) -> Path:
    return data_dir / "happenings" / "cat-actions"


def actions_path(data_dir: Path, batch_id: str) -> Path:
    return actions_folder(data_dir) / f"{batch_id}.glb"


def actions(db: Database) -> list[dict]:
    return store.read(db, ACTIONS, [])


def add_actions(db: Database, data_dir: Path, data: bytes, name: str, now: float | None = None) -> dict:
    """A .glb of a cat's actions (with or without a body to it) into the library. Raises avatars.BadModel."""
    gltf, _ = avatars.read_glb(data)
    names = [str(a.get("name", "")) for a in gltf.get("animations", [])]
    if not names:
        raise avatars.BadModel("这个文件里没有动作")
    batch_id = hashlib.sha256(data).hexdigest()[:10]
    kept = actions(db)
    known = next((b for b in kept if b["id"] == batch_id), None)
    if known:
        return known
    made = {"id": batch_id, "name": clean_name(name) or "actions.glb", "clips": names,
            "added": time.time() if now is None else now}  # fmt: skip
    avatars.keep(actions_path(data_dir, batch_id), data)
    store.write(db, ACTIONS, [*kept, made])
    return made


def remove_actions(db: Database, data_dir: Path, batch_id: str) -> None:
    kept = actions(db)
    if not any(b["id"] == batch_id for b in kept):
        raise BadCat("没有这批动作")
    store.write(db, ACTIONS, [b for b in kept if b["id"] != batch_id])
    avatars.forget(actions_path(data_dir, batch_id))


def resolved(db: Database, model: dict) -> dict:
    """What the page plays for each thing a cat does with this model: its own action where it has one, else
    one of the cats' actions (the newest batch first)."""
    clips = dict(model.get("clips") or {})
    for batch in reversed(actions(db)):
        for use, name in _found(batch["clips"]).items():
            clips.setdefault(use, name)
    return clips


def for_page(db: Database, model: dict | None) -> dict | None:
    """What the page that draws a cat needs of its model: the file, what to play, and the cats' actions to
    look for those in that the file itself lacks."""
    if model is None:
        return None
    own = set(model.get("own") or model["clips"].values())
    clips = resolved(db, model)
    lacks = {name for name in clips.values() if name not in own}
    batches = [b["id"] for b in actions(db) if lacks & set(b["clips"])]
    return {"id": model["id"], "clips": clips, "actions": batches}


def does(model: dict, clips: dict | None = None) -> list[str]:
    """What of its actions the page will play, in words for the owner."""
    clips = model["clips"] if clips is None else clips
    return [words for use, (words, _) in CLIPS.items() if words and use in clips]


# What each thing a cat does is called on the owner's page, those the family are not told of too (lively.md, 106).
SHOWN = {use: words for use, (words, _) in CLIPS.items()} | {
    "sit_down": "坐下",
    "stand_up": "站起来",
    "lie_down": "趴下",
    "get_up": "从趴着起来",
    "doze": "睡着",
    "wake": "醒来",
    "crouch": "蹲下",
    "run": "跑",
    "meow": "叫",
}


def used_for(name: str) -> list[str]:
    """What the page has a cat do with an action of this name, in the owner's words: none when it is not used."""
    return [SHOWN[use] for use, (_, options) in CLIPS.items() if name in options]


def view(db: Database) -> list[dict]:
    """The models, for the owner: what each can do, and every action in its file (lively.md, 106) for them to see
    each one played, as the family's actions are."""
    return [
        {"id": m["id"], "name": m["name"], "look": m["look"], "does": does(m, resolved(db, m)),
         "own": list(m.get("own") or m["clips"].values()), "clips": resolved(db, m)}
        for m in all_(db)
    ]  # fmt: skip


def actions_view(db: Database) -> list[dict]:
    """The cats' actions, for the owner: each batch, and what of it the page plays."""
    return [{"id": b["id"], "name": b["name"], "count": len(b["clips"]), "does": does({"clips": _found(b["clips"])}),
             "clips": list(b["clips"])} for b in actions(db)]  # fmt: skip


def uses_view() -> dict:
    """For each action name the page plays, what it is used for, in the owner's words."""
    return {name: used_for(name) for _, options in CLIPS.values() for name in options}

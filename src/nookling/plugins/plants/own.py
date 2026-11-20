"""Plants the owner makes (lively.md, 40): a name, a model from the models folder for each stage of its growing,
how long each stage takes, how often it wants water, how long it stays full grown.

The five flowers that come with the home only change size as they grow. A pack of models often has a plant drawn
at each stage (a tomato as a seedling, in leaf, in flower, heavy with fruit): the owner puts those in order and
it is something the family can plant, in a pot whose plant stands apart from the pot itself (a flower bed, a clay
pot), and the model changes as it grows. Everything else is as for any plant: it grows while it has water, wilts
dry, dies if left.

For each stage the owner may write what is said of it once it gets there ("种下了一张凳子", ... "长出了一张
沙发！"), and of how it looks withered: the family hear it when they see the plant, and in place of the word
the home would say for that stage.

They are kept in the home's own settings. What a plant is made of is copied into it when it is planted, so one
already growing goes on as it was planted whatever the owner changes afterwards.
"""

from __future__ import annotations

import json
import re

from ...db import Database

KEY = "own_plants"  # in the home table: a list, in the order they were made
NAME_MAX = 12
STAGES = (2, 6)  # models, the first as it is planted and the last full grown
DAYS = (0.25, 30.0)  # each stage
THIRST = (0.5, 14.0)  # days on one watering
LASTS = (1.0, 60.0)  # days it stays full grown
SIZE = (0.2, 3.0)  # times the size the models come at
# Models of real plants come at their real size, and a seedling of six centimetres is lost in a pot drawn a metre
# wide. Unless the owner says how big, a plant is sized so that at its widest it fills the pot, and is no taller
# than someone standing by it.
FILLS, TALL = 0.75, 1.3  # metres
GROWN_MAX = 8
NOTE_MAX = 40  # what the owner says of it as it reaches a stage (lively.md, 43): anything, a joke too
GROWN = "长成了"
ICON = "🪴"
NUMBERED = re.compile(r"^(.*?)[\s_\-]*(\d+)$")  # "Tomato 2", "tomato_02": the same plant at a stage


class BadPlant(ValueError):
    """Why the owner's plant cannot be kept, in the owner's words."""


def all_(db: Database) -> list[dict]:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    try:
        plants = json.loads(row["value"]) if row else []
    except ValueError:
        return []
    return [p for p in plants if isinstance(p, dict) and p.get("name") and p.get("models")]


def get(db: Database, name: str) -> dict | None:
    return next((p for p in all_(db) if p["name"] == name), None)


def _keep(db: Database, plants: list[dict]) -> None:
    db.execute(
        "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (KEY, json.dumps(plants, ensure_ascii=False)),
    )


def _number(value, low: float, high: float, what: str) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise BadPlant(f"{what}要写成数字") from None
    if not low <= n <= high:
        raise BadPlant(f"{what}要在 {low:g} 到 {high:g} 之间")
    return round(n, 2)


def checked(body: dict, found: dict[str, dict], taken: set[str]) -> dict:
    """What the owner asked for, as a plant to keep. ``found``: the models in the folder now, by id; ``taken``:
    names that cannot be used (the flowers that come with the home). Raises BadPlant."""
    name = " ".join(str(body.get("name") or "").split())[:NAME_MAX]
    if not name:
        raise BadPlant("要给它起个名字")
    if name in taken:
        raise BadPlant(f"家里本来就有「{name}」，换个名字")
    ids = body.get("stages")
    if not isinstance(ids, list) or not STAGES[0] <= len(ids) <= STAGES[1]:
        raise BadPlant(f"要挑 {STAGES[0]} 到 {STAGES[1]} 个模型，按从刚种下到长成的顺序")
    rows = []
    for i in ids:
        row = found.get(str(i))
        if row is None:
            raise BadPlant("有个模型在模型库里找不到了，重新扫描后再挑")
        if row["figure"]:
            raise BadPlant(f"「{row['name']}」是带骨骼的人物，不能当植物")
        rows.append(row)
    # What is said of it at each, in the order the models were picked; none is fine.
    said = body.get("notes") if isinstance(body.get("notes"), list) else []
    notes = [" ".join(str(n or "").split())[:NOTE_MAX] for n in said[: len(rows)]]
    notes += [""] * (len(rows) - len(notes))
    # The last of them may be how it looks withered (many packs draw one): not a stage of growing.
    gone, gone_note = None, ""
    if body.get("withered"):
        if len(rows) < STAGES[0] + 1:
            raise BadPlant("除了枯了的样子，还要至少两个生长阶段")
        rows, gone = rows[:-1], rows[-1]
        notes, gone_note = notes[:-1], notes[-1]
    size = fitting(rows) if body.get("size") in (None, "") else _number(body.get("size"), *SIZE, "大小")
    models = [
        {"path": r["path"], "box": r["box"], "scale": round(r["scale"] * size, 4), "name": r["name"]} for r in rows
    ]
    days = body.get("days")
    if not isinstance(days, list) or len(days) != len(models) - 1:
        raise BadPlant("每两个阶段之间要写长几天")
    icon = str(body.get("icon") or ICON).strip()[:4] or ICON
    grown = " ".join(str(body.get("grown") or GROWN).split())[:GROWN_MAX] or GROWN
    return {
        "name": name,
        "models": models,
        "days": [_number(d, *DAYS, "每个阶段的天数") for d in days],
        "thirst": _number(body.get("thirst", 2), *THIRST, "几天浇一次"),
        "lasts": _number(body.get("lasts", 7), *LASTS, "长成后保持几天"),
        "grown": grown,
        "icon": icon,
        "size": size,
        "notes": notes,
        "withered_note": gone_note,
        "withered": {
            "path": gone["path"],
            "box": gone["box"],
            "scale": round(gone["scale"] * size, 4),
            "name": gone["name"],
        }
        if gone
        else None,
    }


def fitting(rows: list[dict]) -> float:
    """How many times their own size a plant's models are drawn, when the owner did not say: so that the widest
    of them fills a pot and the tallest stands no higher than a person."""
    wide = max(max(r["box"][3] - r["box"][0], r["box"][5] - r["box"][2]) * r["scale"] for r in rows)
    tall = max((r["box"][4] - r["box"][1]) * r["scale"] for r in rows)
    fit = min(FILLS / wide if wide > 0 else 1.0, TALL / tall if tall > 0 else 1.0)
    return round(max(SIZE[0], min(SIZE[1], fit)), 2)


def save(db: Database, plant: dict) -> list[dict]:
    """Keep a plant; one of its name is replaced where it stood."""
    plants = all_(db)
    at = next((i for i, p in enumerate(plants) if p["name"] == plant["name"]), None)
    if at is None:
        plants.append(plant)
    else:
        plants[at] = plant
    _keep(db, plants)
    return plants


def remove(db: Database, name: str) -> list[dict]:
    plants = [p for p in all_(db) if p["name"] != name]
    _keep(db, plants)
    return plants


def about(plant: dict) -> str:
    """How it is told to whoever might plant it: what the owner said of it as it is planted, if anything."""
    takes = sum(plant["days"])
    first = (plant.get("notes") or [""])[0]
    rules = f"约 {takes:g} 天{plant.get('grown') or GROWN}，{plant['thirst']:g} 天浇一次"
    return f"「{first}」，{rules}" if first else rules


def as_planted(plant: dict) -> dict:
    """What goes into a plant of this kind when it is planted: all the rules need, and nothing that changes."""
    return {
        "thirst": plant["thirst"],
        "days": list(plant["days"]),
        "lasts": plant["lasts"],
        "grown": plant.get("grown") or GROWN,
        "icon": plant.get("icon") or ICON,
        "notes": list(plant.get("notes") or []),
        "withered_note": plant.get("withered_note") or "",
        "models": [{k: m[k] for k in ("path", "box", "scale")} for m in plant["models"]],
        "withered": {k: plant["withered"][k] for k in ("path", "box", "scale")} if plant.get("withered") else None,
    }


def groups(rows: list[dict]) -> list[dict]:
    """Models in one folder named alike but for a number at the end, in the order of their numbers: likely one
    plant at its stages. For the page to offer, so the owner need not pick them one by one."""
    found: dict[tuple[str, str], list[tuple[int, dict]]] = {}
    for row in rows:
        m = NUMBERED.match(row["name"])
        if not m or row["figure"] or not m.group(1).strip():
            continue
        # Names that differ only in case are one plant: the gardening pack has Pumpkin_0 and PumpKin_1 to 3.
        found.setdefault((row["folder"], m.group(1).strip().casefold()), []).append((int(m.group(2)), row))
    out = []
    for (folder, _), members in sorted(found.items()):
        if STAGES[0] <= len(members) <= STAGES[1] and len({n for n, _ in members}) == len(members):
            members.sort(key=lambda x: x[0])
            name = NUMBERED.match(members[-1][1]["name"]).group(1).strip()
            out.append({"folder": folder, "name": name[:NAME_MAX], "stages": [r["id"] for _, r in members]})
    return out


def view(db: Database, data_dir, rows: list[dict] | None = None) -> dict:
    here = {r["path"] for r in rows} if rows is not None else None
    plants = []
    for p in all_(db):
        made_of = [*p["models"], *([p["withered"]] if p.get("withered") else [])]
        missing = [m["name"] for m in made_of if here is not None and m["path"] not in here]
        plants.append({**p, "about": about(p), "missing": missing})
    limits = {"stages": STAGES, "name": NAME_MAX, "note": NOTE_MAX}
    return {"plants": plants, "groups": groups(rows or []), "limits": limits}

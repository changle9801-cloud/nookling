"""向量记忆 (plug-points.md, 5): a recall engine that finds what is near in meaning, not only in words.

Each memory she may remember is turned into a vector by an embedding model (once, kept in ``memory_vectors``;
again when its words change), and so is what is going on; those closest to it come to mind. The model is any
OpenAI-compatible ``/embeddings`` endpoint: Ollama, LM Studio or llama.cpp on this computer keep everything here;
an address elsewhere means her memories are sent there, and 扩展 → 引擎 says so.

Off until turned on in 扩展 → 插件, and only used once picked in 扩展 → 引擎 → 想起来. The memories stay in the
home's store; this only picks among them.
"""

from __future__ import annotations

import hashlib
import json
import math
from array import array
from urllib.parse import urlparse

import httpx2

from ... import gateway
from ...db import Database
from .. import Engine, Plugin

KEY = "plugin.vectors"
DEFAULTS = {"base_url": "http://127.0.0.1:11434/v1", "model": "bge-m3", "api_key": "", "top": 8, "min_score": 0.45}
LIMITS = {"top": (1, 20)}
BATCH = 32  # texts per call
ABOUT_CHARS = 1500  # of what is going on, the latest part
TIMEOUT = 60.0
LOCAL = ("127.0.0.1", "localhost", "::1", "[::1]")

_cache: dict[tuple[int, str], tuple[str, array]] = {}  # (memory, model) -> (digest, vector)


class EmbedError(Exception):
    pass


def settings(db: Database) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (KEY,))
    return {**DEFAULTS, **(json.loads(row["value"]) if row else {})}


def where(db: Database) -> str:
    host = urlparse(settings(db)["base_url"]).hostname or ""
    return f"本机（{host}）" if host in LOCAL else f"会上传到 {host or '没填的地址'}"


def _model(s: dict) -> str:
    return f"{s['model']}@{s['base_url']}"


def _unit(values) -> array:
    v = array("f", (float(x) for x in values))
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return array("f", (x / norm for x in v))


async def embed(s: dict, texts: list[str]) -> list[array]:
    """Vectors for the texts, of unit length, from the endpoint in the settings."""
    headers = {"Authorization": f"Bearer {s['api_key']}"} if s["api_key"] else {}
    out: list[array] = []
    async with httpx2.AsyncClient(timeout=TIMEOUT, trust_env=True, **gateway.http_options()) as client:
        for start in range(0, len(texts), BATCH):
            part = texts[start : start + BATCH]
            try:
                r = await client.post(s["base_url"].rstrip("/") + "/embeddings", headers=headers,
                                      json={"model": s["model"], "input": part})  # fmt: skip
            except httpx2.HTTPError as e:
                raise EmbedError(f"连不上 {s['base_url']}：{e}") from None
            if r.status_code != 200:
                raise EmbedError(f"嵌入模型出错（{r.status_code}）：{r.text[:200]}")
            data = sorted(r.json().get("data") or [], key=lambda d: d.get("index", 0))
            if len(data) != len(part):
                raise EmbedError("嵌入模型交回的向量数量不对")
            out += [_unit(d["embedding"]) for d in data]
    return out


def _text(m: dict) -> str:
    return f"{m['text']} {m.get('topic') or ''}".strip()


def _digest(model: str, text: str) -> str:
    return hashlib.sha1(f"{model}\n{text}".encode()).hexdigest()


async def vectors(db: Database, s: dict, memories: list[dict]) -> dict[int, array]:
    """Each memory's vector: kept ones as they are, new and changed ones worked out now (and kept)."""
    model = _model(s)
    found: dict[int, array] = {}
    missing: list[dict] = []
    ids = [m["id"] for m in memories]
    stored = {}
    for start in range(0, len(ids), 500):
        part = ids[start : start + 500]
        marks = ",".join("?" * len(part))
        for row in db.all(f"SELECT memory, digest, vector FROM memory_vectors WHERE model = ? AND memory IN ({marks})",
                          (model, *part)):  # fmt: skip
            stored[row["memory"]] = row
    for m in memories:
        digest = _digest(model, _text(m))
        hit = _cache.get((m["id"], model))
        if hit and hit[0] == digest:
            found[m["id"]] = hit[1]
        elif m["id"] in stored and stored[m["id"]]["digest"] == digest:
            v = array("f")
            v.frombytes(stored[m["id"]]["vector"])
            _cache[(m["id"], model)] = (digest, v)
            found[m["id"]] = v
        else:
            missing.append(m)
    if missing:
        made = await embed(s, [_text(m) for m in missing])
        for m, v in zip(missing, made, strict=True):
            digest = _digest(model, _text(m))
            db.execute(
                "INSERT INTO memory_vectors (memory, model, digest, vector) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (memory, model) DO UPDATE SET digest = excluded.digest, vector = excluded.vector",
                (m["id"], model, digest, v.tobytes()),
            )
            _cache[(m["id"], model)] = (digest, v)
            found[m["id"]] = v
    return found


async def recall(db: Database, member_id: str, about: str, memories: list[dict]) -> list[int]:
    """Those closest in meaning to what is going on, closest first; none close enough, none."""
    about = (about or "").strip()[-ABOUT_CHARS:]
    if not about or not memories:
        return []
    s = settings(db)
    kept = await vectors(db, s, memories)
    (want,) = await embed(s, [about])
    scored = sorted(
        ((sum(a * b for a, b in zip(want, kept[m["id"]], strict=False)), m) for m in memories if m["id"] in kept),
        key=lambda x: x[0] + x[1]["importance"] * 0.01,  # alike: the more important first
        reverse=True,
    )
    return [m["id"] for score, m in scored[: s["top"]] if score >= s["min_score"]]


class Settings:
    @staticmethod
    def view(db: Database) -> dict:
        s = settings(db)
        key = s.pop("api_key")
        done = db.one("SELECT count(*) AS n FROM memory_vectors WHERE model = ?", (_model(s | {"api_key": ""}),))
        return {**s, "key_hint": f"…{key[-4:]}" if len(key) >= 8 else ("已填" if key else ""),
                "where": where(db), "local": (urlparse(s["base_url"]).hostname or "") in LOCAL,
                "worked_out": done["n"]}  # fmt: skip

    @staticmethod
    def change(db: Database, body: dict) -> dict:
        s = settings(db)
        if "base_url" in body:
            url = str(body["base_url"] or "").strip().rstrip("/")
            u = urlparse(url)
            if u.scheme not in ("http", "https") or not u.netloc:
                raise ValueError("地址要以 http:// 或 https:// 开头，比如 http://127.0.0.1:11434/v1")
            s["base_url"] = url
        if "model" in body:
            model = str(body["model"] or "").strip()[:100]
            if not model:
                raise ValueError("要填嵌入模型的名字，比如 bge-m3")
            s["model"] = model
        if body.get("api_key"):
            s["api_key"] = str(body["api_key"]).strip()[:500]
        if body.get("clear_key"):
            s["api_key"] = ""
        if "top" in body:
            try:
                top = int(body["top"])
            except (TypeError, ValueError):
                raise ValueError("一次最多想起几条要写数字") from None
            if not LIMITS["top"][0] <= top <= LIMITS["top"][1]:
                raise ValueError("一次最多想起 1 到 20 条")
            s["top"] = top
        if "min_score" in body:
            try:
                score = float(body["min_score"])
            except (TypeError, ValueError):
                raise ValueError("多像才算想得起来要写 0 到 1 之间的数") from None
            if not 0 <= score <= 1:
                raise ValueError("多像才算想得起来要写 0 到 1 之间的数")
            s["min_score"] = score
        db.execute(
            "INSERT INTO home (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (KEY, json.dumps(s, ensure_ascii=False)),
        )
        return Settings.view(db)


async def try_out(db: Database) -> dict:
    """One small embedding, to see the endpoint works: how many numbers a vector has."""
    try:
        (v,) = await embed(settings(db), ["试一下"])
    except EmbedError as e:
        raise ValueError(str(e)) from None
    except (KeyError, TypeError, ValueError):
        raise ValueError("它交回的不像嵌入向量：地址是不是 /v1 结尾、模型是不是嵌入模型？") from None
    return {"dimensions": len(v)}


PLUGIN = Plugin(
    name="vectors",
    title="向量记忆",
    tagline="意思相近的旧事也想得起来",
    i18n={
        "en": {
            "title": "Vector memory",
            "tagline": "Remember old things that mean something alike",
            "about": (
                "A recall engine: an embedding model finds memories close in meaning, so old things said in other "
                "words come back too."
            ),
        }
    },
    about="一个「想起来」的引擎：用嵌入模型找意思相近的记忆，用词不同的旧事也想得起来。"
    "嵌入模型可以在这台电脑上（Ollama、LM Studio），这样记忆不出这台电脑。",
    settings=Settings,
    engines={"vectors": Engine("recall", "向量记忆", "按意思找相近的记忆（嵌入模型）", recall, where=where)},
)

"""Hindsight as a replaceable, derived memory index; SQLite remains the source of truth.

Official HTTP contract: hindsight.vectorize.io/api-reference (retain, recall, documents, operations).
Each home/member/namespace has its own bank. Changed and revoked documents are removed before additions;
asynchronous retain jobs never count as synchronized until completed. No generated fact becomes a local
memory: graph results only select their original, still-visible source records.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import time
from collections import OrderedDict
from datetime import UTC, datetime
from urllib.parse import quote, urlparse

import httpx2

from ... import connections, gateway
from ...db import Database
from .. import Engine, Plugin
from . import relay, selection

KEY = "plugin.hindsight"
IDENTITY = "hindsight_home_id"
STATE = "hindsight.sync."
DEFAULTS = {
    "base_url": "http://127.0.0.1:8888",
    "api_key": "",
    "bank_prefix": "nookling",
    "budget": "mid",
    "max_tokens": 2048,
    "rerank_url": "",
    "evidence_url": "",
    "worker": None,  # 谁来处理: the connection that does the service's model calls, through relay.py
}
TIMEOUT = 45.0
BATCH = 256  # async ingestion: one normal turn can queue a realistic household's existing records
ABOUT_CHARS = 6000
LOCAL = ("127.0.0.1", "localhost", "::1")
BALANCE_LOW = "Hindsight 使用的模型余额不足，已保留可核对的索引进度；补充余额或调整服务端模型后再同步"
RUNNING = ("pending", "processing")
TERMINAL = ("completed", "failed", "cancelled")
CACHE_SECONDS = 60.0
_recall_cache: OrderedDict[str, tuple[float, list[int]]] = OrderedDict()
_diagnostics: dict[tuple[str, str, str], dict] = {}


class HindsightError(ValueError):
    def __init__(self, text: str, status: int = 0):
        super().__init__(text)
        self.status = status


def _load(db: Database, key: str) -> dict:
    row = db.one("SELECT value FROM home WHERE key = ?", (key,))
    return json.loads(row["value"]) if row else {}


def _save(db: Database, key: str, value: dict) -> None:
    db.execute(
        "INSERT INTO home (key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def settings(db: Database) -> dict:
    return {**DEFAULTS, **_load(db, KEY)}


def where(db: Database) -> str:
    host = urlparse(settings(db)["base_url"]).hostname or ""
    place = f"本机服务（{host}）" if host in LOCAL else f"会上传到 {host}"
    worker = connections.get(db, int(settings(db)["worker"])) if settings(db).get("worker") else None
    if worker:
        description = place + f"；抽取记忆由「{worker['name']}」处理（服务要接到小窝的转接口）"
    else:
        description = place + "；服务使用的模型及其数据去向由服务端配置"
    if url := settings(db).get("rerank_url"):
        target = urlparse(url).hostname or ""
        description += f"；原文精排：{'本机' if target in LOCAL else target}"
    if url := settings(db).get("evidence_url"):
        target = urlparse(url).hostname or ""
        description += f"；证据判断：{'本机' if target in LOCAL else target}"
    return description


def _config_id(s: dict) -> str:
    # Rotating a key for the same service does not abandon/re-upload its index.
    return hashlib.sha256((s["base_url"] + "\n" + s["bank_prefix"]).encode()).hexdigest()[:16]


def _identity(db: Database) -> str:
    value = _load(db, IDENTITY)
    if not value:
        value = {"id": secrets.token_hex(10)}
        db.execute("INSERT OR IGNORE INTO home (key,value) VALUES (?,?)", (IDENTITY, json.dumps(value)))
        value = _load(db, IDENTITY)
    return value["id"]


def _scope(db: Database, member: str, s: dict, namespace: str) -> tuple[str, str]:
    if namespace not in ("live", "replay"):
        raise HindsightError("没有这种记忆索引范围")
    who = hashlib.sha256(member.encode()).hexdigest()[:12]
    config = _config_id(s)
    bank = f"{s['bank_prefix']}-{_identity(db)}-{who}-{config[:8]}-{namespace}"
    return STATE + config + "." + who + "." + namespace, bank


def _records(db: Database, member: str, memories: list[dict]) -> list[dict]:
    """Check the visibility boundary again; caller may pass a restricted historical subset."""
    allowed = {
        r["id"]: r
        for r in db.all(
            "SELECT * FROM memories WHERE status='active' AND (member=? OR scope='family') AND stance=0", (member,)
        )
    }
    out = []
    for row in memories:
        current = allowed.get(row.get("id"))
        if current is None or any(current.get(k) != row.get(k) for k in ("text", "scope", "updated")):
            continue
        out.append(current)
    return sorted({r["id"]: r for r in out}.values(), key=lambda r: r["id"])


def _item(row: dict) -> dict:
    metadata = {k: str(row.get(k) or "") for k in ("member", "layer", "scope", "source", "quote", "topic")}
    content = row["text"] + (f"\n话题：{row['topic']}" if row.get("topic") else "")
    digest = hashlib.sha256(json.dumps([content, metadata, row.get("created")], sort_keys=True).encode()).hexdigest()
    metadata.update(nookling_memory_id=str(row["id"]), nookling_digest=digest)
    return {
        "content": content,
        "document_id": f"memory-{row['id']}",
        "metadata": metadata,
        "timestamp": datetime.fromtimestamp(row["created"], UTC).isoformat(),
        "context": f"Nookling {row.get('layer', 'experience')}；记录者 {row.get('member', '')}",
    }


async def _request(s: dict, method: str, path: str, body=None, *, missing_ok=False):
    headers = {"Authorization": f"Bearer {s['api_key']}"} if s["api_key"] else {}
    try:
        async with httpx2.AsyncClient(timeout=TIMEOUT, follow_redirects=False, **gateway.http_options()) as client:
            response = await client.request(method, s["base_url"] + path, headers=headers, json=body)
    except httpx2.HTTPError:
        raise HindsightError("连不上 Hindsight 服务，检查地址、服务状态和网络") from None
    if missing_ok and response.status_code == 404:
        return {}
    if response.status_code not in (200, 201, 202, 204):
        # Never echo a server response: it can contain retained text or credentials.
        if response.status_code == 402:
            raise HindsightError(BALANCE_LOW, 402)
        raise HindsightError(f"Hindsight 请求失败（HTTP {response.status_code}）", response.status_code)
    if not response.content:
        return {}
    try:
        result = response.json()
    except ValueError:
        raise HindsightError("Hindsight 返回的不是 JSON") from None
    if isinstance(result, dict) and result.get("success") is False:
        raise HindsightError("Hindsight 未完成这次操作")
    return result


def _path(bank: str) -> str:
    return "/v1/default/banks/" + quote(bank, safe="")


def _low_balance(operation: dict) -> bool:
    """Classify provider failures without persisting or displaying their potentially private messages."""
    for key in ("error_message", "error", "message"):
        text = operation.get(key)
        if isinstance(text, str) and re.search(
            r"insufficient[ _-]+(?:balance|credit|funds)|credit balance.*too low|payment required|"
            r"(?:http|status(?:[ _-]+code)?)[\s:=\"']*402\b|余额不足",
            text,
            re.I,
        ):
            return True
    return False


def _checkpoint(operation: dict, pending: dict[str, str]) -> set[str]:
    """Only exact document commit checkpoints count; numeric progress is not evidence of which docs landed."""
    meta = operation.get("result_metadata")
    ids = meta.get("facts_committed_document_ids") if isinstance(meta, dict) else None
    return {doc for doc in ids if isinstance(doc, str) and doc in pending} if isinstance(ids, list) else set()


async def _failed_progress(s: dict, bank: str, operation: dict, pending: dict[str, str]) -> tuple[set[str], bool, bool]:
    """Read a failed batch's own and child checkpoints, without running or retrying any model operation.

    Hindsight currently exposes this resumability checkpoint in result_metadata (an internal/versioned
    field). If it is absent or changes shape, documents stay incomplete rather than being guessed complete.
    """
    committed = _checkpoint(operation, pending)
    low_balance = _low_balance(operation)
    children = operation.get("child_operations") or []
    if not isinstance(children, list):
        return committed, low_balance, True
    candidates = {}
    for child in children:
        if not isinstance(child, dict):
            continue
        op_id = child.get("operation_id") or child.get("id")
        if isinstance(op_id, str) and op_id and op_id != operation.get("operation_id"):
            candidates[op_id] = child
        committed |= _checkpoint(child, pending)
        low_balance |= _low_balance(child)
    # One submitted batch is bounded; a malformed response cannot cause unlimited requests.
    unfinished = len(candidates) > BATCH
    semaphore = asyncio.Semaphore(8)

    async def read_child(op_id, summary):
        async with semaphore:
            try:
                detail = await _request(s, "GET", _path(bank) + "/operations/" + quote(op_id, safe=""), missing_ok=True)
            except HindsightError:
                detail = {}
        if not isinstance(detail, dict) or detail.get("operation_id", op_id) != op_id:
            detail = {}
        state = detail.get("status") or summary.get("status")
        return _checkpoint(detail, pending), _low_balance(detail), state not in TERMINAL

    results = await asyncio.gather(*(read_child(op_id, row) for op_id, row in list(candidates.items())[:BATCH]))
    for done, credit_error, still_running in results:
        committed |= done
        low_balance |= credit_error
        unfinished |= still_running
    return committed, low_balance, unfinished


async def sync(db: Database, member_id: str, memories: list[dict], *, namespace="live") -> None:
    s = settings(db)
    key, bank = _scope(db, member_id, s, namespace)
    state = _load(db, key) or {"bank": bank, "documents": {}, "namespace": namespace}
    items = {_item(m)["document_id"]: _item(m) for m in _records(db, member_id, memories)}
    wanted = {doc: item["metadata"]["nookling_digest"] for doc, item in items.items()}
    state["total"] = len(wanted)
    try:
        if pending := state.get("pending"):
            result = await _request(
                s, "GET", _path(bank) + "/operations/" + quote(pending["id"], safe=""), missing_ok=True
            )
            status_ = (result.get("status") or "") if isinstance(result, dict) else ""
            if status_ in RUNNING:
                raise HindsightError("Hindsight 正在建立索引，这次先用内置记忆；下次会继续检查")
            if status_ in ("not_found", ""):
                # The service forgot the job (reset/pruned history): only our derived bank is discarded.
                # A clean rebuild also removes partially retained documents no longer in the manifest.
                await _request(s, "DELETE", _path(bank), missing_ok=True)
                state.update(documents={}, created=False)
                state.pop("pending", None)
                _save(db, key, state)
                raise HindsightError("Hindsight 索引任务已失效，已清理派生索引，下次会重新建立")
            if status_ == "completed":
                committed, low_balance, unfinished = set(pending["documents"]), False, False
            else:
                committed, low_balance, unfinished = await _failed_progress(s, bank, result, pending["documents"])
            # A terminal failed retain can have committed many documents. Keep their original submitted
            # hashes; next sync still deletes them if text changed or visibility was revoked in the meantime.
            state["documents"].update(
                {doc: digest if doc in committed else "incomplete" for doc, digest in pending["documents"].items()}
            )
            if not unfinished:
                state.pop("pending", None)
            _save(db, key, state)
            if low_balance:
                raise HindsightError(BALANCE_LOW, 402)
            if unfinished:
                raise HindsightError("Hindsight 的部分子任务尚未结束或状态未能确认，已保留进度，暂不重新提交")
            if status_ != "completed":
                raise HindsightError("Hindsight 索引任务未完成，已保留已提交的文档；下次仅清理并重试未完成部分")
        obsolete = [doc for doc, digest in state["documents"].items() if wanted.get(doc) != digest]
        # Revocation precedes additions. Never query an index with failed deletions.
        for doc in obsolete:
            await _request(s, "DELETE", _path(bank) + "/documents/" + quote(doc, safe=""), missing_ok=True)
            state["documents"].pop(doc, None)
            _save(db, key, state)
        missing = [doc for doc in wanted if state["documents"].get(doc) != wanted[doc]]
        if missing:
            if not state.get("created"):
                await _request(s, "PUT", _path(bank), {"name": "Nookling memory index"})
                state["created"] = True
                _save(db, key, state)
            batch = missing[:BATCH]
            result = await _request(
                s, "POST", _path(bank) + "/memories", {"items": [items[doc] for doc in batch], "async": True}
            )
            op = result.get("operation_id") if isinstance(result, dict) else None
            if not op:
                # Sync retain responses have success+items_count; never mistake arbitrary 200 JSON for completion.
                if (
                    not isinstance(result, dict)
                    or result.get("success") is not True
                    or result.get("items_count") != len(batch)
                ):
                    raise HindsightError("Hindsight 没有返回可核对的索引任务")
                state["documents"].update({doc: wanted[doc] for doc in batch})
            else:
                state["pending"] = {"id": str(op), "documents": {doc: wanted[doc] for doc in batch}}
            _save(db, key, state)
            if op or len(missing) > len(batch):
                raise HindsightError("Hindsight 正在建立索引，这次先用内置记忆；下次会继续检查")
        state.update(last_sync=time.time(), last_error="")
        _save(db, key, state)
    except HindsightError as e:
        state["last_error"] = str(e)
        _save(db, key, state)
        raise


def _source_ids(response: dict, allowed: dict[str, dict]) -> list[int]:
    """Resolve graph observations through exact provenance, never approximate generated text."""
    results = response.get("results")
    if not isinstance(results, list):
        raise HindsightError("Hindsight 召回结果没有 results 列表")
    facts = response.get("source_facts") or {}
    if not isinstance(facts, dict):
        raise HindsightError("Hindsight 来源信息格式不对")
    ids = []

    def take(fact):
        if not isinstance(fact, dict):
            return
        doc = fact.get("document_id")
        original = allowed.get(doc) if isinstance(doc, str) else None
        meta = fact.get("metadata") or {}
        if original and isinstance(meta, dict):
            digest = meta.get("nookling_digest")
            if digest and digest != original["metadata"]["nookling_digest"]:
                return
            mid = int(original["metadata"]["nookling_memory_id"])
            if mid not in ids:
                ids.append(mid)

    for result in results:
        take(result)
        if isinstance(result, dict):
            for source in result.get("source_fact_ids") or []:
                take(facts.get(str(source)))
    if results and not ids:
        raise HindsightError("Hindsight 召回结果无法对应到仍可见的原始记忆")
    return ids


async def recall(db: Database, member_id: str, about: str, memories: list[dict], *, namespace="live") -> list[int]:
    started = time.perf_counter()
    trace = {"cache_hit": False}
    trace_key = (str(db.path.resolve()), member_id, namespace)
    s = settings(db)
    key, bank = _scope(db, member_id, s, namespace)
    rows = _records(db, member_id, memories)
    if not rows or not about.strip():
        return []
    allowed = {item["document_id"]: item for item in map(_item, rows)}
    state = _load(db, key)
    expected = {doc: item["metadata"]["nookling_digest"] for doc, item in allowed.items()}
    if state.get("pending") or state.get("documents") != expected:
        raise HindsightError("记忆索引尚未同步，这次先用内置记忆")
    member_names = {r["id"]: r["name"] for r in db.all("SELECT id,name FROM members")}
    names = list(member_names.values())
    cache_key = hashlib.sha256(
        json.dumps([str(db.path.resolve()), bank, expected, about, s, names], sort_keys=True).encode()
    ).hexdigest()
    cached = _recall_cache.get(cache_key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        _recall_cache.move_to_end(cache_key)
        _diagnostics[trace_key] = {
            "cache_hit": True,
            "total_ms": (time.perf_counter() - started) * 1000,
            "selected": len(cached[1]),
        }
        return cached[1].copy()
    try:
        remote_started = time.perf_counter()
        response = await _request(
            s,
            "POST",
            _path(bank) + "/memories/recall",
            {
                "query": about[-ABOUT_CHARS:],
                "budget": s["budget"],
                "max_tokens": s["max_tokens"],
                "include": {"source_facts": {"max_tokens": s["max_tokens"]}},
            },
        )
        if not isinstance(response, dict):
            raise HindsightError("Hindsight 召回结果格式不对")
        trace["hindsight_ms"] = (time.perf_counter() - remote_started) * 1000
        # Scope/text may have changed while the server was searching.
        current = {item["document_id"]: item for item in map(_item, _records(db, member_id, rows))}
        ids = _source_ids(response, current)
        trace["graph_sources"] = len(ids)
        if s.get("rerank_url"):
            rank_started = time.perf_counter()
            current_rows = _records(db, member_id, rows)
            pool = selection.candidate_pool(current_rows, about, ids, names)
            scores = await _rank_originals(s, about, pool, member_names=member_names, member_id=member_id)
            trace.update(original_rerank_ms=(time.perf_counter() - rank_started) * 1000, original_pool=len(pool))
            if s.get("evidence_url"):
                from . import evidence

                evidence_started = time.perf_counter()
                checked = selection.evidence_pool(pool, about, scores, ids, names)
                by_id = {r["id"]: r for r in pool}
                anchors = [by_id[mid] for mid in ids if mid in by_id][:2]
                decision_trace = {}
                try:
                    support = await evidence.judge(
                        s["evidence_url"],
                        about,
                        checked,
                        anchors,
                        reader=member_names.get(member_id, ""),
                        names=member_names,
                        trace=decision_trace,
                    )
                except evidence.EvidenceError as exc:
                    raise HindsightError(str(exc)) from None
                # A source can be a necessary identity/cause/update without answering the whole question alone.
                # Ground the topic in corroborated evidence, then protect its directly linked source details.
                # Topic rarity is measured in the authorized corpus, not the deliberately topic-heavy shortlist.
                ids = selection.select_supported(current_rows, about, support, scores, ids, names)
                trace.update(
                    evidence_ms=(time.perf_counter() - evidence_started) * 1000,
                    evidence_pool=len(checked),
                    positive_decisions=sum(p >= 0.5 for p in support.values()),
                    selected_after_evidence=len(ids),
                    evidence=decision_trace,
                )
            else:
                ids = selection.select(pool, about, scores, names)
        # A model request may overlap revocation or a text edit. Revalidate even the locally added sources.
        still_visible = {r["id"] for r in _records(db, member_id, rows)}
        ids = [mid for mid in ids if mid in still_visible]
        if len(still_visible) == len(rows):
            _recall_cache[cache_key] = (time.monotonic(), ids.copy())
            _recall_cache.move_to_end(cache_key)
            while len(_recall_cache) > 128:
                _recall_cache.popitem(last=False)
        trace.update(total_ms=(time.perf_counter() - started) * 1000, selected=len(ids))
        _diagnostics[trace_key] = trace
        return ids
    except HindsightError as e:
        if e.status == 404:  # external index was reset; rebuild it next time
            state.update(documents={}, created=False)
        state["last_error"] = str(e)
        _save(db, key, state)
        raise


def last_diagnostics(db: Database, member_id: str, *, namespace="live") -> dict:
    """Process-local timings/counts only, for diagnostics; never stores a question or memory text."""
    return dict(_diagnostics.get((str(db.path.resolve()), member_id, namespace), {}))


async def _rank_originals(
    s: dict, about: str, rows: list[dict], *, member_names: dict | None = None, member_id: str = ""
) -> dict[int, float]:
    """TEI-compatible local reranking; never forward the Hindsight service credential to another endpoint."""
    import math

    scores = {}
    member_names = member_names or {}
    question = f"{member_names[member_id]}想起自己经历或听说的事：{about}" if member_id in member_names else about
    async with httpx2.AsyncClient(timeout=15.0, follow_redirects=False, **gateway.http_options()) as client:
        for offset in range(0, len(rows), 100):
            batch = rows[offset : offset + 100]
            try:
                response = await client.post(
                    s["rerank_url"] + "/rerank",
                    json={
                        "query": question[-ABOUT_CHARS:],
                        "texts": [
                            f"{member_names.get(r.get('member'), '家庭')}记录：{r['text']}"
                            if member_names
                            else r["text"]
                            for r in batch
                        ],
                        "raw_scores": False,
                        "truncate": True,
                    },
                )
                response.raise_for_status()
                results = response.json()
            except (httpx2.HTTPError, ValueError):
                raise HindsightError("原文精排服务不可用，检查服务地址和运行状态") from None
            if not isinstance(results, list) or len(results) != len(batch):
                raise HindsightError("原文精排服务返回了不完整的排序")
            seen = set()
            for result in results:
                if not isinstance(result, dict):
                    raise HindsightError("原文精排服务返回了无效的分数或来源")
                index, score = result.get("index"), result.get("score")
                if (
                    type(index) is not int
                    or index not in range(len(batch))
                    or index in seen
                    or type(score) not in (int, float)
                    or not math.isfinite(score)
                    or not 0 <= score <= 1
                ):
                    raise HindsightError("原文精排服务返回了无效的分数或来源")
                seen.add(index)
                scores[batch[index]["id"]] = float(score)
    return scores


def status(db: Database) -> dict:
    prefix = STATE + _config_id(settings(db)) + "."
    rows = [json.loads(r["value"]) for r in db.all("SELECT value FROM home WHERE key LIKE ?", (prefix + "%",))]
    live = [r for r in rows if r.get("namespace") == "live"]
    return {
        "members": len(live),
        "documents": sum(sum(digest != "incomplete" for digest in r.get("documents", {}).values()) for r in live),
        "pending": sum(bool(r.get("pending")) for r in live),
        "last_sync": max((r.get("last_sync", 0) for r in live), default=0),
        "last_error": next((r["last_error"] for r in reversed(live) if r.get("last_error")), ""),
    }


class Settings:
    @staticmethod
    def view(db: Database) -> dict:
        s = settings(db)
        key = s.pop("api_key")
        return {
            **s,
            "key_hint": f"…{key[-4:]}" if len(key) >= 8 else ("已填" if key else ""),
            "where": where(db),
            "status": status(db),
            "workers": relay.workers(db),
            "relay_token": relay.token(db),
            "relay_model": relay.MODEL,
        }

    @staticmethod
    def change(db: Database, body: dict) -> dict:
        s = settings(db)
        if "worker" in body:
            cid = body["worker"]
            if cid in (None, "", 0):
                s["worker"] = None
            else:
                conn = connections.get(db, int(cid))
                if conn is None:
                    raise ValueError("没有这个连接")
                if why := relay.why_not(conn):
                    raise ValueError(f"「{conn['name']}」{why}")
                s["worker"] = conn["id"]
        if body.get("new_relay_token"):
            relay.token(db, new=True)
        for field in ("rerank_url", "evidence_url"):
            if field not in body:
                continue
            url = str(body[field] or "").strip().rstrip("/")
            parsed = urlparse(url)
            if url and (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("原文精排和证据判断填写 http:// 或 https:// 服务地址，留空则关闭")
            s[field] = url
        if s.get("evidence_url") and not s.get("rerank_url"):
            raise ValueError("证据判断需要先配置原文精排服务")
        if "base_url" in body:
            url = str(body["base_url"] or "").strip().rstrip("/")
            u = urlparse(url)
            if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment:
                raise ValueError("填写 Hindsight 的 http:// 或 https:// 服务地址，凭证放在 key 栏")
            s["base_url"] = url
        if body.get("api_key"):
            s["api_key"] = str(body["api_key"]).strip()[:500]
        if body.get("clear_key"):
            s["api_key"] = ""
        if "bank_prefix" in body:
            prefix = str(body["bank_prefix"] or "").strip()
            if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,29}", prefix):
                raise ValueError("记忆库前缀用 1–30 个英文字母、数字、下划线或短横线，并以字母开头")
            s["bank_prefix"] = prefix
        if "budget" in body:
            if body["budget"] not in ("low", "mid", "high"):
                raise ValueError("检索深度选择 low、mid 或 high")
            s["budget"] = body["budget"]
        if "max_tokens" in body:
            try:
                count = int(body["max_tokens"])
            except (TypeError, ValueError):
                raise ValueError("召回长度填写 256–8192 的整数") from None
            if not 256 <= count <= 8192:
                raise ValueError("召回长度填写 256–8192 的整数")
            s["max_tokens"] = count
        _save(db, KEY, s)
        return Settings.view(db)


async def try_out(db: Database) -> dict:
    """Only synthetic facts in a disposable bank: no family memories or actor state are submitted."""
    s = settings(db)
    await _request(s, "GET", "/health")
    bank = f"{s['bank_prefix']}-check-{secrets.token_hex(12)}"
    items = [
        _item({"id": n, "text": text, "created": 1800000000, "member": "fixture", "layer": "experience"})
        for n, text in enumerate(
            ("测试角色小蓝想养薄荷，但书桌旁没有空位。", "测试角色小蓝后来移走书桌旁的矮柜，腾出了放花盆的位置。"), 1
        )
    ]
    try:
        await _request(s, "PUT", _path(bank), {"name": "Nookling synthetic check"})
        result = await _request(s, "POST", _path(bank) + "/memories", {"items": items, "async": False})
        if not isinstance(result, dict) or result.get("success") is not True:
            raise HindsightError("Hindsight 没有确认测试记忆写入成功")
        recalled = await _request(
            s,
            "POST",
            _path(bank) + "/memories/recall",
            {
                "query": "小蓝现在为什么可以尝试养薄荷？",
                "budget": "mid",
                "max_tokens": 2048,
                "include": {"source_facts": {"max_tokens": 2048}},
            },
        )
        ids = _source_ids(recalled, {item["document_id"]: item for item in items})
        if set(ids) != {1, 2}:
            raise HindsightError("服务可连接，但未同时找回愿望与条件变化这两条测试记忆")
        return {
            "ok": True,
            "retained": len(items),
            "recalled": len(ids),
            "cleanup": True,
            "summary": "虚构样例已完成写入、关联召回和来源核对；不代表真实生活效果已经验证。",
        }
    finally:
        try:
            await _request(s, "DELETE", _path(bank), missing_ok=True)
        except HindsightError:
            raise HindsightError(f"测试结束，但临时记忆库 {bank} 未能清理，请检查服务后删除它") from None


PLUGIN = Plugin(
    name="hindsight",
    title="Hindsight 记忆",
    tagline="按经历、关系和时间找回原来的事",
    about="连接 Hindsight 服务建立关联索引；原始记忆、权限和来源仍由小窝保管。启用后在引擎中选择才会同步。"
    "建索引时要用模型抽取记忆：可以选家里的一个连接来处理，花费记在它的账上。",
    i18n={
        "en": {
            "title": "Hindsight memory",
            "tagline": "Recall experiences through relations and time",
            "about": "A derived Hindsight index. Nookling retains the authoritative memories and permissions. "
            "Enable and select the engine to sync; service models and costs are configured separately.",
        }
    },
    settings=Settings,
    engines={
        "hindsight": Engine(
            "recall",
            "Hindsight",
            "经历、关系与时间的关联召回，原文由小窝核对",
            recall,
            where=where,
            sync=sync,
            status=status,
        )
    },
)

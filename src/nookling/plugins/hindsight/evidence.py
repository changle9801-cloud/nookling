"""Check canonical sources for question-specific evidence without modifying memory or credentials."""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime
from urllib.parse import urlparse

import httpx2

from ... import gateway

MODEL = "hs-decide-1-flash"
BATCH_SIZE = 8
CONCURRENCY = 2
REQUEST_TIMEOUT = 15.0
TOTAL_TIMEOUT = 20.0
QUERY_CHARS = 1600
MAX_PAYLOAD_CHARS = 24000  # A preflight heuristic, not a token estimate; sources are never truncated.
ERROR = "原文证据判断未完成，请检查本机服务后重试"
TASK = "Showing this memory to someone answering the question would help them, rather than distract them."


class EvidenceError(ValueError):
    """A sanitized failure; callers must not treat it as a successful negative judgement."""


def _too_long(response: httpx2.Response) -> bool:
    """Inspect only machine-readable error codes; never expose a service error body."""
    if response.status_code != 400:
        return False
    try:
        value = response.json()
    except ValueError:
        return False
    if not isinstance(value, dict):
        return False
    error = value.get("error")
    codes = [value.get("code"), value.get("type")]
    if isinstance(error, dict):
        codes.extend((error.get("code"), error.get("type")))
    elif isinstance(error, str):
        codes.append(error)
    detail = value.get("detail")
    if isinstance(detail, dict):
        codes.append(detail.get("error_type"))
    return "max_tokens_exceeded" in codes


def _answers(response: dict, keys: dict[str, int]) -> dict[int, float]:
    answers = response.get("answers") if isinstance(response, dict) else None
    if not isinstance(answers, dict) or set(answers) != set(keys):
        raise EvidenceError(ERROR)
    scores = {}
    for key, mid in keys.items():
        answer = answers[key]
        if not isinstance(answer, dict) or answer.get("type") != "noul":
            raise EvidenceError(ERROR)
        score = answer.get("noul")
        if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
            raise EvidenceError(ERROR)
        scores[mid] = float(score)
    return scores


async def judge(base_url, query, rows, anchors, *, reader="", names=None, trace=None) -> dict[int, float]:
    """Return per-source relevance; one failed batch fails the whole judgement, never a partial result.

    ``anchors`` remains for caller compatibility but is deliberately not sent: each question carries its
    own complete memory, without a shared source pool that could lend another record's evidence to it.
    The only accepted output is numeric judgement; no instructions or actions returned by a model run.
    """
    try:
        if trace is not None:
            trace.update(requests=0, input_tokens=0)
        names = names or {}
        parsed = urlparse(base_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise EvidenceError(ERROR)
        if not isinstance(names, dict) or not isinstance(query, str):
            raise EvidenceError(ERROR)
        rows = list(rows)
        if any(type(row.get("id")) is not int for row in rows) or len({row["id"] for row in rows}) != len(rows):
            raise EvidenceError(ERROR)

        def document(row):
            if not isinstance(row["text"], str):
                raise EvidenceError(ERROR)
            recorder = row.get("member") or row.get("recorder") or "家庭"
            return {"recorder": names.get(recorder, recorder), "text": row["text"]}

        originals = {row["id"]: document(row) for row in rows}
        if not rows:
            return {}
        state = (
            f"Current date: {datetime.now(UTC).date().isoformat()}\n"
            f"Reader: {names.get(reader, reader)}\nQuestion: {query[-QUERY_CHARS:]}"
        )
        semaphore = asyncio.Semaphore(CONCURRENCY)
        async with asyncio.timeout(TOTAL_TIMEOUT):
            async with httpx2.AsyncClient(
                timeout=REQUEST_TIMEOUT,
                follow_redirects=False,
                **gateway.http_options(),
            ) as client:

                async def batch(items):
                    keys = {f"D{i}": row["id"] for i, row in enumerate(items)}
                    body = {
                        "model": MODEL,
                        "state": state,
                        "questions": {
                            key: {
                                "type": "noul",
                                "instructions": {
                                    "task": TASK,
                                    "memory": originals[mid]["text"],
                                    "recorder": originals[mid]["recorder"],
                                },
                            }
                            for key, mid in keys.items()
                        },
                    }

                    async def split():
                        if len(items) < 2:
                            raise EvidenceError(ERROR)
                        middle = len(items) // 2
                        return {**await batch(items[:middle]), **await batch(items[middle:])}

                    if len(items) > 1 and len(json.dumps(body, ensure_ascii=False)) > MAX_PAYLOAD_CHARS:
                        return await split()
                    async with semaphore:
                        if trace is not None:
                            trace["requests"] += 1
                        async with asyncio.timeout(REQUEST_TIMEOUT):
                            response = await client.post(base_url.rstrip("/") + "/v1/systemone", json=body)
                    if _too_long(response):
                        return await split()
                    if response.status_code != 200:
                        raise EvidenceError(ERROR)
                    result = response.json()
                    usage = result.get("usage") if isinstance(result, dict) else None
                    tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
                    if trace is not None and type(tokens) is int and tokens >= 0:
                        trace["input_tokens"] += tokens
                    return _answers(result, keys)

                async with asyncio.TaskGroup() as group:
                    tasks = [
                        group.create_task(batch(rows[i : i + BATCH_SIZE])) for i in range(0, len(rows), BATCH_SIZE)
                    ]
                return {mid: score for task in tasks for mid, score in task.result().items()}
    except Exception:
        raise EvidenceError(ERROR) from None

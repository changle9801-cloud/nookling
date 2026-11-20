"""Hindsight derives associations without becoming the source of truth or crossing privacy boundaries."""

import asyncio
import json

import httpx2
import pytest

from nookling import engines, gateway, members, memory, owner, plugins
from nookling.db import Database
from nookling.plugins import hindsight
from nookling.plugins.hindsight import evidence, selection


class Service:
    def __init__(self):
        self.calls = []
        self.banks = {}
        self.jobs = {}
        self.operation_details = {}
        self.waiting = False
        self.missing_job = False
        self.fail_delete = False
        self.bad_sources = False
        self.after_recall = None

    def handle(self, request):
        method, path = request.method, request.url.path
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path, body))
        if path == "/health":
            return httpx2.Response(200, json={"status": "healthy"})
        parts = path.split("/")
        bank = parts[4]
        suffix = "/".join(parts[5:])
        if method == "PUT" and not suffix:
            self.banks.setdefault(bank, {})
            return httpx2.Response(200, json={"bank_id": bank})
        if method == "DELETE" and not suffix:
            if self.fail_delete:
                return httpx2.Response(500, text="private content must not be displayed")
            self.banks.pop(bank, None)
            return httpx2.Response(200, json={"success": True})
        if method == "DELETE" and suffix.startswith("documents/"):
            if self.fail_delete:
                return httpx2.Response(500, text="private content must not be displayed")
            self.banks[bank].pop(parts[-1], None)
            return httpx2.Response(200, json={"success": True})
        if method == "POST" and suffix == "memories":
            if body.get("async"):
                op = str(len(self.jobs) + 1)
                self.jobs[op] = (bank, body["items"])
                return httpx2.Response(202, json={"success": True, "operation_id": op})
            self.banks[bank].update({item["document_id"]: item for item in body["items"]})
            return httpx2.Response(200, json={"success": True, "items_count": len(body["items"])})
        if method == "GET" and suffix.startswith("operations/"):
            if parts[-1] in self.operation_details:
                return httpx2.Response(200, json=self.operation_details[parts[-1]])
            if self.missing_job:
                return httpx2.Response(404, json={"detail": "operation not found"})
            if self.waiting:
                return httpx2.Response(200, json={"status": "processing"})
            _, items = self.jobs[parts[-1]]
            self.banks[bank].update({item["document_id"]: item for item in items})
            return httpx2.Response(200, json={"status": "completed"})
        if method == "POST" and suffix == "memories/recall":
            if self.bad_sources:
                response = {"results": [{"document_id": "memory-99999", "text": "fabricated"}]}
            else:
                facts = {
                    f"fact-{i}": {"document_id": doc, "metadata": item["metadata"]}
                    for i, (doc, item) in enumerate(self.banks[bank].items())
                }
                response = {"results": [{"id": "observation", "source_fact_ids": list(facts)}], "source_facts": facts}
            if self.after_recall:
                self.after_recall()
            return httpx2.Response(200, json=response)
        raise AssertionError((method, path, body))


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(hindsight, "_recall_cache", type(hindsight._recall_cache)())
    db = Database.open(tmp_path)
    owner.set_up(db, "测试", "test-password")
    a, b = [members.add(db, {"name": n}) for n in ("小蓝", "小红")]
    plugins.switch(db, "hindsight", True)
    service = Service()
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(service.handle))
    yield db, a, b, service
    db.close()


def synced(db, member, rows, **kw):
    try:
        asyncio.run(hindsight.sync(db, member, rows, **kw))
    except hindsight.HindsightError as e:
        assert "正在建立索引" in str(e)
        asyncio.run(hindsight.sync(db, member, rows, **kw))


def test_disabled_or_unselected_plugin_does_not_send_any_memory(home):
    db, a, _, service = home
    memory.add(db, a["id"], "experience", "桌边放不下花盆")
    asyncio.run(memory.remember(db, a["id"], "桌边放不下"))
    assert not service.calls
    engines.choose(db, "recall", "hindsight")
    plugins.switch(db, "hindsight", False)
    asyncio.run(memory.remember(db, a["id"], "桌边放不下"))
    assert not service.calls


def test_async_indexing_falls_back_then_maps_graph_sources_to_original_memories(home):
    db, a, _, service = home
    first = memory.add(db, a["id"], "experience", "想养薄荷但花盆放不下")
    second = memory.add(db, a["id"], "experience", "后来移走了矮柜")
    engines.choose(db, "recall", "hindsight")
    asyncio.run(memory.remember(db, a["id"], "准备养植物"))
    assert not any(path.endswith("/recall") for _, path, _ in service.calls)
    picks = asyncio.run(memory.remember(db, a["id"], "准备养植物"))
    assert {p["id"] for p in picks} == {first["id"], second["id"]}
    posts = sum(method == "POST" and path.endswith("/memories") for method, path, _ in service.calls)
    asyncio.run(memory.remember(db, a["id"], "准备养植物"))
    assert posts == sum(method == "POST" and path.endswith("/memories") for method, path, _ in service.calls)
    assert hindsight.status(db)["documents"] == 2


def test_each_member_and_replay_has_a_separate_bank_and_only_allowed_documents(home):
    db, a, b, service = home
    mine = memory.add(db, a["id"], "experience", "小蓝的私事")
    other = memory.add(db, b["id"], "experience", "小红的秘密")
    shared = memory.add(db, b["id"], "experience", "大家知道的植物", scope="family")
    synced(db, a["id"], [mine, other, shared])  # malicious caller cannot widen visibility
    synced(db, b["id"], memory.candidates(db, b["id"]))
    synced(db, a["id"], [mine], namespace="replay")
    assert len(service.banks) == 3
    contents = [set(items) for items in service.banks.values()]
    assert {f"memory-{mine['id']}", f"memory-{shared['id']}"} in contents
    assert {f"memory-{other['id']}", f"memory-{shared['id']}"} in contents
    assert {f"memory-{mine['id']}"} in contents


def test_changes_delete_old_sources_before_retain_and_revocation_removes_remote_document(home):
    db, a, b, service = home
    first = memory.add(db, a["id"], "knowledge", "喜欢蓝色")
    shared = memory.add(db, b["id"], "experience", "大家看过的植物", scope="family")
    synced(db, a["id"], memory.candidates(db, a["id"]))
    start = len(service.calls)
    memory.change(db, first["id"], {"text": "喜欢绿色"})
    memory.change(db, shared["id"], {"scope": "private"})
    synced(db, a["id"], memory.candidates(db, a["id"]))
    relevant = [(method, path) for method, path, _ in service.calls[start:] if method in ("POST", "DELETE")]
    assert [m for m, _ in relevant[:3]] == ["DELETE", "DELETE", "POST"]
    items = next(iter(service.banks.values()))
    assert set(items) == {f"memory-{first['id']}"}
    assert items[f"memory-{first['id']}"]["content"] == "喜欢绿色"


def test_failed_revocation_never_queries_stale_index_and_does_not_echo_private_errors(home):
    db, a, _, service = home
    old = memory.add(db, a["id"], "experience", "旧秘密")
    synced(db, a["id"], [old])
    memory.remove(db, old["id"])
    service.fail_delete = True
    with pytest.raises(hindsight.HindsightError, match="HTTP 500") as error:
        asyncio.run(hindsight.sync(db, a["id"], []))
    assert "private content" not in str(error.value)
    assert not any(path.endswith("/recall") for _, path, _ in service.calls)


def test_pending_job_is_not_ready_and_can_be_resumed_after_restart(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "想种薄荷")
    service.waiting = True
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    assert hindsight.status(db)["pending"] == 1
    service.waiting = False
    asyncio.run(hindsight.sync(db, a["id"], [item]))
    assert hindsight.status(db)["pending"] == 0


def test_failed_batch_keeps_exact_parent_and_child_commits_and_retries_only_unknown_docs(home):
    db, a, _, service = home
    rows = [memory.add(db, a["id"], "experience", text) for text in ("想种薄荷", "腾出了空位", "选了一个小花盆")]
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], rows))
    op_id = next(iter(service.jobs))
    bank, items = service.jobs[op_id]
    first, second, third = [item["document_id"] for item in items]
    service.banks[bank].update({item["document_id"]: item for item in items[:2]})
    service.operation_details[op_id] = {
        "operation_id": op_id,
        "status": "failed",
        "result_metadata": {"facts_committed_document_ids": [first, "memory-99999", first + "suffix"]},
        "child_operations": [{"operation_id": "child-1", "status": "failed"}],
    }
    service.operation_details["child-1"] = {
        "operation_id": "child-1",
        "status": "failed",
        "result_metadata": {"facts_committed_document_ids": [second, second, None, 3]},
        "error_message": "DeepSeek Error code: 402 Insufficient Balance; private original prompt must not escape",
    }
    with pytest.raises(hindsight.HindsightError, match="模型余额不足") as error:
        asyncio.run(hindsight.sync(db, a["id"], rows))
    assert error.value.status == 402 and "private original prompt" not in str(error.value)
    key, _ = hindsight._scope(db, a["id"], hindsight.settings(db), "live")
    state = hindsight._load(db, key)
    assert state["documents"] == {
        first: items[0]["metadata"]["nookling_digest"],
        second: items[1]["metadata"]["nookling_digest"],
        third: "incomplete",
    }
    assert "pending" not in state
    assert hindsight.status(db)["documents"] == 2
    assert "模型余额不足" in hindsight.status(db)["last_error"]
    start = len(service.calls)
    synced(db, a["id"], rows)
    deletes = [path for method, path, _ in service.calls[start:] if method == "DELETE"]
    batches = [
        body["items"] for method, path, body in service.calls[start:] if method == "POST" and path.endswith("/memories")
    ]
    assert deletes == [hindsight._path(bank) + "/documents/" + third]
    assert [[item["document_id"] for item in batch] for batch in batches] == [[third]]
    assert hindsight.status(db)["documents"] == 3


def test_committed_checkpoint_does_not_override_changed_text_or_revoked_visibility(home):
    db, a, b, service = home
    own = memory.add(db, a["id"], "experience", "想养薄荷")
    shared = memory.add(db, b["id"], "experience", "分享过的植物", scope="family")
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], [own, shared]))
    op_id = next(iter(service.jobs))
    bank, items = service.jobs[op_id]
    service.banks[bank].update({item["document_id"]: item for item in items})
    service.operation_details[op_id] = {
        "status": "failed",
        "result_metadata": {"facts_committed_document_ids": [item["document_id"] for item in items]},
    }
    memory.change(db, own["id"], {"text": "后来改主意想养多肉"})
    memory.change(db, shared["id"], {"scope": "private"})
    current = memory.candidates(db, a["id"])
    with pytest.raises(hindsight.HindsightError, match="保留已提交"):
        asyncio.run(hindsight.sync(db, a["id"], current))
    start = len(service.calls)
    synced(db, a["id"], current)
    deleted = {path.rsplit("/", 1)[-1] for method, path, _ in service.calls[start:] if method == "DELETE"}
    assert deleted == {f"memory-{own['id']}", f"memory-{shared['id']}"}
    assert set(service.banks[bank]) == {f"memory-{own['id']}"}
    assert service.banks[bank][f"memory-{own['id']}"]["content"] == "后来改主意想养多肉"


@pytest.mark.parametrize("metadata", [None, {}, {"facts_committed_document_ids": "memory-1"}, {"processed": 1}])
def test_failed_batch_without_exact_checkpoint_is_still_incomplete(home, metadata):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "想养薄荷")
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    op_id = next(iter(service.jobs))
    service.operation_details[op_id] = {"status": "failed", "result_metadata": metadata, "progress": {"processed": 1}}
    with pytest.raises(hindsight.HindsightError, match="未完成"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    key, _ = hindsight._scope(db, a["id"], hindsight.settings(db), "live")
    assert hindsight._load(db, key)["documents"] == {f"memory-{item['id']}": "incomplete"}
    assert hindsight.status(db)["documents"] == 0


def test_failed_parent_waits_for_still_running_children_without_deleting_or_resubmitting(home):
    db, a, _, service = home
    rows = [memory.add(db, a["id"], "experience", text) for text in ("想种薄荷", "选了小花盆")]
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], rows))
    op_id = next(iter(service.jobs))
    first = f"memory-{rows[0]['id']}"
    second = f"memory-{rows[1]['id']}"
    service.operation_details[op_id] = {
        "status": "failed",
        "result_metadata": {"facts_committed_document_ids": [first]},
        "child_operations": [{"id": "child-running", "status": "processing"}],
    }
    service.operation_details["child-running"] = {"operation_id": "child-running", "status": "processing"}
    start = len(service.calls)
    for _ in range(2):
        with pytest.raises(hindsight.HindsightError, match="子任务尚未结束"):
            asyncio.run(hindsight.sync(db, a["id"], rows))
    assert all(method == "GET" for method, _, _ in service.calls[start:])
    key, _ = hindsight._scope(db, a["id"], hindsight.settings(db), "live")
    assert hindsight._load(db, key)["pending"]["id"] == op_id
    assert hindsight.status(db)["documents"] == 1
    service.operation_details["child-running"] = {
        "operation_id": "child-running",
        "status": "completed",
        "result_metadata": {"facts_committed_document_ids": [second]},
    }
    with pytest.raises(hindsight.HindsightError, match="保留已提交"):
        asyncio.run(hindsight.sync(db, a["id"], rows))
    assert "pending" not in hindsight._load(db, key)
    assert hindsight.status(db)["documents"] == 2


def test_direct_payment_required_response_has_readable_sanitized_error(home, monkeypatch):
    db, _, _, _ = home
    monkeypatch.setattr(
        gateway,
        "transport",
        httpx2.MockTransport(lambda _: httpx2.Response(402, text="secret credential and original memory contents")),
    )
    with pytest.raises(hindsight.HindsightError, match="模型余额不足") as error:
        asyncio.run(hindsight._request(hindsight.settings(db), "GET", "/health"))
    assert error.value.status == 402 and "secret" not in str(error.value)


def test_lost_operation_cleans_only_its_derived_bank_then_rebuilds(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "想种薄荷")
    with pytest.raises(hindsight.HindsightError, match="正在建立索引"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    bank = next(iter(service.banks))
    service.banks[bank]["stale-partial-document"] = {"content": "incomplete old job"}
    service.banks["unrelated-user-bank"] = {"untouched": {}}
    service.missing_job = True
    with pytest.raises(hindsight.HindsightError, match="已失效"):
        asyncio.run(hindsight.sync(db, a["id"], [item]))
    assert bank not in service.banks and "unrelated-user-bank" in service.banks
    service.missing_job = False
    synced(db, a["id"], [item])
    assert set(service.banks[bank]) == {f"memory-{item['id']}"}


def test_unknown_sources_and_scope_change_during_search_are_not_delivered(home):
    db, a, b, service = home
    item = memory.add(db, b["id"], "experience", "分享的事", scope="family")
    synced(db, a["id"], [item])
    service.bad_sources = True
    with pytest.raises(hindsight.HindsightError, match="无法对应"):
        asyncio.run(hindsight.recall(db, a["id"], "事", [item]))
    service.bad_sources = False
    service.after_recall = lambda: memory.change(db, item["id"], {"scope": "private"})
    with pytest.raises(hindsight.HindsightError, match="无法对应"):
        asyncio.run(hindsight.recall(db, a["id"], "事", [item]))


def test_settings_mask_secret_and_validate_destination(home):
    db, _, _, _ = home
    shown = hindsight.Settings.change(db, {"api_key": "secret-123456789", "base_url": "https://memory.example.test/"})
    assert "api_key" not in shown and shown["key_hint"] == "…6789"
    assert shown["base_url"] == "https://memory.example.test"
    assert "服务端配置" in shown["where"]
    for bad in (
        {"base_url": "https://secret@example.test"},
        {"base_url": "file:///x"},
        {"base_url": "https://x.test?key=secret"},
        {"max_tokens": 0},
        {"bank_prefix": "../x"},
        {"budget": "huge"},
    ):
        with pytest.raises(ValueError):
            hindsight.Settings.change(db, bad)
    assert hindsight.Settings.change(db, {"clear_key": True})["key_hint"] == ""


def test_key_rotation_reuses_bank_but_a_different_endpoint_does_not(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "想种薄荷")
    synced(db, a["id"], [item])
    retained = sum(method == "POST" and path.endswith("/memories") for method, path, _ in service.calls)
    hindsight.Settings.change(db, {"api_key": "rotated-service-key"})
    synced(db, a["id"], [item])
    assert retained == sum(method == "POST" and path.endswith("/memories") for method, path, _ in service.calls)
    assert len(service.banks) == 1
    hindsight.Settings.change(db, {"base_url": "http://127.0.0.1:18888"})
    synced(db, a["id"], [item])
    assert len(service.banks) == 2


def test_try_out_uses_only_synthetic_facts_and_deletes_its_bank(home):
    db, a, _, service = home
    memory.add(db, a["id"], "experience", "真实私事不可进入连接测试")
    result = asyncio.run(hindsight.try_out(db))
    assert result == {
        "ok": True,
        "retained": 2,
        "recalled": 2,
        "cleanup": True,
        "summary": "虚构样例已完成写入、关联召回和来源核对；不代表真实生活效果已经验证。",
    }
    assert "真实私事" not in json.dumps(service.calls, ensure_ascii=False)
    assert not service.banks


def test_try_out_cleanup_failure_is_reported(home):
    db, _, _, service = home
    service.fail_delete = True
    with pytest.raises(hindsight.HindsightError, match="未能清理"):
        asyncio.run(hindsight.try_out(db))


def recall_calls(service):
    return sum(path.endswith("/memories/recall") for _, path, _ in service.calls)


def test_small_original_rerank_pool_rescues_remote_omission_without_widening_caller_scope(home, monkeypatch):
    db, a, b, service = home
    event = memory.add(db, a["id"], "experience", "水泵运行时突然停止")
    cause = memory.add(db, a["id"], "experience", "水泵停机因为继电器触点氧化")
    omitted = memory.add(db, a["id"], "experience", "只有我知道的工具箱密码")
    foreign = memory.add(db, b["id"], "experience", "另一个人的私有检修记录")
    synced(db, a["id"], [event, cause])
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test"})
    original_handle = service.handle

    def remote(request):
        response = original_handle(request)
        if request.url.path.endswith("/memories/recall"):
            return httpx2.Response(200, json={"results": [{"document_id": f"memory-{event['id']}"}]})
        return response

    seen = []

    async def rank(settings, query, rows, **kwargs):
        seen.extend(rows)
        return {item["id"]: 0.8 for item in rows}

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(remote))
    monkeypatch.setattr(hindsight, "_rank_originals", rank)
    picked = asyncio.run(hindsight.recall(db, a["id"], "水泵为什么停机", [event, cause, foreign]))
    assert cause["id"] in picked
    assert {item["id"] for item in seen} == {event["id"], cause["id"]}
    assert omitted["id"] not in picked and foreign["id"] not in picked


@pytest.mark.parametrize(
    "payload",
    [
        [{"index": -1, "score": 0.5}, {"index": 1, "score": 0.4}],
        [{"index": 2, "score": 0.5}, {"index": 1, "score": 0.4}],
        [{"index": True, "score": 0.5}, {"index": 0, "score": 0.4}],
        [{"index": "0", "score": 0.5}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": 0.5}, {"index": 0, "score": 0.4}],
        [{"index": 0, "score": float("nan")}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": float("inf")}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": True}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": -0.1}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": 1.1}, {"index": 1, "score": 0.4}],
        [{"index": 0, "score": 0.5}],
        [None, {"index": 1, "score": 0.4}],
        {"results": [{"index": 0, "score": 0.5}, {"index": 1, "score": 0.4}]},
    ],
)
def test_reranker_rejects_malformed_incomplete_or_ambiguous_results(home, monkeypatch, payload):
    db, _, _, _ = home
    response = json.dumps(payload).encode()
    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(lambda _: httpx2.Response(200, content=response)))
    settings = {**hindsight.settings(db), "rerank_url": "http://rank.test"}
    rows = [{"id": 13, "text": "水泵停转"}, {"id": 29, "text": "继电器需要检查"}]
    with pytest.raises(hindsight.HindsightError, match="原文精排"):
        asyncio.run(hindsight._rank_originals(settings, "原因", rows))


def test_reranking_maps_shuffled_batch_indices_and_never_forwards_service_credentials(home, monkeypatch):
    db, _, _, _ = home
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.host == "memory.test":
            return httpx2.Response(200, json={"status": "healthy"})
        body = json.loads(request.content)
        return httpx2.Response(
            200,
            json=[{"index": i, "score": (i + 1) / 101} for i in reversed(range(len(body["texts"])))],
        )

    monkeypatch.setattr(gateway, "transport", httpx2.MockTransport(handle))
    settings = {
        **hindsight.settings(db),
        "base_url": "https://memory.test",
        "rerank_url": "https://rank.test",
        "api_key": "synthetic-service-secret",
    }
    rows = [{"id": 1000 + i, "text": f"试验记录 {i}"} for i in range(103)]
    asyncio.run(hindsight._request(settings, "GET", "/health"))
    scores = asyncio.run(hindsight._rank_originals(settings, "试验", rows))
    assert requests[0].headers["authorization"] == "Bearer synthetic-service-secret"
    rank_requests = requests[1:]
    assert len(rank_requests) == 2
    assert all(request.url.host == "rank.test" and request.url.path == "/rerank" for request in rank_requests)
    assert all("authorization" not in request.headers for request in rank_requests)
    assert all(b"synthetic-service-secret" not in request.content for request in rank_requests)
    assert set(scores) == {item["id"] for item in rows}
    assert scores[1000] == pytest.approx(1 / 101) and scores[1102] == pytest.approx(3 / 101)


@pytest.mark.parametrize("mutation", ["revoke", "edit"])
def test_permission_or_text_change_during_awaited_reranking_is_never_delivered(home, monkeypatch, mutation):
    db, a, b, _ = home
    item = memory.add(db, b["id"], "experience", "共享的水泵检修记录", scope="family")
    synced(db, a["id"], [item])
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test"})

    async def scenario():
        entered, resume = asyncio.Event(), asyncio.Event()

        async def rank(settings, query, rows, **kwargs):
            entered.set()
            await resume.wait()
            return {item["id"]: 0.9 for item in rows}

        monkeypatch.setattr(hindsight, "_rank_originals", rank)
        task = asyncio.create_task(hindsight.recall(db, a["id"], "水泵检修", [item]))
        await asyncio.wait_for(entered.wait(), timeout=2)
        memory.change(db, item["id"], {"scope": "private"} if mutation == "revoke" else {"text": "已撤回旧检修结论"})
        resume.set()
        assert await task == []

    asyncio.run(scenario())
    assert not hindsight._recall_cache


def test_cache_reuses_only_same_query_and_returns_an_independent_list_until_expiry(home, monkeypatch):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "水泵触点修好了")
    synced(db, a["id"], [item])
    ticks = [1000.0]
    monkeypatch.setattr(hindsight.time, "monotonic", lambda: ticks[0])
    first = asyncio.run(hindsight.recall(db, a["id"], "水泵", [item]))
    first.clear()
    assert asyncio.run(hindsight.recall(db, a["id"], "水泵", [item])) == [item["id"]]
    assert recall_calls(service) == 1
    ticks[0] += hindsight.CACHE_SECONDS + 1
    assert asyncio.run(hindsight.recall(db, a["id"], "水泵", [item])) == [item["id"]]
    assert recall_calls(service) == 2


def test_cache_does_not_merge_distinct_queries_with_identical_remote_truncated_suffixes(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "水泵触点修好了")
    synced(db, a["id"], [item])
    suffix = "水" * hindsight.ABOUT_CHARS
    asyncio.run(hindsight.recall(db, a["id"], "甲" + suffix, [item]))
    asyncio.run(hindsight.recall(db, a["id"], "乙" + suffix, [item]))
    assert recall_calls(service) == 2


def test_cache_separates_members_namespaces_and_same_identity_database_copies(home, tmp_path):
    db, a, b, service = home
    shared = memory.add(db, a["id"], "experience", "公共水泵检修完成", scope="family")
    for who in (a, b):
        synced(db, who["id"], [shared])
    synced(db, a["id"], [shared], namespace="replay")
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [shared]))
    asyncio.run(hindsight.recall(db, b["id"], "水泵", [shared]))
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [shared], namespace="replay"))
    copy_path = tmp_path / "copied-home.db"
    db.backup(copy_path)
    copied = Database(copy_path)
    try:
        asyncio.run(hindsight.recall(copied, a["id"], "水泵", [shared]))
    finally:
        copied.close()
    assert recall_calls(service) == 4


def test_cache_invalidates_for_names_settings_and_changed_source_content(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "水泵触点还没修好")
    synced(db, a["id"], [item])
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [item]))
    members.change(db, a["id"], {"name": "小银"})
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [item]))
    hindsight.Settings.change(db, {"budget": "low"})
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [item]))
    changed = memory.change(db, item["id"], {"text": "水泵触点已经修好了"})
    synced(db, a["id"], [changed])
    assert asyncio.run(hindsight.recall(db, a["id"], "水泵", [changed])) == [item["id"]]
    assert recall_calls(service) == 4


def test_cached_shared_memory_is_not_returned_after_permission_withdrawal(home):
    db, a, b, service = home
    own = memory.add(db, a["id"], "experience", "我的工具箱检修记录")
    shared = memory.add(db, b["id"], "experience", "公共检修记录", scope="family")
    original_rows = [own, shared]
    synced(db, a["id"], original_rows)
    assert set(asyncio.run(hindsight.recall(db, a["id"], "检修", original_rows))) == {own["id"], shared["id"]}
    memory.change(db, shared["id"], {"scope": "private"})
    with pytest.raises(hindsight.HindsightError, match="尚未同步"):
        asyncio.run(hindsight.recall(db, a["id"], "检修", original_rows))
    assert recall_calls(service) == 1
    synced(db, a["id"], original_rows)
    assert asyncio.run(hindsight.recall(db, a["id"], "检修", original_rows)) == [own["id"]]


def test_cache_uses_source_metadata_digest_even_when_text_and_ids_are_unchanged(home):
    db, a, _, service = home
    item = memory.add(db, a["id"], "experience", "水泵检查完成", quote="早期测量", source="note:first")
    synced(db, a["id"], [item])
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [item]))
    db.execute("UPDATE memories SET quote=?, source=? WHERE id=?", ("复测结果", "note:rechecked", item["id"]))
    updated = memory.get(db, item["id"])
    assert updated["id"] == item["id"] and updated["text"] == item["text"]
    synced(db, a["id"], [updated])
    asyncio.run(hindsight.recall(db, a["id"], "水泵", [updated]))
    assert recall_calls(service) == 2


def test_evidence_settings_require_reranking_and_invalid_changes_are_atomic(home):
    db, _, _, _ = home
    before = hindsight.settings(db)
    with pytest.raises(ValueError, match="需要先配置原文精排"):
        hindsight.Settings.change(db, {"evidence_url": "http://evidence.test"})
    assert hindsight.settings(db) == before
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test", "evidence_url": "http://evidence.test"})
    configured = hindsight.settings(db)
    with pytest.raises(ValueError, match="需要先配置原文精排"):
        hindsight.Settings.change(db, {"rerank_url": ""})
    assert hindsight.settings(db) == configured
    shown = hindsight.Settings.change(db, {"rerank_url": "", "evidence_url": ""})
    assert shown["rerank_url"] == shown["evidence_url"] == ""


@pytest.mark.parametrize("judgement", ["empty", "unrelated"])
def test_evidence_empty_selection_is_not_replaced_by_native_fill(home, monkeypatch, judgement):
    db, a, _, _ = home
    item = memory.add(db, a["id"], "knowledge", "主人喜欢早晨喝温水", about="owner")
    synced(db, a["id"], [item])
    engines.choose(db, "recall", "hindsight")
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test", "evidence_url": "http://evidence.test"})
    seen = []

    async def rank(settings, query, rows, **kwargs):
        return {item["id"]: 0.95 for item in rows}

    async def judge(url, query, rows, anchors, **kwargs):
        seen.append(url)
        return {} if judgement == "empty" else {item["id"]: 0.0 for item in rows}

    monkeypatch.setattr(hindsight, "_rank_originals", rank)
    monkeypatch.setattr(evidence, "judge", judge)
    assert asyncio.run(memory.remember(db, a["id"], "陌生钟表是谁送的")) == []
    assert seen == ["http://evidence.test"]


def test_supported_pipeline_passes_full_authorized_corpus_while_judging_only_shortlist(home, monkeypatch):
    db, a, _, _ = home
    rows = [memory.add(db, a["id"], "experience", f"Terraloom 检查部位 {i} 的读数 {i + 11}") for i in range(6)]
    synced(db, a["id"], rows)
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test", "evidence_url": "http://evidence.test"})
    seen = []
    original_select = selection.select_supported

    async def rank(settings, query, candidates, **kwargs):
        return {item["id"]: 0.9 for item in candidates}

    async def judge(url, query, candidates, anchors, **kwargs):
        assert {item["id"] for item in candidates} == {item["id"] for item in rows[:2]}
        return {item["id"]: 0.9 for item in candidates}

    def select(candidates, query, support, relevance, recalled, names=(), **kwargs):
        seen.append({item["id"] for item in candidates})
        return original_select(candidates, query, support, relevance, recalled, names, **kwargs)

    monkeypatch.setattr(hindsight, "_rank_originals", rank)
    monkeypatch.setattr(evidence, "judge", judge)
    monkeypatch.setattr(selection, "evidence_pool", lambda *args, **kwargs: rows[:2])
    monkeypatch.setattr(selection, "select_supported", select)
    picked = asyncio.run(hindsight.recall(db, a["id"], "检修情况", rows))
    assert seen == [{item["id"] for item in rows}]
    assert set(picked) == {item["id"] for item in rows[:2]}


@pytest.mark.parametrize("mutation", ["revoke", "edit"])
def test_evidence_await_does_not_deliver_or_cache_revoked_or_changed_memory(home, monkeypatch, mutation):
    db, a, b, _ = home
    own = memory.add(db, a["id"], "experience", "Arborwave 机器运行正常")
    shared = memory.add(db, b["id"], "experience", "另一部机器的保险丝损坏", scope="family")
    rows = [own, shared]
    synced(db, a["id"], rows)
    hindsight.Settings.change(db, {"rerank_url": "http://rank.test", "evidence_url": "http://evidence.test"})

    async def rank(settings, query, candidates, **kwargs):
        return {item["id"]: 0.9 for item in candidates}

    async def scenario():
        entered, resume = asyncio.Event(), asyncio.Event()

        async def judge(url, query, candidates, anchors, **kwargs):
            entered.set()
            await resume.wait()
            return {item["id"]: 0.9 for item in candidates}

        monkeypatch.setattr(evidence, "judge", judge)
        task = asyncio.create_task(hindsight.recall(db, a["id"], "机器检修状态", rows))
        await asyncio.wait_for(entered.wait(), timeout=2)
        memory.change(db, shared["id"], {"scope": "private"} if mutation == "revoke" else {"text": "撤回旧故障结论"})
        resume.set()
        assert await task == [own["id"]]

    monkeypatch.setattr(hindsight, "_rank_originals", rank)
    asyncio.run(scenario())
    assert not hindsight._recall_cache

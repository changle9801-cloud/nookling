"""Selection contracts use invented memories, independent of the diagnostic replay questions."""

import pytest

from nookling.plugins.hindsight import selection


def row(mid, text):
    return {"id": mid, "text": text, "topic": "", "member": "reader", "scope": "private"}


def test_small_pool_keeps_originals_missing_from_remote_results_without_accepting_unknown_ids():
    sources = [row(41, "试验风扇会停转"), row(72, "停转是接线松动导致的，重新接紧后恢复")]
    pool = selection.candidate_pool(sources, "风扇为什么停转", [41, 999999])
    assert {item["id"] for item in pool} == {41, 72}
    assert all(item in sources for item in pool)


def test_large_pool_combines_local_match_and_one_topic_hop_within_callers_sources():
    sources = [row(i, f"备忘 archive{i}：整理旧报纸") for i in range(1, 501)]
    sources += [
        row(601, "为什么水泵停机？MistralPump 等待检修"),
        row(602, "MistralPump 的继电器触点氧化，清理后已恢复"),
    ]
    pool = selection.candidate_pool(sources, "为什么水泵停机", [999999])
    ids = {item["id"] for item in pool}
    assert {601, 602} <= ids
    assert ids <= {item["id"] for item in sources}
    assert len(pool) < len(sources)


def test_duplicates_cannot_spend_the_budget_reserved_for_a_distinct_cause():
    event = "试验风扇安装后转速很稳，但运行一会就会停止，需要继续检查接线。"
    sources = [row(i, event + "。" * i) for i in range(1, 7)]
    cause = row(90, "试验风扇停转的原因是接线端子松动，压紧端子后连续运行正常。")
    sources.append(cause)
    scores = {i: 1 - i * 0.01 for i in range(1, 7)} | {90: 0.75}
    limit = len(sources[0]["text"]) + len(cause["text"]) + 40
    picked = selection.select(sources, "试验风扇为何停转，后来查出了什么原因", scores, limit=limit)
    assert 90 in picked
    assert len(set(picked) & set(range(1, 7))) == 1
    assert sum(len(item["text"]) + 20 for item in sources if item["id"] in picked) <= limit


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("最终测量噪音是 36 分贝", "最终测量噪音是 28 分贝"),
        ("接口损坏已经确认", "接口损坏尚未确认"),
        ("导线接反导致停机", "更正：并不是导线接反导致停机"),
    ],
)
def test_similar_records_keep_different_numbers_certainty_and_corrections(old, new):
    context = "工作台试验风扇的电源检查记录，拆开外壳并检查接口与导线之后，"
    sources = [row(31, context + old), row(57, context + new)]
    picked = selection.select(sources, "试验风扇检查结果是什么，有没有更正", {31: 0.9, 57: 0.85})
    assert set(picked) == {31, 57}


def test_semantic_evidence_does_not_require_literal_query_overlap():
    sources = [row(81, "给窗边盆栽取名 Silverfern。"), row(93, "Silverfern 今天抽出了新叶。")]
    picked = selection.select(sources, "那个小家伙最近长得如何", {81: 0.8, 93: 0.9})
    assert 93 in picked


def test_selection_rejects_foreign_score_ids_and_respects_an_empty_scope():
    sources = [row(64, "试验风扇修好了")]
    assert selection.select(sources, "风扇", {64: 0.8, 999999: 1.0}) == [64]
    assert selection.candidate_pool([], "风扇", [999999]) == []
    assert selection.select([], "风扇", {999999: 1.0}) == []


def test_order_and_id_changes_do_not_change_selected_evidence():
    sources = [row(12, "水泵装好后噪声很大"), row(47, "检查发现水泵底座螺丝松了，拧紧后安静下来")]
    scores = {12: 0.85, 47: 0.9}
    picked = selection.select(sources, "水泵为何吵，怎么修好", scores)
    changed = [{**item, "id": item["id"] + 700} for item in reversed(sources)]
    again = selection.select(changed, "水泵为何吵，怎么修好", {mid + 700: score for mid, score in scores.items()})
    assert [next(item["text"] for item in sources if item["id"] == mid) for mid in picked] == [
        next(item["text"] for item in changed if item["id"] == mid) for mid in again
    ]


def test_supported_selection_uses_full_corpus_for_topic_rarity_and_preserves_one_hop_details():
    background = [row(7000 + i, f"archive{i}：折好收据放进抽屉") for i in range(200)]
    topic = [
        row(8191, "Terraloom 检修时，我把蜂鸣声误认成水泵故障。"),
        row(8243, "Terraloom 的蜂鸣来自松动的电池盖，和水泵无关。"),
        row(8327, "Terraloom 的事后，小葵说不懂可以慢慢查，我听完松了口气。"),
        row(8459, "Terraloom 运来时放在木箱里。"),
        row(8513, "Terraloom 安装时先固定脚架。"),
        row(8681, "Terraloom 保养时先切断电源。"),
    ]
    unjudged = row(8791, "Terraloom 别的资料，尚未交给证据判断器。")
    support = {item["id"]: 0.25 for item in topic} | {8191: 0.9, 999999: 1.0}
    relevance = {item["id"]: 0.12 for item in topic} | {8191: 0.9, unjudged["id"]: 1.0, 999999: 1.0}
    picked = selection.select_supported(
        background + topic + [unjudged],
        "那次误会的原因是什么，谁安慰了我",
        support,
        relevance,
        [8191],
    )
    assert {8191, 8243, 8327} <= set(picked)
    assert set(picked) <= {item["id"] for item in topic}


def test_supported_details_do_not_extend_the_anchor_chain_to_two_hops():
    sources = [
        row(9101, "Terraloom 检修已经结束。"),
        row(9127, "Terraloom 的工具放在 Riverpine 箱子。"),
        row(9181, "Riverpine 装了一些旧照片。"),
    ]
    picked = selection.select_supported(
        sources,
        "检修结果",
        {9101: 0.9, 9127: 0.25, 9181: 0.25},
        {9101: 0.9, 9127: 0.12, 9181: 0.12},
        [9101],
    )
    assert 9127 in picked and 9181 not in picked


@pytest.mark.parametrize(
    ("support", "relevance"), [({}, {4117: 1.0}), ({4117: 0.03}, {4117: 1.0}), ({4117: 1.0}, {4117: 0.005})]
)
def test_similarity_or_unsupported_decision_alone_cannot_create_an_anchor(support, relevance):
    sources = [row(4117, "下午在客厅读小说，晚饭吃面条。")]
    assert selection.select_supported(sources, "谁修好了窗边机器", support, relevance, [4117]) == []
    assert selection.select_supported([], "谁修好了窗边机器", support, relevance, [4117]) == []


@pytest.mark.parametrize("identity_kind", ["thing_source", "explicit_naming"])
def test_named_household_identity_and_progress_need_a_trusted_anchor_for_that_same_name(identity_kind):
    identity = row(4211, "窗边有一盆《灯穗》，是迷迭香。")
    if identity_kind == "thing_source":
        identity["source"] = "thing:synthetic-lampsprig"
    else:
        identity["text"] = "给窗边的迷迭香取名《灯穗》。"
    progress = row(4297, "灯穗长出了两片新叶。")
    anchor = row(4373, "想给灯穗换大一点的盆，旧盆已经放不下。")
    sources = [identity, progress, anchor]
    support = {4211: 0.09, 4297: 0.1, 4373: 0.9}
    relevance = {4211: 0.005, 4297: 0.005, 4373: 0.9}
    picked = selection.select_supported(sources, "那盆小家伙怎样了", support, relevance, [4211, 4297, 4373])
    assert set(picked) == {4211, 4297, 4373}
    assert (
        selection.select_supported(
            sources,
            "那盆小家伙怎样了",
            {**support, 4373: 0.01},
            relevance,
            [4211, 4297, 4373],
        )
        == []
    )
    other_anchor = {**anchor, "text": "窗边的铜羽机器需要修理，线圈已经断了。"}
    picked = selection.select_supported(
        [identity, progress, other_anchor],
        "窗边机器怎样了",
        support,
        relevance,
        [4211, 4297, 4373],
    )
    assert picked == [4373]


@pytest.mark.parametrize("reading", ["读了《笛桐集》这本小说。", "读了名为《笛桐集》的小说。"])
def test_book_titles_and_shared_rooms_do_not_gain_household_object_protection(reading):
    sources = [
        row(4517, reading + "我喜欢里面的桥梁故事。"),
        row(4583, "《笛桐集》的封面是灰色，放在客厅桌面。"),
        row(4639, "客厅桌面的旧收据刚刚收起来。"),
    ]
    picked = selection.select_supported(
        sources,
        "喜欢的桥梁故事",
        {4517: 0.9, 4583: 0.1, 4639: 0.1},
        {4517: 0.9, 4583: 0.15, 4639: 0.15},
        [4517, 4583, 4639],
    )
    assert picked == [4517]


def test_supported_selection_has_eight_record_ceiling_and_never_truncates_a_record_to_fit():
    sources = [row(4801 + i * 7, f"检测设备 Arbor{i}，记录的读数是 {i + 20} 单位。") for i in range(12)]
    support = {item["id"]: 0.9 for item in sources}
    relevance = {item["id"]: 0.9 for item in sources}
    picked = selection.select_supported(sources, "最近的检测记录", support, relevance, [])
    assert len(picked) == 8
    budget = max(len(item["text"]) + 20 for item in sources)
    limited = selection.select_supported(sources, "最近的检测记录", support, relevance, [], limit=budget)
    assert len(limited) == 1
    assert sum(len(item["text"]) + 20 for item in sources if item["id"] in limited) <= budget


def test_corroborated_admission_of_mixing_devices_is_kept_before_old_claims_within_budget():
    anchor = row(10217, "桌边组装设备的作者确认拉索连接到末端，但松开后怎样复位还没看清。")
    old_claim = row(10459, "Marshwing 前端用了拉索，底座轴上能看到弹簧。")
    correction = row(10687, "我把两台设备说混了，视频其实是 Larchspring，用的是纤维线，外壳里的弹簧还没看清。")
    sources = [anchor, old_claim, correction]
    budget = len(anchor["text"]) + len(correction["text"]) + 40
    picked = selection.select_supported(
        sources,
        "桌边组装设备的复位结构怎样，先前有没有说错",
        {10217: 0.95, 10459: 0.65, 10687: 0.21},
        {10217: 0.95, 10459: 0.85, 10687: 0.55},
        [10217, 10459, 10687],
        limit=budget,
    )
    assert picked == [10217, 10687]
    assert sum(len(item["text"]) + 20 for item in sources if item["id"] in picked) <= budget


@pytest.mark.parametrize(
    ("support", "relevance", "graph_location"),
    [
        (0.04, 0.08, "early"),  # Unrelated despite claiming to correct a mistake.
        (0.04, 0.99, "early"),  # Similarity alone is insufficient.
        (0.99, 0.01, "early"),  # Evidence judgement alone is insufficient.
        (0.25, 0.60, "absent"),
        (0.25, 0.60, "late"),
    ],
)
def test_self_correction_words_cannot_replace_corroboration(support, relevance, graph_location):
    anchor = row(11027, "Arbordial 门锁换了把手，修理完成。")
    unrelated = row(11351, "我把两位作家的名字记错了，《山岚志》的译者还没核对。")
    recalled = [anchor["id"]]
    if graph_location == "early":
        recalled.append(unrelated["id"])
    elif graph_location == "late":
        recalled.extend(range(12000, 12023))
        recalled.append(unrelated["id"])
    picked = selection.select_supported(
        [anchor, unrelated],
        "门锁怎样修好",
        {anchor["id"]: 0.95, unrelated["id"]: support},
        {anchor["id"]: 0.95, unrelated["id"]: relevance},
        recalled,
    )
    assert picked == [anchor["id"]]

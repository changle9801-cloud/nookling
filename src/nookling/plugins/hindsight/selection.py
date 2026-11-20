"""Select canonical sources, not extracted paraphrases, for a small memory context.

Hindsight supplies semantic/graph candidates. Local lexical retrieval and one bounded topic hop rescue
source-level details; a local reranker sees the original records. Selection then rewards complementary
evidence instead of spending every slot on near-duplicates. No question or memory IDs are special-cased.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from ... import memory

POOL_LIMIT = 80
FULL_SCAN_LIMIT = 400  # small homes can rerank all originals on the local GPU; no retrieval miss is necessary
LEXICAL_LIMIT = 24
MAX_SELECTED = 10
EVIDENCE_LIMIT = 80
MAX_SUPPORTED = 8
# Context about talking/browsing/rooms is not evidence that two memories describe the same subject.
CONTEXT = set(
    [
        "上次",
        "那次",
        "里面",
        "那里",
        "这次",
        "当时",
        "看到",
        "看过",
        "说过",
        "讲了",
        "说了",
        "提到",
        "记录",
        "例子",
        "事情",
        "视频",
        "首页",
        "客厅",
        "书房",
        "家里",
        "里人",
        "大家",
        "作者",
        "内容",
        "这个",
        "那个",
        "一段",
        "一篇",
        "一份",
    ]
)
QUALIFIERS = re.compile(r"不|没|未|仅|只有|可能|多半|猜|确认|核对|更正|纠正|改口|其实")
CORRECTIONS = re.compile(r"更正|纠正|改口|认错|弄清|其实|先前.{0,12}错|之前.{0,12}错")
SELF_CORRECTION = re.compile(
    r"(?:我|之前|先前|原先|刚才|上次).{0,20}(?:说混|弄混|搞混|记错|说错|看错|搞错|误把|误认|错把)"
    r"|更正|纠正|改口|认错|I (?:confused|mixed up|was wrong)",
    re.I,
)


def features(text: str, names=()) -> set[str]:
    return memory.terms(text, names) - CONTEXT


class Sources:
    def __init__(self, rows: list[dict], query: str, names=()):
        self.rows = {r["id"]: r for r in rows}
        self.words = {r["id"]: features(f"{r['text']} {r.get('topic', '')}", names) for r in rows}
        self.query = features(query, names)
        counts = Counter(w for words in self.words.values() for w in words)
        self.idf = {w: math.log(1 + (len(rows) - n + 0.5) / (n + 0.5)) for w, n in counts.items()}
        self.df = counts
        self.average = sum(map(len, self.words.values())) / max(1, len(rows))

    def lexical(self, mid: int) -> float:
        words = self.words[mid]
        weight = sum(self.idf[w] for w in words & self.query)
        return weight * 2.2 / (1 + 1.2 * (0.25 + 0.75 * len(words) / max(1, self.average)))

    def related(self, left: int, right: int, *, exclude=()) -> float:
        """A rare subject phrase can link a detail without sharing the current question's words."""
        common = (self.words[left] & self.words[right]) - set(exclude)
        rare = {w for w in common if self.df[w] <= max(3, len(self.rows) * 0.06)}
        # One accidental bigram is insufficient. A distinctive Latin name is a whole token already.
        if len(rare) < 2 and not any(re.fullmatch(r"[a-z][a-z0-9_]{4,}", w) for w in rare):
            return 0.0
        weight = sum(self.idf[w] for w in rare)
        normalizer = min(sum(self.idf[w] for w in self.words[mid]) for mid in (left, right))
        return weight / max(1.0, normalizer)


def candidate_pool(rows: list[dict], query: str, recalled: list[int], names=()) -> list[dict]:
    if len(rows) <= FULL_SCAN_LIMIT:
        return sorted(rows, key=lambda r: r["id"])
    sources = Sources(rows, query, names)
    semantic = list(dict.fromkeys(mid for mid in recalled if mid in sources.rows))
    lexical = sorted(sources.rows, key=lambda mid: (-sources.lexical(mid), mid))
    lexical = [mid for mid in lexical if sources.lexical(mid) > 0][:LEXICAL_LIMIT]
    pool = list(dict.fromkeys(semantic[:40] + lexical))
    seeds = list(dict.fromkeys(semantic[:6] + lexical[:6]))
    neighbors = [
        (max((sources.related(mid, seed) for seed in seeds if seed != mid), default=0), mid)
        for mid in sources.rows
        if mid not in pool
    ]
    neighbors.sort(key=lambda item: (-item[0], item[1]))
    pool += [mid for score, mid in neighbors[:16] if score >= 0.12]
    return [sources.rows[mid] for mid in pool[:POOL_LIMIT]]


def evidence_pool(rows: list[dict], query: str, scores: dict[int, float], recalled: list[int], names=()) -> list[dict]:
    """Keep independent source, graph and lexical routes until evidence is judged, before any context truncation."""
    sources = Sources(rows, query, names)
    ranked = sorted((mid for mid in scores if mid in sources.rows), key=lambda mid: (-scores[mid], mid))
    lexical = sorted(sources.rows, key=lambda mid: (-sources.lexical(mid), mid))
    lexical = [mid for mid in lexical if sources.lexical(mid) > 0]
    routes = [ranked[:32], [mid for mid in recalled if mid in sources.rows][:24], lexical[:32]]
    picked = []
    for position in range(max(map(len, routes), default=0)):
        for route in routes:
            if position < len(route) and route[position] not in picked:
                picked.append(route[position])
    return [sources.rows[mid] for mid in picked[:EVIDENCE_LIMIT]]


def select_supported(
    rows: list[dict],
    query: str,
    support: dict[int, float],
    relevance: dict[int, float],
    recalled: list[int],
    names=(),
    *,
    limit=memory.RECALL_CHARS,
) -> list[int]:
    """Prune clear non-evidence, but preserve linked details that cannot answer the whole question alone.

    ``rows`` is the complete authorized source set; judging only a shortlist must not make its subject
    look like a generic word. Only IDs actually judged in ``support`` can be admitted.
    The decision model is a noisy judge, not a proof checker. Require corroboration from original-text
    relevance for an anchor, then permit only one bounded hop to its causes/identity/updates. In particular
    a weak standalone score must not erase the consequence of an otherwise well-supported event.
    """
    if not rows:
        return []
    sources = Sources(rows, query, names)
    quality = {mid: support.get(mid, 0) * math.sqrt(max(0, relevance.get(mid, 0))) for mid in sources.rows}
    anchors = sorted((mid for mid in quality if quality[mid] >= 0.2), key=lambda mid: (-quality[mid], mid))[:8]
    if not anchors:
        return []
    anchor_floor = max(0.2, quality[anchors[0]] * 0.4)
    anchors = [mid for mid in anchors if quality[mid] >= anchor_floor]
    named = set()
    for row in rows:
        # Naming an object is an event; merely reading a title described as "named ..." is not.
        if str(row.get("source", "")).startswith("thing:") or re.search(r"取名|起名", row["text"]):
            named.update(re.findall(r"[《「]([A-Za-z0-9_一-鿿-]{2,12})[》」]", row["text"]))

    def named_link(mid):
        return any(
            word in sources.rows[mid]["text"] and word in sources.rows[anchor]["text"]
            for word in named
            for anchor in anchors
            if anchor != mid
        )

    def linked(mid):
        for anchor in anchors:
            if anchor == mid:
                continue
            # Repeating the query's broad words is not an independent connection between two events.
            if sources.related(mid, anchor, exclude=sources.query) >= 0.03:
                return True
        return False

    def correction(mid):
        return (
            bool(SELF_CORRECTION.search(sources.rows[mid]["text"]))
            and support.get(mid, 0) >= 0.2
            and relevance.get(mid, 0) >= 0.5
            and mid in recalled[:24]
        )

    admitted = [
        mid
        for mid in sources.rows
        if quality[mid] >= anchor_floor
        or correction(mid)
        or (
            (relevance.get(mid, 0) >= 0.1 or mid in recalled[:24])
            and ((support.get(mid, 0) >= 0.2 and linked(mid)) or (support.get(mid, 0) >= 0.08 and named_link(mid)))
        )
    ]
    semantic_order = sorted(relevance, key=lambda mid: (-relevance[mid], mid))
    semantic_rank = {mid: 1 / (1 + rank / 5) for rank, mid in enumerate(semantic_order)}
    graph_rank = {mid: 1 / (1 + rank / 5) for rank, mid in enumerate(dict.fromkeys(recalled))}
    lexical_max = max((sources.lexical(mid) for mid in admitted), default=1) or 1
    score = {
        mid: 0.35 * semantic_rank.get(mid, 0)
        + 0.20 * graph_rank.get(mid, 0)
        + 0.15 * sources.lexical(mid) / lexical_max
        + 0.30 * support.get(mid, 0)
        for mid in admitted
    }
    # Only a decisive evidence winner overrides retrieval consensus; uncertain disagreements keep their rank.
    if len(anchors) == 1 or quality[anchors[0]] - quality[anchors[1]] >= 0.1:
        protected = anchors[0]
        score[protected] = max(score.values(), default=0) + 0.5
    # An explicitly named household object's condition belongs to the same chain even in an indirect query.
    # Arbitrary quoted titles and shared rooms cannot grant this protection.
    anchor_score = max(score.values(), default=0)
    for mid in admitted:
        if named_link(mid):
            score[mid] = max(score[mid], anchor_score * 0.6)
        if correction(mid):
            # A corroborated admission of mixing up projects belongs before the old claims it qualifies.
            score[mid] = max(score[mid], anchor_score * 0.95)
    picked, used = [], 0
    for mid in sorted(score, key=lambda mid: (-score[mid], mid)):
        row = sources.rows[mid]
        cost = len(row["text"]) + 20
        if used + cost > limit or any(_duplicate(row, sources.rows[old], sources.words) for old in picked):
            continue
        picked.append(mid)
        used += cost
        if len(picked) == MAX_SUPPORTED:
            break
    return picked


def _duplicate(left: dict, right: dict, words: dict[int, set[str]]) -> bool:
    a, b = words[left["id"]], words[right["id"]]
    if len(a & b) / max(1, len(a | b)) < 0.74:
        return False
    # A new number or changed certainty is evidence, even in otherwise nearly identical records.
    return set(re.findall(r"\d+(?:\.\d+)?", left["text"])) == set(re.findall(r"\d+(?:\.\d+)?", right["text"])) and set(
        QUALIFIERS.findall(left["text"])
    ) == set(QUALIFIERS.findall(right["text"]))


def select(rows: list[dict], query: str, scores: dict[int, float], names=(), *, limit=memory.RECALL_CHARS) -> list[int]:
    """Relative relevance plus topic-linked complementary evidence, bounded before host context packing."""
    if not scores:
        return []
    sources = Sources(rows, query, names)
    ranked = sorted((mid for mid in scores if mid in sources.rows), key=lambda mid: (-scores[mid], mid))
    if not ranked:
        return []
    top = max(scores[mid] for mid in ranked)
    if top <= 0:
        return []
    # These are relative scores within one request, never a universal probability of having an answer.
    relative = {mid: scores[mid] / max(top, 1e-12) for mid in ranked}
    anchors = ranked[:3]
    links = {
        mid: max((sources.related(mid, anchor) for anchor in anchors if anchor != mid), default=0) for mid in ranked
    }
    eligible = [mid for mid in ranked if relative[mid] >= 0.12 or links[mid] >= 0.12]
    selected, used, covered = [], 0, set()
    while eligible and len(selected) < MAX_SELECTED:
        choices = []
        for mid in eligible:
            row = sources.rows[mid]
            if used + len(row["text"]) + 20 > limit:
                continue
            if any(_duplicate(row, sources.rows[old], sources.words) for old in selected):
                continue
            hit = sources.words[mid] & sources.query
            novelty = sum(sources.idf[w] for w in hit - covered) / max(1.0, sum(sources.idf[w] for w in hit))
            # A correction is promoted only within an already grounded topic, never merely for its wording.
            correction = 0.12 if CORRECTIONS.search(row["text"]) and links[mid] >= 0.12 else 0
            value = relative[mid] + 0.22 * novelty + min(0.25, links[mid]) + correction
            choices.append((value, -ranked.index(mid), mid))
        if not choices:
            break
        _, _, mid = max(choices)
        eligible.remove(mid)
        selected.append(mid)
        used += len(sources.rows[mid]["text"]) + 20
        covered |= sources.words[mid] & sources.query
    return selected

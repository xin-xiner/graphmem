# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Cluster builders for Dream mode."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.config import DreamConfig
from openviking.retrieve.memory_dream.patterns import QUESTION_PATTERNS, TASK_PATTERNS
from openviking.retrieve.memory_dream.utils import safe_filename


class DreamClusterBuilder:
    def __init__(self, config: DreamConfig, store):
        self.config = config
        self.store = store

    def build(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        clusters: list[dict[str, Any]] = []
        memories = snapshot.get("memories", {})
        if isinstance(memories, Mapping):
            clusters.extend(self._high_access(memories))
            clusters.extend(self._entity_clusters(memories))
        clusters.extend(self._coaccess_clusters())
        clusters.extend(self._query_clusters(snapshot))
        clusters.extend(self._task_clusters(events))
        clusters.extend(self._question_clusters(events))
        clusters.extend(self._feedback_clusters(events))
        clusters.extend(self._timeline_clusters(events))
        clusters.extend(self._graph_clusters())
        clusters.extend(self._skill_clusters(snapshot))
        clusters.extend(self._keyword_clusters(events))
        return self._balanced(clusters)

    def _high_access(self, memories: Mapping[str, Any]) -> list[dict[str, Any]]:
        high_access = sorted(
            memories.items(),
            key=lambda item: int(item[1].get("access_count", 0) or 0) if isinstance(item[1], Mapping) else 0,
            reverse=True,
        )[: self.config.max_cluster_size]
        if not high_access:
            return []
        return [{
            "cluster_id": "memory:high-access",
            "cluster_type": "memory_cleaning",
            "seed": "high-access",
            "uris": [uri for uri, _ in high_access],
            "recommended_tasks": ["memory_cleaning", "memory_consolidation"],
        }]

    def _coaccess_clusters(self) -> list[dict[str, Any]]:
        if not self.config.cluster_coaccess:
            return []
        return [
            {
                "cluster_id": f"coaccess:{safe_filename(left)}:{safe_filename(right)}",
                "cluster_type": "co_access",
                "seed": f"{count}x",
                "uris": [left, right],
                "co_access_count": count,
                "recommended_tasks": ["memory_consolidation", "experience_abstraction"],
            }
            for left, right, count in self.store.top_coaccess_pairs(min_count=2)[: self.config.max_clusters]
        ]

    def _query_clusters(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not self.config.cluster_question:
            return []
        patterns = snapshot.get("query_patterns", {})
        if not isinstance(patterns, Mapping):
            return []
        return [
            {
                "cluster_id": f"query:{safe_filename(pattern)}",
                "cluster_type": "query_pattern",
                "seed": pattern,
                "query_count": stat.get("query_count", 0),
                "last_query": stat.get("last_query", ""),
                "recommended_tasks": ["experience_abstraction", "route_optimization"],
            }
            for pattern, stat in list(patterns.items())[: self.config.max_clusters]
            if isinstance(stat, Mapping)
        ]

    def _task_clusters(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not self.config.cluster_task:
            return []
        counts = self._pattern_counts(events, TASK_PATTERNS, include_reason=True)
        return self._count_clusters(counts, "task", "task_intent", ["experience_abstraction", "todo_discovery", "skill_generation"])

    def _question_clusters(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not self.config.cluster_question:
            return []
        counts = self._pattern_counts(events, QUESTION_PATTERNS, include_reason=False)
        return self._count_clusters(counts, "question", "question_type", ["experience_abstraction", "skill_generation"])

    def _entity_clusters(self, memories: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not self.config.cluster_entity:
            return []
        entity_uris: dict[str, list[str]] = defaultdict(list)
        for uri, stat in memories.items():
            if not isinstance(stat, Mapping):
                continue
            text = " ".join([uri, str(stat.get("abstract", "") or "")])
            for entity in re.findall(r"\b[A-Z][A-Za-z0-9_-]{2,}\b", text):
                if len(entity_uris[entity]) < self.config.max_cluster_size:
                    entity_uris[entity].append(uri)
        return [
            {
                "cluster_id": f"entity:{safe_filename(entity)}",
                "cluster_type": "entity",
                "seed": entity,
                "uris": uris,
                "recommended_tasks": ["memory_consolidation", "experience_abstraction", "risk_prediction"],
            }
            for entity, uris in sorted(entity_uris.items(), key=lambda item: (-len(item[1]), item[0]))[:10]
        ]

    def _feedback_clusters(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not self.config.cluster_feedback:
            return []
        by_query: dict[str, Counter[str]] = defaultdict(Counter)
        for event in events:
            if event.get("event") != "feedback":
                continue
            signal = str(event.get("signal", "")).lower()
            key = "positive" if signal in {"success", "positive", "correct", "judge_correct"} else "negative"
            by_query[str(event.get("query", "") or event.get("query_id", "unknown"))][key] += 1
        return [
            {
                "cluster_id": f"feedback:{safe_filename(query)}",
                "cluster_type": "feedback_competition",
                "seed": query[:160],
                "positive": counts["positive"],
                "negative": counts["negative"],
                "recommended_tasks": ["experience_abstraction", "memory_cleaning", "risk_prediction"],
            }
            for query, counts in by_query.items()
            if counts["positive"] and counts["negative"]
        ]

    def _timeline_clusters(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not self.config.cluster_timeline:
            return []
        counts = Counter((str(event.get("timestamp", ""))[:10] or "unknown") for event in events)
        return [
            {
                "cluster_id": f"timeline:{day}",
                "cluster_type": "timeline_window",
                "seed": day,
                "event_count": count,
                "recommended_tasks": ["todo_discovery", "risk_prediction", "experience_abstraction"],
            }
            for day, count in sorted(counts.items())[-10:]
        ]

    def _graph_clusters(self) -> list[dict[str, Any]]:
        if not self.config.cluster_graph:
            return []
        adjacency: dict[str, set[str]] = defaultdict(set)
        for left, right, _ in self.store.top_coaccess_pairs(min_count=2)[: self.config.max_clusters * 3]:
            adjacency[left].add(right)
            adjacency[right].add(left)
        clusters: list[dict[str, Any]] = []
        seen: set[str] = set()
        for uri in sorted(adjacency, key=lambda key: -len(adjacency[key]))[:10]:
            if uri in seen:
                continue
            component = {uri, *list(adjacency[uri])[: self.config.max_cluster_size - 1]}
            seen.update(component)
            clusters.append({
                "cluster_id": f"graph:{safe_filename(uri)}",
                "cluster_type": "coaccess_graph_community",
                "seed": uri,
                "uris": sorted(component),
                "degree": len(adjacency[uri]),
                "recommended_tasks": ["memory_consolidation", "experience_abstraction"],
            })
        return clusters

    def _skill_clusters(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        if not self.config.cluster_skill:
            return []
        traces = snapshot.get("skill_traces", {})
        if not isinstance(traces, Mapping):
            return []
        return [
            {
                "cluster_id": f"skill:{safe_filename(name)}",
                "cluster_type": "skill_trace",
                "seed": name,
                "call_count": trace.get("call_count", 0),
                "success_count": trace.get("success_count", 0),
                "recommended_tasks": ["skill_generation", "skill_optimization"],
            }
            for name, trace in list(traces.items())[: self.config.max_clusters]
            if isinstance(trace, Mapping)
        ]

    def _keyword_clusters(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        if not self.config.cluster_keyword:
            return []
        terms = Counter()
        for event in events:
            text = " ".join([str(event.get("query", "")), str(event.get("reason", ""))]).lower()
            for token in re.findall(r"[\w\u4e00-\u9fff]+", text):
                if len(token) > 2:
                    terms[token] += 1
        return self._count_clusters(terms, "keyword", "keyword", ["todo_discovery", "risk_prediction", "experience_abstraction"])[:10]

    @staticmethod
    def _pattern_counts(events: Sequence[Mapping[str, Any]], patterns: Mapping[str, Sequence[str]], *, include_reason: bool) -> Counter[str]:
        counts: Counter[str] = Counter()
        for event in events:
            parts = [str(event.get("query", ""))]
            if include_reason:
                parts.append(str(event.get("reason", "")))
            text = " ".join(parts).lower()
            for name, items in patterns.items():
                if any(pattern in text for pattern in items):
                    counts[name] += 1
        return counts

    @staticmethod
    def _count_clusters(counts: Mapping[str, int], prefix: str, cluster_type: str, tasks: list[str]) -> list[dict[str, Any]]:
        return [
            {
                "cluster_id": f"{prefix}:{safe_filename(seed)}",
                "cluster_type": cluster_type,
                "seed": seed,
                "frequency": count,
                "recommended_tasks": tasks,
            }
            for seed, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

    def _balanced(self, clusters: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for cluster in clusters:
            grouped[str(cluster.get("cluster_type", "unknown"))].append(dict(cluster))
        selected: list[dict[str, Any]] = []
        while len(selected) < self.config.max_clusters:
            added = False
            for cluster_type in sorted(grouped):
                if grouped[cluster_type]:
                    selected.append(grouped[cluster_type].pop(0))
                    added = True
                    if len(selected) >= self.config.max_clusters:
                        break
            if not added:
                break
        return selected

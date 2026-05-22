# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Experience abstraction proposals."""

from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.utils import safe_filename


class ExperienceBuilder:
    def __init__(self, max_clusters: int):
        self.max_clusters = max_clusters

    def build(
        self,
        snapshot: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        clusters: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        route_cards = self._route_cards(events, clusters)
        legacy = self._query_cards(snapshot) + self._feedback_cards(events)
        return (route_cards + legacy[: max(0, self.max_clusters - len(route_cards))])[: self.max_clusters]

    def _query_cards(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        patterns = snapshot.get("query_patterns", {})
        if not isinstance(patterns, Mapping):
            return []
        return [
            {
                "experience_id": f"exp-query-{safe_filename(pattern)}",
                "scope": "retrieval.query_pattern",
                "trigger": stat.get("last_query", pattern),
                "strategy": ["reuse successful route/source", "prefer memories with positive feedback", "verify conflicting memories"],
                "why_it_works": "Repeated query patterns can reuse retrieval and feedback evidence accumulated in prior runs.",
                "failure_modes": ["cold start", "query drift", "stale memories"],
                "support_count": stat.get("query_count", 0),
                "evidence": {"pattern": pattern, "source_counts": stat.get("source_counts", {})},
                "confidence": min(0.9, 0.45 + int(stat.get("query_count", 0) or 0) / 20.0),
            }
            for pattern, stat in patterns.items()
            if isinstance(stat, Mapping) and int(stat.get("query_count", 0) or 0) >= 2
        ]

    @staticmethod
    def _feedback_cards(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        feedback = Counter(str(event.get("signal", "")) for event in events if event.get("event") == "feedback")
        if not feedback:
            return []
        return [{
            "experience_id": "exp-feedback-learning",
            "scope": "memory.feedback",
            "trigger": "memory retrieval receives repeated success/failure feedback",
            "strategy": ["increase utility for useful memories", "downweight repeated distractors", "keep evidence for later consolidation"],
            "why_it_works": "Feedback separates behaviorally useful memories from distractors.",
            "failure_modes": ["biased judge", "too few repeated examples"],
            "support_count": sum(feedback.values()),
            "evidence": dict(feedback),
            "confidence": 0.8,
        }]

    @staticmethod
    def _route_cards(events: Sequence[Mapping[str, Any]], clusters: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        feedback = Counter(str(event.get("signal", "")) for event in events if event.get("event") == "feedback")
        cluster_counts = Counter(str(cluster.get("cluster_type", "")) for cluster in clusters)
        specs = [
            ("task", "experience.task", cluster_counts.get("task_intent", 0)),
            ("question_type", "experience.question_type", cluster_counts.get("question_type", 0) + cluster_counts.get("query_pattern", 0)),
            ("failure_mode", "experience.failure_mode", feedback.get("failure", 0) + feedback.get("negative", 0) + feedback.get("judge_wrong", 0)),
            ("success_path", "experience.success_path", feedback.get("success", 0) + feedback.get("positive", 0) + cluster_counts.get("skill_trace", 0)),
            ("entity_domain", "experience.entity_domain", cluster_counts.get("entity", 0)),
            ("contrastive", "experience.contrastive", cluster_counts.get("feedback_competition", 0)),
        ]
        return [
            {
                "experience_id": f"exp-route-{route}",
                "route": route,
                "scope": scope,
                "trigger": f"{route} pattern has repeated supporting evidence.",
                "strategy": ["extract reusable action rules", "preserve evidence links", "validate before promotion"],
                "why_it_works": "This route turns repeated episodes into reusable action rules instead of plain summaries.",
                "failure_modes": ["too few examples", "stale or biased evidence"],
                "support_count": int(count),
                "evidence": {"cluster_counts": dict(cluster_counts), "feedback": dict(feedback)},
                "confidence": min(0.9, 0.45 + int(count) / 20.0),
            }
            for route, scope, count in specs
            if count > 0
        ]

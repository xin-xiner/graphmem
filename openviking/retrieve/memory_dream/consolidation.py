# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Memory consolidation proposals."""

from __future__ import annotations

from typing import Any, Mapping


class MemoryConsolidationBuilder:
    def __init__(self, store, max_clusters: int):
        self.store = store
        self.max_clusters = max_clusters

    def build(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        memories = snapshot.get("memories", {})
        memories = memories if isinstance(memories, Mapping) else {}
        return [
            self._proposal(index, left, right, count, memories)
            for index, (left, right, count) in enumerate(
                self.store.top_coaccess_pairs(min_count=2)[: self.max_clusters],
                start=1,
            )
        ]

    @staticmethod
    def _proposal(index: int, left: str, right: str, count: int, memories: Mapping[str, Any]) -> dict[str, Any]:
        left_stat = memories.get(left, {}) if isinstance(memories.get(left, {}), Mapping) else {}
        right_stat = memories.get(right, {}) if isinstance(memories.get(right, {}), Mapping) else {}
        return {
            "proposal_id": f"consolidate-{index:04d}",
            "action": "create_summary_memory_draft",
            "source_uris": [left, right],
            "co_access_count": count,
            "summary_seed": "; ".join(filter(None, [
                str(left_stat.get("abstract", "") or "")[:240],
                str(right_stat.get("abstract", "") or "")[:240],
            ])),
            "confidence": min(0.95, 0.45 + count / 20.0),
        }

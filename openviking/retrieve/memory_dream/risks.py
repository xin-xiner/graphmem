# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Risk prediction proposals."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.cleaning import MemoryCleaningBuilder
from openviking.retrieve.memory_dream.patterns import RISK_PATTERNS


class RiskCardBuilder:
    def __init__(self, max_clusters: int):
        self.max_clusters = max_clusters
        self.cleaning = MemoryCleaningBuilder()

    def build(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        risks = self._memory_risks(snapshot)
        risks.extend(self._event_risks(events, max(0, self.max_clusters - len(risks))))
        return risks[: self.max_clusters]

    def _memory_risks(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        risks = []
        for item in self.cleaning.build(snapshot):
            if "repeated_negative_feedback" not in item.get("reasons", []) and "already_suppressed" not in item.get("reasons", []):
                continue
            risks.append({
                "risk_id": f"risk-{len(risks)+1:04d}",
                "title": "Memory may repeatedly mislead retrieval",
                "severity": "medium",
                "linked_uri": item.get("uri", ""),
                "why_now": ", ".join(item.get("reasons", [])),
                "recommended_action": "review, consolidate, or keep suppressed until revalidated",
                "confidence": item.get("confidence", 0.6),
            })
        return risks

    @staticmethod
    def _event_risks(events: Sequence[Mapping[str, Any]], limit: int) -> list[dict[str, Any]]:
        risks = []
        for event in events:
            text = " ".join([str(event.get("query", "")), str(event.get("reason", ""))]).lower()
            if any(pattern in text for pattern in RISK_PATTERNS):
                risks.append({
                    "risk_id": f"risk-event-{len(risks)+1:04d}",
                    "title": "Recent event contains failure/risk signal",
                    "severity": "low",
                    "linked_uri": event.get("uri", ""),
                    "why_now": text[:300],
                    "recommended_action": "inspect related memory and feedback before promotion",
                    "confidence": 0.5,
                })
            if len(risks) >= limit:
                break
        return risks

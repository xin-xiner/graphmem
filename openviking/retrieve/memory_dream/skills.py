# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Skill evolution proposals."""

from __future__ import annotations

from typing import Any, Mapping


class SkillProposalBuilder:
    def __init__(self, max_clusters: int):
        self.max_clusters = max_clusters

    def build(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        traces = snapshot.get("skill_traces", {})
        if not isinstance(traces, Mapping):
            return []
        proposals = []
        for skill_name, trace in traces.items():
            if isinstance(trace, Mapping) and int(trace.get("call_count", 0) or 0) > 0:
                proposals.append(self._proposal(len(proposals) + 1, skill_name, trace))
        return proposals[: self.max_clusters]

    @staticmethod
    def _proposal(index: int, skill_name: str, trace: Mapping[str, Any]) -> dict[str, Any]:
        call_count = int(trace.get("call_count", 0) or 0)
        success_count = int(trace.get("success_count", 0) or 0)
        success_rate = success_count / max(call_count, 1)
        return {
            "proposal_id": f"skill-{index:04d}",
            "skill_name": skill_name,
            "action": "generate_draft_skill" if success_rate >= 0.5 else "optimize_existing_skill",
            "call_count": call_count,
            "success_count": success_count,
            "failure_count": int(trace.get("failure_count", 0) or 0),
            "success_rate": round(success_rate, 6),
            "recommended_steps": [step for step, _ in list((trace.get("step_counts", {}) or {}).items())[:8]],
            "last_query": trace.get("last_query", ""),
            "confidence": min(0.95, 0.4 + call_count / 25.0 + success_rate / 3.0),
        }

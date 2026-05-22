# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Memory cleaning proposals."""

from __future__ import annotations

from typing import Any, Mapping


class MemoryCleaningBuilder:
    def build(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        proposals: list[dict[str, Any]] = []
        seen_abstracts: dict[str, str] = {}
        memories = snapshot.get("memories", {})
        if not isinstance(memories, Mapping):
            return proposals
        for uri, stat in memories.items():
            if not isinstance(stat, Mapping):
                continue
            reasons = self._reasons(stat, seen_abstracts)
            abstract = self._abstract_key(stat)
            if reasons:
                proposal = self._proposal(uri, stat, reasons, seen_abstracts.get(abstract, ""))
                proposal["proposal_id"] = f"clean-{len(proposals)+1:04d}"
                proposals.append(proposal)
            if abstract and abstract not in seen_abstracts:
                seen_abstracts[abstract] = uri
        return proposals

    @staticmethod
    def _abstract_key(stat: Mapping[str, Any]) -> str:
        return " ".join(str(stat.get("abstract", "") or "").split()).lower()

    def _reasons(self, stat: Mapping[str, Any], seen_abstracts: Mapping[str, str]) -> list[str]:
        utility = float(stat.get("utility_q", 0.0) or 0.0)
        negative = int(stat.get("negative_feedback", 0) or 0) + int(stat.get("judge_wrong", 0) or 0)
        abstract = self._abstract_key(stat)
        reasons: list[str] = []
        if stat.get("suppressed"):
            reasons.append("already_suppressed")
        if negative >= 2 and utility < 0:
            reasons.append("repeated_negative_feedback")
        if not abstract:
            reasons.append("missing_abstract")
        if abstract and abstract in seen_abstracts:
            reasons.append("duplicate_abstract")
        return reasons

    def _proposal(self, uri: str, stat: Mapping[str, Any], reasons: list[str], duplicate_of: str) -> dict[str, Any]:
        negative = int(stat.get("negative_feedback", 0) or 0) + int(stat.get("judge_wrong", 0) or 0)
        return {
            "uri": uri,
            "action": "downweight_or_review",
            "reasons": reasons,
            "utility_q": float(stat.get("utility_q", 0.0) or 0.0),
            "negative_feedback": negative,
            "duplicate_of": duplicate_of,
            "confidence": 0.75 if "repeated_negative_feedback" in reasons else 0.55,
        }

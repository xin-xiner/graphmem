# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Proactive suggestions and apply-plan proposals."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.config import DreamConfig


class ProactiveBuilder:
    def __init__(self, config: DreamConfig):
        self.config = config

    @staticmethod
    def suggestions(proposals: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
        suggestions = [
            {
                "suggestion_id": f"suggest-risk-{index:04d}",
                "type": "risk_review",
                "title": risk.get("title", "Review risk"),
                "why_now": risk.get("why_now", ""),
                "confidence": risk.get("confidence", 0.5),
                "source": risk.get("risk_id", ""),
            }
            for index, risk in enumerate(proposals.get("risk_cards", [])[:5], start=1)
        ]
        for skill in proposals.get("skill_proposals", [])[:5]:
            if float(skill.get("success_rate", 0.0) or 0.0) >= 0.7:
                suggestions.append({
                    "suggestion_id": f"suggest-skill-{len(suggestions)+1:04d}",
                    "type": "skill_promotion",
                    "title": f"Review draft skill for {skill.get('skill_name', '')}",
                    "why_now": f"{skill.get('success_count', 0)} successful calls out of {skill.get('call_count', 0)}",
                    "confidence": skill.get("confidence", 0.6),
                    "source": skill.get("proposal_id", ""),
                })
        return suggestions

    def apply_plan(
        self,
        proposals: Mapping[str, Sequence[Mapping[str, Any]]],
        proactive: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return {
            "auto_apply_enabled": self.config.auto_apply,
            "require_eval": self.config.require_eval,
            "status": "not_applied",
            "reason": "Dream MVP writes proposals only; source memory mutation remains gated.",
            "candidate_counts": {key: len(value) for key, value in proposals.items()},
            "proactive_suggestions": len(proactive),
        }

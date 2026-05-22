# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Aggregate Dream proposal builders."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.cleaning import MemoryCleaningBuilder
from openviking.retrieve.memory_dream.config import DreamConfig
from openviking.retrieve.memory_dream.consolidation import MemoryConsolidationBuilder
from openviking.retrieve.memory_dream.experience import ExperienceBuilder
from openviking.retrieve.memory_dream.proactive import ProactiveBuilder
from openviking.retrieve.memory_dream.risks import RiskCardBuilder
from openviking.retrieve.memory_dream.skills import SkillProposalBuilder
from openviking.retrieve.memory_dream.todo_cards import TodoCardBuilder


class DreamProposalBuilder:
    def __init__(self, config: DreamConfig, store, dream_root: Path):
        self.config = config
        self.cleaning = MemoryCleaningBuilder()
        self.consolidation = MemoryConsolidationBuilder(store, config.max_clusters)
        self.experience = ExperienceBuilder(config.max_clusters)
        self.skills = SkillProposalBuilder(config.max_clusters)
        self.todos = TodoCardBuilder(dream_root, config.max_clusters)
        self.risks = RiskCardBuilder(config.max_clusters)
        self.proactive = ProactiveBuilder(config)

    def build_all(
        self,
        snapshot: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        clusters: Sequence[Mapping[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        return {
            "memory_cleaning": self.cleaning.build(snapshot) if self.config.memory_cleaning else [],
            "memory_consolidation": self.consolidation.build(snapshot) if self.config.memory_consolidation else [],
            "experience_cards": self.experience.build(snapshot, events, clusters) if self.config.experience_abstraction else [],
            "skill_proposals": self.skills.build(snapshot) if self.config.skill_evolution else [],
            "todo_cards": self.todos.build(events) if self.config.todo_discovery else [],
            "risk_cards": self.risks.build(snapshot, events) if self.config.risk_prediction else [],
        }

    def proactive_suggestions(self, proposals: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
        return self.proactive.suggestions(proposals)

    def apply_plan(
        self,
        proposals: Mapping[str, Sequence[Mapping[str, Any]]],
        proactive: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return self.proactive.apply_plan(proposals, proactive)

# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Configuration for memory Dream mode."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any


def env_enabled(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


@dataclass
class DreamConfig:
    enabled: bool = True
    memory_cleaning: bool = True
    memory_consolidation: bool = True
    experience_abstraction: bool = True
    skill_evolution: bool = True
    todo_discovery: bool = True
    risk_prediction: bool = True
    proactive_suggestions: bool = True
    analyzer: str = "deterministic"
    llm_refine: bool = False
    max_cluster_size: int = 20
    max_clusters: int = 50
    require_eval: bool = True
    auto_apply: bool = False
    todo_capture_on_write: bool = True
    cluster_keyword: bool = True
    cluster_entity: bool = True
    cluster_task: bool = True
    cluster_question: bool = True
    cluster_coaccess: bool = True
    cluster_feedback: bool = True
    cluster_timeline: bool = True
    cluster_graph: bool = True
    cluster_skill: bool = True

    @classmethod
    def from_env(cls) -> "DreamConfig":
        return cls(
            enabled=env_enabled("OPENVIKING_DREAM_ENABLE", True),
            memory_cleaning=env_enabled("OPENVIKING_DREAM_MEMORY_CLEANING", True),
            memory_consolidation=env_enabled("OPENVIKING_DREAM_MEMORY_CONSOLIDATION", True),
            experience_abstraction=env_enabled("OPENVIKING_DREAM_EXPERIENCE_ABSTRACTION", True),
            skill_evolution=env_enabled("OPENVIKING_DREAM_SKILL_EVOLUTION", True),
            todo_discovery=env_enabled("OPENVIKING_DREAM_TODO_DISCOVERY", True),
            risk_prediction=env_enabled("OPENVIKING_DREAM_RISK_PREDICTION", True),
            proactive_suggestions=env_enabled("OPENVIKING_DREAM_PROACTIVE_SUGGESTIONS", True),
            analyzer=os.environ.get("OPENVIKING_DREAM_ANALYZER", "deterministic").strip().lower(),
            llm_refine=env_enabled("OPENVIKING_DREAM_LLM_REFINE", False),
            max_cluster_size=int(os.environ.get("OPENVIKING_DREAM_MAX_CLUSTER_SIZE", "20")),
            max_clusters=int(os.environ.get("OPENVIKING_DREAM_MAX_CLUSTERS", "50")),
            require_eval=env_enabled("OPENVIKING_DREAM_REQUIRE_EVAL", True),
            auto_apply=env_enabled("OPENVIKING_DREAM_AUTO_APPLY", False),
            todo_capture_on_write=env_enabled("OPENVIKING_DREAM_TODO_CAPTURE_ON_WRITE", True),
            cluster_keyword=env_enabled("OPENVIKING_DREAM_CLUSTER_KEYWORD", True),
            cluster_entity=env_enabled("OPENVIKING_DREAM_CLUSTER_ENTITY", True),
            cluster_task=env_enabled("OPENVIKING_DREAM_CLUSTER_TASK", True),
            cluster_question=env_enabled("OPENVIKING_DREAM_CLUSTER_QUESTION", True),
            cluster_coaccess=env_enabled("OPENVIKING_DREAM_CLUSTER_COACCESS", True),
            cluster_feedback=env_enabled("OPENVIKING_DREAM_CLUSTER_FEEDBACK", True),
            cluster_timeline=env_enabled("OPENVIKING_DREAM_CLUSTER_TIMELINE", True),
            cluster_graph=env_enabled("OPENVIKING_DREAM_CLUSTER_GRAPH", True),
            cluster_skill=env_enabled("OPENVIKING_DREAM_CLUSTER_SKILL", True),
        )

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0

from pydantic import BaseModel, Field


class GraphRetrievalConfig(BaseModel):
    """Configuration for graph-enhanced retrieval."""

    enabled: bool = Field(
        default=False,
        description="Master switch for graph retrieval. When False, all graph queries are skipped.",
    )

    # Strategy switches
    enable_entity: bool = Field(default=True, description="Enable entity lookup strategy")
    enable_event: bool = Field(default=True, description="Enable event lookup strategy")
    enable_entity_entity: bool = Field(default=True, description="Enable entity-entity path strategy")
    enable_entity_event: bool = Field(default=True, description="Enable entity-event participation strategy")
    enable_event_event: bool = Field(default=True, description="Enable event-event network strategy")

    # Fusion parameters
    graph_result_limit: int = Field(default=20, ge=1, le=100, description="Max graph results to return")
    default_graph_score: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description="Default score assigned to graph results when no native score is available",
    )

    # Rerank parameters
    graph_rerank_threshold: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Trigger vector semantic rerank when graph results exceed this count",
    )
    graph_rerank_topk: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Number of top results to keep after semantic rerank",
    )

    graph_rerank_min_score: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description="After vector semantic rerank, drop results with score below this threshold",
    )

    # Fallback strategy
    fallback_to_vector: bool = Field(
        default=True,
        description="When True, fallback to vector retrieval if graph query returns empty results or fails",
    )


class RetrievalConfig(BaseModel):
    """Configuration for retrieval ranking behavior."""

    hotness_alpha: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "Weight for blending hotness into final retrieval scores. "
            "0 disables hotness boost; 1 uses only hotness."
        ),
    )
    score_propagation_alpha: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        description=(
            "Weight for each child result's own score when blending with its parent score "
            "during hierarchical retrieval. 0 uses only the parent score; "
            "1 uses only the child score."
        ),
    )

    graph_retrieval: GraphRetrievalConfig = Field(
        default_factory=GraphRetrievalConfig,
        description="Graph-enhanced retrieval configuration",
    )

    model_config = {"extra": "forbid"}

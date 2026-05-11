# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Graph database configuration for OpenViking secondary index."""

from typing import List, Optional

from pydantic import BaseModel, Field


class GraphDBConfig(BaseModel):
    """Configuration for graph database (Neo4j) secondary index."""

    enabled: bool = Field(default=False, description="Enable graph database secondary index")
    backend: str = Field(default="neo4j", description="Graph database backend (neo4j)")
    # Neo4j connection settings
    uri: str = Field(default="bolt://localhost:7687", description="Neo4j Bolt URI")
    username: str = Field(default="neo4j", description="Neo4j username")
    password: str = Field(default="", description="Neo4j password")
    database: str = Field(default="neo4j", description="Neo4j database name")
    # Deprecated: kept for backward compat with KuzuDB config
    path: str = Field(default="{workspace}/graph", description="Deprecated: storage path (unused by Neo4j)")
    auto_extract_relations: bool = Field(default=True, description="Auto-extract relations from LLM extraction")
    confidence_threshold: float = Field(default=0.8, ge=0.0, le=1.0, description="Minimum confidence for relations to be written to graph")
    relation_types: List[str] = Field(
        default_factory=lambda: ["RELATES_TO", "KNOWS", "OWNS", "LOCATED_AT", "PARTICIPATED_IN", "FOLLOWS"],
        description="Standard relation types supported by the graph",
    )
    sync_on_write: bool = Field(default=True, description="Sync graph index on file write")
    use_queue: bool = Field(default=False, description="Use QueueManager for graph sync (production)")
    queue_batch_size: int = Field(default=50, ge=1, description="Batch size for queued graph sync")
    queue_max_concurrent: int = Field(default=5, ge=1, description="Max concurrent graph sync workers")

    model_config = {"extra": "forbid"}

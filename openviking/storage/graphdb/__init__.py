# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Graph database secondary index layer for OpenViking.

Provides Neo4j-backed graph storage for entity/event nodes and relation edges,
serving as a secondary index over VikingFS file storage.
"""

from openviking.storage.graphdb.graph_manager import GraphManager
from openviking.storage.graphdb.neo4j_backend import Neo4jBackend
from openviking.storage.graphdb.schema import GraphSchema

__all__ = ["GraphManager", "Neo4jBackend", "GraphSchema"]

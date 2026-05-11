# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Graph search service for OpenViking secondary index queries.

Wraps GraphManager and exposes high-level query methods used by routers
and internal retrieval components.
"""

from typing import Any, Dict, List, Optional

from openviking.storage.graphdb.graph_manager import GraphManager
from openviking_cli.utils import get_logger

logger = get_logger(__name__)


class GraphSearchService:
    """High-level graph query service."""

    def __init__(self, graph_manager: Optional[GraphManager] = None):
        self._gm = graph_manager

    def set_graph_manager(self, graph_manager: GraphManager) -> None:
        self._gm = graph_manager

    def _ensure_gm(self) -> GraphManager:
        if not self._gm:
            raise RuntimeError("GraphSearchService not initialized with GraphManager")
        return self._gm

    async def knowledge_graph(
        self,
        uri: str,
        depth: int = 1,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        """Get knowledge subgraph centered on a node."""
        return await self._ensure_gm().get_knowledge_subgraph(
            uri=uri, depth=depth, rel_types=rel_types, min_confidence=min_confidence, limit=limit,
            account_id=account_id, user_id=user_id,
        )

    async def neighbors(
        self,
        uri: str,
        direction: str = "both",
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        """Get neighbors of a node with connecting edges."""
        return await self._ensure_gm().get_neighbors(
            uri=uri, direction=direction, rel_types=rel_types, min_confidence=min_confidence, limit=limit,
            account_id=account_id, user_id=user_id,
        )

    async def path(
        self,
        from_uri: str,
        to_uri: str,
        max_depth: int = 3,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        """Find paths between two nodes."""
        return await self._ensure_gm().find_path(
            from_uri=from_uri, to_uri=to_uri, max_depth=max_depth, rel_types=rel_types, min_confidence=min_confidence,
            account_id=account_id, user_id=user_id,
        )

    async def timeline(
        self,
        uri: str,
        since: Optional[str] = None,
        until: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        """Get timeline events for an entity."""
        return await self._ensure_gm().get_timeline(
            uri=uri, since=since, until=until, event_types=event_types, limit=limit,
            account_id=account_id, user_id=user_id,
        )

    async def search_entity(self, name: str, account_id: str = "", user_id: str = "") -> Optional[str]:
        """Resolve an entity name to its URI."""
        return await self._ensure_gm().resolve_entity_uri(name, account_id=account_id, user_id=user_id)

    async def stats(self, account_id: str = "", user_id: str = "") -> Dict[str, Any]:
        """Get graph statistics."""
        return await self._ensure_gm().get_stats(account_id=account_id, user_id=user_id)

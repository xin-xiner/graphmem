# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Tenant-aware graph manager for OpenViking secondary index.

Uses a single Neo4j instance with property-based tenant isolation
(account_id / user_id on each node), avoiding per-tenant database proliferation.
"""

from collections import defaultdict
from typing import Any, Dict, List, Optional

from openviking.storage.graphdb.neo4j_backend import Neo4jBackend
from openviking.storage.graphdb.schema import GraphSchema
from openviking_cli.utils import get_logger

logger = get_logger(__name__)


class GraphManager:
    """High-level graph manager wrapping Neo4jBackend with tenant isolation."""

    def __init__(
        self,
        base_path: str = "",
        confidence_threshold: float = 0.8,
        relation_types: Optional[List[str]] = None,
        neo4j_uri: str = "bolt://localhost:7687",
        neo4j_username: str = "neo4j",
        neo4j_password: str = "",
        neo4j_database: str = "neo4j",
    ):
        self._base_path = base_path  # kept for API compatibility; unused by Neo4j
        self.confidence_threshold = confidence_threshold
        self._relation_types = relation_types or GraphSchema.get_standard_relation_types()
        self._neo4j_uri = neo4j_uri
        self._neo4j_username = neo4j_username
        self._neo4j_password = neo4j_password
        self._neo4j_database = neo4j_database
        self._backend: Optional[Neo4jBackend] = None
        self._initialized = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def initialize(self) -> None:
        """Initialize Neo4j driver and schema."""
        if self._initialized:
            return
        self._backend = Neo4jBackend(
            uri=self._neo4j_uri,
            username=self._neo4j_username,
            password=self._neo4j_password,
            database=self._neo4j_database,
        )
        # Initialize schema (constraints + indexes)
        async with self._backend._driver.session(database=self._neo4j_database) as session:
            await GraphSchema.initialize(session)
        self._initialized = True
        logger.info(
            "[GraphManager] Initialized Neo4j at %s (db=%s, threshold=%.2f)",
            self._neo4j_uri,
            self._neo4j_database,
            self.confidence_threshold,
        )

    async def close(self) -> None:
        """Close Neo4j driver."""
        if self._backend:
            await self._backend.close()
            self._backend = None
        self._initialized = False
        logger.info("[GraphManager] Closed")

    def _ensure_backend(self) -> Neo4jBackend:
        if not self._initialized or self._backend is None:
            raise RuntimeError("GraphManager not initialized")
        return self._backend

    # ------------------------------------------------------------------
    # Entity / Event node ops
    # ------------------------------------------------------------------
    async def upsert_entity(
        self,
        uri: str,
        name: str,
        entity_type: str,
        abstract: str = "",
        account_id: str = "",
        user_id: str = "",
        created_at: str = "",
        updated_at: str = "",
        **kwargs: Any,
    ) -> None:
        """Upsert an Entity node.

        De-duplicates by name (case-insensitive): if an entity with the same
        name already exists, reuses its URI to avoid duplicate graph nodes.
        """
        backend = self._ensure_backend()
        existing_uri = await self.resolve_entity_uri(name, account_id, user_id)
        if existing_uri and existing_uri != uri:
            logger.info(
                "[GraphManager] Entity '%s' already exists at %s, reusing instead of %s",
                name, existing_uri, uri,
            )
            uri = existing_uri
        await backend.upsert_entity(
            uri=uri,
            name=name,
            entity_type=entity_type,
            abstract=abstract,
            account_id=account_id,
            user_id=user_id,
            created_at=created_at,
            updated_at=updated_at,
        )

    async def upsert_event(
        self,
        uri: str,
        title: str,
        event_date: str = "",
        event_type: str = "general",
        abstract: str = "",
        account_id: str = "",
        user_id: str = "",
        created_at: str = "",
        **kwargs: Any,
    ) -> None:
        """Upsert an Event node.

        De-duplicates by title (case-insensitive): if an event with the same
        title already exists, reuses its URI to avoid duplicate graph nodes.
        """
        backend = self._ensure_backend()
        existing_uri = await self.resolve_event_uri(title, account_id, user_id)
        if existing_uri and existing_uri != uri:
            logger.info(
                "[GraphManager] Event '%s' already exists at %s, reusing instead of %s",
                title, existing_uri, uri,
            )
            uri = existing_uri
        await backend.upsert_event(
            uri=uri,
            title=title,
            event_date=event_date,
            event_type=event_type,
            abstract=abstract,
            account_id=account_id,
            user_id=user_id,
            created_at=created_at,
        )

    async def delete_node(
        self, uri: str, account_id: str = "", user_id: str = ""
    ) -> None:
        """Delete a node and all its relations."""
        backend = self._ensure_backend()
        await backend.delete_node(uri)

    # ------------------------------------------------------------------
    # Relation ops
    # ------------------------------------------------------------------
    async def upsert_relation(
        self,
        from_uri: str,
        to_uri: str,
        rel_type: str,
        confidence: float,
        since: str = "",
        account_id: str = "",
        user_id: str = "",
    ) -> None:
        """Upsert a relation edge between two nodes."""
        if confidence < self.confidence_threshold:
            logger.debug(
                "[GraphManager] Dropping relation (conf %.2f < threshold %.2f): %s-%s-%s",
                confidence, self.confidence_threshold, from_uri, rel_type, to_uri,
            )
            return

        backend = self._ensure_backend()
        await backend.upsert_relation(
            from_uri=from_uri,
            to_uri=to_uri,
            rel_type=rel_type,
            confidence=confidence,
            since=since,
        )

    async def delete_relations_of(
        self, uri: str, account_id: str = "", user_id: str = ""
    ) -> None:
        """Delete all relations connected to a node."""
        backend = self._ensure_backend()
        await backend.delete_relations_of(uri)

    async def delete_relation_between(
        self, from_uri: str, to_uri: str, account_id: str = "", user_id: str = ""
    ) -> None:
        """Delete all relations between two specific nodes."""
        backend = self._ensure_backend()
        await backend.delete_relation_between(from_uri, to_uri)

    # ------------------------------------------------------------------
    # Resolve helper
    # ------------------------------------------------------------------
    async def resolve_entity_uri(
        self, name: str, account_id: str = "", user_id: str = ""
    ) -> Optional[str]:
        """Resolve an entity name to its URI (exact match on name, fallback to case-insensitive)."""
        backend = self._ensure_backend()

        # Exact match
        cypher = "MATCH (n:Node:Dialog:Entity {name: $name}) RETURN n.uri AS uri LIMIT 1"
        result = await backend.execute(cypher, {"name": name})
        if result:
            return result[0].get("uri")

        # Case-insensitive match
        cypher = "MATCH (n:Node:Dialog:Entity) WHERE lower(n.name) = lower($name) RETURN n.uri AS uri LIMIT 1"
        result = await backend.execute(cypher, {"name": name})
        if result:
            return result[0].get("uri")

        return None

    async def resolve_event_uri(
        self, title: str, account_id: str = "", user_id: str = ""
    ) -> Optional[str]:
        """Resolve an event title to its URI (exact match on title, fallback to case-insensitive)."""
        backend = self._ensure_backend()

        # Exact match
        cypher = "MATCH (n:Node:Dialog:Event {name: $title}) RETURN n.uri AS uri LIMIT 1"
        result = await backend.execute(cypher, {"title": title})
        if result:
            return result[0].get("uri")

        # Case-insensitive match
        cypher = "MATCH (n:Node:Dialog:Event) WHERE lower(n.name) = lower($title) RETURN n.uri AS uri LIMIT 1"
        result = await backend.execute(cypher, {"title": title})
        if result:
            return result[0].get("uri")

        return None

    # ------------------------------------------------------------------
    # Query APIs (mirror Server Router needs)
    # ------------------------------------------------------------------
    async def get_neighbors(
        self,
        uri: str,
        direction: str = "both",
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        backend = self._ensure_backend()
        return await backend.get_neighbors(
            uri, direction, rel_types, min_confidence, limit
        )

    async def find_path(
        self,
        from_uri: str,
        to_uri: str,
        max_depth: int = 3,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        backend = self._ensure_backend()
        return await backend.find_path(
            from_uri, to_uri, max_depth, rel_types, min_confidence
        )

    async def get_timeline(
        self,
        uri: str,
        since: Optional[str] = None,
        until: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        backend = self._ensure_backend()
        return await backend.get_timeline(
            uri, since, until, event_types, limit
        )

    async def get_knowledge_subgraph(
        self,
        uri: str,
        depth: int = 1,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
        account_id: str = "",
        user_id: str = "",
    ) -> Dict[str, Any]:
        backend = self._ensure_backend()
        return await backend.get_knowledge_subgraph(
            uri, depth, rel_types, min_confidence, limit
        )

    async def get_stats(
        self, account_id: str = "", user_id: str = ""
    ) -> Dict[str, Any]:
        backend = self._ensure_backend()
        return await backend.get_stats()

    # ------------------------------------------------------------------
    # Graph retrieval queries (Phase 1)
    # ------------------------------------------------------------------
    async def search_entities(
        self,
        keywords: str = "",
        names: list = None,
        account_id: str = "",
        user_id: str = "",
        limit: int = 50,
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.search_entities(
            keywords=keywords,
            names=names or [],
            account_id=account_id,
            user_id=user_id,
            limit=limit,
        )

    async def search_events(
        self,
        keywords: str = "",
        event_from: str | None = None,
        event_to: str | None = None,
        account_id: str = "",
        user_id: str = "",
        limit: int = 50,
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.search_events(
            keywords=keywords,
            event_from=event_from,
            event_to=event_to,
            account_id=account_id,
            user_id=user_id,
            limit=limit,
        )

    async def query_entity_entity(
        self,
        entities: list = None,
        account_id: str = "",
        user_id: str = "",
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.query_entity_entity(
            entities=entities or [],
            account_id=account_id,
            user_id=user_id,
        )

    async def search_events_by_participants(
        self,
        entities: list = None,
        keywords: str | None = None,
        event_from: str | None = None,
        event_to: str | None = None,
        account_id: str = "",
        user_id: str = "",
        limit: int = 50,
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.search_events_by_participants(
            entities=entities or [],
            keywords=keywords,
            event_from=event_from,
            event_to=event_to,
            account_id=account_id,
            user_id=user_id,
            limit=limit,
        )

    async def query_event_event_path(
        self,
        event_a: str = "",
        event_b: str = "",
        account_id: str = "",
        user_id: str = "",
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.query_event_event_path(
            event_a=event_a,
            event_b=event_b,
            account_id=account_id,
            user_id=user_id,
        )

    async def query_event_event_network(
        self,
        keywords: str = "",
        event_from: str | None = None,
        event_to: str | None = None,
        account_id: str = "",
        user_id: str = "",
    ) -> list[dict]:
        backend = self._ensure_backend()
        return await backend.query_event_event_network(
            keywords=keywords,
            event_from=event_from,
            event_to=event_to,
            account_id=account_id,
            user_id=user_id,
        )

    # ------------------------------------------------------------------
    # Batch ops (for queue-based sync)
    # ------------------------------------------------------------------
    async def batch_upsert(self, ops: List[Dict[str, Any]]) -> None:
        """Process a batch of graph sync operations."""
        backend = self._ensure_backend()
        for op in ops:
            op_type = op.get("op_type")
            try:
                if op_type == "upsert_entity":
                    await backend.upsert_entity(
                        uri=op["uri"],
                        name=op.get("name", ""),
                        entity_type=op.get("entity_type", "unknown"),
                        abstract=op.get("abstract", ""),
                        account_id=op.get("account_id", ""),
                        user_id=op.get("user_id", ""),
                    )
                elif op_type == "upsert_event":
                    await backend.upsert_event(
                        uri=op["uri"],
                        title=op.get("title", ""),
                        event_date=op.get("event_date", ""),
                        event_type=op.get("event_type", "general"),
                        abstract=op.get("abstract", ""),
                        account_id=op.get("account_id", ""),
                        user_id=op.get("user_id", ""),
                    )
                elif op_type == "upsert_relation":
                    conf = op.get("confidence", 0.0)
                    if conf >= self.confidence_threshold:
                        await backend.upsert_relation(
                            from_uri=op["uri"],
                            to_uri=op.get("target_uri", ""),
                            rel_type=op.get("rel_type", "RELATES_TO"),
                            confidence=conf,
                            since=op.get("since", ""),
                        )
                elif op_type == "delete_node":
                    await backend.delete_node(op["uri"])
            except Exception as e:
                logger.warning("[GraphManager] Batch op failed: %s - %s", op, e)

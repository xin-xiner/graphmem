# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Neo4j backend for OpenViking graph secondary index."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from openviking_cli.utils import get_logger

from .schema import GraphSchema

logger = get_logger(__name__)


def _now_iso() -> str:
    """Return current UTC time in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Neo4jBackend:
    """Low-level Neo4j async connection and Cypher execution wrapper."""

    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        database: str = "neo4j",
    ):
        self._uri = uri
        self._username = username
        self._password = password
        self._database = database
        self._driver = None
        self._init_db()

    def _init_db(self) -> None:
        """Initialize Neo4j async driver."""
        try:
            import neo4j
        except ImportError:
            logger.error("[Neo4jBackend] neo4j package not installed. Run: pip install neo4j")
            raise RuntimeError("neo4j package is required for graph index") from None

        self._driver = neo4j.AsyncGraphDatabase.driver(
            self._uri,
            auth=(self._username, self._password),
        )
        logger.info("[Neo4jBackend] Driver created for %s (db=%s)", self._uri, self._database)

    # ------------------------------------------------------------------
    # Session helpers
    # ------------------------------------------------------------------
    async def _session(self):
        """Return an async session."""
        return self._driver.session(database=self._database)

    async def execute(self, cypher: str, params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Execute a Cypher query and return records as list of dicts."""
        params = params or {}
        try:
            async with self._driver.session(database=self._database) as session:
                result = await session.run(cypher, **params)
                records = []
                async for record in result:
                    records.append(dict(record))
                return records
        except Exception as e:
            logger.error("[Neo4jBackend] Cypher error: %s | query: %s", e, cypher[:200])
            raise

    # ------------------------------------------------------------------
    # Node CRUD
    # ------------------------------------------------------------------
    async def upsert_entity(
        self,
        uri: str,
        name: str,
        entity_type: str,
        abstract: str,
        account_id: str,
        user_id: str,
        created_at: str = "",
        updated_at: str = "",
    ) -> None:
        """Upsert an Entity node with multi-label :Node:Dialog:Entity."""
        now = _now_iso()
        cypher = """
            MERGE (e:Node:Dialog:Entity {uri: $uri})
            SET e.name = $name,
                e.node_type = $node_type,
                e.abstract = $abstract,
                e.account_id = $account_id,
                e.user_id = $user_id,
                e.updated_at = $updated_at,
                e.created_at = coalesce(e.created_at, $created_at)
        """
        await self.execute(cypher, {
            "uri": uri,
            "name": name or "",
            "node_type": entity_type or "unknown",
            "abstract": (abstract or "")[:500],
            "account_id": account_id or "",
            "user_id": user_id or "",
            "updated_at": updated_at or now,
            "created_at": created_at or now,
        })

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
    ) -> None:
        """Upsert an Event node with multi-label :Node:Dialog:Event."""
        now = _now_iso()
        cypher = """
            MERGE (ev:Node:Dialog:Event {uri: $uri})
            SET ev.name = $title,
                ev.node_type = "event",
                ev.abstract = $abstract,
                ev.event_date = $event_date,
                ev.account_id = $account_id,
                ev.user_id = $user_id,
                ev.updated_at = $updated_at,
                ev.created_at = coalesce(ev.created_at, $created_at)
        """
        await self.execute(cypher, {
            "uri": uri,
            "title": (title or "")[:200],
            "event_date": event_date or "",
            "abstract": (abstract or "")[:500],
            "account_id": account_id or "",
            "user_id": user_id or "",
            "updated_at": now,
            "created_at": created_at or now,
        })

    async def delete_node(self, uri: str) -> None:
        """Delete a node and all its relations by URI (DETACH DELETE)."""
        cypher = """
            MATCH (n:Node {uri: $uri})
            DETACH DELETE n
        """
        await self.execute(cypher, {"uri": uri})

    # ------------------------------------------------------------------
    # Relation CRUD
    # ------------------------------------------------------------------
    async def upsert_relation(
        self,
        from_uri: str,
        to_uri: str,
        rel_type: str,
        confidence: float,
        since: str = "",
    ) -> None:
        """Upsert a relation edge between two nodes."""
        standard_types = set(GraphSchema.get_standard_relation_types())
        if rel_type not in standard_types:
            logger.warning("[Neo4jBackend] Unknown relation type '%s', defaulting to RELATES_TO", rel_type)
            rel_type = "RELATES_TO"

        # Build relation-specific property SETs
        set_parts = ["r.confidence = $confidence"]
        params = {
            "from_uri": from_uri,
            "to_uri": to_uri,
            "confidence": float(confidence),
        }

        if GraphSchema.supports_since(rel_type) and since:
            set_parts.append("r.since = $since")
            params["since"] = since

        set_clause = ", ".join(set_parts)

        cypher = f"""
            MATCH (a:Node {{uri: $from_uri}}), (b:Node {{uri: $to_uri}})
            MERGE (a)-[r:{rel_type}]->(b)
            ON CREATE SET {set_clause}
            ON MATCH SET {set_clause}
        """
        await self.execute(cypher, params)

    async def delete_relations_of(self, uri: str) -> None:
        """Delete all relations connected to a node."""
        cypher = """
            MATCH (n:Node {uri: $uri})-[r]-()
            DELETE r
        """
        await self.execute(cypher, {"uri": uri})

    async def delete_relation_between(self, from_uri: str, to_uri: str) -> None:
        """Delete all relations between two specific nodes."""
        cypher = """
            MATCH (a:Node {uri: $from_uri})-[r]-(b:Node {uri: $to_uri})
            DELETE r
        """
        await self.execute(cypher, {"from_uri": from_uri, "to_uri": to_uri})

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    async def get_neighbors(
        self,
        uri: str,
        direction: str = "both",
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Get neighbors of a node with their connecting edges."""
        # Build relationship pattern
        if rel_types:
            rel_pattern = "|".join(f":{rt}" for rt in rel_types)
            rel_match = f"[r:{rel_pattern}]"
        else:
            rel_match = "[r]"

        if direction == "outgoing":
            pattern = f"(n:Node {{uri: $uri}})-{rel_match}->(m)"
        elif direction == "incoming":
            pattern = f"(n:Node {{uri: $uri}})<-{rel_match}-(m)"
        else:
            pattern = f"(n:Node {{uri: $uri}})-{rel_match}-(m)"

        cypher = f"""
            MATCH {pattern}
            WHERE r.confidence >= $min_confidence
            RETURN DISTINCT
                m.uri AS uri,
                m.name AS name,
                m.node_type AS type,
                m.abstract AS abstract,
                type(r) AS relation,
                r.confidence AS confidence,
                r.since AS since,
                startNode(r).uri AS source,
                endNode(r).uri AS target
            LIMIT $limit
        """
        records = await self.execute(cypher, {
            "uri": uri,
            "min_confidence": min_confidence,
            "limit": limit,
        })

        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []
        seen_nodes: set = set()

        for row in records:
            node_uri = row["uri"]
            if node_uri and node_uri not in seen_nodes:
                seen_nodes.add(node_uri)
                nodes.append({
                    "uri": node_uri,
                    "name": row.get("name"),
                    "type": row.get("type"),
                    "abstract": row.get("abstract"),
                })
            edges.append({
                "source": row.get("source"),
                "target": row.get("target"),
                "relation": row.get("relation"),
                "confidence": row.get("confidence"),
                "since": row.get("since") or "",
            })

        return {"nodes": nodes, "edges": edges, "total": len(nodes)}

    async def find_path(
        self,
        from_uri: str,
        to_uri: str,
        max_depth: int = 3,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
    ) -> Dict[str, Any]:
        """Find paths between two nodes using variable-length paths."""
        if rel_types:
            rel_pattern = "|".join(f":{rt}" for rt in rel_types)
            rel_match = f"[{rel_pattern}*1..{max_depth}]"
        else:
            rel_match = f"[*1..{max_depth}]"

        cypher = f"""
            MATCH path = shortestPath(
                (a:Node {{uri: $from_uri}})-{rel_match}-(b:Node {{uri: $to_uri}})
            )
            WHERE ALL(r IN relationships(path) WHERE r.confidence >= $min_confidence)
            RETURN path
            LIMIT 5
        """
        records = await self.execute(cypher, {
            "from_uri": from_uri,
            "to_uri": to_uri,
            "min_confidence": min_confidence,
        })

        paths: List[Dict[str, Any]] = []
        for row in records:
            path = row.get("path")
            if not path:
                continue

            nodes = []
            for node in path.nodes:
                nodes.append({
                    "uri": node.get("uri", ""),
                    "name": node.get("name", ""),
                    "type": node.get("node_type", ""),
                })

            edges = []
            path_confidence = 1.0
            for rel in path.relationships:
                conf = rel.get("confidence", 1.0)
                path_confidence *= float(conf)
                edges.append({
                    "relation": rel.type,
                    "confidence": conf,
                    "since": rel.get("since") or "",
                })

            paths.append({
                "nodes": nodes,
                "edges": edges,
                "path_confidence": path_confidence,
                "hop_count": len(edges),
            })

        return {"paths": paths}

    async def get_timeline(
        self,
        uri: str,
        since: Optional[str] = None,
        until: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Get timeline events for an entity."""
        filters = ["r.confidence >= 0.0"]
        params: Dict[str, Any] = {"uri": uri, "limit": limit}

        if since:
            filters.append("ev.event_date >= $since")
            params["since"] = since
        if until:
            filters.append("ev.event_date <= $until")
            params["until"] = until
        if event_types:
            filters.append("ev.node_type IN $event_types")
            params["event_types"] = event_types

        where_clause = "WHERE " + " AND ".join(filters)

        cypher = f"""
            MATCH (n:Node {{uri: $uri}})-[r:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
            {where_clause}
            RETURN ev.uri AS uri,
                   ev.name AS title,
                   ev.event_date AS date,
                   ev.node_type AS type,
                   ev.abstract AS abstract,
                   r.confidence AS confidence
            ORDER BY ev.event_date DESC
            LIMIT $limit
        """
        records = await self.execute(cypher, params)
        events = []
        for row in records:
            events.append({
                "uri": row.get("uri"),
                "title": row.get("title"),
                "date": row.get("date"),
                "type": row.get("type"),
                "abstract": row.get("abstract"),
                "confidence": row.get("confidence"),
                "related_entities": [uri],
            })
        return {"events": events}

    async def get_knowledge_subgraph(
        self,
        uri: str,
        depth: int = 1,
        rel_types: Optional[List[str]] = None,
        min_confidence: float = 0.0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Get knowledge subgraph centered on a node."""
        # Fetch center node info
        center: Dict[str, Any] = {"uri": uri, "name": "", "type": ""}
        center_records = await self.execute(
            "MATCH (center:Node {uri: $uri}) RETURN center.name AS name, center.node_type AS type",
            {"uri": uri},
        )
        if center_records:
            center["name"] = center_records[0].get("name", "")
            center["type"] = center_records[0].get("type", "")

        # Build relationship pattern
        if rel_types:
            rel_pattern = "|".join(f":{rt}" for rt in rel_types)
            rel_match = f"[r:{rel_pattern}]"
        else:
            rel_match = "[r]"

        cypher = f"""
            MATCH (center:Node {{uri: $uri}})-{rel_match}-(neighbor)
            WHERE r.confidence >= $min_confidence
            RETURN DISTINCT
                neighbor.uri AS uri,
                neighbor.name AS name,
                neighbor.node_type AS type,
                neighbor.abstract AS abstract,
                type(r) AS relation,
                r.confidence AS confidence,
                r.since AS since,
                startNode(r).uri AS source,
                endNode(r).uri AS target
            LIMIT $limit
        """
        records = await self.execute(cypher, {
            "uri": uri,
            "min_confidence": min_confidence,
            "limit": limit,
        })

        nodes: List[Dict[str, Any]] = []
        edges: List[Dict[str, Any]] = []
        seen: set = set()

        for row in records:
            n_uri = row.get("uri")
            if n_uri and n_uri not in seen:
                seen.add(n_uri)
                nodes.append({
                    "uri": n_uri,
                    "name": row.get("name"),
                    "type": row.get("type"),
                    "abstract": row.get("abstract"),
                })
            edges.append({
                "source": row.get("source"),
                "target": row.get("target"),
                "relation": row.get("relation"),
                "confidence": row.get("confidence"),
                "since": row.get("since") or "",
            })

        return {"center": center, "nodes": nodes, "edges": edges}

    async def get_stats(self) -> Dict[str, Any]:
        """Get graph statistics."""
        stats = {"node_count": 0, "edge_count": 0}
        try:
            result = await self.execute("MATCH (n) RETURN count(n) AS cnt")
            if result:
                stats["node_count"] = result[0].get("cnt", 0)
        except Exception as e:
            logger.warning("[Neo4jBackend] Failed to count nodes: %s", e)

        try:
            result = await self.execute("MATCH ()-[r]->() RETURN count(r) AS cnt")
            if result:
                stats["edge_count"] = result[0].get("cnt", 0)
        except Exception as e:
            logger.warning("[Neo4jBackend] Failed to count edges: %s", e)

        return stats

    async def close(self) -> None:
        """Close Neo4j driver."""
        if self._driver:
            await self._driver.close()
            self._driver = None
            logger.info("[Neo4jBackend] Driver closed")

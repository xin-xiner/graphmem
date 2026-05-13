# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Graph retrieval router: dispatch query plan to corresponding graph strategy."""

import asyncio
import re
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

from openviking_cli.retrieve.types import GraphQueryPlan, TimeRange
from openviking_cli.utils.logger import get_logger

logger = get_logger(__name__)

StrategyType = Literal[
    "entity",
    "event",
    "entity-entity",
    "entity-event",
    "event-event",
]

# Common English stop words that cause Lucene false matches when left unquoted
_STOP_WORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "as", "is", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "must", "shall", "can", "need", "dare", "ought",
}


def _build_keywords(events: List[str]) -> str:
    """Build Lucene OR query from events, filtering stop words to reduce false matches."""
    cleaned = []
    for event in events:
        # Keep only meaningful tokens (length > 1 and not a stop word)
        tokens = [t for t in event.lower().split() if len(t) > 1 and t not in _STOP_WORDS]
        if tokens:
            cleaned.append(" ".join(tokens))
    return " OR ".join(cleaned) if cleaned else ""


class GraphEntityDictionary:
    """In-memory dictionary of known entity/event names for fast (non-LLM) extraction.

    Loads names from Neo4j on first use and refreshes periodically.
    Extraction uses word-boundary regex matching to avoid false positives
    (e.g. "Jon" matching "Jonathan").
    """

    def __init__(self, graph_manager, refresh_interval_sec: int = 60):
        self._graph = graph_manager
        self._refresh_interval = refresh_interval_sec
        self._last_refresh = 0.0
        self._entity_patterns: List[Tuple[str, re.Pattern]] = []
        self._event_patterns: List[Tuple[str, re.Pattern]] = []
        self._lock = asyncio.Lock()

    async def refresh(self) -> None:
        """Refresh name lists from Neo4j if cache is stale."""
        now = time.monotonic()
        if now - self._last_refresh < self._refresh_interval:
            return
        async with self._lock:
            if now - self._last_refresh < self._refresh_interval:
                return
            try:
                backend = self._graph._backend
                er = await backend.execute(
                    "MATCH (n:Node:Dialog:Entity) RETURN collect(DISTINCT n.name) AS names"
                )
                evr = await backend.execute(
                    "MATCH (n:Node:Dialog:Event) RETURN collect(DISTINCT n.name) AS names"
                )
                entity_names = {n.lower() for n in er[0].get("names", []) if n and len(n) > 1}
                event_names = {n.lower() for n in evr[0].get("names", []) if n and len(n) > 1}
                self._entity_patterns = [
                    (name, re.compile(r"\b" + re.escape(name) + r"\b", re.IGNORECASE))
                    for name in entity_names
                ]
                self._event_patterns = [
                    (name, re.compile(r"\b" + re.escape(name) + r"\b", re.IGNORECASE))
                    for name in event_names
                ]
                self._last_refresh = now
                logger.info(
                    "[GraphEntityDictionary] Refreshed: %d entities, %d events",
                    len(self._entity_patterns),
                    len(self._event_patterns),
                )
            except Exception as e:
                logger.warning("[GraphEntityDictionary] Refresh failed: %s", e)

    def extract(self, query: str) -> Tuple[List[str], List[str]]:
        """Return (entities, events) found in query via word-boundary matching."""
        entities = [name for name, pat in self._entity_patterns if pat.search(query)]
        events = [name for name, pat in self._event_patterns if pat.search(query)]
        return entities, events


class GraphRetrievalRouter:
    """
    Router that maps a GraphQueryPlan to one of 5 graph query strategies.

    Usage:
        router = GraphRetrievalRouter(graph_manager)
        plan = GraphQueryPlan(entities=["Jon"], events=["lost job"])
        results = await router.route(plan, aid="default", uid="default")
    """

    def __init__(self, graph_manager):
        self._graph = graph_manager
        self._dictionary = GraphEntityDictionary(graph_manager)

    # ------------------------------------------------------------------
    # Strategy derivation
    # ------------------------------------------------------------------
    @staticmethod
    def derive_strategy(plan: GraphQueryPlan) -> Optional[StrategyType]:
        """
        Auto-derive strategy from entity/event counts.

        | entities | events | strategy       |
        |----------|--------|----------------|
        | 0        | 0      | None (vector)  |
        | 1        | 0      | entity         |
        | >=2      | 0      | entity-entity  |
        | 0        | 1      | event          |
        | 0        | >=2    | event-event    |
        | >=1      | >=1    | entity-event   |
        """
        n_e = len(plan.entities)
        n_v = len(plan.events)

        if n_e == 0 and n_v == 0:
            return None

        if n_e >= 1 and n_v == 0:
            return "entity" if n_e == 1 else "entity-entity"

        if n_e == 0 and n_v >= 1:
            return "event" if n_v == 1 else "event-event"

        return "entity-event"

    # ------------------------------------------------------------------
    # Fast dictionary-based extraction (no LLM)
    # ------------------------------------------------------------------
    async def extract_plan_from_query(self, query: str) -> Optional[GraphQueryPlan]:
        """Extract a GraphQueryPlan from raw query text using in-memory dictionary.

        Returns None when no known entities/events are matched.
        """
        await self._dictionary.refresh()
        entities, events = self._dictionary.extract(query)
        if not entities and not events:
            return None
        logger.info(
            "[GraphRouter] Dictionary extraction: entities=%s events=%s",
            entities, events,
        )
        return GraphQueryPlan(entities=entities, events=events, time_range=TimeRange())

    # ------------------------------------------------------------------
    # Public entry
    # ------------------------------------------------------------------
    async def route(
        self,
        plan: GraphQueryPlan,
        aid: str,
        uid: str,
        *,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        Execute the graph query matching the plan's strategy.

        Returns empty list when strategy is None (caller should fall back
        to pure vector retrieval).
        """
        strategy = self.derive_strategy(plan)
        if strategy is None:
            logger.debug("[GraphRouter] No graph strategy derived; skip graph retrieval")
            return []

        t_from = plan.time_range.from_date
        t_to = plan.time_range.to_date

        logger.info(
            "[GraphRouter] strategy=%s entities=%s events=%s time=%s-%s",
            strategy, plan.entities, plan.events, t_from, t_to,
        )

        match strategy:
            case "entity":
                return await self._query_entity(plan.entities, aid, uid, limit)

            case "event":
                return await self._query_event(
                    plan.events, t_from, t_to, aid, uid, limit
                )

            case "entity-entity":
                return await self._query_entity_entity(plan.entities, aid, uid)

            case "entity-event":
                return await self._query_entity_event(
                    plan.entities, plan.events, t_from, t_to, aid, uid, limit
                )

            case "event-event":
                return await self._query_event_event(
                    plan.events, t_from, t_to, aid, uid, limit
                )

        return []

    # ------------------------------------------------------------------
    # Internal strategy implementations
    # ------------------------------------------------------------------
    async def _query_entity(
        self,
        entities: List[str],
        aid: str,
        uid: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Strategy: entity — lookup entity properties."""
        return await self._graph.search_entities(
            keywords="",
            names=entities,
            account_id=aid,
            user_id=uid,
            limit=limit,
        )

    async def _query_event(
        self,
        events: List[str],
        event_from: Optional[str],
        event_to: Optional[str],
        aid: str,
        uid: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Strategy: event — fulltext search events."""
        keywords = _build_keywords(events)
        return await self._graph.search_events(
            keywords=keywords,
            event_from=event_from,
            event_to=event_to,
            account_id=aid,
            user_id=uid,
            limit=limit,
        )

    async def _query_entity_entity(
        self,
        entities: List[str],
        aid: str,
        uid: str,
    ) -> List[Dict[str, Any]]:
        """Strategy: entity-entity — query relationships between entities (1-3 hops)."""
        return await self._graph.query_entity_entity(
            entities=entities,
            account_id=aid,
            user_id=uid,
        )

    async def _query_entity_event(
        self,
        entities: List[str],
        events: List[str],
        event_from: Optional[str],
        event_to: Optional[str],
        aid: str,
        uid: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Strategy: entity-event — events participated by entities."""
        keywords = _build_keywords(events) if events else None
        return await self._graph.search_events_by_participants(
            entities=entities,
            keywords=keywords,
            event_from=event_from,
            event_to=event_to,
            account_id=aid,
            user_id=uid,
            limit=limit,
        )

    async def _query_event_event(
        self,
        events: List[str],
        event_from: Optional[str],
        event_to: Optional[str],
        aid: str,
        uid: str,
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Strategy: event-event — relationships between events.

        Dispatch by event count:
        - len(events) == 2 → shortest path between two events
        - len(events) >= 3 → relationship network among multiple events
        """
        if len(events) == 2:
            return await self._graph.query_event_event_path(
                event_a=events[0],
                event_b=events[1],
                account_id=aid,
                user_id=uid,
            )
        return await self._graph.query_event_event_network(
            keywords=_build_keywords(events),
            event_from=event_from,
            event_to=event_to,
            account_id=aid,
            user_id=uid,
        )

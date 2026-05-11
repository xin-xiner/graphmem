# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Neo4j schema constraints and indexes for OpenViking graph secondary index."""

from typing import List

from openviking_cli.utils import get_logger

logger = get_logger(__name__)


class GraphSchema:
    """Manages Neo4j schema constraints and indexes."""

    # Constraints
    CONSTRAINTS: List[str] = [
        # URI uniqueness across all nodes
        "CREATE CONSTRAINT node_uri_unique IF NOT EXISTS FOR (n:Node) REQUIRE n.uri IS UNIQUE",
    ]

    # Indexes
    INDEXES: List[str] = [
        # Node name lookup
        "CREATE INDEX node_name_idx IF NOT EXISTS FOR (n:Node) ON (n.name)",
        # Tenant isolation queries
        "CREATE INDEX node_account_user_idx IF NOT EXISTS FOR (n:Node) ON (n.account_id, n.user_id)",
        # Event date ordering
        "CREATE INDEX event_date_idx IF NOT EXISTS FOR (e:Node:Dialog:Event) ON (e.event_date)",
    ]

    # Fulltext indexes
    FULLTEXT_INDEXES: List[str] = [
        # Node name and abstract fuzzy search
        "CREATE FULLTEXT INDEX node_fulltext IF NOT EXISTS FOR (n:Node) ON EACH [n.name, n.abstract]",
    ]

    @classmethod
    async def initialize(cls, session) -> None:
        """Execute all schema DDL on a Neo4j session."""
        for ddl in cls.CONSTRAINTS:
            try:
                await session.run(ddl)
                logger.debug("[GraphSchema] Constraint created: %s", ddl[:60])
            except Exception as e:
                err_msg = str(e).lower()
                if "already exists" in err_msg or "equivalent" in err_msg:
                    logger.debug("[GraphSchema] Skipped (already exists): %s", ddl[:60])
                else:
                    logger.warning("[GraphSchema] Constraint failed: %s - %s", ddl[:60], e)

        for ddl in cls.INDEXES:
            try:
                await session.run(ddl)
                logger.debug("[GraphSchema] Index created: %s", ddl[:60])
            except Exception as e:
                err_msg = str(e).lower()
                if "already exists" in err_msg or "equivalent" in err_msg:
                    logger.debug("[GraphSchema] Skipped (already exists): %s", ddl[:60])
                else:
                    logger.warning("[GraphSchema] Index failed: %s - %s", ddl[:60], e)

        for ddl in cls.FULLTEXT_INDEXES:
            try:
                await session.run(ddl)
                logger.debug("[GraphSchema] Fulltext index created: %s", ddl[:60])
            except Exception as e:
                err_msg = str(e).lower()
                if "already exists" in err_msg or "equivalent" in err_msg:
                    logger.debug("[GraphSchema] Skipped (already exists): %s", ddl[:60])
                else:
                    logger.warning("[GraphSchema] Fulltext index failed: %s - %s", ddl[:60], e)

    # Relation types that support the 'since' property
    RELATION_TYPES_WITH_SINCE: frozenset[str] = frozenset({"KNOWS", "OWNS", "LOCATED_AT"})

    @classmethod
    def get_standard_relation_types(cls) -> List[str]:
        """Return list of standard relation type names."""
        return ["RELATES_TO", "KNOWS", "OWNS", "LOCATED_AT", "PARTICIPATED_IN", "FOLLOWS"]

    @classmethod
    def supports_since(cls, rel_type: str) -> bool:
        """Check if a relation type supports the 'since' property."""
        return rel_type.upper() in cls.RELATION_TYPES_WITH_SINCE

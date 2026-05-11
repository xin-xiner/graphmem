# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Graph database endpoints for OpenViking HTTP Server.

Exposes Neo4j secondary index query APIs for knowledge graph retrieval,
neighbor exploration, path finding, and timeline queries.
"""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from openviking.server.auth import get_request_context
from openviking.server.dependencies import get_service
from openviking.server.identity import RequestContext
from openviking.server.models import Response
from openviking.server.telemetry import run_operation
from openviking.telemetry import TelemetryRequest

router = APIRouter(prefix="/api/v1/graph", tags=["graph"])


# ------------------------------------------------------------------
# Request models
# ------------------------------------------------------------------
class KnowledgeGraphRequest(BaseModel):
    """Request model for knowledge subgraph retrieval."""

    uri: str = Field(..., description="Center node URI")
    depth: int = Field(default=1, ge=1, le=3, description="Expansion depth")
    rel_types: Optional[List[str]] = Field(default=None, description="Filter by relation types")
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    limit: int = Field(default=50, ge=1, le=200)
    telemetry: TelemetryRequest = False


class NeighborsRequest(BaseModel):
    """Request model for neighbor retrieval."""

    uri: str = Field(..., description="Source node URI")
    direction: Literal["both", "incoming", "outgoing"] = Field(default="both")
    rel_types: Optional[List[str]] = Field(default=None, description="Filter by relation types")
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    limit: int = Field(default=50, ge=1, le=200)
    telemetry: TelemetryRequest = False


class PathRequest(BaseModel):
    """Request model for path finding."""

    from_uri: str = Field(..., description="Start node URI")
    to_uri: str = Field(..., description="End node URI")
    max_depth: int = Field(default=3, ge=1, le=5)
    rel_types: Optional[List[str]] = Field(default=None, description="Filter by relation types")
    min_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    telemetry: TelemetryRequest = False


class TimelineRequest(BaseModel):
    """Request model for timeline retrieval."""

    uri: str = Field(..., description="Entity URI")
    since: Optional[str] = Field(default=None, description="Start date (YYYY-MM-DD)")
    until: Optional[str] = Field(default=None, description="End date (YYYY-MM-DD)")
    event_types: Optional[List[str]] = Field(default=None, description="Filter by event types")
    limit: int = Field(default=50, ge=1, le=200)
    telemetry: TelemetryRequest = False


class EntitySearchRequest(BaseModel):
    """Request model for entity URI resolution by name."""

    name: str = Field(..., description="Entity name to resolve")
    telemetry: TelemetryRequest = False


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------
def _get_graph_search(service):
    gs = getattr(service, "graph_search", None)
    if gs is None:
        raise HTTPException(status_code=503, detail="Graph database not enabled")
    return gs


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------
@router.post("/knowledge-graph")
async def knowledge_graph(
    request: KnowledgeGraphRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get knowledge subgraph centered on a node."""
    service = get_service()
    gs = _get_graph_search(service)

    execution = await run_operation(
        operation="graph.knowledge_graph",
        telemetry=request.telemetry,
        fn=lambda: gs.knowledge_graph(
            uri=request.uri,
            depth=request.depth,
            rel_types=request.rel_types,
            min_confidence=request.min_confidence,
            limit=request.limit,
            account_id=_ctx.account_id or "",
            user_id=_ctx.user.user_id if _ctx.user else "",
        ),
    )
    return Response(
        status="ok",
        result=execution.result,
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.post("/neighbors")
async def neighbors(
    request: NeighborsRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get neighbors of a node with connecting edges."""
    service = get_service()
    gs = _get_graph_search(service)

    execution = await run_operation(
        operation="graph.neighbors",
        telemetry=request.telemetry,
        fn=lambda: gs.neighbors(
            uri=request.uri,
            direction=request.direction,
            rel_types=request.rel_types,
            min_confidence=request.min_confidence,
            limit=request.limit,
            account_id=_ctx.account_id or "",
            user_id=_ctx.user.user_id if _ctx.user else "",
        ),
    )
    return Response(
        status="ok",
        result=execution.result,
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.post("/path")
async def find_path(
    request: PathRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Find paths between two nodes."""
    service = get_service()
    gs = _get_graph_search(service)

    execution = await run_operation(
        operation="graph.path",
        telemetry=request.telemetry,
        fn=lambda: gs.path(
            from_uri=request.from_uri,
            to_uri=request.to_uri,
            max_depth=request.max_depth,
            rel_types=request.rel_types,
            min_confidence=request.min_confidence,
            account_id=_ctx.account_id or "",
            user_id=_ctx.user.user_id if _ctx.user else "",
        ),
    )
    return Response(
        status="ok",
        result=execution.result,
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.get("/timeline")
async def timeline(
    uri: str = Query(..., description="Entity URI"),
    since: Optional[str] = Query(default=None, description="Start date (YYYY-MM-DD)"),
    until: Optional[str] = Query(default=None, description="End date (YYYY-MM-DD)"),
    event_types: Optional[List[str]] = Query(default=None, description="Filter by event types"),
    limit: int = Query(default=50, ge=1, le=200),
    telemetry: TelemetryRequest = False,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get timeline events for an entity."""
    service = get_service()
    gs = _get_graph_search(service)

    execution = await run_operation(
        operation="graph.timeline",
        telemetry=telemetry,
        fn=lambda: gs.timeline(
            uri=uri,
            since=since,
            until=until,
            event_types=event_types,
            limit=limit,
            account_id=_ctx.account_id or "",
            user_id=_ctx.user.user_id if _ctx.user else "",
        ),
    )
    return Response(
        status="ok",
        result=execution.result,
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.post("/search")
async def entity_search(
    request: EntitySearchRequest,
    _ctx: RequestContext = Depends(get_request_context),
):
    """Resolve an entity name to its URI."""
    service = get_service()
    gs = _get_graph_search(service)

    execution = await run_operation(
        operation="graph.search",
        telemetry=request.telemetry,
        fn=lambda: gs.search_entity(
            request.name,
            account_id=_ctx.account_id or "",
            user_id=_ctx.user.user_id if _ctx.user else "",
        ),
    )
    uri = execution.result
    return Response(
        status="ok",
        result={"uri": uri, "found": uri is not None},
        telemetry=execution.telemetry,
    ).model_dump(exclude_none=True)


@router.get("/stats")
async def graph_stats(
    _ctx: RequestContext = Depends(get_request_context),
):
    """Get graph database statistics."""
    service = get_service()
    gs = _get_graph_search(service)

    result = await gs.stats(
        account_id=_ctx.account_id or "",
        user_id=_ctx.user.user_id if _ctx.user else "",
    )
    return Response(status="ok", result=result)

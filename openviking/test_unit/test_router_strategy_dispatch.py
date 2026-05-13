# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
功能测试: GraphRetrievalRouter 策略推导和 dispatch

输入: 不同组合的 entities + events
预期: 正确推导 strategy 并调用对应的 GraphManager 方法

运行: python test_router_strategy_dispatch.py
"""

import asyncio
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from unittest.mock import AsyncMock, MagicMock

from openviking.retrieve.graph_retrieval_router import GraphRetrievalRouter
from openviking_cli.retrieve.types import GraphQueryPlan, TimeRange


async def test_all_strategies():
    """Test derive_strategy + route dispatch for all 5 strategies."""

    # Setup mock GraphManager
    mock_graph = MagicMock()
    mock_graph.search_entities = AsyncMock(return_value=[{"uri": "e1"}])
    mock_graph.search_events = AsyncMock(return_value=[{"uri": "ev1"}])
    mock_graph.query_entity_entity = AsyncMock(return_value=[{"hops": 1}])
    mock_graph.search_events_by_participants = AsyncMock(return_value=[{"uri": "ev2"}])
    mock_graph.query_event_event_path = AsyncMock(return_value=[{"hops": 2}])
    mock_graph.query_event_event_network = AsyncMock(return_value=[{"uri": "ev3"}])

    router = GraphRetrievalRouter(graph_manager=mock_graph)

    test_cases = [
        # (entities, events, expected_strategy, expected_method_name)
        (["Jon"], [], "entity", "search_entities"),
        (["Jon", "Mary"], [], "entity-entity", "query_entity_entity"),
        ([], ["graduation"], "event", "search_events"),
        (["Jon"], ["lost job"], "entity-event", "search_events_by_participants"),
        ([], ["A", "B"], "event-event", "query_event_event_path"),
        ([], ["A", "B", "C"], "event-event", "query_event_event_network"),
    ]

    for entities, events, expected_strategy, expected_method in test_cases:
        plan = GraphQueryPlan(entities=entities, events=events, time_range=TimeRange())

        # 1. Test derive_strategy
        strategy = router.derive_strategy(plan)
        assert strategy == expected_strategy, f"derive_strategy failed: {entities}/{events} -> expected {expected_strategy}, got {strategy}"
        print(f"derive_strategy({entities}, {events}) -> {strategy} [OK]")

        # 2. Test route dispatch
        result = await router.route(plan, aid="test_aid", uid="test_uid")
        assert len(result) == 1, f"Expected result for {expected_strategy}, got {result}"

        # 验证调用了预期的方法
        method = getattr(mock_graph, expected_method)
        assert method.await_count > 0, f"Expected {expected_method} to be called for {expected_strategy}"
        print(f"route() dispatched to {expected_method} [OK]")

        # Reset mocks for next case
        mock_graph.search_entities.reset_mock()
        mock_graph.search_events.reset_mock()
        mock_graph.query_entity_entity.reset_mock()
        mock_graph.search_events_by_participants.reset_mock()
        mock_graph.query_event_event_path.reset_mock()
        mock_graph.query_event_event_network.reset_mock()

    # 3. Test empty plan returns None + empty list
    empty_plan = GraphQueryPlan(entities=[], events=[], time_range=TimeRange())
    assert router.derive_strategy(empty_plan) is None
    result = await router.route(empty_plan, aid="test", uid="test")
    assert result == [], "Empty plan should return empty list"
    print("Empty plan -> None strategy, empty result [OK]")

    print("\n[PASS] All strategy derivation and dispatch tests passed")


if __name__ == "__main__":
    try:
        asyncio.run(test_all_strategies())
    except Exception as e:
        print(f"\n[FAIL] {e}")
        sys.exit(1)

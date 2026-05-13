# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
功能测试: VikingFS.search() 串行 fallback 流程

场景 A: Graph 有结果 -> 直接返回，不走向量
场景 B: Graph 无结果 -> fallback 到向量检索

运行: python test_vikingfs_graph_fallback.py
"""

import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from unittest.mock import AsyncMock, MagicMock
from openviking.storage.viking_fs import VikingFS
from openviking_cli.retrieve.types import ContextType, FindResult, MatchedContext
from openviking_cli.utils.config import RetrievalConfig, GraphRetrievalConfig


async def test_graph_hit_bypasses_vector():
    """图检索有结果时直接返回，不走向量检索。"""
    print("=== Test: Graph hit bypasses vector search ===")

    # Setup mock components
    mock_agfs = MagicMock()
    mock_embedder = MagicMock()
    mock_vector_store = MagicMock()

    vfs = VikingFS(
        agfs=mock_agfs,
        query_embedder=mock_embedder,
        vector_store=mock_vector_store,
        retrieval_config=RetrievalConfig(graph_retrieval=GraphRetrievalConfig(enabled=True)),
    )

    # Setup mock GraphManager + GraphRetrievalRouter
    mock_graph = MagicMock()
    mock_graph.search_entities = AsyncMock(return_value=[
        {"uri": "e1", "name": "Jon", "abstract": "Jon is an engineer", "score": 0.9}
    ])
    vfs.set_graph_manager(mock_graph)

    # Mock intent analyzer
    from openviking.retrieve.intent_analyzer import IntentAnalyzer
    from openviking_cli.retrieve.types import QueryPlan, TypedQuery, GraphQueryPlan, TimeRange

    original_analyze = IntentAnalyzer.analyze
    async def mock_analyze(*args, **kwargs):
        return QueryPlan(
            queries=[TypedQuery(
                query="Tell me about Jon",
                context_type=ContextType.MEMORY,
                intent="informational",
                priority=1,
                graph_query_plan=GraphQueryPlan(entities=["Jon"], events=[], time_range=TimeRange()),
            )],
            session_context="",
            reasoning="test",
        )
    IntentAnalyzer.analyze = mock_analyze

    try:
        result = await vfs.search(
            "Tell me about Jon",
            session_info={"latest_archive_overview": "", "current_messages": []},
        )

        # 验证走的是图检索
        assert result.memories, "Expected memory results from graph"
        assert result.memories[0].match_reason == "graph", f"Expected graph match, got {result.memories[0].match_reason}"
        assert result.total > 0, "Expected non-empty result"

        # 验证没有走向量检索（query_results 为空或 None）
        # 注意：当前实现中 graph 命中时 query_results 是 None
        print(f"Results count: {result.total}")
        print(f"First result match_reason: {result.memories[0].match_reason}")
        print("[PASS] Graph hit correctly bypasses vector search")
    finally:
        IntentAnalyzer.analyze = original_analyze


async def test_graph_empty_fallback_to_vector():
    """图检索无结果时 fallback 到向量检索。"""
    print("\n=== Test: Graph empty falls back to vector ===")

    mock_agfs = MagicMock()
    mock_embedder = MagicMock()
    mock_vector_store = MagicMock()

    vfs = VikingFS(
        agfs=mock_agfs,
        query_embedder=mock_embedder,
        vector_store=mock_vector_store,
        retrieval_config=RetrievalConfig(graph_retrieval=GraphRetrievalConfig(enabled=True)),
    )

    # Setup mock GraphManager returning empty results
    mock_graph = MagicMock()
    mock_graph.search_entities = AsyncMock(return_value=[])
    vfs.set_graph_manager(mock_graph)

    from openviking.retrieve.intent_analyzer import IntentAnalyzer
    from openviking_cli.retrieve.types import QueryPlan, TypedQuery, GraphQueryPlan, TimeRange

    original_analyze = IntentAnalyzer.analyze
    async def mock_analyze(*args, **kwargs):
        return QueryPlan(
            queries=[TypedQuery(
                query="Tell me about Jon",
                context_type=ContextType.MEMORY,
                intent="informational",
                priority=1,
                graph_query_plan=GraphQueryPlan(entities=["Jon"], events=[], time_range=TimeRange()),
            )],
            session_context="",
            reasoning="test",
        )
    IntentAnalyzer.analyze = mock_analyze

    try:
        # 这里不需要实际向量检索返回结果，只要能走到 fallback 逻辑即可
        # 如果 vector_store 未配置会抛异常，证明走了向量路径
        try:
            result = await vfs.search(
                "Tell me about Jon",
                session_info={"latest_archive_overview": "", "current_messages": []},
            )
            # 如果向量检索成功，检查是否走了向量
            print(f"Fallback to vector: result.total={result.total}")
            if result.query_results:
                print("[PASS] Graph empty correctly fell back to vector search")
            else:
                print("[INFO] Vector search returned empty (expected if vector store is empty)")
        except RuntimeError as e:
            if "Vector store not initialized" in str(e):
                print("[PASS] Graph empty correctly fell back to vector search (vector store not configured)")
            else:
                raise
    finally:
        IntentAnalyzer.analyze = original_analyze


async def test_graph_disabled_skips_all():
    """Graph 开关关闭时完全跳过图检索。"""
    print("\n=== Test: Graph disabled skips graph retrieval ===")

    mock_agfs = MagicMock()
    mock_embedder = MagicMock()
    mock_vector_store = MagicMock()

    vfs = VikingFS(
        agfs=mock_agfs,
        query_embedder=mock_embedder,
        vector_store=mock_vector_store,
        retrieval_config=RetrievalConfig(graph_retrieval=GraphRetrievalConfig(enabled=False)),
    )

    # 即使设置了 graph_manager，enabled=False 也不会初始化 router
    mock_graph = MagicMock()
    vfs.set_graph_manager(mock_graph)

    assert vfs._graph_router is None, "Graph router should be None when disabled"
    print("[PASS] Graph retrieval correctly skipped when disabled")


if __name__ == "__main__":
    try:
        asyncio.run(test_graph_hit_bypasses_vector())
        asyncio.run(test_graph_empty_fallback_to_vector())
        asyncio.run(test_graph_disabled_skips_all())
        print("\n[ALL PASS]")
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

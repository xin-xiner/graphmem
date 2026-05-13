# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
功能测试: IntentAnalyzer 在非 memory context 下不提取 graph_query_plan

输入: "Create an RFC document"
Context: skill
预期: graph_query_plan is None

运行: python test_intent_analyzer_non_memory.py
"""

import asyncio
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from openviking.retrieve.intent_analyzer import IntentAnalyzer
from openviking_cli.retrieve.types import ContextType


async def test_skill_no_graph_plan():
    analyzer = IntentAnalyzer(max_recent_messages=5)

    result = await analyzer.analyze(
        compression_summary="",
        messages=[],
        current_message="Create an RFC document",
        context_type=ContextType.SKILL,
    )

    assert result.queries, "Expected at least one query"
    q = result.queries[0]

    print(f"Query text: {q.query}")
    print(f"Context type: {q.context_type}")
    print(f"GraphPlan: {q.graph_query_plan}")

    # 验证 graph_query_plan 为空/None
    assert q.graph_query_plan is None, f"graph_query_plan should be None for skill context, got {q.graph_query_plan}"

    print("\n[PASS] Skill context correctly skips graph_query_plan extraction")


async def test_resource_no_graph_plan():
    analyzer = IntentAnalyzer(max_recent_messages=5)

    result = await analyzer.analyze(
        compression_summary="",
        messages=[],
        current_message="What is the standard format for RFC documents",
        context_type=ContextType.RESOURCE,
    )

    assert result.queries, "Expected at least one query"
    q = result.queries[0]

    print(f"Query text: {q.query}")
    print(f"Context type: {q.context_type}")
    print(f"GraphPlan: {q.graph_query_plan}")

    assert q.graph_query_plan is None, f"graph_query_plan should be None for resource context, got {q.graph_query_plan}"

    print("\n[PASS] Resource context correctly skips graph_query_plan extraction")


if __name__ == "__main__":
    try:
        asyncio.run(test_skill_no_graph_plan())
        asyncio.run(test_resource_no_graph_plan())
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

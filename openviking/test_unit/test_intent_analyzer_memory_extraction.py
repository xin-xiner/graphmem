# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
功能测试: IntentAnalyzer 在 memory context 下提取 graph_query_plan

输入: "What happened to Jon after he lost his job in 2023?"
预期: entities=["Jon"], events=["lost job"], time_range.from_date="2023-01-01"

运行: python test_intent_analyzer_memory_extraction.py
"""

import asyncio
import os
import sys

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from openviking.retrieve.intent_analyzer import IntentAnalyzer
from openviking_cli.retrieve.types import ContextType


async def test_memory_extraction():
    analyzer = IntentAnalyzer(max_recent_messages=5)

    result = await analyzer.analyze(
        compression_summary="",
        messages=[],
        current_message="What happened to Jon after he lost his job in 2023?",
        context_type=ContextType.MEMORY,
    )

    assert result.queries, "Expected at least one query"
    q = result.queries[0]

    print(f"Query text: {q.query}")
    print(f"Context type: {q.context_type}")

    # 验证 graph_query_plan 存在
    assert q.graph_query_plan is not None, "graph_query_plan should NOT be None for memory context"
    print(f"GraphPlan entities: {q.graph_query_plan.entities}")
    print(f"GraphPlan events: {q.graph_query_plan.events}")
    print(f"GraphPlan time_range: {q.graph_query_plan.time_range}")

    # 验证提取内容 (允许 LLM 输出略有差异，用包含性检查)
    entities = [e.lower() for e in q.graph_query_plan.entities]
    events = [e.lower() for e in q.graph_query_plan.events]

    assert "jon" in entities, f"Expected 'Jon' in entities, got {q.graph_query_plan.entities}"
    assert any("lost" in e or "job" in e for e in events), f"Expected 'lost job' related event, got {q.graph_query_plan.events}"
    assert q.graph_query_plan.time_range.from_date is not None, "Expected time_range.from_date to be set"
    assert "2023" in q.graph_query_plan.time_range.from_date, f"Expected 2023 in from_date, got {q.graph_query_plan.time_range.from_date}"

    print("\n[PASS] Memory context graph_query_plan extraction works correctly")


if __name__ == "__main__":
    try:
        asyncio.run(test_memory_extraction())
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

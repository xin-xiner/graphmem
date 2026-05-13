# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""
功能测试: Neo4jBackend 查询方法 Cypher 语法验证

前提: Neo4j 已启动且 schema 已初始化 (有 node_fulltext 索引)
预期: 6 个查询方法能正常执行不报错 (数据可能为空，但不抛异常)

运行: python test_neo4j_cypher_validation.py
"""

import asyncio
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from openviking.storage.graphdb.neo4j_backend import Neo4jBackend


NEO4J_URI = "bolt://localhost:7687"
NEO4J_USER = "neo4j"
NEO4J_PASS = "password"  # CHANGE THIS to your actual password
NEO4J_DB = "neo4j"


async def test_all_queries():
    backend = Neo4jBackend(
        uri=NEO4J_URI,
        username=NEO4J_USER,
        password=NEO4J_PASS,
        database=NEO4J_DB,
    )

    aid, uid = "test_account", "test_user"

    # 1. search_entities (by names)
    print("1. Testing search_entities (by names)...")
    result = await backend.search_entities(
        keywords="", names=["Jon"],
        account_id=aid, user_id=uid, limit=10,
    )
    print(f"   Result count: {len(result)}")

    # 2. search_entities (by keywords)
    print("2. Testing search_entities (by keywords)...")
    result = await backend.search_entities(
        keywords="Jon", names=[],
        account_id=aid, user_id=uid, limit=10,
    )
    print(f"   Result count: {len(result)}")

    # 3. search_events
    print("3. Testing search_events...")
    result = await backend.search_events(
        keywords="graduation",
        event_from="2020-01-01", event_to="2025-12-31",
        account_id=aid, user_id=uid, limit=10,
    )
    print(f"   Result count: {len(result)}")

    # 4. query_entity_entity
    print("4. Testing query_entity_entity...")
    result = await backend.query_entity_entity(
        entities=["Jon", "Mary"],
        account_id=aid, user_id=uid,
    )
    print(f"   Result count: {len(result)}")

    # 5. search_events_by_participants
    print("5. Testing search_events_by_participants...")
    result = await backend.search_events_by_participants(
        entities=["Jon"], keywords="lost job",
        event_from=None, event_to=None,
        account_id=aid, user_id=uid, limit=10,
    )
    print(f"   Result count: {len(result)}")

    # 6. query_event_event_path
    print("6. Testing query_event_event_path...")
    result = await backend.query_event_event_path(
        event_a="graduation", event_b="first job",
        account_id=aid, user_id=uid,
    )
    print(f"   Result count: {len(result)}")

    # 7. query_event_event_network
    print("7. Testing query_event_event_network...")
    result = await backend.query_event_event_network(
        keywords="graduation OR job OR marriage",
        event_from=None, event_to=None,
        account_id=aid, user_id=uid,
    )
    print(f"   Result count: {len(result)}")

    await backend.close()
    print("\n[PASS] All Cypher queries executed without errors")


if __name__ == "__main__":
    try:
        asyncio.run(test_all_queries())
    except Exception as e:
        print(f"\n[FAIL] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

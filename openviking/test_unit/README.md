# 图检索功能测试脚本

每个脚本可独立运行，不需要 pytest。

## 测试文件列表

| 文件 | 测试内容 | 依赖 |
|------|---------|------|
| `test_intent_analyzer_memory_extraction.py` | memory context 下 LLM 提取 graph_query_plan | LLM API |
| `test_intent_analyzer_non_memory.py` | skill/resource context 下 graph_query_plan 为空 | LLM API |
| `test_router_strategy_dispatch.py` | 5 种策略推导 + route dispatch 正确性 | 无外部依赖 |
| `test_neo4j_cypher_validation.py` | 6 个 Cypher 查询 Neo4j 执行不报错 | Neo4j 实例 |
| `test_vikingfs_graph_fallback.py` | VikingFS.search() 串行 fallback 流程 | mock |

## 运行方式

```bash
# 1. 意图分析 - memory 提取
python test_intent_analyzer_memory_extraction.py

# 2. 意图分析 - 非 memory 不提取
python test_intent_analyzer_non_memory.py

# 3. 路由策略推导和分发（纯 mock，最快）
python test_router_strategy_dispatch.py

# 4. Neo4j Cypher 语法验证（需改密码）
python test_neo4j_cypher_validation.py

# 5. VikingFS fallback 流程
python test_vikingfs_graph_fallback.py
```

## 预期输出示例

### test_intent_analyzer_memory_extraction.py
```
Query text: Jon lost job 2023 aftermath
Context type: memory
GraphPlan entities: ['Jon']
GraphPlan events: ['lost job']
GraphPlan time_range: TimeRange(from_date='2023-01-01', to_date='2023-12-31')

[PASS] Memory context graph_query_plan extraction works correctly
```

### test_router_strategy_dispatch.py
```
derive_strategy(['Jon'], []) -> entity [OK]
route() dispatched to search_entities [OK]
derive_strategy(['Jon', 'Mary'], []) -> entity-entity [OK]
route() dispatched to query_entity_entity [OK]
...
[PASS] All strategy derivation and dispatch tests passed
```

### test_neo4j_cypher_validation.py
```
1. Testing search_entities (by names)...
   Result count: 0
2. Testing search_entities (by keywords)...
   Result count: 0
...
[PASS] All Cypher queries executed without errors
```

> 数据为空是正常的（测试环境可能没有数据），关键是**不抛异常**。

## 注意事项

1. **test_intent_analyzer_*.py** 需要 LLM API 可用（会实际调用 VLM）
2. **test_neo4j_cypher_validation.py** 需要修改文件里的 `NEO4J_PASS` 为你的密码
3. **test_vikingfs_graph_fallback.py** 使用了 mock，但依赖 IntentAnalyzer 导入

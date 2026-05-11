# Neo4j Graph Secondary Index 设计方案

## 1. 架构目标

将 OpenViking 的图数据库从 KuzuDB 迁移至 Neo4j，作为**二级索引**（secondary index）。核心目标：

- **实体静态属性** → 存 VikingFS `.md` 文件（主存储）
- **实体间关系 + 事件** → 同步到 Neo4j（图索引）
- **语义检索** → 利用 Neo4j 全文索引实现事件/实体内容搜索
- **时序查询** → 利用 `PARTICIPATED_IN` 关系查询人生经历时间线

## 2. 多标签节点设计

采用 L0/L1/L2 三层标签体系：

```
:Node:Dialog:Entity    ← 实体（人、企业、项目等）
:Node:Dialog:Event     ← 事件（经历、里程碑、成就等）
```

| 层级 | 标签 | 含义 |
|------|------|------|
| L0 | `:Node` | 所有图节点的根标签 |
| L1 | `:Dialog` | 对话场景标签 |
| L2 | `:Entity` / `:Event` | 实体类型或事件类型 |

**属性设计（所有节点通用）：**

- `uri` — VikingFS 文件路径（唯一标识）
- `name` — 实体名或事件标题
- `node_type` — 细分类别（person, business, event 等）
- `abstract` — 摘要（实体为前200字内容，事件为 summary）
- `event_date` — 事件专属属性（YYYY-MM-DD）
- `account_id` / `user_id` — 租户隔离

## 3. 记忆提取两阶段分离

V2 记忆提取采用**单次 LLM 调用**，但在 prompt 中强制要求 LLM 按以下顺序输出：

### Phase 1 — 提取静态实体（Entities）

- 只提取**不受时间影响的固有属性**
- 禁止写入：事件、成就、时间、前后状态变化
- **规则**：当不确定某条事实属于 entity 还是 event 时，**优先作为 event**

### Phase 2 — 提取事件（Events）

- 每个独立经历、里程碑、状态变化都作为**独立事件文件**
- 高召回原则：宁可冗余，不可遗漏
- 每个事件必须与涉及的实体建立 `PARTICIPATED_IN` 关系

**Prompt 注入位置：** `extract_loop.py` system message

### Entity vs Event 区分原则

```
Entities = 此刻的静态快照（名片）
Events   = 任何随时间发生的变化（日记）
```

**具体边界：**

| 应该放在 Entity | 应该放在 Event |
|----------------|---------------|
| 职业身份（当前） | 失业、跳槽、创业 |
| 技能/特长 | 获得某个奖项/成就 |
| 行业/规模 | 参与某个项目/活动 |
| 技术栈 | 时间相关的任何经历 |

## 4. Schema 配置

### 4.1 Neo4j Schema（`storage/graphdb/schema.py`）

```python
CONSTRAINTS = [
    "CREATE CONSTRAINT node_uri_unique IF NOT EXISTS FOR (n:Node) REQUIRE n.uri IS UNIQUE",
]

INDEXES = [
    "CREATE INDEX node_name_idx IF NOT EXISTS FOR (n:Node) ON (n.name)",
    "CREATE INDEX node_account_user_idx IF NOT EXISTS FOR (n:Node) ON (n.account_id, n.user_id)",
    "CREATE INDEX event_date_idx IF NOT EXISTS FOR (e:Node:Dialog:Event) ON (e.event_date)",
]

FULLTEXT_INDEXES = [
    "CREATE FULLTEXT INDEX node_fulltext IF NOT EXISTS FOR (n:Node) ON EACH [n.name, n.abstract]",
]
```

### 4.2 关系类型

```python
RELATION_TYPES_WITH_SINCE = {"KNOWS", "OWNS", "LOCATED_AT"}
STANDARD_TYPES = ["RELATES_TO", "KNOWS", "OWNS", "LOCATED_AT", "PARTICIPATED_IN", "FOLLOWS"]
```

## 5. Graph 同步流程

### 5.1 写入链路（Commit 时触发）

```
Session Commit
    │
    ▼
ExtractLoop (LLM 提取 entities + events + relations)
    │
    ▼
MemoryUpdater.apply_operations()
    ├── 写入 VikingFS (.md 文件)
    ├── Vectorize (向量化入库)
    └── _sync_to_graph() ──▶ Neo4j
            ├── upsert_entity()   ──▶ MERGE :Node:Dialog:Entity
            ├── upsert_event()    ──▶ MERGE :Node:Dialog:Event
            └── 后续: _sync_graph_relations() ──▶ CREATE 关系边
```

### 5.2 核心同步规则

1. **Entity 同步**：URI 路径推断 `entity_type`（`.../entities/{category}/...`）
2. **Event 同步**：`abstract` 从 `MEMORY_FIELDS` JSON 的 `summary` 字段读取
3. **Event Date**：优先从 URI 路径提取（`.../events/YYYY/MM/DD/...`），其次从内容首行正则
4. **关系同步**：基于 `operations.relations` 数组，用实体名 → URI 映射解析后创建边

### 5.3 关键修复记录

| 问题 | 修复位置 | 方案 |
|------|---------|------|
| `MERGE ... ON CREATE SET` 语法错误 | `neo4j_backend.py` | 改用 `coalesce(node.created_at, $created_at)` |
| `relations` 被过滤丢失 | `extract_loop.py` | `expected_fields` 加入 `"relations"` |
| 实体名解析失败 | `compressor_v2.py` | basename（文件名）作为主要解析策略 |
| 双同步覆盖节点 | `compressor_v2.py` | `_sync_graph_relations` 只创建关系，不重复 upsert 节点 |
| LLM 看不到 schema 规则 | `extract_loop.py` | 注入 `type_descriptions` 到 system prompt |
| 事件/实体内容混写 | `entities.yaml` + `events.yaml` | Content Boundaries 规则强化 |

## 6. 全文检索

Neo4j 内置全文索引 `node_fulltext`，覆盖 `name` 和 `abstract`。

### 6.1 基本用法

```cypher
-- 搜索所有含 "lost job" 的节点
CALL db.index.fulltext.queryNodes('node_fulltext', 'lost job')
YIELD node, score
RETURN node.name, node.abstract, score
ORDER BY score DESC
```

### 6.2 限定事件类型

```cypher
CALL db.index.fulltext.queryNodes('node_fulltext', 'lost job')
YIELD node, score
WHERE node.node_type = 'event'
RETURN node.name, node.event_date, node.abstract, score
```

### 6.3 从实体出发搜索事件

```cypher
-- 先定位 Jon，再搜他的事件
CALL db.index.fulltext.queryNodes('node_fulltext', 'Jon') YIELD node AS jon
WITH jon ORDER BY score DESC LIMIT 1
MATCH (jon)-[:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
RETURN ev.name, ev.event_date, ev.abstract
ORDER BY ev.event_date DESC
```

## 7. 常用 Cypher 查询示例

### 7.1 查看某人经历的所有事件

```cypher
MATCH (p:Node:Dialog:Entity {name: 'Jon'})-[:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
RETURN ev.name AS event, ev.event_date AS date, ev.abstract AS summary
ORDER BY date
```

### 7.2 两人共同参与的事件

```cypher
MATCH (jon:Node:Dialog:Entity {name: 'Jon'})-[:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
      <-[:PARTICIPATED_IN]-(gina:Node:Dialog:Entity {name: 'Gina'})
RETURN ev.name, ev.event_date, ev.abstract
ORDER BY ev.event_date
```

### 7.3 多人共同参与（通用 N 人）

```cypher
UNWIND $names AS person_name
MATCH (p:Node:Dialog:Entity)-[:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
WHERE lower(p.name) = lower(person_name)
WITH ev, collect(DISTINCT p.name) AS participants
WHERE size(participants) = size($names)
RETURN ev.name, ev.event_date, ev.abstract, participants
ORDER BY ev.event_date
```
参数：`$names = ['Jon', 'Gina']`（支持任意人数）

### 7.4 时间线查询

```cypher
MATCH (p:Node:Dialog:Entity {name: 'Jon'})-[:PARTICIPATED_IN]->(ev:Node:Dialog:Event)
WHERE ev.event_date >= '2023-01-01' AND ev.event_date <= '2023-12-31'
RETURN ev.name, ev.event_date, ev.abstract
ORDER BY ev.event_date
```

## 8. 修改文件清单

| 文件 | 修改内容 |
|------|---------|
| `storage/graphdb/neo4j_backend.py` | Neo4j 异步驱动封装、CRUD、全文检索 `search_text()` |
| `storage/graphdb/graph_manager.py` | 租户隔离封装、关系阈值过滤、URI 解析 |
| `storage/graphdb/schema.py` | 约束、索引、全文索引 DDL |
| `storage/viking_fs.py` | 移除 `_sync_write_to_graph`（避免循环导入+双同步） |
| `session/memory/extract_loop.py` | 注入 `type_descriptions`、提取顺序规则、关系强制规则 |
| `session/memory/memory_updater.py` | `_sync_to_graph()` 同步实体/事件到 Neo4j |
| `session/memory/schema_model_generator.py` | `RelationItem` Pydantic Model、加入 `relations` 字段 |
| `session/compressor_v2.py` | 编排提取流程、`_sync_graph_relations()` 关系同步 |
| `session/memory/utils/content.py` | `deserialize_metadata` 改用 `json_repair` |
| `prompts/templates/memory/entities.yaml` | Content Boundaries 规则、通用排除原则 |
| `prompts/templates/memory/profile.yaml` | "只记录当前用户"规则 |
| `prompts/templates/memory/events.yaml` | 高召回规则、独立事件提取、反合并规则 |
| `session/memory/session_extract_context_provider.py` | Schema 过滤、上下文传递 |
| `ov.conf` | 存储配置中添加 `graphdb` 配置项 |

## 9. 配置示例

```toml
[storage]
# ... 其他存储配置 ...

[storage.graphdb]
enabled = true
backend = "neo4j"
uri = "bolt://localhost:7687"
username = "neo4j"
password = "xxx"
database = "neo4j"

[memory]
version = "v2"
eager_prefetch = false
```

## 10. 已知限制

1. **单次 LLM 调用**：entities 和 events 在同一个 JSON 中返回，LLM 可能仍然混淆边界。如需更严格分离，需改为两次 LLM 调用（实体先行 → 事件跟进）。
2. **事件去重**：当前没有跨 session 的事件去重机制，同一经历在不同对话中可能被多次提取。
3. **Abstract 截断**：event 的 `abstract` 限制 500 字符，长 summary 会被截断，影响全文检索召回。
4. **关系方向**：`PARTICIPATED_IN` 默认从 Entity 指向 Event（单向）。如需双向遍历，Cypher 查询不受影响。

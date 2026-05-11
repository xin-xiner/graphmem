# 图记忆（Graph Memory）场景化分析

## 1. 核心前提

图记忆（Neo4j 二级索引）的价值在于：**建立实体间的动态关系网络**。它最适合处理"谁/什么"与"谁/什么"在"何时/何地"以何种方式产生关联。

三种场景对图记忆的需求差异极大：

| 维度 | 对话场景 | 编程场景 | 科研场景 |
|------|---------|---------|---------|
| 核心实体 | 人、组织、项目 | 代码库、模块、API | 论文、概念、作者 |
| 时间敏感度 | 高（人生经历） | 中（版本演进） | 低（知识积累） |
| 关系复杂度 | 中（人际网络） | 高（依赖图） | 极高（引用网络） |
| 查询模式 | 时序+语义 | 拓扑+依赖 | 引用+关联 |

---

## 2. 对话场景（Conversation）

### 2.1 适用性评估：★★★★★

对话是图记忆**最自然**的应用场景。用户和助手的对话天然产生：
- **人物实体**（用户本人、提到的朋友、同事、公众人物）
- **事件**（经历、计划、约定、情绪变化）
- **关系**（认识、合作、冲突、亲属）

### 2.2 实体设计

| 类型 | 内容 | 示例 |
|------|------|------|
| `person` | 静态属性：职业、技能、性格、偏好 | "软件工程师，擅长 Python，内向" |
| `business` | 行业、规模、状态 | "AI 初创公司，50人，B轮" |
| `project` | 目标、技术栈、状态 | "开源推荐系统，Go+Redis，活跃" |
| `location` | 地理、类型 | "旧金山，远程办公为主" |

### 2.3 事件设计

| 类型 | 触发条件 | 示例 |
|------|---------|------|
| `career_change` | 职业状态变化 | "2023年1月从银行离职，开始创业" |
| `achievement` | 获得成果 | "2022年舞蹈比赛获一等奖" |
| `meeting` | 人际互动 | "2023年7月与 Gina 讨论舞蹈工作室合作" |
| `plan` | 未来约定 | "约定下周三一起排练" |

### 2.4 关系设计

```
(Jon)-[:KNOWS {since: "2020"}]->(Gina)
(Jon)-[:PARTICIPATED_IN]->(job_loss_event)
(Jon)-[:OWNS]->(dance_studio)
```

### 2.5 查询模式

- **人生时间线**：`MATCH (p:Person)-[:PARTICIPATED_IN]->(ev:Event) ORDER BY ev.date`
- **社交重叠**：`MATCH (a)-[:PARTICIPATED_IN]->(ev)<-[:PARTICIPATED_IN]-(b)`
- **语义搜索**：全文索引检索事件内容中的关键词

### 2.6 局限

- 对话是**流式输入**，实体和事件可能分散在多个 session 中，需要跨 session 去重
- 用户可能提及**虚构人物**或**名人**，需要区分"用户的实体"和"通用知识"
- 情绪状态是瞬时的，不适合作为实体静态属性，但可作为 event 的情绪标签

---

## 3. 编程场景（Coding / Software Engineering）

### 3.1 适用性评估：★★★★☆

编程场景非常适合图记忆，但**实体定义需要重新设计**。代码世界的核心不是"人"，而是"代码实体"及其依赖关系。

### 3.2 实体设计

| 类型 | 内容 | 示例 |
|------|------|------|
| `codebase` | 仓库、语言、框架 | "openviking 后端，Python，FastAPI" |
| `module` | 模块、职责 | "storage/graphdb — Neo4j 封装" |
| `function` | 函数签名、职责 | `upsert_entity(uri, name, ...)` |
| `api` | 接口、协议 | "REST /api/v1/memories/commit" |
| `class` | 类、继承关系 | `GraphManager` |
| `data_model` | 数据模型、Schema | `MemoryTypeSchema` |
| `dependency` | 外部库、版本 | "neo4j-driver ^5.0" |

### 3.3 事件设计

代码世界的事件是**变更历史**（类似 Git）：

| 类型 | 触发条件 | 示例 |
|------|---------|------|
| `refactor` | 代码重构 | "将 KuzuDB 替换为 Neo4j" |
| `bug_fix` | 修复问题 | "修复 Cypher ON CREATE SET 语法错误" |
| `feature_add` | 新增功能 | "添加全文检索 search_text()" |
| `api_change` | 接口变更 | "新增 graph_manager.query() 方法" |
| `dependency_update` | 依赖升级 | "neo4j 驱动从 4.x 升级到 5.x" |

### 3.4 关系设计

编程场景的关系是**代码依赖图**：

```
(GraphManager)-[:DEPENDS_ON]->(Neo4jBackend)
(GraphManager)-[:IMPORTS]->(GraphSchema)
(upsert_entity)-[:BELONGS_TO]->(Neo4jBackend)
(GraphManager)-[:USES {version: "5.x"}]->(neo4j_driver)
```

### 3.5 与对话场景的差异

| 维度 | 对话场景 | 编程场景 |
|------|---------|---------|
| 时间线含义 | 人生经历 | 版本演进/技术债累积 |
| PARTICIPATED_IN | 人参与事件 | 模块参与重构/特性 |
| KNOWS | 人际关系 | 模块间调用关系 |
| OWNS | 人拥有企业 | 模块拥有子函数 |

### 3.6 查询模式

- **依赖分析**：`MATCH (m:Module)-[:DEPENDS_ON*1..3]->(dep)` — 找某模块的间接依赖
- **变更影响**：`MATCH (refactor:Event {type: 'refactor'})-[:AFFECTS]->(module)` — 某重构影响了哪些模块
- **接口消费者**：`MATCH (api:API)<-[:CALLS]-(consumer)` — 谁调用了这个 API

### 3.7 局限

- **AST 粒度**：函数/类级别的实体需要从代码解析（Tree-sitter / LSP）提取，而非 LLM 从对话中推断
- **版本漂移**：代码实体随时间变化（函数签名改了），需要版本化或合并策略
- **与 Git 重叠**：部分功能（变更历史、blame）Git 做得更好，图记忆应聚焦**跨模块语义关系**

### 3.8 建议

编程场景的图记忆应作为**代码知识图谱**的补充层：
- 用 AST 分析提取实体和依赖（准确）
- 用 LLM 从对话/PR/注释中提取设计决策、技术债、架构意图（语义）
- 两者在图数据库中融合，支持"为什么这里这样设计"的查询

---

## 4. 科研场景（Research / Scientific Work）

### 4.1 适用性评估：★★★★★

科研场景是图记忆的**高价值场景**。学术界天然是图结构：
- 论文引用网络
- 作者合作关系
- 概念/方法之间的演进关系
- 实验数据与结论之间的支持关系

### 4.2 实体设计

| 类型 | 内容 | 示例 |
|------|------|------|
| `paper` | 标题、摘要、年份、期刊 | "Attention Is All You Need, 2017, NeurIPS" |
| `author` | 姓名、机构、h-index | "Ashish Vaswani, Google Brain" |
| `concept` | 技术概念、方法 | "Transformer, Self-Attention, BERT" |
| `dataset` | 数据集、规模、领域 | "WMT 2014, 4500万句对" |
| `experiment` | 实验配置、结果 | "BLEU 28.4, 英德翻译, 8x P100" |
| `institution` | 机构、国家 | "Google Brain, 美国" |

### 4.3 事件设计

科研的"事件"是**知识演进节点**：

| 类型 | 触发条件 | 示例 |
|------|---------|------|
| `publication` | 论文发表 | "2023年5月发表 GPT-4 技术报告" |
| `citation` | 被引用/引用他人 | "被引用 5000 次" |
| `method_adoption` | 方法被采用 | "BERT 的预训练范式被 RoBERTa 继承" |
| `experiment_run` | 实验执行 | "在 ImageNet 上训练 ResNet-152" |
| `collaboration` | 合作开始/结束 | "与 OpenAI 合作 RLHF 项目" |

### 4.4 关系设计

科研场景的关系是**知识谱系**：

```
(paper:Attention_Is_All_You_Need)-[:CITES]->(paper:Neural_Machine_Translation)
(author:Vaswani)-[:AUTHORED {position: "first"}]->(paper:Attention_Is_All_You_Need)
(concept:Transformer)-[:EVOLVED_INTO]->(concept:BERT)
(concept:Transformer)-[:EVOLVED_INTO]->(concept:GPT)
(experiment:WMT_EnDe)-[:EVALUATES]->(model:Transformer_Big)
```

### 4.5 查询模式

- **引用网络**：`MATCH (p:Paper)-[:CITES*1..5]->(target)` — 某论文的知识溯源
- **概念谱系**：`MATCH (concept:Concept)-[:EVOLVED_INTO*1..3]->(descendant)` — 方法演进链
- **合作网络**：`MATCH (a:Author)-[:COAUTHORED]->(b:Author)` — 作者合作关系
- **方法迁移**：`MATCH (method:Concept)-[:USED_IN]->(paper:Paper)` — 某方法在哪些领域被应用

### 4.6 与编程场景的协同

科研和编程高度重叠（AI 研究）：
- 论文中的方法 → 代码实现（`concept` 与 `module` 的 `IMPLEMENTS` 关系）
- 实验结果 → 代码配置（`experiment` 与 `function` 的 `PRODUCED_BY` 关系）
- 作者 → 开发者（`author` 与 `person` 的 `IS` 关系）

### 4.7 局限

- **数据源**：论文元数据需要从 Semantic Scholar / CrossRef / arXiv API 获取，LLM 从对话中推断不可靠
- **引用网络规模**：单篇热门论文可能有上万引用，图查询需要分页和采样
- **概念消歧**："Attention" 在不同领域含义不同，需要领域标签或上下文消歧
- **时效性**：科研知识更新快，需要定期同步最新论文

### 4.8 建议

科研场景的图记忆应**对接学术数据库**：
- 用 Semantic Scholar API 批量导入论文、作者、引用关系
- 用 LLM 从对话中提取"用户正在读哪篇论文"、"对哪个方法感兴趣"
- 在用户提问时，结合图数据库中的引用网络给出"相关论文推荐"

---

## 5. 三场景对比总结

| 维度 | 对话 | 编程 | 科研 |
|------|------|------|------|
| **核心图结构** | 人-事-时网络 | 模块-依赖-版本图 | 论文-引用-概念谱系 |
| **实体粒度** | 粗（人/企业/项目） | 细（函数/类/模块） | 中（论文/概念/作者） |
| **事件粒度** | 人生里程碑 | 代码变更 | 论文发表/方法演进 |
| **时间敏感度** | 高 | 中 | 低 |
| **数据源** | LLM 从对话提取 | AST + LLM | 学术 API + LLM |
| **查询价值** | 回忆人生细节 | 理解代码架构 | 追踪知识演进 |
| **图记忆定位** | 主存储（VikingFS）的索引 | 代码知识图谱 | 学术知识图谱 |

---

## 6. 通用设计原则

### 6.1 场景切换机制

同一用户可能在不同场景下切换（上午写代码，下午读论文，晚上聊天）。图记忆需要：
- **命名空间隔离**：`user/default/memories/dialog/`、`user/default/memories/code/`、`user/default/memories/research/`
- **或者标签区分**：同一图数据库中，节点增加 `scene: dialog | code | research` 属性
- **建议**：标签区分更灵活，支持跨场景查询（"我读过的论文和写过的代码有什么关联"）

### 6.2 实体消歧

三场景实体可能重名：
- "Transformer" 在对话中可能指变形金刚（电影），在科研中指注意力机制
- 解决方案：节点增加 `domain` 属性，查询时过滤

### 6.3 关系权重

不同场景的关系应有不同置信度策略：
- 对话：`KNOWS` 关系 confidence 较低（基于语言推断）
- 编程：`DEPENDS_ON` 关系 confidence 应为 1.0（基于 AST 解析，确定性强）
- 科研：`CITES` 关系 confidence 应为 1.0（基于引用数据，确定性强）

### 6.4 生命周期

| 场景 | 实体生命周期 | 事件生命周期 |
|------|-------------|-------------|
| 对话 | 长（人会持续存在） | 长（经历不可逆） |
| 编程 | 中（模块可能被重构/删除） | 短（旧版本事件可能过期） |
| 科研 | 极长（论文永久存在） | 极长（发表时间不变） |

编程场景需要更激进的**实体过期清理**机制（删除已不存在的模块节点）。

---

## 7. 实施建议

### 第一阶段：对话场景（已落地）

当前已实现：
- ✅ `person`、`business`、`project` 实体
- ✅ 事件提取与 `PARTICIPATED_IN` 关系
- ✅ 全文检索 + 时间线查询

### 第二阶段：编程场景（建议）

需要新增：
- `codebase`、`module`、`function`、`api` 实体类型
- `DEPENDS_ON`、`CALLS`、`IMPORTS`、`IMPLEMENTS` 关系类型
- 与 LSP / AST parser 的集成接口
- 代码变更事件（对接 Git history）

### 第三阶段：科研场景（建议）

需要新增：
- `paper`、`author`、`concept`、`dataset` 实体类型
- `CITES`、`COAUTHORED`、`EVOLVED_INTO`、`EVALUATES` 关系类型
- Semantic Scholar / arXiv API 集成
- 概念消歧机制（领域标签 + embedding 相似度）

---

## 8. 附录：三场景实体-关系对照表

### 8.1 对话场景

```
(:Person {name, role, traits})
(:Business {name, industry, scale})
(:Project {name, goal, tech_stack})
(:Event {name, date, abstract})
(:Location {name, type})

(Person)-[:KNOWS {since}]->(Person)
(Person)-[:OWNS]->(Business)
(Person)-[:PARTICIPATED_IN]->(Event)
(Business)-[:LOCATED_AT]->(Location)
(Person)-[:WORKS_ON]->(Project)
```

### 8.2 编程场景

```
(:Codebase {name, language, framework})
(:Module {name, path, responsibility})
(:Function {name, signature, doc})
(:Class {name, inherits})
(:API {path, method, protocol})
(:Dependency {name, version})

(Codebase)-[:CONTAINS]->(Module)
(Module)-[:DEPENDS_ON]->(Module)
(Module)-[:IMPORTS]->(Dependency)
(Function)-[:BELONGS_TO]->(Module)
(Class)-[:INHERITS_FROM]->(Class)
(API)-[:IMPLEMENTED_BY]->(Function)
```

### 8.3 科研场景

```
(:Paper {title, year, venue, doi})
(:Author {name, institution, h_index})
(:Concept {name, domain, definition})
(:Dataset {name, size, domain})
(:Experiment {config, result, metric})

(Paper)-[:CITES]->(Paper)
(Author)-[:AUTHORED {position}]->(Paper)
(Paper)-[:INTRODUCES]->(Concept)
(Concept)-[:EVOLVED_INTO]->(Concept)
(Experiment)-[:USES]->(Dataset)
(Experiment)-[:EVALUATES]->(Paper)
(Author)-[:COAUTHORED {year}]->(Author)
```

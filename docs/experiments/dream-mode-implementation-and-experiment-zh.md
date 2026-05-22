# Dream 模式实现及实验报告

## 1. 实现概览

Dream 模式已经从单文件重构为面向对象的包：

```text
openviking/retrieve/memory_dream/
  config.py          # DreamConfig 和所有开关
  clusters.py        # 多视角 cluster builder
  cleaning.py        # 记忆清理
  consolidation.py   # 记忆整合
  experience.py      # 经验抽象
  skills.py          # skill 生成/优化
  todo.py            # 写入记忆时轻量 todo 捕获
  todo_cards.py      # 离线 todo 复核整理
  risks.py           # 风险预测
  proactive.py       # 主动建议和 apply plan
  proposals.py       # 聚合各能力 builder
  engine.py          # DreamEngine 编排
```

公共入口保持稳定：

```python
from openviking.retrieve.memory_dream import DreamConfig, DreamEngine, capture_todo_candidate
```

本轮测试使用 deterministic analyzer，没有调用 LLM：

```json
{
  "backend": "deterministic",
  "llm_calls": 0
}
```

## 2. 测试数据和运行方式

主测试使用之前 strategy ablation 生成的 workspace：

```text
result/memory_evolution_strategy_ablation/full_workspace
```

运行命令：

```powershell
py -3.12 benchmark\memory_evolution\run_dream.py `
  --workspace result\memory_evolution_strategy_ablation\full_workspace `
  --limit-events 60 `
  --max-clusters 20 `
  --output result\dream_refactor_final_smoke_report.json
```

主测试摘要：

```json
{
  "memory_cleaning": 33,
  "memory_consolidation": 20,
  "experience_cards": 20,
  "skill_proposals": 20,
  "todo_cards": 0,
  "risk_cards": 20,
  "proactive_suggestions": 9,
  "auto_applied": false
}
```

另外单独运行了 todo 写入捕获 demo：

```text
result/dream_todo_demo_report.json
```

## 3. 策略一：多视角 Cluster 生成

### 实现方案

`DreamClusterBuilder` 从多种来源生成 cluster：

- co-access cluster
- co-access graph/community cluster
- entity cluster
- feedback competition cluster
- keyword/topic cluster
- high-access memory cluster
- query pattern cluster
- question type cluster
- skill trace cluster
- task intent cluster
- timeline window cluster

为了避免某一种 cluster 挤占全部配额，当前用 balanced sampling 按 `cluster_type` 轮询采样。

### 实际输入和输出例子

输入来自 `memory_stats.json` 的 co-access 统计。实际输出：

```json
{
  "cluster_id": "coaccess:locomo-conv-42-evidence-D1-11:locomo-conv-42-evidence-D1-13",
  "cluster_type": "co_access",
  "seed": "211x",
  "uris": [
    "locomo://conv-42/evidence/D1:11",
    "locomo://conv-42/evidence/D1:13"
  ],
  "co_access_count": 211,
  "recommended_tasks": [
    "memory_consolidation",
    "experience_abstraction"
  ]
}
```

输入来自 query 和 feedback 日志。实际输出：

```json
{
  "cluster_id": "feedback:When-did-Caroline-go-to-the-LGBTQ-support-group",
  "cluster_type": "feedback_competition",
  "seed": "When did Caroline go to the LGBTQ support group?",
  "positive": 1,
  "negative": 1,
  "recommended_tasks": [
    "experience_abstraction",
    "memory_cleaning",
    "risk_prediction"
  ]
}
```

## 4. 策略二：记忆清理

### 实现方案

`MemoryCleaningBuilder` 根据以下信号生成清理 proposal：

- `suppressed=true`
- 负反馈累计，例如 `negative_feedback + judge_wrong >= 2`
- `utility_q < 0`
- 缺少 abstract
- abstract 重复

当前不会删除记忆，只建议 review/downweight。

### 实际输入和输出例子

输入来自 `memory_stats.json`：

```json
{
  "uri": "locomo://conv-26/evidence/D1:3",
  "utility_q": -0.428571,
  "negative_feedback": 4,
  "suppressed": true
}
```

输出：

```json
{
  "proposal_id": "clean-0001",
  "uri": "locomo://conv-26/evidence/D1:3",
  "action": "downweight_or_review",
  "reasons": [
    "already_suppressed",
    "repeated_negative_feedback"
  ],
  "utility_q": -0.428571,
  "negative_feedback": 4,
  "confidence": 0.75
}
```

## 5. 策略三：记忆整合

### 实现方案

`MemoryConsolidationBuilder` 使用 co-access pair 生成 summary memory draft proposal。  
高共现说明这些记忆经常共同服务同类问题，适合合并成更高层抽象记忆。

### 实际输入和输出例子

输入：

```json
{
  "left": "locomo://conv-42/evidence/D1:11",
  "right": "locomo://conv-42/evidence/D1:13",
  "co_access_count": 211
}
```

输出：

```json
{
  "proposal_id": "consolidate-0001",
  "action": "create_summary_memory_draft",
  "source_uris": [
    "locomo://conv-42/evidence/D1:11",
    "locomo://conv-42/evidence/D1:13"
  ],
  "co_access_count": 211,
  "summary_seed": "Nate's main hobbies are playing video games and watching movies.; Nate enjoys action and sci-fi movies for their cool effects.",
  "confidence": 0.95
}
```

## 6. 策略四：经验抽象

### 实现方案

`ExperienceBuilder` 实现 6 条经验抽象路线：

- task experience
- question-type experience
- failure-mode experience
- success-path experience
- entity/domain experience
- contrastive success-vs-failure experience

它不是普通总结，而是把 episode/cluster 变成可复用行动规则。

### 实际输入和输出例子

输入来自 task cluster、question cluster、feedback 统计：

```json
{
  "cluster_counts": {
    "task_intent": 2,
    "question_type": 2,
    "skill_trace": 2,
    "feedback_competition": 2
  },
  "feedback": {
    "failure": 11,
    "success": 15
  }
}
```

输出 task experience：

```json
{
  "experience_id": "exp-route-task",
  "route": "task",
  "scope": "experience.task",
  "trigger": "task pattern has repeated supporting evidence.",
  "strategy": [
    "extract reusable action rules",
    "preserve evidence links",
    "validate before promotion"
  ],
  "failure_modes": [
    "too few examples",
    "stale or biased evidence"
  ],
  "support_count": 2,
  "confidence": 0.55
}
```

输出 question-type experience：

```json
{
  "experience_id": "exp-route-question_type",
  "route": "question_type",
  "scope": "experience.question_type",
  "support_count": 4,
  "confidence": 0.65
}
```

## 7. 策略五：Skill 生成与优化

### 实现方案

`SkillProposalBuilder` 读取 `skill_traces.json`：

- 成功率较高：生成 draft skill
- 成功率较低：建议优化已有 skill
- 步骤来自 `step_counts`

DreamEngine 会额外写 draft `SKILL.md` 到：

```text
evolution/dream/drafts/skills/
```

### 实际输入和输出例子

输入：

```json
{
  "skill_name": "locomo-session-1-memory-qa",
  "call_count": 78,
  "success_count": 53,
  "failure_count": 25
}
```

输出：

```json
{
  "proposal_id": "skill-0001",
  "skill_name": "locomo-session-1-memory-qa",
  "action": "generate_draft_skill",
  "call_count": 78,
  "success_count": 53,
  "failure_count": 25,
  "success_rate": 0.679487,
  "recommended_steps": [
    "answer with cited memory",
    "map question to evidence session",
    "retrieve observation facts"
  ],
  "last_query": "How long did Calvin plan to stay in Japan?",
  "confidence": 0.95
}
```

## 8. 策略六：Todo 轻量捕获和离线复核

### 实现方案

在线轻量捕获在 `todo.py`：

- `capture_todo_candidate(...)`
- `looks_like_todo(...)`

写入路径已接入：

- `VikingFS.write`
- `VikingFS.write_file`
- `VikingFS.append_file`

触发后写入：

```text
evolution/dream/todo_candidates.jsonl
```

离线复核在 `TodoCardBuilder`：

- 读取 candidates
- 去重
- 生成 todo cards
- 标记是否需要 completion check 和 evidence confirmation

### 实际输入和输出例子

测试输入：

```text
need to verify dream todo capture and write the experiment report
```

调用：

```python
capture_todo_candidate(
    workspace,
    source_text="need to verify dream todo capture and write the experiment report",
    source_uri="memory://demo/todo-1",
    source="demo",
)
```

Dream 输出：

```json
{
  "todo_id": "todo-0001",
  "task": "need to verify dream todo capture and write the experiment report",
  "status": "candidate_from_memory_write",
  "source_event": "demo",
  "source_uri": "memory://demo/todo-1",
  "evidence_uris": [
    "memory://demo/todo-1"
  ],
  "confidence": 0.55,
  "offline_review": {
    "deduplicated": true,
    "needs_completion_check": true,
    "needs_user_or_artifact_confirmation": true
  }
}
```

## 9. 策略七：风险预测

### 实现方案

`RiskCardBuilder` 从两类信号生成风险：

- memory risk：清理 proposal 中的 `already_suppressed` 或 `repeated_negative_feedback`
- event risk：query/reason 中出现 error、failed、blocked、timeout 等风险词

### 实际输入和输出例子

输入来自清理 proposal：

```json
{
  "uri": "locomo://conv-26/evidence/D1:3",
  "reasons": [
    "already_suppressed",
    "repeated_negative_feedback"
  ]
}
```

输出：

```json
{
  "risk_id": "risk-0001",
  "title": "Memory may repeatedly mislead retrieval",
  "severity": "medium",
  "linked_uri": "locomo://conv-26/evidence/D1:3",
  "why_now": "already_suppressed, repeated_negative_feedback",
  "recommended_action": "review, consolidate, or keep suppressed until revalidated",
  "confidence": 0.75
}
```

## 10. 策略八：主动建议

### 实现方案

`ProactiveBuilder` 从 risk cards 和高成功率 skill proposal 中生成建议：

- 风险建议：提醒 review
- skill 建议：提醒检查是否可 promoted

当前只写 proposal，不主动通知用户。

### 实际输出例子

```json
{
  "suggestion_id": "suggest-risk-0001",
  "type": "risk_review",
  "title": "Memory may repeatedly mislead retrieval",
  "why_now": "already_suppressed, repeated_negative_feedback",
  "confidence": 0.75,
  "source": "risk-0001"
}
```

## 11. 自进化消融指标背景

之前三数据集 strategy ablation 的关键结果：

| 策略 | Top-1 相关率 | MRR | suppressed | route patterns | skill traces |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | 0.000000 | 0.393244 | 0 | 0 | 0 |
| feedback_rerank | 0.267896 | 0.448966 | 0 | 0 | 0 |
| feedback_rerank_forgetting | 0.587097 | 0.707356 | 29 | 0 | 0 |
| full | 0.587097 | 0.707720 | 29 | 3208 | 63 |

这说明直接提升检索指标的主因是：

```text
feedback learning + utility rerank + reversible forgetting/downweighting
```

Dream 模式则负责把这些运行信号进一步整理成：

- 清理建议
- 整合建议
- 经验卡
- skill 草稿
- todo 卡片
- 风险卡片
- 主动建议

## 12. 当前限制

- 本次测试使用 deterministic analyzer，LLM/hybrid analyzer 只是预留接口。
- Dream 默认不自动修改原始记忆，也不自动安装 skill。
- Todo 捕获是轻量规则匹配，后续可以接 LLM 做隐含 todo 判断。
- 实体 cluster 当前基于简单正则，后续可以替换为 NER 或图谱实体解析。
- 经验抽象已经有 6 条路线，但自然语言质量还可通过 LLM refine 提升。

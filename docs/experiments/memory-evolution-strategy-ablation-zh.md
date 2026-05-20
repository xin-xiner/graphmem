# 记忆自进化策略消融实验报告

## 实验设置

- 总样本数：3255
- LoCoMo：1650
- StreamBench：1500
- Evo-Memory：105
- 详细 JSON：`D:\xin\openviking\openviking_neo4j\result\memory_evolution_strategy_ablation\strategy_ablation_record.json`

## 总体指标

| 策略 | Top-1 相关率 | MRR | Top-1 提升 | MRR 提升 | suppression | co-access | route patterns | skill traces |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline` | 0.000000 | 0.393244 | +0.000000 | +0.000000 | 0 | 1987 | 0 | 0 |
| `feedback_only` | 0.000000 | 0.393244 | +0.000000 | +0.000000 | 0 | 1987 | 0 | 0 |
| `rerank_only` | 0.000000 | 0.251622 | +0.000000 | -0.141622 | 0 | 2016 | 0 | 0 |
| `feedback_rerank` | 0.267896 | 0.448966 | +0.267896 | +0.055722 | 0 | 2051 | 0 | 0 |
| `feedback_rerank_forgetting` | 0.587097 | 0.707356 | +0.587097 | +0.314112 | 29 | 1963 | 0 | 0 |
| `route_stats_only` | 0.000000 | 0.393244 | +0.000000 | +0.000000 | 0 | 1987 | 3208 | 0 |
| `skill_trace_only` | 0.000000 | 0.393244 | +0.000000 | +0.000000 | 0 | 1987 | 0 | 63 |
| `full` | 0.587097 | 0.707720 | +0.587097 | +0.314476 | 29 | 1964 | 3208 | 63 |

## 分数据集指标

### locomo

| 策略 | 样本数 | Top-1 相关率 | MRR |
| --- | ---: | ---: | ---: |
| `baseline` | 1650 | 0.000000 | 0.500000 |
| `feedback_only` | 1650 | 0.000000 | 0.500000 |
| `rerank_only` | 1650 | 0.000000 | 0.220727 |
| `feedback_rerank` | 1650 | 0.473939 | 0.582121 |
| `feedback_rerank_forgetting` | 1650 | 0.929697 | 0.954081 |
| `route_stats_only` | 1650 | 0.000000 | 0.500000 |
| `skill_trace_only` | 1650 | 0.000000 | 0.500000 |
| `full` | 1650 | 0.930303 | 0.954788 |

### streambench

| 策略 | 样本数 | Top-1 相关率 | MRR |
| --- | ---: | ---: | ---: |
| `baseline` | 1500 | 0.000000 | 0.268339 |
| `feedback_only` | 1500 | 0.000000 | 0.268339 |
| `rerank_only` | 1500 | 0.000000 | 0.268221 |
| `feedback_rerank` | 1500 | 0.010000 | 0.273922 |
| `feedback_rerank_forgetting` | 1500 | 0.201333 | 0.425474 |
| `route_stats_only` | 1500 | 0.000000 | 0.268339 |
| `skill_trace_only` | 1500 | 0.000000 | 0.268339 |
| `full` | 1500 | 0.200667 | 0.425487 |

### evomemory

| 策略 | 样本数 | Top-1 相关率 | MRR |
| --- | ---: | ---: | ---: |
| `baseline` | 105 | 0.000000 | 0.500000 |
| `feedback_only` | 105 | 0.000000 | 0.500000 |
| `rerank_only` | 105 | 0.000000 | 0.500000 |
| `feedback_rerank` | 105 | 0.714286 | 0.857143 |
| `feedback_rerank_forgetting` | 105 | 0.714286 | 0.857143 |
| `route_stats_only` | 105 | 0.000000 | 0.500000 |
| `skill_trace_only` | 105 | 0.000000 | 0.500000 |
| `full` | 105 | 0.714286 | 0.857143 |

## 进化事件与有效性分析

- `feedback_only` 主要沉淀监督信号，本轮内不改变排序，所以指标通常接近 baseline；它的价值在于为后续 rerank、遗忘和训练提供数据。
- `rerank_only` 没有反馈可学，只有历史 stats 存在时才会生效；冷启动 ablation 中它应接近 baseline。
- `feedback_rerank` 把正负反馈转成 utility，能提升重复任务或重复实体上的排序；LoCoMo 与 Evo-Memory 中重复模式更明显。
- `feedback_rerank_forgetting` 在错误候选多次获得负反馈后触发 suppression，用可逆降权替代删除，因此能减少高分错误记忆继续占据第一名。
- `route_stats_only` 不直接改变答案，但会记录 query pattern 到 retrieval source 的表现，为后续 graph/vector/hybrid 通路选择提供证据。
- `skill_trace_only` 不直接改变检索，但会沉淀成功/失败轨迹，生成更接近 Hermes/SkillX 思路的 skill 优化素材。
- `full` 同时启用反馈、重排、遗忘、route stats 和 skill trace，因此既能在本轮提升检索指标，也能留下整合和 skill 优化产物。

## 新的自进化插入点

1. 检索前：根据 query pattern 的 route stats 选择 graph/vector/hybrid 通路和 top-k。
2. 检索中：按 utility、hotness、suppression 和 co-access community 动态调整候选分数。
3. 检索后：把 judge/user feedback 回写到 memory utility，并记录错误候选。
4. 记忆维护：把高共现、高成功的记忆生成整合草稿；把高负反馈记忆降权进入待复审池。
5. Skill 维护：把重复调用轨迹聚合成 draft skill，再通过 held-out eval 决定是否发布。
6. 训练层：把 access log、feedback、skill trace 转成优化样本，供 DSPy 或其他优化器使用。

## DSPy 可用性判断

本轮检查了 `D:\xin\Project\dspy` 中的 skill 自进化设计资料。该方向适合做一个可选优化层：

- 将 `access_log.jsonl` 与 `memory_stats.json` 转成 DSPy train/eval examples。
- 将 route recommendation 作为可搜索的检索策略参数空间。
- 将 skill trace 聚合出的步骤作为 DSPy module 的 instruction/demo 初值。
- 将 LoCoMo/StreamBench/Evo-Memory 指标封装为 metric，驱动 prompt、demo、route 参数优化。
- 优化后的结果先写成 draft skill 或策略配置，经过 held-out 集合验证再发布。

因此 DSPy 更适合作为“离线进化编译器”，而不是直接放进在线检索热路径。下一步可实现 `dspy_evolution_bridge.py`，负责把演化日志导出为 DSPy 数据集和 optimizer blueprint。

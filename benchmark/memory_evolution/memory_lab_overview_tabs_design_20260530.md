# Memory Lab Overview & Dream Tabs Design

## 本次改动目标
- LoCoMo 导入只使用 `conversation` 的原始对话内容，不再写入 `qa`。
- 在 Dream 下方增加“记忆测试入口”，支持输入查询并返回匹配记忆。

## 设计约束
- 保持当前服务结构不变，优先复用 `memory_lab_app.py` 的现有工作流。
- 导入与查询接口都保持独立，失败时返回可定位错误。
- 查询入口仅做本地检索，不调用 LLM，作为最小成本 smoke 测试通道。

## 数据流程（本次）
1. `POST /api/import_dataset`（`dataset=locomo`）  
   - 从 `benchmark/locomo/data/locomo10.json` 读取样本。
   - 仅提取 `conversation` 下每个 `session_*` 列表里的 `text` 条目。
   - 每条对话记录通过 `_append_memory_item` 落盘到 `messages.jsonl`，并写入检索日志。
2. `POST /api/query_memory`  
   - 输入 `{query, top_k}`，在本地 `messages.jsonl` 上做词项重叠检索。
   - 返回 `query_id`、按得分排序结果、命中元信息，便于人工验证记忆是否能命中原始对话。
   - 所有测试查询写入 `record_retrieval`，用于 `access_log` 追踪。

## API 与 UI 变更
- 新增 `QueryIn` 结构体，字段：
  - `query: str`
  - `top_k: int = 8`
  - `dataset_filter: str | None = None`（预留扩展）
- 新增按钮区块（Dream 区块下方）：
  - Query 输入框
  - Top-k 输入框（默认 5）
- 前端展示：
  - 查询文本
  - query_id
  - 每条命中结果（uri、speaker、score、text 预览）
  - 通过 `access_log` 可回看检索事件

## 验证点
- LoCoMo 导入样本时导入条目必须对应原始对话行数，而非 QA 数量。
- 查询“我昨天去看了什么书？”等问题能返回相关 speaker 文本（至少一条非空命中）。

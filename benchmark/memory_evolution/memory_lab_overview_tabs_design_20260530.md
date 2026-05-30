# Memory Lab Overview & Dream Tabs 调整设计（v1）

## 目标
- 将左侧 `Workspace Overview` 明确为 **Dream 前输入面板**：展示原始输入数据（messages、TODO candidates、access log、memory stats、query patterns）。
- 将右侧 `tabs` 明确为 **Dream 后结果面板**：展示 Dream 报告、记忆变更、Experience、Skill Candidate、Dream TODO、Risk Card。
- 每个面板都支持 **文本视图 / 原始 JSON 视图** 的切换。
- 点击 overview 上的数量卡片，展示对应原始条目（messages/todo/access/统计），JSON 视图要求美化输出。

## 功能分解
- `raw_inputs` 后端透出:
  - `messages`
  - `todo_candidates`
  - `access_log`
  - `memory_stats`（按 `access_count` 等排序后的列表）
  - `query_patterns`
- 前端状态与渲染:
  - `activeOverviewCard`：控制 overview 当前展示的原始数据组别。
  - `overviewMode`：`text` 或 `json`。
  - `active`：当前 dream 标签页。
  - `tabMode`：`text` 或 `json`。
- 左侧 metrics 由 `overviewCards` 构建，点击后调用 `renderOverviewContent`。
- 标签页数据来源:
  - `latest_dream` / `latest_dream.proposals`
  - 聚合函数: `dream_changes`, `experience_cards`, `skill_candidates`, `todo_cards`, `risk_cards`, `clusters`。

## 可复核点
- 仅在 dream 后产物中展示：
  - TODO: `proposals.todo_cards`
  - Risk: `proposals.risk_cards`
  - Skill: `proposals.skill_proposals`
- 原始 TODO 候选仍保留在消息区（write-time 产生），与 dream 后 todo list 区分。

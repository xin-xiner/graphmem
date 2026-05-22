# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Dream mode keyword patterns."""

TODO_PATTERNS = [
    "todo",
    "need to",
    "should",
    "must",
    "next step",
    "follow up",
    "continue",
    "implement",
    "verify",
    "download",
    "test",
    "继续",
    "需要",
    "应该",
    "待办",
    "下一步",
    "不要忘",
    "记得",
]

RISK_PATTERNS = [
    "risk",
    "error",
    "failed",
    "failure",
    "wrong",
    "timeout",
    "blocked",
    "server error",
    "风险",
    "失败",
    "错误",
    "阻塞",
    "超时",
]

TASK_PATTERNS = {
    "benchmark": ["benchmark", "eval", "ablation", "评测", "测试"],
    "implementation": ["implement", "code", "开发", "实现", "修改"],
    "debugging": ["error", "failed", "fix", "server error", "失败", "错误", "修复"],
    "data": ["download", "dataset", "data", "下载", "数据集"],
    "reporting": ["report", "summary", "总结", "报告", "分析"],
    "memory_qa": ["relationship", "when", "who", "what", "关系", "什么时候", "谁"],
}

QUESTION_PATTERNS = {
    "relationship": ["relationship", "related", "关系"],
    "time": ["when", "date", "什么时候", "时间"],
    "reason": ["why", "reason", "为什么", "原因"],
    "person": ["who", "谁"],
    "procedure": ["how", "怎么", "如何"],
}

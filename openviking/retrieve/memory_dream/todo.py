# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Lightweight todo capture for Dream mode."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from openviking.retrieve.memory_dream.config import DreamConfig
from openviking.retrieve.memory_dream.patterns import TODO_PATTERNS
from openviking.retrieve.memory_dream.utils import append_jsonl, utc_now


def looks_like_todo(text: str) -> bool:
    lowered = text.lower()
    return bool(text.strip()) and any(pattern in lowered for pattern in TODO_PATTERNS)


def capture_todo_candidate(
    workspace: str | Path,
    *,
    source_text: str,
    source_uri: str = "",
    source: str = "memory_write",
    metadata: Mapping[str, Any] | None = None,
    config: DreamConfig | None = None,
) -> dict[str, Any] | None:
    cfg = config or DreamConfig.from_env()
    if not cfg.enabled or not cfg.todo_discovery or not cfg.todo_capture_on_write:
        return None
    if not looks_like_todo(source_text):
        return None
    candidate = {
        "todo_id": f"todo-candidate-{uuid4().hex[:12]}",
        "created_at": utc_now(),
        "source": source,
        "source_uri": source_uri,
        "trigger_text": source_text[:1000],
        "status": "candidate",
        "confidence": 0.55,
        "metadata": dict(metadata or {}),
    }
    root = Path(workspace).expanduser() / "evolution" / "dream"
    append_jsonl(root / "todo_candidates.jsonl", candidate)
    return candidate

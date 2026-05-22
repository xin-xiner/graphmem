# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Todo card proposals."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from openviking.retrieve.memory_dream.patterns import TODO_PATTERNS
from openviking.retrieve.memory_dream.utils import read_jsonl


class TodoCardBuilder:
    def __init__(self, root: Path, max_clusters: int):
        self.root = root
        self.max_clusters = max_clusters

    def build(self, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        cards: list[dict[str, Any]] = []
        seen: set[str] = set()
        self._add_candidates(cards, seen)
        self._add_event_cards(cards, seen, events)
        return cards[: self.max_clusters]

    def _add_candidates(self, cards: list[dict[str, Any]], seen: set[str]) -> None:
        for candidate in read_jsonl(self.root / "todo_candidates.jsonl"):
            task = str(candidate.get("trigger_text", "") or "").strip()
            if not self._accept(task, seen):
                continue
            cards.append({
                "todo_id": f"todo-{len(cards)+1:04d}",
                "task": task[:500],
                "status": "candidate_from_memory_write",
                "source_event": candidate.get("source", "memory_write"),
                "source_uri": candidate.get("source_uri", ""),
                "evidence_uris": [candidate.get("source_uri", "")] if candidate.get("source_uri") else [],
                "confidence": candidate.get("confidence", 0.55),
                "offline_review": self._offline_review(),
            })

    def _add_event_cards(self, cards: list[dict[str, Any]], seen: set[str], events: Sequence[Mapping[str, Any]]) -> None:
        for event in events:
            text = " ".join([str(event.get("query", "")), str(event.get("reason", "")), str(event.get("metadata", ""))])
            if not any(pattern in text.lower() for pattern in TODO_PATTERNS) or not self._accept(text, seen):
                continue
            cards.append({
                "todo_id": f"todo-{len(cards)+1:04d}",
                "task": text[:500],
                "status": "candidate_from_event_log",
                "source_event": event.get("event", ""),
                "query_id": event.get("query_id", ""),
                "evidence_uris": [
                    ctx.get("uri", "")
                    for ctx in event.get("contexts", [])
                    if isinstance(ctx, Mapping) and ctx.get("uri")
                ],
                "confidence": 0.55,
                "offline_review": self._offline_review(),
            })

    @staticmethod
    def _accept(task: str, seen: set[str]) -> bool:
        key = task[:160].lower()
        if not task.strip() or key in seen:
            return False
        seen.add(key)
        return True

    @staticmethod
    def _offline_review() -> dict[str, bool]:
        return {
            "deduplicated": True,
            "needs_completion_check": True,
            "needs_user_or_artifact_confirmation": True,
        }

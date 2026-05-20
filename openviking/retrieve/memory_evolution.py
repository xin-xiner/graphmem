# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Lightweight memory self-evolution store.

The first version is intentionally file-based and deterministic. It records
retrieval access, feedback, utility scores, and co-access signals without
mutating memory content.
"""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, MutableMapping, Sequence
from uuid import uuid4


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_filename(value: str, fallback: str = "item") -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip()).strip("-")
    return text[:80] or fallback


def _context_uri(ctx: Any) -> str:
    if isinstance(ctx, Mapping):
        return str(ctx.get("uri", "") or "")
    return str(getattr(ctx, "uri", "") or "")


def _context_score(ctx: Any) -> float:
    try:
        if isinstance(ctx, Mapping):
            return float(ctx.get("score", 0.0) or 0.0)
        return float(getattr(ctx, "score", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _context_type(ctx: Any) -> str:
    if isinstance(ctx, Mapping):
        raw = ctx.get("context_type", "")
    else:
        raw = getattr(ctx, "context_type", "")
    return str(getattr(raw, "value", raw) or "")


def _context_abstract(ctx: Any) -> str:
    if isinstance(ctx, Mapping):
        return str(ctx.get("abstract", "") or "")
    return str(getattr(ctx, "abstract", "") or "")


@dataclass
class MemoryStat:
    uri: str
    context_type: str = ""
    abstract: str = ""
    access_count: int = 0
    prompt_inclusion_count: int = 0
    positive_feedback: int = 0
    negative_feedback: int = 0
    judge_correct: int = 0
    judge_wrong: int = 0
    utility_q: float = 0.0
    first_accessed_at: str = ""
    last_accessed_at: str = ""
    co_access: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MemoryStat":
        return cls(
            uri=str(data.get("uri", "") or ""),
            context_type=str(data.get("context_type", "") or ""),
            abstract=str(data.get("abstract", "") or ""),
            access_count=int(data.get("access_count", 0) or 0),
            prompt_inclusion_count=int(data.get("prompt_inclusion_count", 0) or 0),
            positive_feedback=int(data.get("positive_feedback", 0) or 0),
            negative_feedback=int(data.get("negative_feedback", 0) or 0),
            judge_correct=int(data.get("judge_correct", 0) or 0),
            judge_wrong=int(data.get("judge_wrong", 0) or 0),
            utility_q=float(data.get("utility_q", 0.0) or 0.0),
            first_accessed_at=str(data.get("first_accessed_at", "") or ""),
            last_accessed_at=str(data.get("last_accessed_at", "") or ""),
            co_access=dict(data.get("co_access", {}) or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "context_type": self.context_type,
            "abstract": self.abstract,
            "access_count": self.access_count,
            "prompt_inclusion_count": self.prompt_inclusion_count,
            "positive_feedback": self.positive_feedback,
            "negative_feedback": self.negative_feedback,
            "judge_correct": self.judge_correct,
            "judge_wrong": self.judge_wrong,
            "utility_q": round(self.utility_q, 6),
            "first_accessed_at": self.first_accessed_at,
            "last_accessed_at": self.last_accessed_at,
            "co_access": dict(sorted(self.co_access.items(), key=lambda item: (-item[1], item[0]))),
        }


class MemoryEvolutionStore:
    """File-backed store for memory access and feedback signals."""

    def __init__(self, workspace: str | Path):
        self.workspace = Path(workspace).expanduser()
        self.root = self.workspace / "evolution"
        self.root.mkdir(parents=True, exist_ok=True)
        self.access_log_path = self.root / "access_log.jsonl"
        self.stats_path = self.root / "memory_stats.json"
        self.drafts_path = self.root / "drafts"
        self.drafts_path.mkdir(parents=True, exist_ok=True)

    def _load_stats(self) -> dict[str, MemoryStat]:
        if not self.stats_path.exists():
            return {}
        try:
            data = json.loads(self.stats_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        memories = data.get("memories", data) if isinstance(data, dict) else {}
        if not isinstance(memories, dict):
            return {}
        return {
            uri: MemoryStat.from_dict({"uri": uri, **stat})
            for uri, stat in memories.items()
            if isinstance(stat, Mapping)
        }

    def _write_stats(self, stats: Mapping[str, MemoryStat]) -> None:
        payload = {
            "updated_at": _utc_now(),
            "memories": {uri: stat.to_dict() for uri, stat in sorted(stats.items())},
        }
        tmp = self.stats_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.stats_path)

    def _append_event(self, event: Mapping[str, Any]) -> None:
        with self.access_log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def record_retrieval(
        self,
        query: str,
        contexts: Sequence[Any],
        *,
        source: str = "search",
        prompt_included: bool = False,
        metadata: Mapping[str, Any] | None = None,
    ) -> str:
        query_id = str(uuid4())
        now = _utc_now()
        stats = self._load_stats()
        uris = [_context_uri(ctx) for ctx in contexts if _context_uri(ctx)]

        for rank, ctx in enumerate(contexts, start=1):
            uri = _context_uri(ctx)
            if not uri:
                continue
            stat = stats.get(uri) or MemoryStat(uri=uri)
            stat.context_type = stat.context_type or _context_type(ctx)
            stat.abstract = _context_abstract(ctx) or stat.abstract
            stat.access_count += 1
            if prompt_included:
                stat.prompt_inclusion_count += 1
            if not stat.first_accessed_at:
                stat.first_accessed_at = now
            stat.last_accessed_at = now
            for other_uri in uris:
                if other_uri and other_uri != uri:
                    stat.co_access[other_uri] = int(stat.co_access.get(other_uri, 0)) + 1
            stats[uri] = stat

        self._write_stats(stats)
        self._append_event(
            {
                "event": "retrieval",
                "query_id": query_id,
                "timestamp": now,
                "source": source,
                "query": query,
                "metadata": dict(metadata or {}),
                "contexts": [
                    {
                        "rank": rank,
                        "uri": _context_uri(ctx),
                        "context_type": _context_type(ctx),
                        "score": _context_score(ctx),
                        "abstract": _context_abstract(ctx),
                    }
                    for rank, ctx in enumerate(contexts, start=1)
                    if _context_uri(ctx)
                ],
            }
        )
        return query_id

    def record_feedback(
        self,
        *,
        query_id: str = "",
        uri: str,
        signal: str,
        reason: str = "",
        query: str = "",
    ) -> None:
        stats = self._load_stats()
        stat = stats.get(uri) or MemoryStat(uri=uri)
        normalized = signal.strip().lower()
        if normalized in {"positive", "correct", "judge_correct", "success"}:
            stat.positive_feedback += 1
            if normalized == "judge_correct":
                stat.judge_correct += 1
        elif normalized in {"negative", "wrong", "judge_wrong", "failure"}:
            stat.negative_feedback += 1
            if normalized == "judge_wrong":
                stat.judge_wrong += 1
        stat.utility_q = self.compute_utility(stat)
        stats[uri] = stat
        self._write_stats(stats)
        self._append_event(
            {
                "event": "feedback",
                "query_id": query_id,
                "timestamp": _utc_now(),
                "uri": uri,
                "query": query,
                "signal": signal,
                "reason": reason,
                "utility_q": stat.utility_q,
            }
        )

    @staticmethod
    def compute_utility(stat: MemoryStat) -> float:
        positive = stat.positive_feedback + stat.judge_correct
        negative = stat.negative_feedback + stat.judge_wrong
        total = positive + negative
        if total == 0:
            return stat.utility_q
        # Smoothed utility in [-1, 1].
        return ((positive + 1.0) / (total + 2.0)) * 2.0 - 1.0

    @staticmethod
    def hotness(access_count: int) -> float:
        if access_count <= 0:
            return 0.0
        return math.log1p(access_count) / math.log1p(access_count + 10)

    def adjusted_score(self, uri: str, semantic_score: float) -> float:
        stat = self._load_stats().get(uri)
        if not stat:
            return semantic_score
        utility = self.compute_utility(stat)
        hotness = self.hotness(stat.access_count)
        return semantic_score + 0.10 * utility + 0.05 * hotness

    def rerank_contexts(self, contexts: Sequence[Any]) -> list[Any]:
        stats = self._load_stats()

        def score(ctx: Any) -> float:
            uri = _context_uri(ctx)
            semantic = _context_score(ctx)
            stat = stats.get(uri)
            if not stat:
                return semantic
            return semantic + 0.10 * self.compute_utility(stat) + 0.05 * self.hotness(stat.access_count)

        ranked = list(contexts)
        for ctx in ranked:
            uri = _context_uri(ctx)
            if not uri:
                continue
            try:
                setattr(ctx, "_semantic_score", _context_score(ctx))
                setattr(ctx, "score", score(ctx))
            except Exception:
                pass
        ranked.sort(key=score, reverse=True)
        return ranked

    def top_coaccess_pairs(self, min_count: int = 3) -> list[tuple[str, str, int]]:
        stats = self._load_stats()
        seen: set[tuple[str, str]] = set()
        pairs: list[tuple[str, str, int]] = []
        for uri, stat in stats.items():
            for other, count in stat.co_access.items():
                pair = tuple(sorted((uri, other)))
                if pair in seen or count < min_count:
                    continue
                seen.add(pair)
                pairs.append((pair[0], pair[1], int(count)))
        pairs.sort(key=lambda item: (-item[2], item[0], item[1]))
        return pairs

    def snapshot(self) -> dict[str, Any]:
        stats = self._load_stats()
        return {
            "workspace": str(self.workspace),
            "stats_path": str(self.stats_path),
            "access_log_path": str(self.access_log_path),
            "memory_count": len(stats),
            "memories": {uri: stat.to_dict() for uri, stat in sorted(stats.items())},
        }

    def write_draft(self, kind: str, name: str, content: str) -> Path:
        target_dir = self.drafts_path / _safe_filename(kind)
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{_safe_filename(name)}.md"
        path.write_text(content, encoding="utf-8")
        return path


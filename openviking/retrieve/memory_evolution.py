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
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, MutableMapping, Sequence
from uuid import uuid4


def _env_enabled(name: str, default: bool = True) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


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


def _query_pattern(query: str) -> str:
    tokens = re.findall(r"[\w\u4e00-\u9fff]+", query.lower())
    useful = [token for token in tokens if len(token) > 1][:8]
    return "-".join(useful) or "empty-query"


@dataclass
class EvolutionConfig:
    track_access: bool = True
    feedback_learning: bool = True
    utility_rerank: bool = True
    forgetting: bool = False
    route_stats: bool = True
    skill_trace: bool = True
    write_through: bool = True
    utility_weight: float = 0.10
    hotness_weight: float = 0.05
    suppression_penalty: float = 0.35
    suppression_threshold: float = -0.35
    suppression_min_negative: int = 2

    @classmethod
    def from_env(cls) -> "EvolutionConfig":
        return cls(
            track_access=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_TRACK_ACCESS", True),
            feedback_learning=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_FEEDBACK", True),
            utility_rerank=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_RERANK", True),
            forgetting=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_FORGETTING", False),
            route_stats=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_ROUTE_STATS", True),
            skill_trace=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_SKILL_TRACE", True),
            write_through=_env_enabled("OPENVIKING_MEMORY_EVOLUTION_WRITE_THROUGH", True),
            utility_weight=float(os.environ.get("OPENVIKING_MEMORY_EVOLUTION_UTILITY_WEIGHT", "0.10")),
            hotness_weight=float(os.environ.get("OPENVIKING_MEMORY_EVOLUTION_HOTNESS_WEIGHT", "0.05")),
            suppression_penalty=float(os.environ.get("OPENVIKING_MEMORY_EVOLUTION_SUPPRESSION_PENALTY", "0.35")),
            suppression_threshold=float(os.environ.get("OPENVIKING_MEMORY_EVOLUTION_SUPPRESSION_THRESHOLD", "-0.35")),
            suppression_min_negative=int(os.environ.get("OPENVIKING_MEMORY_EVOLUTION_SUPPRESSION_MIN_NEGATIVE", "2")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_access": self.track_access,
            "feedback_learning": self.feedback_learning,
            "utility_rerank": self.utility_rerank,
            "forgetting": self.forgetting,
            "route_stats": self.route_stats,
            "skill_trace": self.skill_trace,
            "write_through": self.write_through,
            "utility_weight": self.utility_weight,
            "hotness_weight": self.hotness_weight,
            "suppression_penalty": self.suppression_penalty,
            "suppression_threshold": self.suppression_threshold,
            "suppression_min_negative": self.suppression_min_negative,
        }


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
    effective_weight: float = 1.0
    suppressed: bool = False
    suppression_reason: str = ""
    first_accessed_at: str = ""
    last_accessed_at: str = ""
    last_feedback_at: str = ""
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
            effective_weight=float(data.get("effective_weight", 1.0) or 1.0),
            suppressed=bool(data.get("suppressed", False)),
            suppression_reason=str(data.get("suppression_reason", "") or ""),
            first_accessed_at=str(data.get("first_accessed_at", "") or ""),
            last_accessed_at=str(data.get("last_accessed_at", "") or ""),
            last_feedback_at=str(data.get("last_feedback_at", "") or ""),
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
            "effective_weight": round(self.effective_weight, 6),
            "suppressed": self.suppressed,
            "suppression_reason": self.suppression_reason,
            "first_accessed_at": self.first_accessed_at,
            "last_accessed_at": self.last_accessed_at,
            "last_feedback_at": self.last_feedback_at,
            "co_access": dict(sorted(self.co_access.items(), key=lambda item: (-item[1], item[0]))),
        }


class MemoryEvolutionStore:
    """File-backed store for memory access and feedback signals."""

    def __init__(self, workspace: str | Path, config: EvolutionConfig | None = None):
        self.workspace = Path(workspace).expanduser()
        self.config = config or EvolutionConfig.from_env()
        self.root = self.workspace / "evolution"
        self.root.mkdir(parents=True, exist_ok=True)
        self.access_log_path = self.root / "access_log.jsonl"
        self.stats_path = self.root / "memory_stats.json"
        self.query_stats_path = self.root / "query_stats.json"
        self.skill_trace_path = self.root / "skill_traces.json"
        self.drafts_path = self.root / "drafts"
        self.drafts_path.mkdir(parents=True, exist_ok=True)
        self._stats_cache: dict[str, MemoryStat] | None = None
        self._query_stats_cache: dict[str, Any] | None = None
        self._skill_trace_cache: dict[str, Any] | None = None

    def _load_stats(self) -> dict[str, MemoryStat]:
        if self._stats_cache is not None:
            return self._stats_cache
        if not self.stats_path.exists():
            self._stats_cache = {}
            return self._stats_cache
        try:
            data = json.loads(self.stats_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._stats_cache = {}
            return self._stats_cache
        memories = data.get("memories", data) if isinstance(data, dict) else {}
        if not isinstance(memories, dict):
            self._stats_cache = {}
            return self._stats_cache
        self._stats_cache = {
            uri: MemoryStat.from_dict({"uri": uri, **stat})
            for uri, stat in memories.items()
            if isinstance(stat, Mapping)
        }
        return self._stats_cache

    def _write_stats(self, stats: Mapping[str, MemoryStat]) -> None:
        self._stats_cache = dict(stats)
        if not self.config.write_through:
            return
        self._persist_stats(stats)

    def _persist_stats(self, stats: Mapping[str, MemoryStat]) -> None:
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

    def _load_json_mapping(self, path: Path, root_key: str) -> dict[str, Any]:
        if path == self.query_stats_path and self._query_stats_cache is not None:
            return self._query_stats_cache
        if path == self.skill_trace_path and self._skill_trace_cache is not None:
            return self._skill_trace_cache
        if not path.exists():
            payload = {}
            if path == self.query_stats_path:
                self._query_stats_cache = payload
            elif path == self.skill_trace_path:
                self._skill_trace_cache = payload
            return payload
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
            if path == self.query_stats_path:
                self._query_stats_cache = payload
            elif path == self.skill_trace_path:
                self._skill_trace_cache = payload
            return payload
        if not isinstance(data, dict):
            payload = {}
            if path == self.query_stats_path:
                self._query_stats_cache = payload
            elif path == self.skill_trace_path:
                self._skill_trace_cache = payload
            return payload
        payload = data.get(root_key, data)
        payload = payload if isinstance(payload, dict) else {}
        if path == self.query_stats_path:
            self._query_stats_cache = payload
        elif path == self.skill_trace_path:
            self._skill_trace_cache = payload
        return payload

    def _write_json_mapping(self, path: Path, root_key: str, values: Mapping[str, Any]) -> None:
        if path == self.query_stats_path:
            self._query_stats_cache = dict(values)
        elif path == self.skill_trace_path:
            self._skill_trace_cache = dict(values)
        if not self.config.write_through:
            return
        self._persist_json_mapping(path, root_key, values)

    def _persist_json_mapping(self, path: Path, root_key: str, values: Mapping[str, Any]) -> None:
        payload = {"updated_at": _utc_now(), root_key: values}
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def flush(self) -> None:
        if self._stats_cache is not None:
            self._persist_stats(self._stats_cache)
        if self._query_stats_cache is not None:
            self._persist_json_mapping(self.query_stats_path, "patterns", self._query_stats_cache)
        if self._skill_trace_cache is not None:
            self._persist_json_mapping(self.skill_trace_path, "skills", self._skill_trace_cache)

    def _refresh_suppression(self, stat: MemoryStat) -> bool:
        was_suppressed = stat.suppressed
        negative = stat.negative_feedback + stat.judge_wrong
        if (
            self.config.forgetting
            and negative >= self.config.suppression_min_negative
            and stat.utility_q <= self.config.suppression_threshold
        ):
            stat.suppressed = True
            stat.effective_weight = max(0.0, 1.0 - self.config.suppression_penalty)
            stat.suppression_reason = (
                f"utility_q={stat.utility_q:.3f}, negative={negative}, "
                f"threshold={self.config.suppression_threshold}"
            )
        else:
            stat.suppressed = False
            stat.effective_weight = 1.0
            stat.suppression_reason = ""
        return was_suppressed != stat.suppressed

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
        if not self.config.track_access:
            self._append_event(
                {
                    "event": "retrieval_skipped",
                    "query_id": query_id,
                    "timestamp": _utc_now(),
                    "source": source,
                    "query": query,
                    "reason": "track_access_disabled",
                    "metadata": dict(metadata or {}),
                }
            )
            return query_id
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
            self._refresh_suppression(stat)
            stats[uri] = stat

        self._write_stats(stats)
        if self.config.route_stats:
            self.record_route_event(query=query, source=source, query_id=query_id)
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
        normalized = signal.strip().lower()
        if not self.config.feedback_learning:
            self._append_event(
                {
                    "event": "feedback_skipped",
                    "query_id": query_id,
                    "timestamp": _utc_now(),
                    "uri": uri,
                    "query": query,
                    "signal": signal,
                    "reason": "feedback_learning_disabled",
                }
            )
            return
        stats = self._load_stats()
        stat = stats.get(uri) or MemoryStat(uri=uri)
        if normalized in {"positive", "correct", "judge_correct", "success"}:
            stat.positive_feedback += 1
            if normalized == "judge_correct":
                stat.judge_correct += 1
        elif normalized in {"negative", "wrong", "judge_wrong", "failure"}:
            stat.negative_feedback += 1
            if normalized == "judge_wrong":
                stat.judge_wrong += 1
        stat.utility_q = self.compute_utility(stat)
        stat.last_feedback_at = _utc_now()
        suppression_changed = self._refresh_suppression(stat)
        stats[uri] = stat
        self._write_stats(stats)
        if self.config.route_stats and query:
            self.record_route_feedback(query=query, signal=normalized)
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
        if suppression_changed:
            self._append_event(
                {
                    "event": "memory_suppression_changed",
                    "query_id": query_id,
                    "timestamp": _utc_now(),
                    "uri": uri,
                    "query": query,
                    "suppressed": stat.suppressed,
                    "effective_weight": stat.effective_weight,
                    "reason": stat.suppression_reason,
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
        if not stat or not self.config.utility_rerank:
            return semantic_score
        utility = self.compute_utility(stat)
        hotness = self.hotness(stat.access_count)
        adjusted = semantic_score + self.config.utility_weight * utility + self.config.hotness_weight * hotness
        if self.config.forgetting and stat.suppressed:
            adjusted -= self.config.suppression_penalty
        return adjusted

    def rerank_contexts(self, contexts: Sequence[Any]) -> list[Any]:
        if not self.config.utility_rerank:
            return list(contexts)
        stats = self._load_stats()

        def score(ctx: Any) -> float:
            uri = _context_uri(ctx)
            semantic = _context_score(ctx)
            stat = stats.get(uri)
            if not stat:
                return semantic
            adjusted = semantic + self.config.utility_weight * self.compute_utility(stat)
            adjusted += self.config.hotness_weight * self.hotness(stat.access_count)
            if self.config.forgetting and stat.suppressed:
                adjusted -= self.config.suppression_penalty
            return adjusted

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

    def record_route_event(self, *, query: str, source: str, query_id: str = "") -> None:
        if not self.config.route_stats:
            return
        pattern = _query_pattern(query)
        stats = self._load_json_mapping(self.query_stats_path, "patterns")
        item = dict(stats.get(pattern, {}) or {})
        item["query_count"] = int(item.get("query_count", 0) or 0) + 1
        item["last_query"] = query
        item["last_query_id"] = query_id
        item["last_source"] = source
        source_counts = dict(item.get("source_counts", {}) or {})
        source_counts[source] = int(source_counts.get(source, 0) or 0) + 1
        item["source_counts"] = source_counts
        item["updated_at"] = _utc_now()
        stats[pattern] = item
        self._write_json_mapping(self.query_stats_path, "patterns", stats)

    def record_route_feedback(self, *, query: str, signal: str) -> None:
        if not self.config.route_stats:
            return
        pattern = _query_pattern(query)
        stats = self._load_json_mapping(self.query_stats_path, "patterns")
        item = dict(stats.get(pattern, {}) or {})
        source = str(item.get("last_source", "") or "")
        if not source:
            return
        route_feedback = dict(item.get("route_feedback", {}) or {})
        source_feedback = dict(route_feedback.get(source, {}) or {})
        key = "positive" if signal in {"positive", "correct", "judge_correct", "success"} else "negative"
        source_feedback[key] = int(source_feedback.get(key, 0) or 0) + 1
        route_feedback[source] = source_feedback
        item["route_feedback"] = route_feedback
        item["updated_at"] = _utc_now()
        stats[pattern] = item
        self._write_json_mapping(self.query_stats_path, "patterns", stats)

    def record_skill_trace(
        self,
        *,
        skill_name: str,
        query: str,
        steps: Sequence[str],
        signal: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        if not self.config.skill_trace:
            return
        normalized = signal.strip().lower()
        traces = self._load_json_mapping(self.skill_trace_path, "skills")
        item = dict(traces.get(skill_name, {}) or {})
        item["call_count"] = int(item.get("call_count", 0) or 0) + 1
        if normalized in {"positive", "correct", "judge_correct", "success"}:
            item["success_count"] = int(item.get("success_count", 0) or 0) + 1
        elif normalized in {"negative", "wrong", "judge_wrong", "failure"}:
            item["failure_count"] = int(item.get("failure_count", 0) or 0) + 1
        step_counts = dict(item.get("step_counts", {}) or {})
        for step in steps:
            step_counts[str(step)] = int(step_counts.get(str(step), 0) or 0) + 1
        item["step_counts"] = dict(sorted(step_counts.items(), key=lambda entry: (-entry[1], entry[0])))
        item["last_query"] = query
        item["last_signal"] = signal
        item["last_metadata"] = dict(metadata or {})
        item["updated_at"] = _utc_now()
        traces[skill_name] = item
        self._write_json_mapping(self.skill_trace_path, "skills", traces)
        self._append_event(
            {
                "event": "skill_trace",
                "timestamp": _utc_now(),
                "skill_name": skill_name,
                "query": query,
                "steps": list(steps),
                "signal": signal,
                "metadata": dict(metadata or {}),
            }
        )

    def snapshot(self) -> dict[str, Any]:
        stats = self._load_stats()
        return {
            "workspace": str(self.workspace),
            "config": self.config.to_dict(),
            "stats_path": str(self.stats_path),
            "access_log_path": str(self.access_log_path),
            "query_stats_path": str(self.query_stats_path),
            "skill_trace_path": str(self.skill_trace_path),
            "memory_count": len(stats),
            "memories": {uri: stat.to_dict() for uri, stat in sorted(stats.items())},
            "query_patterns": self._load_json_mapping(self.query_stats_path, "patterns"),
            "skill_traces": self._load_json_mapping(self.skill_trace_path, "skills"),
        }

    def write_draft(self, kind: str, name: str, content: str) -> Path:
        target_dir = self.drafts_path / _safe_filename(kind)
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"{_safe_filename(name)}.md"
        path.write_text(content, encoding="utf-8")
        return path

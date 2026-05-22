# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Dream mode for offline memory self-organization.

The module implements the full dream pipeline shape:
collect -> cluster -> analyze -> validate -> propose -> optional apply.

The first analyzer is deterministic so tests can run cheaply. LLM/hybrid
backends are configuration-compatible extension points and intentionally do
not run unless implemented/enabled by a later integration.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4

from openviking.retrieve.memory_evolution import MemoryEvolutionStore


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


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _read_jsonl(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
        if limit and len(rows) >= limit:
            break
    return rows


TODO_PATTERNS = [
    "todo",
    "need to",
    "should",
    "must",
    "next step",
    "follow up",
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


@dataclass
class DreamConfig:
    enabled: bool = True
    memory_cleaning: bool = True
    memory_consolidation: bool = True
    experience_abstraction: bool = True
    skill_evolution: bool = True
    todo_discovery: bool = True
    risk_prediction: bool = True
    proactive_suggestions: bool = True
    analyzer: str = "deterministic"
    llm_refine: bool = False
    max_cluster_size: int = 20
    max_clusters: int = 50
    require_eval: bool = True
    auto_apply: bool = False

    @classmethod
    def from_env(cls) -> "DreamConfig":
        return cls(
            enabled=_env_enabled("OPENVIKING_DREAM_ENABLE", True),
            memory_cleaning=_env_enabled("OPENVIKING_DREAM_MEMORY_CLEANING", True),
            memory_consolidation=_env_enabled("OPENVIKING_DREAM_MEMORY_CONSOLIDATION", True),
            experience_abstraction=_env_enabled("OPENVIKING_DREAM_EXPERIENCE_ABSTRACTION", True),
            skill_evolution=_env_enabled("OPENVIKING_DREAM_SKILL_EVOLUTION", True),
            todo_discovery=_env_enabled("OPENVIKING_DREAM_TODO_DISCOVERY", True),
            risk_prediction=_env_enabled("OPENVIKING_DREAM_RISK_PREDICTION", True),
            proactive_suggestions=_env_enabled("OPENVIKING_DREAM_PROACTIVE_SUGGESTIONS", True),
            analyzer=os.environ.get("OPENVIKING_DREAM_ANALYZER", "deterministic").strip().lower(),
            llm_refine=_env_enabled("OPENVIKING_DREAM_LLM_REFINE", False),
            max_cluster_size=int(os.environ.get("OPENVIKING_DREAM_MAX_CLUSTER_SIZE", "20")),
            max_clusters=int(os.environ.get("OPENVIKING_DREAM_MAX_CLUSTERS", "50")),
            require_eval=_env_enabled("OPENVIKING_DREAM_REQUIRE_EVAL", True),
            auto_apply=_env_enabled("OPENVIKING_DREAM_AUTO_APPLY", False),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "memory_cleaning": self.memory_cleaning,
            "memory_consolidation": self.memory_consolidation,
            "experience_abstraction": self.experience_abstraction,
            "skill_evolution": self.skill_evolution,
            "todo_discovery": self.todo_discovery,
            "risk_prediction": self.risk_prediction,
            "proactive_suggestions": self.proactive_suggestions,
            "analyzer": self.analyzer,
            "llm_refine": self.llm_refine,
            "max_cluster_size": self.max_cluster_size,
            "max_clusters": self.max_clusters,
            "require_eval": self.require_eval,
            "auto_apply": self.auto_apply,
        }


class DreamEngine:
    """Offline dream pass over an OpenViking evolution workspace."""

    def __init__(self, workspace: str | Path, config: DreamConfig | None = None):
        self.workspace = Path(workspace).expanduser()
        self.config = config or DreamConfig.from_env()
        self.store = MemoryEvolutionStore(self.workspace)
        self.root = self.store.root / "dream"
        self.root.mkdir(parents=True, exist_ok=True)

    def run(self, *, limit_events: int = 0) -> dict[str, Any]:
        run_id = f"dream-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
        if not self.config.enabled:
            report = self._empty_report(run_id, "dream_disabled")
            self._persist_run(report)
            return report

        snapshot = self.store.snapshot()
        events = _read_jsonl(self.store.access_log_path, limit=limit_events)
        clusters = self._build_clusters(snapshot, events)
        proposals = {
            "memory_cleaning": self._memory_cleaning(snapshot, events) if self.config.memory_cleaning else [],
            "memory_consolidation": self._memory_consolidation(snapshot) if self.config.memory_consolidation else [],
            "experience_cards": self._experience_cards(snapshot, events, clusters) if self.config.experience_abstraction else [],
            "skill_proposals": self._skill_proposals(snapshot) if self.config.skill_evolution else [],
            "todo_cards": self._todo_cards(snapshot, events) if self.config.todo_discovery else [],
            "risk_cards": self._risk_cards(snapshot, events) if self.config.risk_prediction else [],
        }
        proactive = self._proactive_suggestions(proposals) if self.config.proactive_suggestions else []
        apply_plan = self._apply_plan(proposals, proactive)
        report = {
            "run_id": run_id,
            "timestamp": _utc_now(),
            "workspace": str(self.workspace),
            "config": self.config.to_dict(),
            "analyzer_status": self._analyzer_status(),
            "input_counts": {
                "events": len(events),
                "memories": len(snapshot.get("memories", {})),
                "query_patterns": len(snapshot.get("query_patterns", {})),
                "skill_traces": len(snapshot.get("skill_traces", {})),
                "clusters": len(clusters),
            },
            "clusters": clusters,
            "proposals": proposals,
            "proactive_suggestions": proactive,
            "apply_plan": apply_plan,
            "summary": {
                "memory_cleaning": len(proposals["memory_cleaning"]),
                "memory_consolidation": len(proposals["memory_consolidation"]),
                "experience_cards": len(proposals["experience_cards"]),
                "skill_proposals": len(proposals["skill_proposals"]),
                "todo_cards": len(proposals["todo_cards"]),
                "risk_cards": len(proposals["risk_cards"]),
                "proactive_suggestions": len(proactive),
                "auto_applied": False,
            },
        }
        self._persist_run(report)
        self._write_skill_drafts(proposals["skill_proposals"], run_id)
        return report

    def _empty_report(self, run_id: str, reason: str) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "timestamp": _utc_now(),
            "workspace": str(self.workspace),
            "config": self.config.to_dict(),
            "disabled_reason": reason,
            "summary": {},
        }

    def _analyzer_status(self) -> dict[str, Any]:
        if self.config.analyzer == "deterministic" and not self.config.llm_refine:
            return {"backend": "deterministic", "llm_calls": 0}
        return {
            "backend": self.config.analyzer,
            "llm_refine": self.config.llm_refine,
            "llm_calls": 0,
            "status": "configured_but_not_invoked_in_low_cost_test_path",
        }

    def _persist_run(self, report: Mapping[str, Any]) -> None:
        _write_json(self.root / "latest_report.json", report)
        _write_json(self.root / "reports" / f"{report['run_id']}.json", report)
        with (self.root / "dream_runs.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"run_id": report["run_id"], "timestamp": report["timestamp"], "summary": report.get("summary", {})}, ensure_ascii=False) + "\n")
        proposals = report.get("proposals", {})
        if isinstance(proposals, Mapping):
            for name, rows in proposals.items():
                _write_json(self.root / f"{name}.json", rows)
        _write_json(self.root / "proactive_suggestions.json", report.get("proactive_suggestions", []))
        _write_json(self.root / "apply_plan.json", report.get("apply_plan", {}))

    def _build_clusters(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        clusters: list[dict[str, Any]] = []
        memories = snapshot.get("memories", {})
        if isinstance(memories, Mapping):
            high_access = sorted(
                memories.items(),
                key=lambda item: int(item[1].get("access_count", 0) or 0) if isinstance(item[1], Mapping) else 0,
                reverse=True,
            )[: self.config.max_cluster_size]
            if high_access:
                clusters.append(
                    {
                        "cluster_id": "memory:high-access",
                        "cluster_type": "memory_cleaning",
                        "seed": "high-access",
                        "uris": [uri for uri, _ in high_access],
                        "recommended_tasks": ["memory_cleaning", "memory_consolidation"],
                    }
                )
        for left, right, count in self.store.top_coaccess_pairs(min_count=2)[: self.config.max_clusters]:
            clusters.append(
                {
                    "cluster_id": f"coaccess:{_safe_filename(left)}:{_safe_filename(right)}",
                    "cluster_type": "co_access",
                    "seed": f"{count}x",
                    "uris": [left, right],
                    "co_access_count": count,
                    "recommended_tasks": ["memory_consolidation", "experience_abstraction"],
                }
            )
        query_patterns = snapshot.get("query_patterns", {})
        if isinstance(query_patterns, Mapping):
            for pattern, stat in list(query_patterns.items())[: self.config.max_clusters]:
                if isinstance(stat, Mapping):
                    clusters.append(
                        {
                            "cluster_id": f"query:{_safe_filename(pattern)}",
                            "cluster_type": "query_pattern",
                            "seed": pattern,
                            "query_count": stat.get("query_count", 0),
                            "last_query": stat.get("last_query", ""),
                            "recommended_tasks": ["experience_abstraction", "route_optimization"],
                        }
                    )
        skill_traces = snapshot.get("skill_traces", {})
        if isinstance(skill_traces, Mapping):
            for skill_name, trace in list(skill_traces.items())[: self.config.max_clusters]:
                if isinstance(trace, Mapping):
                    clusters.append(
                        {
                            "cluster_id": f"skill:{_safe_filename(skill_name)}",
                            "cluster_type": "skill_trace",
                            "seed": skill_name,
                            "call_count": trace.get("call_count", 0),
                            "success_count": trace.get("success_count", 0),
                            "recommended_tasks": ["skill_generation", "skill_optimization"],
                        }
                    )
        if events:
            terms = Counter()
            for event in events:
                text = " ".join([str(event.get("query", "")), str(event.get("reason", ""))]).lower()
                for token in re.findall(r"[\w\u4e00-\u9fff]+", text):
                    if len(token) > 2:
                        terms[token] += 1
            for token, count in terms.most_common(10):
                clusters.append(
                    {
                        "cluster_id": f"keyword:{_safe_filename(token)}",
                        "cluster_type": "keyword",
                        "seed": token,
                        "frequency": count,
                        "recommended_tasks": ["todo_discovery", "risk_prediction", "experience_abstraction"],
                    }
                )
        return clusters[: self.config.max_clusters]

    def _memory_cleaning(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        proposals = []
        seen_abstracts: dict[str, str] = {}
        memories = snapshot.get("memories", {})
        if not isinstance(memories, Mapping):
            return proposals
        for uri, stat in memories.items():
            if not isinstance(stat, Mapping):
                continue
            utility = float(stat.get("utility_q", 0.0) or 0.0)
            negative = int(stat.get("negative_feedback", 0) or 0) + int(stat.get("judge_wrong", 0) or 0)
            abstract = " ".join(str(stat.get("abstract", "") or "").split()).lower()
            reasons = []
            if stat.get("suppressed"):
                reasons.append("already_suppressed")
            if negative >= 2 and utility < 0:
                reasons.append("repeated_negative_feedback")
            if not abstract:
                reasons.append("missing_abstract")
            if abstract and abstract in seen_abstracts:
                reasons.append("duplicate_abstract")
            if reasons:
                proposals.append(
                    {
                        "proposal_id": f"clean-{len(proposals)+1:04d}",
                        "uri": uri,
                        "action": "downweight_or_review",
                        "reasons": reasons,
                        "utility_q": utility,
                        "negative_feedback": negative,
                        "duplicate_of": seen_abstracts.get(abstract, "") if abstract else "",
                        "confidence": 0.75 if negative >= 2 else 0.55,
                    }
                )
            if abstract and abstract not in seen_abstracts:
                seen_abstracts[abstract] = uri
        return proposals

    def _memory_consolidation(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        memories = snapshot.get("memories", {})
        if not isinstance(memories, Mapping):
            memories = {}
        proposals = []
        for left, right, count in self.store.top_coaccess_pairs(min_count=2)[: self.config.max_clusters]:
            left_stat = memories.get(left, {}) if isinstance(memories.get(left, {}), Mapping) else {}
            right_stat = memories.get(right, {}) if isinstance(memories.get(right, {}), Mapping) else {}
            proposals.append(
                {
                    "proposal_id": f"consolidate-{len(proposals)+1:04d}",
                    "action": "create_summary_memory_draft",
                    "source_uris": [left, right],
                    "co_access_count": count,
                    "summary_seed": "; ".join(
                        item
                        for item in [
                            str(left_stat.get("abstract", "") or "")[:240],
                            str(right_stat.get("abstract", "") or "")[:240],
                        ]
                        if item
                    ),
                    "confidence": min(0.95, 0.45 + count / 20.0),
                }
            )
        return proposals

    def _experience_cards(
        self,
        snapshot: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        clusters: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        cards = []
        query_patterns = snapshot.get("query_patterns", {})
        if isinstance(query_patterns, Mapping):
            for pattern, stat in query_patterns.items():
                if not isinstance(stat, Mapping):
                    continue
                query_count = int(stat.get("query_count", 0) or 0)
                if query_count < 2:
                    continue
                cards.append(
                    {
                        "experience_id": f"exp-query-{_safe_filename(pattern)}",
                        "scope": "retrieval.query_pattern",
                        "trigger": stat.get("last_query", pattern),
                        "strategy": ["reuse successful route/source", "prefer memories with positive feedback", "verify conflicting memories"],
                        "why_it_works": "Repeated query patterns can reuse retrieval and feedback evidence accumulated in prior runs.",
                        "failure_modes": ["cold start", "query drift", "stale memories"],
                        "support_count": query_count,
                        "evidence": {"pattern": pattern, "source_counts": stat.get("source_counts", {})},
                        "confidence": min(0.9, 0.45 + query_count / 20.0),
                    }
                )
        feedback = Counter()
        for event in events:
            if event.get("event") == "feedback":
                feedback[str(event.get("signal", ""))] += 1
        if feedback:
            cards.append(
                {
                    "experience_id": "exp-feedback-learning",
                    "scope": "memory.feedback",
                    "trigger": "memory retrieval receives repeated success/failure feedback",
                    "strategy": ["increase utility for useful memories", "downweight repeated distractors", "keep evidence for later consolidation"],
                    "why_it_works": "Feedback separates memories that are semantically similar but behaviorally useful from distractors.",
                    "failure_modes": ["biased judge", "too few repeated examples"],
                    "support_count": sum(feedback.values()),
                    "evidence": dict(feedback),
                    "confidence": 0.8,
                }
            )
        return cards[: self.config.max_clusters]

    def _skill_proposals(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        proposals = []
        traces = snapshot.get("skill_traces", {})
        if not isinstance(traces, Mapping):
            return proposals
        for skill_name, trace in traces.items():
            if not isinstance(trace, Mapping):
                continue
            call_count = int(trace.get("call_count", 0) or 0)
            success_count = int(trace.get("success_count", 0) or 0)
            if call_count <= 0:
                continue
            success_rate = success_count / max(call_count, 1)
            action = "generate_draft_skill" if success_rate >= 0.5 else "optimize_existing_skill"
            proposals.append(
                {
                    "proposal_id": f"skill-{len(proposals)+1:04d}",
                    "skill_name": skill_name,
                    "action": action,
                    "call_count": call_count,
                    "success_count": success_count,
                    "failure_count": int(trace.get("failure_count", 0) or 0),
                    "success_rate": round(success_rate, 6),
                    "recommended_steps": [step for step, _ in list((trace.get("step_counts", {}) or {}).items())[:8]],
                    "last_query": trace.get("last_query", ""),
                    "confidence": min(0.95, 0.4 + call_count / 25.0 + success_rate / 3.0),
                }
            )
        return proposals[: self.config.max_clusters]

    def _todo_cards(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        cards = []
        for event in events:
            text = " ".join([str(event.get("query", "")), str(event.get("reason", "")), str(event.get("metadata", ""))])
            lowered = text.lower()
            if not text.strip() or not any(pattern in lowered for pattern in TODO_PATTERNS):
                continue
            cards.append(
                {
                    "todo_id": f"todo-{len(cards)+1:04d}",
                    "task": text[:500],
                    "status": "candidate",
                    "source_event": event.get("event", ""),
                    "query_id": event.get("query_id", ""),
                    "evidence_uris": [
                        ctx.get("uri", "")
                        for ctx in event.get("contexts", [])
                        if isinstance(ctx, Mapping) and ctx.get("uri")
                    ],
                    "confidence": 0.55,
                }
            )
            if len(cards) >= self.config.max_clusters:
                break
        return cards

    def _risk_cards(self, snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        risks = []
        for item in self._memory_cleaning(snapshot, events):
            if "repeated_negative_feedback" in item.get("reasons", []) or "already_suppressed" in item.get("reasons", []):
                risks.append(
                    {
                        "risk_id": f"risk-{len(risks)+1:04d}",
                        "title": "Memory may repeatedly mislead retrieval",
                        "severity": "medium",
                        "linked_uri": item.get("uri", ""),
                        "why_now": ", ".join(item.get("reasons", [])),
                        "recommended_action": "review, consolidate, or keep suppressed until revalidated",
                        "confidence": item.get("confidence", 0.6),
                    }
                )
        for event in events:
            text = " ".join([str(event.get("query", "")), str(event.get("reason", ""))]).lower()
            if any(pattern in text for pattern in RISK_PATTERNS):
                risks.append(
                    {
                        "risk_id": f"risk-{len(risks)+1:04d}",
                        "title": "Recent event contains failure/risk signal",
                        "severity": "low",
                        "linked_uri": event.get("uri", ""),
                        "why_now": text[:300],
                        "recommended_action": "inspect related memory and feedback before promotion",
                        "confidence": 0.5,
                    }
                )
            if len(risks) >= self.config.max_clusters:
                break
        return risks[: self.config.max_clusters]

    def _proactive_suggestions(self, proposals: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
        suggestions = []
        for risk in proposals.get("risk_cards", [])[:5]:
            suggestions.append(
                {
                    "suggestion_id": f"suggest-risk-{len(suggestions)+1:04d}",
                    "type": "risk_review",
                    "title": risk.get("title", "Review risk"),
                    "why_now": risk.get("why_now", ""),
                    "confidence": risk.get("confidence", 0.5),
                    "source": risk.get("risk_id", ""),
                }
            )
        for skill in proposals.get("skill_proposals", [])[:5]:
            if float(skill.get("success_rate", 0.0) or 0.0) >= 0.7:
                suggestions.append(
                    {
                        "suggestion_id": f"suggest-skill-{len(suggestions)+1:04d}",
                        "type": "skill_promotion",
                        "title": f"Review draft skill for {skill.get('skill_name', '')}",
                        "why_now": f"{skill.get('success_count', 0)} successful calls out of {skill.get('call_count', 0)}",
                        "confidence": skill.get("confidence", 0.6),
                        "source": skill.get("proposal_id", ""),
                    }
                )
        return suggestions

    def _apply_plan(
        self,
        proposals: Mapping[str, Sequence[Mapping[str, Any]]],
        proactive: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return {
            "auto_apply_enabled": self.config.auto_apply,
            "require_eval": self.config.require_eval,
            "status": "not_applied",
            "reason": "Dream MVP writes proposals only; source memory mutation remains gated.",
            "candidate_counts": {key: len(value) for key, value in proposals.items()},
            "proactive_suggestions": len(proactive),
        }

    def _write_skill_drafts(self, proposals: Sequence[Mapping[str, Any]], run_id: str) -> None:
        target = self.root / "drafts" / "skills"
        target.mkdir(parents=True, exist_ok=True)
        for proposal in proposals:
            skill_name = str(proposal.get("skill_name", "dream-skill"))
            path = target / _safe_filename(skill_name) / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            steps = "\n".join(
                f"{index}. {step}"
                for index, step in enumerate(proposal.get("recommended_steps", []) or ["Search relevant memories", "Verify evidence", "Answer conservatively"], start=1)
            )
            content = f"""# {skill_name}

Generated by Dream mode run `{run_id}`.

Use this draft when repeated traces match the skill name or last query:

{proposal.get("last_query", "")}

## Workflow

{steps}

## Promotion Notes

- action: {proposal.get("action", "")}
- call_count: {proposal.get("call_count", 0)}
- success_count: {proposal.get("success_count", 0)}
- success_rate: {proposal.get("success_rate", 0)}
- confidence: {proposal.get("confidence", 0)}
- status: draft, not installed
"""
            path.write_text(content, encoding="utf-8")

# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Dream mode orchestration."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4

from openviking.retrieve.memory_dream.clusters import DreamClusterBuilder
from openviking.retrieve.memory_dream.config import DreamConfig
from openviking.retrieve.memory_dream.proposals import DreamProposalBuilder
from openviking.retrieve.memory_dream.utils import read_jsonl, safe_filename, utc_now, write_json
from openviking.retrieve.memory_evolution import MemoryEvolutionStore


class DreamEngine:
    """Offline dream pass over an OpenViking evolution workspace."""

    def __init__(self, workspace: str | Path, config: DreamConfig | None = None):
        self.workspace = Path(workspace).expanduser()
        self.config = config or DreamConfig.from_env()
        self.store = MemoryEvolutionStore(self.workspace)
        self.root = self.store.root / "dream"
        self.root.mkdir(parents=True, exist_ok=True)
        self.clusters = DreamClusterBuilder(self.config, self.store)
        self.proposals = DreamProposalBuilder(self.config, self.store, self.root)

    def run(self, *, limit_events: int = 0) -> dict[str, Any]:
        run_id = self._new_run_id()
        if not self.config.enabled:
            report = self._empty_report(run_id, "dream_disabled")
            self._persist(report)
            return report

        snapshot = self.store.snapshot()
        events = read_jsonl(self.store.access_log_path, limit=limit_events)
        clusters = self.clusters.build(snapshot, events)
        proposals = self.proposals.build_all(snapshot, events, clusters)
        proactive = self.proposals.proactive_suggestions(proposals) if self.config.proactive_suggestions else []
        report = self._report(run_id, snapshot, events, clusters, proposals, proactive)
        self._persist(report)
        self._write_skill_drafts(proposals["skill_proposals"], run_id)
        return report

    @staticmethod
    def _new_run_id() -> str:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return f"dream-{stamp}-{uuid4().hex[:8]}"

    def _empty_report(self, run_id: str, reason: str) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "timestamp": utc_now(),
            "workspace": str(self.workspace),
            "config": self.config.to_dict(),
            "disabled_reason": reason,
            "summary": {},
        }

    def _report(
        self,
        run_id: str,
        snapshot: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        clusters: Sequence[Mapping[str, Any]],
        proposals: Mapping[str, list[dict[str, Any]]],
        proactive: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "timestamp": utc_now(),
            "workspace": str(self.workspace),
            "config": self.config.to_dict(),
            "analyzer_status": self._analyzer_status(),
            "input_counts": self._input_counts(snapshot, events, clusters),
            "clusters": list(clusters),
            "proposals": dict(proposals),
            "proactive_suggestions": list(proactive),
            "apply_plan": self.proposals.apply_plan(proposals, proactive),
            "summary": self._summary(proposals, proactive),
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

    @staticmethod
    def _input_counts(snapshot: Mapping[str, Any], events: Sequence[Mapping[str, Any]], clusters: Sequence[Mapping[str, Any]]) -> dict[str, int]:
        return {
            "events": len(events),
            "memories": len(snapshot.get("memories", {})),
            "query_patterns": len(snapshot.get("query_patterns", {})),
            "skill_traces": len(snapshot.get("skill_traces", {})),
            "clusters": len(clusters),
        }

    @staticmethod
    def _summary(proposals: Mapping[str, Sequence[Mapping[str, Any]]], proactive: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        return {
            "memory_cleaning": len(proposals["memory_cleaning"]),
            "memory_consolidation": len(proposals["memory_consolidation"]),
            "experience_cards": len(proposals["experience_cards"]),
            "skill_proposals": len(proposals["skill_proposals"]),
            "todo_cards": len(proposals["todo_cards"]),
            "risk_cards": len(proposals["risk_cards"]),
            "proactive_suggestions": len(proactive),
            "auto_applied": False,
        }

    def _persist(self, report: Mapping[str, Any]) -> None:
        write_json(self.root / "latest_report.json", report)
        write_json(self.root / "reports" / f"{report['run_id']}.json", report)
        with (self.root / "dream_runs.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"run_id": report["run_id"], "timestamp": report["timestamp"], "summary": report.get("summary", {})}, ensure_ascii=False) + "\n")
        proposals = report.get("proposals", {})
        if isinstance(proposals, Mapping):
            for name, rows in proposals.items():
                write_json(self.root / f"{name}.json", rows)
        write_json(self.root / "proactive_suggestions.json", report.get("proactive_suggestions", []))
        write_json(self.root / "apply_plan.json", report.get("apply_plan", {}))

    def _write_skill_drafts(self, proposals: Sequence[Mapping[str, Any]], run_id: str) -> None:
        target = self.root / "drafts" / "skills"
        target.mkdir(parents=True, exist_ok=True)
        for proposal in proposals:
            skill_name = str(proposal.get("skill_name", "dream-skill"))
            path = target / safe_filename(skill_name) / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self._skill_draft_content(proposal, run_id), encoding="utf-8")

    @staticmethod
    def _skill_draft_content(proposal: Mapping[str, Any], run_id: str) -> str:
        steps = "\n".join(
            f"{index}. {step}"
            for index, step in enumerate(proposal.get("recommended_steps", []) or ["Search relevant memories", "Verify evidence", "Answer conservatively"], start=1)
        )
        return f"""# {proposal.get("skill_name", "dream-skill")}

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

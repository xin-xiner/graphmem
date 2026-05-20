# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Analyze query-route feedback and write retrieval route recommendations."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_workspace() -> Path:
    configured = os.environ.get("OPENVIKING_EVOLUTION_WORKSPACE")
    if configured:
        return Path(configured)
    return Path.cwd()


def _utility(feedback: dict[str, Any]) -> float:
    positive = int(feedback.get("positive", 0) or 0)
    negative = int(feedback.get("negative", 0) or 0)
    total = positive + negative
    if total == 0:
        return 0.0
    return ((positive + 1.0) / (total + 2.0)) * 2.0 - 1.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--min-query-count", type=int, default=2)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    store = MemoryEvolutionStore(args.workspace)
    patterns = store.snapshot().get("query_patterns", {})
    recommendations = []
    if isinstance(patterns, dict):
        for pattern, stats in patterns.items():
            if not isinstance(stats, dict):
                continue
            if int(stats.get("query_count", 0) or 0) < args.min_query_count:
                continue
            route_feedback = stats.get("route_feedback", {})
            source_counts = stats.get("source_counts", {})
            if not isinstance(route_feedback, dict):
                route_feedback = {}
            scored = []
            for source, feedback in route_feedback.items():
                if isinstance(feedback, dict):
                    scored.append((source, _utility(feedback), feedback))
            scored.sort(key=lambda item: (-item[1], item[0]))
            best_source = scored[0][0] if scored else max(source_counts, key=source_counts.get, default="")
            recommendations.append(
                {
                    "pattern": pattern,
                    "query_count": stats.get("query_count", 0),
                    "last_query": stats.get("last_query", ""),
                    "source_counts": source_counts,
                    "route_feedback": route_feedback,
                    "recommended_source": best_source,
                    "reason": "highest feedback utility" if scored else "most frequently observed source",
                }
            )

    report = {
        "workspace": str(args.workspace.resolve()),
        "min_query_count": args.min_query_count,
        "recommendation_count": len(recommendations),
        "recommendations": recommendations,
    }
    output = args.output or (store.drafts_path / "route_stats" / "recommendations.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

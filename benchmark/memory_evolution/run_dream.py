# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Run OpenViking Dream mode over an evolution workspace."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_workspace() -> Path:
    configured = os.environ.get("OPENVIKING_EVOLUTION_WORKSPACE")
    if configured:
        return Path(configured)
    return Path.cwd()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--limit-events", type=int, default=0)
    parser.add_argument("--analyzer", choices=["deterministic", "llm", "hybrid"], default=None)
    parser.add_argument("--max-clusters", type=int, default=None)
    parser.add_argument("--output", type=Path, default=None)
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_dream import DreamConfig, DreamEngine

    args = parse_args()
    config = DreamConfig.from_env()
    if args.analyzer:
        config.analyzer = args.analyzer
    if args.max_clusters is not None:
        config.max_clusters = args.max_clusters
    engine = DreamEngine(args.workspace, config=config)
    report = engine.run(limit_events=args.limit_events)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"run_id": report["run_id"], "summary": report.get("summary", {}), "report": str((engine.root / "latest_report.json").resolve())}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

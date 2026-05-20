# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Record a skill/workflow execution trace into the evolution workspace."""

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
    parser.add_argument("--skill-name", required=True)
    parser.add_argument("--query", default="")
    parser.add_argument("--steps", nargs="+", required=True)
    parser.add_argument(
        "--signal",
        required=True,
        choices=["positive", "negative", "correct", "wrong", "judge_correct", "judge_wrong", "success", "failure"],
    )
    parser.add_argument("--metadata-json", default="{}", help="Optional JSON object with run metadata.")
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    try:
        metadata = json.loads(args.metadata_json)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"--metadata-json must be valid JSON: {exc}") from exc
    if not isinstance(metadata, dict):
        raise SystemExit("--metadata-json must decode to an object")

    store = MemoryEvolutionStore(args.workspace)
    store.record_skill_trace(
        skill_name=args.skill_name,
        query=args.query,
        steps=args.steps,
        signal=args.signal,
        metadata=metadata,
    )
    summary = {
        "workspace": str(args.workspace.resolve()),
        "skill_name": args.skill_name,
        "signal": args.signal,
        "step_count": len(args.steps),
        "skill_trace_path": str(store.skill_trace_path.resolve()),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

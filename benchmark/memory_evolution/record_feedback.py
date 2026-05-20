# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Record memory feedback into an OpenViking evolution workspace."""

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
    parser.add_argument(
        "--workspace",
        type=Path,
        default=_default_workspace(),
        help="OpenViking workspace containing the evolution/ directory.",
    )
    parser.add_argument("--query-id", default="", help="Query id returned by a retrieval event.")
    parser.add_argument("--query", default="", help="Original query text, useful for audit logs.")
    parser.add_argument(
        "--uris",
        nargs="+",
        required=True,
        help="One or more memory/resource/skill URIs that should receive this feedback.",
    )
    parser.add_argument(
        "--signal",
        required=True,
        choices=["positive", "negative", "correct", "wrong", "judge_correct", "judge_wrong", "success", "failure"],
        help="Feedback signal to apply.",
    )
    parser.add_argument("--reason", default="", help="Optional human or judge explanation.")
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    store = MemoryEvolutionStore(args.workspace)
    for uri in args.uris:
        store.record_feedback(
            query_id=args.query_id,
            uri=uri,
            signal=args.signal,
            reason=args.reason,
            query=args.query,
        )

    summary = {
        "workspace": str(Path(args.workspace).resolve()),
        "signal": args.signal,
        "updated_uris": args.uris,
        "stats_path": str(store.stats_path.resolve()),
        "access_log_path": str(store.access_log_path.resolve()),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

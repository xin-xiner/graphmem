# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Generate inspectable consolidation drafts from memory evolution stats."""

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


def _short(text: str, limit: int = 700) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _memory_block(uri: str, memory: dict[str, object]) -> str:
    abstract = _short(str(memory.get("abstract", "")))
    co_access = memory.get("co_access", {}) if isinstance(memory.get("co_access", {}), dict) else {}
    top_neighbors = sorted(co_access.items(), key=lambda item: (-int(item[1]), item[0]))[:5]
    neighbor_lines = "\n".join(f"  - `{other}`: {count}" for other, count in top_neighbors) or "  - None"
    return f"""### `{uri}`

- context_type: `{memory.get("context_type", "")}`
- access_count: {memory.get("access_count", 0)}
- positive_feedback: {memory.get("positive_feedback", 0)}
- negative_feedback: {memory.get("negative_feedback", 0)}
- judge_correct: {memory.get("judge_correct", 0)}
- judge_wrong: {memory.get("judge_wrong", 0)}
- utility_q: {memory.get("utility_q", 0)}
- top_co_access:
{neighbor_lines}

Abstract:

> {abstract or "No abstract recorded."}
"""


def _draft_content(pair: tuple[str, str, int], memories: dict[str, dict[str, object]]) -> str:
    left, right, count = pair
    return f"""# Consolidation Candidate

## Why This Draft Exists

These memories were retrieved together {count} times. That repeated co-access suggests they may represent a relationship, recurring situation, or higher-level fact worth summarizing.

## Candidate Summary Placeholder

Review the source memories below and decide whether to create a higher-level memory. The first version does not call an LLM or mutate the memory store automatically.

## Source Memories

{_memory_block(left, memories.get(left, {}))}

{_memory_block(right, memories.get(right, {}))}

## Suggested Next Action

- Create a summary memory only if both source memories support the same stable fact or reusable abstraction.
- Keep both source memories if they contain conflicting, time-sensitive, or independent details.
- Add negative feedback to this draft's sources if the pair is frequently retrieved together but hurts answers.
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--min-count", type=int, default=3, help="Minimum co-access count for a pair.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum number of drafts to write.")
    parser.add_argument(
        "--summary-json",
        type=Path,
        default=None,
        help="Optional path for a machine-readable run summary.",
    )
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    store = MemoryEvolutionStore(args.workspace)
    snapshot = store.snapshot()
    memories = snapshot.get("memories", {})
    if not isinstance(memories, dict):
        memories = {}

    pairs = store.top_coaccess_pairs(min_count=args.min_count)[: args.limit]
    drafts = []
    for index, pair in enumerate(pairs, start=1):
        left, right, count = pair
        name = f"{index:03d}-{count}x-{Path(left).name}-{Path(right).name}"
        path = store.write_draft("consolidations", name, _draft_content(pair, memories))
        drafts.append({"path": str(path.resolve()), "left": left, "right": right, "co_access_count": count})

    summary = {
        "workspace": str(Path(args.workspace).resolve()),
        "min_count": args.min_count,
        "limit": args.limit,
        "draft_count": len(drafts),
        "drafts": drafts,
    }
    if args.summary_json:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

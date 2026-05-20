# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Export memory-evolution artifacts into DSPy-friendly training files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _iter_strategy_records(record: dict[str, Any], strategy: str) -> list[dict[str, Any]]:
    strategies = record.get("strategies", {})
    selected = strategies.get(strategy, {}) if isinstance(strategies, dict) else {}
    records = selected.get("records") or selected.get("sample_records", [])
    return records if isinstance(records, list) else []


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _build_examples(record: dict[str, Any], strategy: str) -> list[dict[str, Any]]:
    examples = []
    for row in _iter_strategy_records(record, strategy):
        ranked = row.get("ranked", [])
        if not isinstance(ranked, list):
            ranked = []
        examples.append(
            {
                "dataset": row.get("dataset", ""),
                "case_id": row.get("id", ""),
                "input": {
                    "query": row.get("query", ""),
                    "ranked_uris": [item.get("uri", "") for item in ranked if isinstance(item, dict)],
                },
                "output": {
                    "top_uri": row.get("top_uri", ""),
                    "top1_relevant": row.get("top1_relevant", False),
                    "mrr": row.get("mrr", 0.0),
                },
                "supervision": {
                    "positive_uris": [
                        item.get("uri", "")
                        for item in ranked
                        if isinstance(item, dict) and item.get("relevant")
                    ],
                    "negative_uris": [
                        item.get("uri", "")
                        for item in ranked
                        if isinstance(item, dict) and not item.get("relevant")
                    ],
                },
            }
        )
    return examples


def _split_examples(examples: list[dict[str, Any]], train_ratio: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    by_dataset: dict[str, list[dict[str, Any]]] = {}
    for example in examples:
        by_dataset.setdefault(str(example.get("dataset", "unknown")), []).append(example)
    train: list[dict[str, Any]] = []
    eval_rows: list[dict[str, Any]] = []
    for rows in by_dataset.values():
        cutoff = max(1, int(len(rows) * train_ratio))
        train.extend(rows[:cutoff])
        eval_rows.extend(rows[cutoff:])
    return train, eval_rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record",
        type=Path,
        default=Path("result") / "memory_evolution_strategy_ablation" / "strategy_ablation_record.json",
    )
    parser.add_argument("--strategy", default="full")
    parser.add_argument("--output-dir", type=Path, default=Path("result") / "memory_evolution_dspy")
    parser.add_argument("--train-ratio", type=float, default=0.8)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    record = _read_json(args.record)
    examples = _build_examples(record, args.strategy)
    train, eval_rows = _split_examples(examples, args.train_ratio)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    train_path = args.output_dir / "dspy_train.jsonl"
    eval_path = args.output_dir / "dspy_eval.jsonl"
    blueprint_path = args.output_dir / "dspy_blueprint.json"
    _write_jsonl(train_path, train)
    _write_jsonl(eval_path, eval_rows)
    blueprint = {
        "source_record": str(args.record.resolve()),
        "strategy": args.strategy,
        "local_dspy_path": "D:\\xin\\Project\\dspy",
        "module_goal": "Optimize memory retrieval instructions, route selection, and skill workflow prompts from feedback traces.",
        "inputs": ["query", "ranked_uris"],
        "outputs": ["top_uri", "top1_relevant", "mrr"],
        "metrics": [
            {"name": "top1_relevant_rate", "direction": "maximize"},
            {"name": "mrr", "direction": "maximize"},
            {"name": "suppressed_bad_memory_rate", "direction": "inspect"},
        ],
        "search_space": {
            "retrieval_route": ["vector", "graph", "hybrid"],
            "rerank_weights": ["utility_weight", "hotness_weight", "suppression_penalty"],
            "skill_instruction": "derived from successful skill trace steps",
            "demonstrations": "sampled from train positive/negative uri supervision",
        },
        "publish_policy": {
            "write_output_as": "draft skill or strategy config",
            "require_eval_improvement": True,
            "do_not_modify_online_runtime_directly": True,
        },
        "counts": {"examples": len(examples), "train": len(train), "eval": len(eval_rows)},
    }
    blueprint_path.write_text(json.dumps(blueprint, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "train": str(train_path.resolve()),
                "eval": str(eval_path.resolve()),
                "blueprint": str(blueprint_path.resolve()),
                "counts": blueprint["counts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

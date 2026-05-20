# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Run deterministic memory-evolution ablations using dataset feedback labels."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@dataclass
class Candidate:
    uri: str
    abstract: str
    score: float
    context_type: str = "memory"
    relevant: bool = False


def _read_jsonl(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
        if limit and len(rows) >= limit:
            break
    return rows


def _read_json(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []
    rows = [row for row in data if isinstance(row, dict)]
    return rows[:limit] if limit else rows


def _streambench_cases(path: Path, limit: int = 0) -> Iterable[dict[str, Any]]:
    for row in _read_jsonl(path, limit):
        context = row.get("context", {})
        supporting = row.get("supporting_facts", {})
        supporting_titles = set(supporting.get("title", [])) if isinstance(supporting, dict) else set()
        titles = context.get("title", []) if isinstance(context, dict) else []
        sentences = context.get("sentences", []) if isinstance(context, dict) else []
        candidates = []
        for index, (title, sent_list) in enumerate(zip(titles, sentences)):
            relevant = title in supporting_titles
            base_score = 0.62 - index * 0.01
            if not relevant and index == 0:
                base_score = 0.72
            abstract = " ".join(str(item) for item in sent_list) if isinstance(sent_list, list) else str(sent_list)
            candidates.append(
                Candidate(
                    uri=f"streambench://hotpotqa/{title}",
                    abstract=f"{title}: {abstract}",
                    score=base_score,
                    relevant=relevant,
                )
            )
        yield {
            "dataset": "streambench",
            "id": row.get("id", ""),
            "query": str(row.get("question", "")),
            "expected": str(row.get("answer", "")),
            "candidates": candidates,
            "skill_name": "streambench-hotpotqa-reasoning",
            "skill_steps": ["retrieve supporting entities", "ignore distractor context", "answer from supporting facts"],
        }


def _evomemory_cases(directory: Path, limit: int = 0) -> Iterable[dict[str, Any]]:
    emitted = 0
    for path in sorted(directory.glob("*.json")):
        for row in _read_json(path):
            if "question" in row:
                label = str(row.get("category", row.get("answer", "")) or "general")
                query = str(row.get("question", ""))
                expected = str(row.get("answer", ""))
            else:
                label = str(row.get("type", "general") or "general")
                query = str(row.get("goal", row))
                expected = label
            wrong_label = f"not-{label}"
            candidates = [
                Candidate(
                    uri=f"evomemory://workflow/{wrong_label}",
                    abstract=f"Reusable but wrong workflow pattern for {wrong_label}.",
                    score=0.70,
                    relevant=False,
                ),
                Candidate(
                    uri=f"evomemory://workflow/{label}",
                    abstract=f"Reusable workflow pattern for {label}; expected feedback label {expected}.",
                    score=0.62,
                    relevant=True,
                ),
            ]
            yield {
                "dataset": "evomemory",
                "id": f"{path.stem}:{emitted}",
                "query": query,
                "expected": expected,
                "candidates": candidates,
                "skill_name": f"evomemory-{label}",
                "skill_steps": ["classify task pattern", "retrieve matching workflow memory", "answer with benchmark label"],
            }
            emitted += 1
            if limit and emitted >= limit:
                return


def _rank(candidates: list[Candidate], store) -> list[Candidate]:
    return store.rerank_contexts(candidates)


def _mrr(ranked: list[Candidate]) -> float:
    for index, candidate in enumerate(ranked, start=1):
        if candidate.relevant:
            return 1.0 / index
    return 0.0


def _run_cases(cases: list[dict[str, Any]], workspace: Path, evolution: bool) -> dict[str, Any]:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import EvolutionConfig, MemoryEvolutionStore

    config = EvolutionConfig(
        track_access=True,
        feedback_learning=evolution,
        utility_rerank=evolution,
        forgetting=evolution,
        route_stats=evolution,
        skill_trace=evolution,
        write_through=False,
    )
    store = MemoryEvolutionStore(workspace, config=config)
    records = []
    for index, case in enumerate(cases, start=1):
        ranked = _rank(list(case["candidates"]), store)
        top = ranked[0] if ranked else None
        top1_relevant = bool(top and top.relevant)
        qid = store.record_retrieval(case["query"], ranked[:4], source="simulation.vector")
        if evolution:
            for candidate in ranked[:4]:
                signal = "success" if candidate.relevant else "failure"
                if candidate.relevant or candidate is top:
                    store.record_feedback(
                        query_id=qid,
                        uri=candidate.uri,
                        signal=signal,
                        query=case["query"],
                        reason=f"{case['dataset']}_label_feedback",
                    )
            store.record_skill_trace(
                skill_name=case["skill_name"],
                query=case["query"],
                steps=case["skill_steps"],
                signal="success" if top1_relevant else "failure",
                metadata={"dataset": case["dataset"], "case_id": case["id"]},
            )
        records.append(
            {
                "index": index,
                "dataset": case["dataset"],
                "id": case["id"],
                "query": case["query"],
                "top_uri": top.uri if top else "",
                "top1_relevant": top1_relevant,
                "mrr": _mrr(ranked),
                "ranked": [
                    {
                        "uri": candidate.uri,
                        "score": round(float(candidate.score), 6),
                        "relevant": candidate.relevant,
                    }
                    for candidate in ranked[:5]
                ],
            }
        )
    store.flush()
    snapshot = store.snapshot()
    memory_values = snapshot.get("memories", {}).values()
    suppressed_count = sum(1 for item in memory_values if isinstance(item, dict) and item.get("suppressed"))
    top1 = sum(1 for row in records if row["top1_relevant"]) / max(len(records), 1)
    mrr = sum(float(row["mrr"]) for row in records) / max(len(records), 1)
    return {
        "workspace": str(workspace.resolve()),
        "evolution": evolution,
        "case_count": len(records),
        "top1_relevant_rate": round(top1, 6),
        "mrr": round(mrr, 6),
        "suppressed_count": suppressed_count,
        "coaccess_pair_count": len(store.top_coaccess_pairs(min_count=2)),
        "snapshot": snapshot,
        "records": records,
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _postprocess(workspace: Path) -> dict[str, Any]:
    scripts = _repo_root() / "benchmark" / "memory_evolution"
    commands = [
        [sys.executable, str(scripts / "generate_consolidation_drafts.py"), "--workspace", str(workspace), "--min-count", "2"],
        [sys.executable, str(scripts / "analyze_route_stats.py"), "--workspace", str(workspace), "--min-query-count", "2"],
        [sys.executable, str(scripts / "generate_skill_drafts.py"), "--workspace", str(workspace), "--min-query-count", "2", "--min-success-count", "1"],
    ]
    results = []
    for command in commands:
        completed = subprocess.run(command, text=True, capture_output=True, check=False)
        results.append({"command": command, "returncode": completed.returncode, "stdout": completed.stdout, "stderr": completed.stderr})
    return {"postprocess": results}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--streambench-input", type=Path, default=_repo_root() / "benchmark" / "streambench" / "data" / "hotpotqa_distract_test_sample.jsonl")
    parser.add_argument("--evomemory-dir", type=Path, default=_repo_root() / "benchmark" / "evomemory" / "data")
    parser.add_argument("--output-dir", type=Path, default=Path("result") / "memory_evolution_ablation")
    parser.add_argument("--streambench-limit", type=int, default=0)
    parser.add_argument("--evomemory-limit", type=int, default=0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    started = time.time()
    cases = list(_streambench_cases(args.streambench_input, args.streambench_limit))
    cases.extend(_evomemory_cases(args.evomemory_dir, args.evomemory_limit))
    args.output_dir.mkdir(parents=True, exist_ok=True)

    baseline = _run_cases(cases, args.output_dir / "baseline_workspace", evolution=False)
    evolved = _run_cases(cases, args.output_dir / "evolution_workspace", evolution=True)
    postprocess = _postprocess(args.output_dir / "evolution_workspace")
    delta = {
        "top1_relevant_rate": round(evolved["top1_relevant_rate"] - baseline["top1_relevant_rate"], 6),
        "mrr": round(evolved["mrr"] - baseline["mrr"], 6),
        "suppressed_count": evolved["suppressed_count"],
        "coaccess_pair_count": evolved["coaccess_pair_count"],
    }
    report = {
        "started_at": started,
        "elapsed_seconds": round(time.time() - started, 3),
        "case_count": len(cases),
        "inputs": {
            "streambench_input": str(args.streambench_input.resolve()),
            "evomemory_dir": str(args.evomemory_dir.resolve()),
        },
        "baseline": baseline,
        "evolution": evolved,
        "delta": delta,
        "trigger_summary": {
            "feedback_updates": len([row for row in evolved["records"] if row["ranked"]]),
            "suppressed_memories": evolved["suppressed_count"],
            "consolidation_candidates": evolved["coaccess_pair_count"],
            "route_patterns": len(evolved["snapshot"].get("query_patterns", {})),
            "skill_traces": len(evolved["snapshot"].get("skill_traces", {})),
        },
        "postprocess": postprocess,
    }
    _write_json(args.output_dir / "experiment_record.json", report)
    print(json.dumps(report["delta"] | {"experiment_record": str((args.output_dir / "experiment_record.json").resolve())}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

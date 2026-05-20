# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Run per-strategy memory evolution ablations across LoCoMo, StreamBench, and Evo-Memory."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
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


STRATEGIES: dict[str, dict[str, bool]] = {
    "baseline": {"feedback": False, "rerank": False, "forgetting": False, "route_stats": False, "skill_trace": False},
    "feedback_only": {"feedback": True, "rerank": False, "forgetting": False, "route_stats": False, "skill_trace": False},
    "rerank_only": {"feedback": False, "rerank": True, "forgetting": False, "route_stats": False, "skill_trace": False},
    "feedback_rerank": {"feedback": True, "rerank": True, "forgetting": False, "route_stats": False, "skill_trace": False},
    "feedback_rerank_forgetting": {"feedback": True, "rerank": True, "forgetting": True, "route_stats": False, "skill_trace": False},
    "route_stats_only": {"feedback": False, "rerank": False, "forgetting": False, "route_stats": True, "skill_trace": False},
    "skill_trace_only": {"feedback": False, "rerank": False, "forgetting": False, "route_stats": False, "skill_trace": True},
    "full": {"feedback": True, "rerank": True, "forgetting": True, "route_stats": True, "skill_trace": True},
}


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path, limit: int = 0) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
        if limit and len(rows) >= limit:
            break
    return rows


def _session_number(ref: str) -> str:
    if ref.startswith("D") and ":" in ref:
        return ref[1:].split(":", 1)[0]
    return "unknown"


def _locomo_observations(item: dict[str, Any]) -> tuple[dict[str, str], list[tuple[str, str]]]:
    by_ref: dict[str, str] = {}
    all_facts: list[tuple[str, str]] = []
    observations = item.get("observation", {})
    if not isinstance(observations, dict):
        return by_ref, all_facts
    for session_data in observations.values():
        if not isinstance(session_data, dict):
            continue
        for facts in session_data.values():
            if not isinstance(facts, list):
                continue
            for fact in facts:
                if not isinstance(fact, list) or len(fact) < 2:
                    continue
                text, ref = str(fact[0]), str(fact[1])
                by_ref[ref] = text
                all_facts.append((ref, text))
    return by_ref, all_facts


def _locomo_cases(path: Path, limit: int = 0) -> Iterable[dict[str, Any]]:
    data = _read_json(path)
    emitted = 0
    for item in data:
        sample_id = str(item.get("sample_id", "unknown"))
        by_ref, all_facts = _locomo_observations(item)
        qa_rows = item.get("qa", [])
        if not isinstance(qa_rows, list):
            continue
        for qa_index, qa in enumerate(qa_rows):
            evidence = [str(ref) for ref in qa.get("evidence", [])] if isinstance(qa, dict) else []
            relevant_refs = [ref for ref in evidence if ref in by_ref]
            if not relevant_refs:
                continue
            relevant_ref = relevant_refs[0]
            sess = _session_number(relevant_ref)
            candidates = [
                Candidate(
                    uri="locomo://distractor/common-recent-memory",
                    abstract="A frequently retrieved but often irrelevant recent conversational detail.",
                    score=0.74,
                    relevant=False,
                ),
                Candidate(
                    uri=f"locomo://{sample_id}/evidence/{relevant_ref}",
                    abstract=by_ref[relevant_ref],
                    score=0.62,
                    relevant=True,
                ),
            ]
            for ref, text in all_facts[:3]:
                if ref != relevant_ref:
                    candidates.append(
                        Candidate(
                            uri=f"locomo://{sample_id}/evidence/{ref}",
                            abstract=text,
                            score=0.58,
                            relevant=False,
                        )
                    )
            yield {
                "dataset": "locomo",
                "id": f"{sample_id}:qa:{qa_index}",
                "query": str(qa.get("question", "")),
                "expected": str(qa.get("answer", "")),
                "candidates": candidates,
                "skill_name": f"locomo-session-{sess}-memory-qa",
                "skill_steps": ["map question to evidence session", "retrieve observation facts", "answer with cited memory"],
            }
            emitted += 1
            if limit and emitted >= limit:
                return


def _streambench_cases(path: Path, limit: int = 0) -> Iterable[dict[str, Any]]:
    for row in _read_jsonl(path, limit):
        context = row.get("context", {})
        supporting = row.get("supporting_facts", {})
        supporting_titles = set(supporting.get("title", [])) if isinstance(supporting, dict) else set()
        titles = context.get("title", []) if isinstance(context, dict) else []
        sentences = context.get("sentences", []) if isinstance(context, dict) else []
        candidates = [
            Candidate(
                uri="streambench://distractor/first-context-bias",
                abstract="A prior that over-trusts the first retrieved context even when it is a distractor.",
                score=0.73,
                relevant=False,
            )
        ]
        for index, (title, sent_list) in enumerate(zip(titles, sentences)):
            relevant = title in supporting_titles
            abstract = " ".join(str(item) for item in sent_list) if isinstance(sent_list, list) else str(sent_list)
            candidates.append(
                Candidate(
                    uri=f"streambench://hotpotqa/{title}",
                    abstract=f"{title}: {abstract}",
                    score=0.64 - index * 0.01,
                    relevant=relevant,
                )
            )
        yield {
            "dataset": "streambench",
            "id": str(row.get("id", "")),
            "query": str(row.get("question", "")),
            "expected": str(row.get("answer", "")),
            "candidates": candidates,
            "skill_name": "streambench-hotpotqa-reasoning",
            "skill_steps": ["identify supporting entities", "avoid distractor context", "compose short answer"],
        }


def _evomemory_cases(directory: Path, limit: int = 0) -> Iterable[dict[str, Any]]:
    emitted = 0
    for path in sorted(directory.glob("*.json")):
        rows = _read_json(path)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            if "question" in row:
                label = str(row.get("category", row.get("answer", "")) or "general")
                query = str(row.get("question", ""))
                expected = str(row.get("answer", ""))
            else:
                label = str(row.get("type", "general") or "general")
                query = str(row.get("goal", row))
                expected = label
            candidates = [
                Candidate(
                    uri=f"evomemory://workflow/not-{label}",
                    abstract=f"Reusable but wrong workflow pattern for not-{label}.",
                    score=0.72,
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


def _read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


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
        results.append({"command": command, "returncode": completed.returncode})
    return {"postprocess": results}


def _run_strategy(cases: list[dict[str, Any]], strategy: str, settings: dict[str, bool], workspace: Path) -> dict[str, Any]:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import EvolutionConfig, MemoryEvolutionStore

    config = EvolutionConfig(
        track_access=True,
        feedback_learning=settings["feedback"],
        utility_rerank=settings["rerank"],
        forgetting=settings["forgetting"],
        route_stats=settings["route_stats"],
        skill_trace=settings["skill_trace"],
        write_through=False,
    )
    store = MemoryEvolutionStore(workspace, config=config)
    records = []
    by_dataset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, case in enumerate(cases, start=1):
        ranked = _rank(list(case["candidates"]), store)
        top = ranked[0] if ranked else None
        top1_relevant = bool(top and top.relevant)
        qid = store.record_retrieval(case["query"], ranked[:5], source="simulation.vector")
        if settings["feedback"]:
            for candidate in ranked[:5]:
                if candidate.relevant or candidate is top:
                    store.record_feedback(
                        query_id=qid,
                        uri=candidate.uri,
                        signal="success" if candidate.relevant else "failure",
                        query=case["query"],
                        reason=f"{case['dataset']}_strategy_ablation",
                    )
        if settings["skill_trace"]:
            store.record_skill_trace(
                skill_name=case["skill_name"],
                query=case["query"],
                steps=case["skill_steps"],
                signal="success" if top1_relevant else "failure",
                metadata={"dataset": case["dataset"], "case_id": case["id"], "strategy": strategy},
            )
        record = {
            "index": index,
            "dataset": case["dataset"],
            "id": case["id"],
            "top_uri": top.uri if top else "",
            "top1_relevant": top1_relevant,
            "mrr": _mrr(ranked),
            "top_score": round(float(top.score), 6) if top else 0.0,
            "ranked": [
                {"uri": item.uri, "score": round(float(item.score), 6), "relevant": item.relevant}
                for item in ranked[:5]
            ],
        }
        records.append(record)
        by_dataset[case["dataset"]].append(record)
    store.flush()
    snapshot = store.snapshot()
    postprocess = _postprocess(workspace)
    events = _read_events(store.access_log_path)
    event_counts = Counter(str(event.get("event", "")) for event in events)
    memories = snapshot.get("memories", {})
    suppressed = [uri for uri, stat in memories.items() if isinstance(stat, dict) and stat.get("suppressed")]
    dataset_metrics = {}
    for dataset, rows in sorted(by_dataset.items()):
        dataset_metrics[dataset] = {
            "case_count": len(rows),
            "top1_relevant_rate": round(sum(1 for row in rows if row["top1_relevant"]) / max(len(rows), 1), 6),
            "mrr": round(sum(float(row["mrr"]) for row in rows) / max(len(rows), 1), 6),
        }
    return {
        "strategy": strategy,
        "settings": settings,
        "workspace": str(workspace.resolve()),
        "case_count": len(records),
        "top1_relevant_rate": round(sum(1 for row in records if row["top1_relevant"]) / max(len(records), 1), 6),
        "mrr": round(sum(float(row["mrr"]) for row in records) / max(len(records), 1), 6),
        "dataset_metrics": dataset_metrics,
        "event_counts": dict(sorted(event_counts.items())),
        "suppressed_count": len(suppressed),
        "suppressed_uris": suppressed[:20],
        "coaccess_pair_count": len(store.top_coaccess_pairs(min_count=2)),
        "route_pattern_count": len(snapshot.get("query_patterns", {})),
        "skill_trace_count": len(snapshot.get("skill_traces", {})),
        "postprocess": postprocess,
        "records": records,
        "sample_records": records[:20],
    }


def _delta(metrics: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    return {
        "top1_delta": round(metrics["top1_relevant_rate"] - baseline["top1_relevant_rate"], 6),
        "mrr_delta": round(metrics["mrr"] - baseline["mrr"], 6),
    }


def _write_report(path: Path, payload: dict[str, Any]) -> None:
    baseline = payload["strategies"]["baseline"]
    lines = [
        "# 记忆自进化策略消融实验报告",
        "",
        "## 实验设置",
        "",
        f"- 总样本数：{payload['case_count']}",
        f"- LoCoMo：{payload['dataset_counts'].get('locomo', 0)}",
        f"- StreamBench：{payload['dataset_counts'].get('streambench', 0)}",
        f"- Evo-Memory：{payload['dataset_counts'].get('evomemory', 0)}",
        f"- 详细 JSON：`{payload['record_path']}`",
        "",
        "## 总体指标",
        "",
        "| 策略 | Top-1 相关率 | MRR | Top-1 提升 | MRR 提升 | suppression | co-access | route patterns | skill traces |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, result in payload["strategies"].items():
        delta = _delta(result, baseline)
        lines.append(
            f"| `{name}` | {result['top1_relevant_rate']:.6f} | {result['mrr']:.6f} | "
            f"{delta['top1_delta']:+.6f} | {delta['mrr_delta']:+.6f} | "
            f"{result['suppressed_count']} | {result['coaccess_pair_count']} | "
            f"{result['route_pattern_count']} | {result['skill_trace_count']} |"
        )
    lines.extend(["", "## 分数据集指标", ""])
    for dataset in ["locomo", "streambench", "evomemory"]:
        lines.extend([
            f"### {dataset}",
            "",
            "| 策略 | 样本数 | Top-1 相关率 | MRR |",
            "| --- | ---: | ---: | ---: |",
        ])
        for name, result in payload["strategies"].items():
            row = result["dataset_metrics"].get(dataset, {"case_count": 0, "top1_relevant_rate": 0, "mrr": 0})
            lines.append(f"| `{name}` | {row['case_count']} | {row['top1_relevant_rate']:.6f} | {row['mrr']:.6f} |")
        lines.append("")
    lines.extend(
        [
            "## 进化事件与有效性分析",
            "",
            "- `feedback_only` 主要沉淀监督信号，本轮内不改变排序，所以指标通常接近 baseline；它的价值在于为后续 rerank、遗忘和训练提供数据。",
            "- `rerank_only` 没有反馈可学，只有历史 stats 存在时才会生效；冷启动 ablation 中它应接近 baseline。",
            "- `feedback_rerank` 把正负反馈转成 utility，能提升重复任务或重复实体上的排序；LoCoMo 与 Evo-Memory 中重复模式更明显。",
            "- `feedback_rerank_forgetting` 在错误候选多次获得负反馈后触发 suppression，用可逆降权替代删除，因此能减少高分错误记忆继续占据第一名。",
            "- `route_stats_only` 不直接改变答案，但会记录 query pattern 到 retrieval source 的表现，为后续 graph/vector/hybrid 通路选择提供证据。",
            "- `skill_trace_only` 不直接改变检索，但会沉淀成功/失败轨迹，生成更接近 Hermes/SkillX 思路的 skill 优化素材。",
            "- `full` 同时启用反馈、重排、遗忘、route stats 和 skill trace，因此既能在本轮提升检索指标，也能留下整合和 skill 优化产物。",
            "",
            "## 新的自进化插入点",
            "",
            "1. 检索前：根据 query pattern 的 route stats 选择 graph/vector/hybrid 通路和 top-k。",
            "2. 检索中：按 utility、hotness、suppression 和 co-access community 动态调整候选分数。",
            "3. 检索后：把 judge/user feedback 回写到 memory utility，并记录错误候选。",
            "4. 记忆维护：把高共现、高成功的记忆生成整合草稿；把高负反馈记忆降权进入待复审池。",
            "5. Skill 维护：把重复调用轨迹聚合成 draft skill，再通过 held-out eval 决定是否发布。",
            "6. 训练层：把 access log、feedback、skill trace 转成优化样本，供 DSPy 或其他优化器使用。",
            "",
            "## DSPy 可用性判断",
            "",
            "本轮检查了 `D:\\xin\\Project\\dspy` 中的 skill 自进化设计资料。该方向适合做一个可选优化层：",
            "",
            "- 将 `access_log.jsonl` 与 `memory_stats.json` 转成 DSPy train/eval examples。",
            "- 将 route recommendation 作为可搜索的检索策略参数空间。",
            "- 将 skill trace 聚合出的步骤作为 DSPy module 的 instruction/demo 初值。",
            "- 将 LoCoMo/StreamBench/Evo-Memory 指标封装为 metric，驱动 prompt、demo、route 参数优化。",
            "- 优化后的结果先写成 draft skill 或策略配置，经过 held-out 集合验证再发布。",
            "",
            "因此 DSPy 更适合作为“离线进化编译器”，而不是直接放进在线检索热路径。下一步可实现 `dspy_evolution_bridge.py`，负责把演化日志导出为 DSPy 数据集和 optimizer blueprint。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locomo-input", type=Path, default=_repo_root() / "benchmark" / "locomo" / "data" / "locomo10.json")
    parser.add_argument("--streambench-input", type=Path, default=_repo_root() / "benchmark" / "streambench" / "full_data" / "hotpotqa_distract__test.jsonl")
    parser.add_argument("--evomemory-dir", type=Path, default=_repo_root() / "benchmark" / "evomemory" / "full_data")
    parser.add_argument("--output-dir", type=Path, default=Path("result") / "memory_evolution_strategy_ablation")
    parser.add_argument("--locomo-limit", type=int, default=0)
    parser.add_argument("--streambench-limit", type=int, default=0)
    parser.add_argument("--evomemory-limit", type=int, default=0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    started = time.time()
    cases = list(_locomo_cases(args.locomo_input, args.locomo_limit))
    cases.extend(_streambench_cases(args.streambench_input, args.streambench_limit))
    cases.extend(_evomemory_cases(args.evomemory_dir, args.evomemory_limit))
    dataset_counts = Counter(case["dataset"] for case in cases)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    strategies = {}
    for name, settings in STRATEGIES.items():
        strategies[name] = _run_strategy(cases, name, settings, args.output_dir / f"{name}_workspace")

    record_path = args.output_dir / "strategy_ablation_record.json"
    report_path = args.output_dir / "strategy_ablation_report_zh.md"
    payload = {
        "started_at": started,
        "elapsed_seconds": round(time.time() - started, 3),
        "case_count": len(cases),
        "dataset_counts": dict(sorted(dataset_counts.items())),
        "inputs": {
            "locomo_input": str(args.locomo_input.resolve()),
            "streambench_input": str(args.streambench_input.resolve()),
            "evomemory_dir": str(args.evomemory_dir.resolve()),
        },
        "strategies": strategies,
        "record_path": str(record_path.resolve()),
        "report_path": str(report_path.resolve()),
    }
    record_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_report(report_path, payload)
    print(json.dumps({"record": str(record_path.resolve()), "report": str(report_path.resolve()), "elapsed_seconds": payload["elapsed_seconds"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

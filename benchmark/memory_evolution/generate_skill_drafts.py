# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Promote repeated successful memory workflows into draft Codex skills."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "about",
    "between",
    "for",
    "from",
    "how",
    "is",
    "me",
    "of",
    "please",
    "tell",
    "the",
    "to",
    "what",
    "who",
    "with",
    "关系",
    "什么",
    "是谁",
    "哪些",
    "一下",
    "请",
}

POSITIVE_SIGNALS = {"positive", "correct", "judge_correct", "success"}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_workspace() -> Path:
    configured = os.environ.get("OPENVIKING_EVOLUTION_WORKSPACE")
    if configured:
        return Path(configured)
    return Path.cwd()


def _safe_slug(value: str, fallback: str = "memory-workflow") -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip().lower()).strip("-")
    return text[:64] or fallback


def _tokens(query: str) -> list[str]:
    raw = re.findall(r"[\w\u4e00-\u9fff]+", query.lower())
    return [token for token in raw if token not in STOPWORDS and len(token) > 1]


def _pattern(query: str) -> str:
    tokens = _tokens(query)
    if not tokens:
        return "memory-qa"
    return "-".join(tokens[:5])


def _read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _skill_content(name: str, group: dict[str, Any]) -> str:
    examples = "\n".join(f"- {query}" for query, _ in group["queries"].most_common(5))
    uris = "\n".join(f"- `{uri}`" for uri, _ in group["uris"].most_common(10)) or "- No supporting URI recorded."
    trace_steps = "\n".join(
        f"{index}. {step}"
        for index, (step, _) in enumerate(group.get("steps", Counter()).most_common(8), start=1)
    )
    if not trace_steps:
        trace_steps = (
            "1. Search OpenViking memory for the user's exact query and the most specific entities in it.\n"
            "2. Prefer memories that have high feedback utility, repeated successful access, or appear in the supporting URI list below.\n"
            "3. For relationship or timeline questions, check at least two supporting memories when available before answering.\n"
            "4. Answer with the concrete facts found in memory. If memory evidence is thin or conflicting, say what is uncertain.\n"
            "5. After the answer is judged or corrected, record feedback for the memories that helped or misled the response."
        )
    return f"""# {name}

Use this skill when the user asks a repeated memory question matching these examples:

{examples}

## Workflow

{trace_steps}

## Supporting Memory URIs

{uris}

## Promotion Notes

- query_count: {group["query_count"]}
- success_count: {group["success_count"]}
- trace_success_count: {group.get("trace_success_count", 0)}
- generated_from: `evolution/access_log.jsonl`, `evolution/skill_traces.json`
- status: draft, not installed
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--min-query-count", type=int, default=3)
    parser.add_argument("--min-success-count", type=int, default=2)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--summary-json", type=Path, default=None)
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    store = MemoryEvolutionStore(args.workspace)
    events = _read_events(store.access_log_path)

    query_by_id: dict[str, str] = {}
    uris_by_id: dict[str, list[str]] = defaultdict(list)
    groups: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "query_count": 0,
            "success_count": 0,
            "trace_success_count": 0,
            "queries": Counter(),
            "uris": Counter(),
            "steps": Counter(),
        }
    )

    for event in events:
        if event.get("event") != "retrieval":
            continue
        query = str(event.get("query", "") or "")
        if not query:
            continue
        query_id = str(event.get("query_id", "") or "")
        if query_id:
            query_by_id[query_id] = query
        contexts = event.get("contexts", [])
        if isinstance(contexts, list):
            uris_by_id[query_id].extend(
                str(ctx.get("uri", "") or "") for ctx in contexts if isinstance(ctx, dict) and ctx.get("uri")
            )
        key = _pattern(query)
        groups[key]["query_count"] += 1
        groups[key]["queries"][query] += 1
        for uri in uris_by_id[query_id]:
            groups[key]["uris"][uri] += 1

    for event in events:
        if event.get("event") != "feedback":
            continue
        if str(event.get("signal", "")).strip().lower() not in POSITIVE_SIGNALS:
            continue
        query = str(event.get("query", "") or "") or query_by_id.get(str(event.get("query_id", "") or ""), "")
        if not query:
            continue
        key = _pattern(query)
        groups[key]["success_count"] += 1
        uri = str(event.get("uri", "") or "")
        if uri:
            groups[key]["uris"][uri] += 2

    skill_traces = store.snapshot().get("skill_traces", {})
    if isinstance(skill_traces, dict):
        for skill_name, trace in skill_traces.items():
            if not isinstance(trace, dict):
                continue
            success_count = int(trace.get("success_count", 0) or 0)
            call_count = int(trace.get("call_count", 0) or 0)
            if success_count <= 0:
                continue
            last_query = str(trace.get("last_query", "") or skill_name)
            key = _pattern(last_query)
            groups[key]["query_count"] += call_count
            groups[key]["success_count"] += success_count
            groups[key]["trace_success_count"] += success_count
            groups[key]["queries"][last_query] += call_count or 1
            step_counts = trace.get("step_counts", {})
            if isinstance(step_counts, dict):
                for step, count in step_counts.items():
                    groups[key]["steps"][str(step)] += int(count or 0)

    candidates = [
        (key, group)
        for key, group in groups.items()
        if group["query_count"] >= args.min_query_count and group["success_count"] >= args.min_success_count
    ]
    candidates.sort(key=lambda item: (-item[1]["success_count"], -item[1]["query_count"], item[0]))

    drafts = []
    for key, group in candidates[: args.limit]:
        name = f"memory-{_safe_slug(key)}"
        target_dir = store.drafts_path / "skills" / name
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / "SKILL.md"
        path.write_text(_skill_content(name, group), encoding="utf-8")
        drafts.append(
            {
                "name": name,
                "path": str(path.resolve()),
                "query_count": group["query_count"],
                "success_count": group["success_count"],
            }
        )

    summary = {
        "workspace": str(Path(args.workspace).resolve()),
        "min_query_count": args.min_query_count,
        "min_success_count": args.min_success_count,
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

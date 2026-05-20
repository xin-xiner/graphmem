# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Run small StreamBench samples through OpenViking and save evolution traces."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_workspace() -> Path:
    return Path(os.environ.get("OPENVIKING_EVOLUTION_WORKSPACE", Path.cwd()))


def _load_ovcli_config() -> dict[str, Any]:
    path = Path.home() / ".openviking" / "ovcli.conf"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _chat(message: str, *, user: str, timeout: int) -> dict[str, Any]:
    config = _load_ovcli_config()
    endpoint = str(config.get("url", "http://localhost:1933")).rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "X-API-Key": config.get("api_key", "ov-test-key-12345"),
        "X-OpenViking-Account": config.get("account", "default"),
        "X-OpenViking-User": user,
    }
    response = requests.post(
        f"{endpoint}/bot/v1/chat",
        json={"message": message, "stream": False, "user_id": user},
        headers=headers,
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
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


def _load_samples(path: Path, limit: int) -> list[dict[str, Any]]:
    samples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        samples.append(json.loads(line))
        if len(samples) >= limit:
            break
    return samples


def _context_text(sample: dict[str, Any], max_chars: int) -> str:
    context = sample.get("context", {})
    titles = context.get("title", []) if isinstance(context, dict) else []
    sentences = context.get("sentences", []) if isinstance(context, dict) else []
    blocks = []
    for title, sent_list in zip(titles, sentences):
        if isinstance(sent_list, list):
            blocks.append(f"{title}: {' '.join(str(s) for s in sent_list)}")
    return "\n".join(blocks)[:max_chars]


def _prompt(sample: dict[str, Any], include_context: bool, max_context_chars: int) -> str:
    parts = ["Answer the question as briefly as possible."]
    if include_context:
        parts.append("Context:\n" + _context_text(sample, max_context_chars))
    parts.append("Question: " + str(sample.get("question", "")))
    return "\n\n".join(parts)


def _supporting_uris(events: list[dict[str, Any]]) -> list[str]:
    uris: list[str] = []
    for event in events:
        if event.get("event") != "retrieval":
            continue
        contexts = event.get("contexts", [])
        if not isinstance(contexts, list):
            continue
        for ctx in contexts:
            if isinstance(ctx, dict) and ctx.get("uri"):
                uris.append(str(ctx["uri"]))
    return sorted(set(uris))


def _is_correct(answer: str, expected: str) -> bool:
    return expected.strip().lower() in answer.strip().lower()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(__file__).with_name("data") / "hotpotqa_distract_test_sample.jsonl")
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--output-dir", type=Path, default=Path("result") / "streambench_evolution")
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--user", default="streambench-evolution")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--dry-run", action="store_true", help="Do not call the bot; save prompts and expected answers only.")
    parser.add_argument("--include-context", action="store_true", help="Include dataset context in the bot prompt.")
    parser.add_argument("--max-context-chars", type=int, default=6000)
    return parser.parse_args()


def main() -> int:
    sys.path.insert(0, str(_repo_root()))
    from openviking.retrieve.memory_evolution import MemoryEvolutionStore

    args = parse_args()
    store = MemoryEvolutionStore(args.workspace)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    samples = _load_samples(args.input, args.limit)
    before_events = _read_jsonl(store.access_log_path)
    results = []

    for index, sample in enumerate(samples, start=1):
        events_before_count = len(_read_jsonl(store.access_log_path))
        prompt = _prompt(sample, args.include_context, args.max_context_chars)
        started_at = time.time()
        error = ""
        if args.dry_run:
            body = {"message": "", "usage": {}, "dry_run": True}
            answer = ""
            correct = None
        else:
            try:
                body = _chat(prompt, user=args.user, timeout=args.timeout)
                answer = str(body.get("message", ""))
                correct = _is_correct(answer, str(sample.get("answer", "")))
            except Exception as exc:
                body = {}
                answer = ""
                correct = False
                error = repr(exc)

        new_events = _read_jsonl(store.access_log_path)[events_before_count:]
        uris = _supporting_uris(new_events)
        signal = "judge_correct" if correct else "judge_wrong"
        if correct is not None:
            for uri in uris:
                store.record_feedback(uri=uri, signal=signal, query=str(sample.get("question", "")), reason="streambench_smoke")

        record = {
            "index": index,
            "id": sample.get("id"),
            "question": sample.get("question"),
            "expected_answer": sample.get("answer"),
            "prompt": prompt,
            "answer": answer,
            "correct": correct,
            "elapsed_seconds": round(time.time() - started_at, 3),
            "error": error,
            "usage": body.get("usage", {}) if isinstance(body, dict) else {},
            "retrieval_events": new_events,
            "feedback_uris": uris,
        }
        (args.output_dir / f"sample_{index:03d}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        results.append(record)

    summary = {
        "dataset": "StreamBench/hotpotqa_distract",
        "input": str(args.input.resolve()),
        "workspace": str(args.workspace.resolve()),
        "output_dir": str(args.output_dir.resolve()),
        "limit": args.limit,
        "dry_run": args.dry_run,
        "new_event_count_before_feedback": len(_read_jsonl(store.access_log_path)) - len(before_events),
        "results": [
            {
                "index": row["index"],
                "id": row["id"],
                "correct": row["correct"],
                "feedback_uri_count": len(row["feedback_uris"]),
                "error": row["error"],
            }
            for row in results
        ],
        "evolution_snapshot": store.snapshot(),
    }
    (args.output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

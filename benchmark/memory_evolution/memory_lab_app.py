# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Small local UI for testing memory evolution and Dream mode."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Mapping
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _safe_name(value: str) -> str:
    kept = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in value.strip())
    return kept.strip("-")[:80] or "item"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _read_jsonl(path: Path, limit: int = 200) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows[-limit:]


def _write_jsonl(path: Path, row: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


class MessageIn(BaseModel):
    speaker: str = Field(default="user", max_length=40)
    text: str = Field(min_length=1, max_length=8000)
    tags: str = Field(default="", max_length=500)


class DreamIn(BaseModel):
    mode: str = Field(default="all", pattern="^(all|memory|skills|todos)$")
    limit_events: int = Field(default=200, ge=0, le=5000)
    max_clusters: int = Field(default=20, ge=1, le=200)


class SeedIn(BaseModel):
    count: int = Field(default=1, ge=1, le=20)


class DatasetIn(BaseModel):
    dataset: Literal["locomo", "streambench", "evomemory"] = "locomo"
    limit: int = Field(default=5, ge=1, le=200)


class QueryIn(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=50)
    dataset_filter: str | None = Field(default=None, max_length=80)


class WorkspaceIn(BaseModel):
    workspace: str = Field(default="", min_length=1, max_length=260)


class MemoryLab:
    def __init__(self, workspace: Path):
        sys.path.insert(0, str(_repo_root()))
        from openviking.retrieve.memory_evolution import MemoryEvolutionStore

        self.workspace = workspace.expanduser().resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.store = MemoryEvolutionStore(self.workspace)
        self.messages_path = self.workspace / "messages.jsonl"
        self._import_tasks: dict[str, dict[str, Any]] = {}
        self._import_threads: dict[str, threading.Thread] = {}
        self._import_lock = threading.Lock()

    @staticmethod
    def _as_sorted_records(value: Any, *, sort_key: str = "access_count") -> list[dict[str, Any]]:
        if not isinstance(value, Mapping):
            return []
        items = []
        for key, row in value.items():
            if not isinstance(row, Mapping):
                continue
            item = dict(row)
            if "uri" not in item:
                item["uri"] = str(key)
            items.append(item)
        if not items:
            return []
        if sort_key in {"uri", "uri_desc"}:
            return sorted(items, key=lambda item: item.get("uri", ""))
        return sorted(items, key=lambda item: float(item.get(sort_key, 0) or 0), reverse=True)

    def _read_messages(self, *, limit: int = 0) -> list[dict[str, Any]]:
        read_limit = limit if limit > 0 else 200000
        return _read_jsonl(self.messages_path, read_limit)

    @staticmethod
    def _tokenize_text(value: str) -> set[str]:
        return {token for token in re.findall(r"[\w\u4e00-\u9fff]+", value.lower()) if token}

    @staticmethod
    def _read_patterns(raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, Mapping):
            return []
        patterns = raw.get("patterns", raw.get("query_patterns", {})) if isinstance(raw.get("patterns", None), Mapping) else raw
        if not isinstance(patterns, Mapping):
            return []
        return [
            {
                "pattern": str(pattern),
                "query_count": int(value.get("query_count", 0) or 0),
                "last_query": str(value.get("last_query", "") or ""),
                "source_counts": value.get("source_counts", {}),
            }
            for pattern, value in sorted(patterns.items(), key=lambda item: item[0])
            if isinstance(value, Mapping)
        ]

    @staticmethod
    def _normalize_text(value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    def _new_import_task(self, dataset: str, limit: int) -> tuple[str, dict[str, Any]]:
        task_id = uuid4().hex
        task: dict[str, Any] = {
            "task_id": task_id,
            "dataset": dataset,
            "status": "running",
            "limit": limit,
            "total": 0,
            "imported": 0,
            "skipped": 0,
            "created_count": 0,
            "last_item": "",
            "error": "",
            "updated_at": _utc_now(),
            "result": None,
        }
        with self._import_lock:
            self._import_tasks[task_id] = task
        return task_id, task

    def _update_import_task(self, task_id: str, **updates: Any) -> None:
        with self._import_lock:
            task = self._import_tasks.get(task_id)
            if not task:
                return
            task.update(updates)
            task["updated_at"] = _utc_now()

    def _finish_import_task(self, task_id: str, payload: Mapping[str, Any] | None = None) -> None:
        with self._import_lock:
            task = self._import_tasks.get(task_id)
            if not task:
                return
            task["status"] = "done"
            task["updated_at"] = _utc_now()
            if payload is not None:
                task["result"] = dict(payload)

    def _fail_import_task(self, task_id: str, error: str) -> None:
        with self._import_lock:
            task = self._import_tasks.get(task_id)
            if not task:
                return
            task["status"] = "failed"
            task["error"] = str(error)
            task["updated_at"] = _utc_now()

    def _import_progress(self, task_id: str, *, last_item: str = "") -> dict[str, Any]:
        with self._import_lock:
            task = self._import_tasks.get(task_id)
            if not task:
                return {}
            task["updated_at"] = _utc_now()
            if last_item:
                task["last_item"] = last_item
            return dict(task)

    def state(self) -> dict[str, Any]:
        latest_report = _read_json(self.store.root / "dream" / "latest_report.json", {})
        preset_root = self.workspace.parent
        presets = [
            preset_root / "memory_lab_workspace",
            preset_root / "memory_lab_workspace_locomo",
            preset_root / "memory_lab_workspace_streambench",
            preset_root / "memory_lab_workspace_evomemory",
        ]
        memory_stats = _read_json(self.store.stats_path, {"memories": {}})
        query_patterns = self._read_patterns(_read_json(self.store.query_stats_path, {}))
        return {
            "workspace": str(self.workspace),
            "messages": _read_jsonl(self.messages_path),
            "memory_stats": _read_json(self.store.stats_path, {"memories": {}}),
            "access_log": _read_jsonl(self.store.access_log_path),
            "query_stats": _read_json(self.store.query_stats_path, {}),
            "skill_traces": _read_json(self.store.skill_trace_path, {}),
            "todo_candidates": _read_jsonl(self.store.root / "dream" / "todo_candidates.jsonl"),
            "latest_dream": latest_report,
            "memory_stats_entries": self._as_sorted_records(memory_stats.get("memories", memory_stats)),
            "query_pattern_records": query_patterns,
            "raw_inputs": {
                "messages": _read_jsonl(self.messages_path),
                "todo_candidates": _read_jsonl(self.store.root / "dream" / "todo_candidates.jsonl"),
                "access_log": _read_jsonl(self.store.access_log_path),
                "memory_stats": self._as_sorted_records(memory_stats.get("memories", memory_stats)),
                "query_patterns": query_patterns,
            },
            "dream_files": self._dream_files(),
            "workspace_presets": sorted({str(path.resolve()) for path in presets}),
        }

    def add_message(self, payload: MessageIn) -> dict[str, Any]:
        return self._append_memory_item(
            text=payload.text,
            speaker=payload.speaker,
            tags=payload.tags,
            source="memory_lab_message",
            uri_prefix="memory-lab://message",
        )

    def seed_examples(self, count: int) -> dict[str, Any]:
        samples = [
            MessageIn(
                text="Alice and Bob are working on the billing migration. Need to verify the retry policy tomorrow.",
                tags="project,billing",
            ),
            MessageIn(
                text="The last retrieval picked an old distractor memory. Mark this as a failure case for relationship QA.",
                tags="failure,retrieval",
            ),
            MessageIn(
                text="When a user asks about people relationships, first find co-mentioned names, then verify evidence before answering.",
                tags="skill,relationship",
            ),
            MessageIn(
                text="The API key rotation is due next week and could block deployment if nobody checks the staging secret.",
                tags="risk,todo",
            ),
            MessageIn(
                text="For repeated StreamBench-style questions, avoid trusting the first context when supporting facts point elsewhere.",
                tags="experience,streambench",
            ),
        ]
        created = [self.add_message(samples[index % len(samples)]) for index in range(count)]
        return {"created": created}

    def import_dataset(self, payload: DatasetIn) -> dict[str, Any]:
        if payload.dataset == "locomo":
            return self._import_locomo(payload.limit)
        if payload.dataset == "streambench":
            return self._import_streambench(payload.limit)
        return self._import_evomemory(payload.limit)

    def import_dataset_async(self, payload: DatasetIn) -> dict[str, Any]:
        task_id, task = self._new_import_task(payload.dataset, payload.limit)

        def worker() -> None:
            try:
                if payload.dataset == "locomo":
                    result = self._import_locomo(payload.limit, task_id=task_id)
                elif payload.dataset == "streambench":
                    result = self._import_streambench(payload.limit, task_id=task_id)
                else:
                    result = self._import_evomemory(payload.limit, task_id=task_id)
                self._finish_import_task(task_id, payload=result)
            except Exception as exc:
                self._fail_import_task(task_id, str(exc))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self._import_threads[task_id] = thread
        return {
            "job_id": task_id,
            "dataset": payload.dataset,
            "status": task["status"],
            "total": task["total"],
        }

    def import_status(self, task_id: str) -> dict[str, Any]:
        status = self._import_progress(task_id)
        if not status:
            raise HTTPException(status_code=404, detail=f"import job not found: {task_id}")
        return status

    def _append_memory_item(
        self,
        *,
        text: str,
        speaker: str = "user",
        tags: str = "",
        source: str = "memory_lab_message",
        uri_prefix: str = "memory-lab://message",
        source_uri: str = "",
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        from openviking.retrieve.memory_dream import capture_todo_candidate

        normalized = text.strip()
        if not normalized:
            return {"message": None, "query_id": "", "todo_candidate": None}

        message_id = f"msg-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
        uri = source_uri.strip() or f"{uri_prefix}/{_safe_name(message_id)}"
        speaker = speaker.strip() or "user"
        tag_list = [item.strip() for item in tags.split(",") if item.strip()]
        message = {
            "id": message_id,
            "uri": uri,
            "created_at": _utc_now(),
            "speaker": speaker,
            "text": normalized[:8000],
            "tags": tag_list,
        }
        _write_jsonl(self.messages_path, message)
        query_id = self.store.record_retrieval(
            query=normalized,
            contexts=[
                {
                    "uri": uri,
                    "context_type": "message",
                    "score": 1.0,
                    "abstract": normalized[:1000],
                }
            ],
            source=source,
            prompt_included=True,
            metadata={"message_id": message_id, "tags": tag_list, **dict(metadata or {})},
        )
        todo = capture_todo_candidate(
            self.workspace,
            source_text=normalized,
            source_uri=uri,
            source=source,
            metadata={"message_id": message_id, "speaker": speaker, "tags": tag_list, **dict(metadata or {})},
        )
        return {"message": message, "query_id": query_id, "todo_candidate": todo}

    def query_memory(self, payload: QueryIn) -> dict[str, Any]:
        query = self._normalize_text(payload.query)
        top_k = max(1, payload.top_k)
        dataset_filter = self._normalize_text(payload.dataset_filter or "")
        messages = self._read_messages()
        if not messages:
            query_id = self.store.record_retrieval(
                query=query,
                contexts=[],
                source="memory_lab_query",
                prompt_included=True,
                metadata={"top_k": top_k, "dataset_filter": dataset_filter, "results": 0},
            )
            return {"query_id": query_id, "query": query, "count": 0, "results": []}

        query_tokens = self._tokenize_text(query)
        scored: list[dict[str, Any]] = []
        lowered_query = query.lower()
        for row in messages:
            if not isinstance(row, Mapping):
                continue
            uri = str(row.get("uri", "")).strip()
            if not uri:
                continue
            text = self._normalize_text(row.get("text"))
            if not text:
                continue
            speaker = self._normalize_text(row.get("speaker", ""))
            tags = row.get("tags", [])
            if dataset_filter:
                dataset_lower = dataset_filter.lower()
                tag_text = " ".join([str(item) for item in (tags if isinstance(tags, list) else [])]).lower()
                if dataset_lower not in uri.lower() and dataset_lower not in tag_text.lower():
                    continue
            text_tokens = self._tokenize_text(text)
            overlap = len(query_tokens & text_tokens)
            has_substring = 1.0 if lowered_query and lowered_query in text.lower() else 0.0
            score = float(overlap) + has_substring
            if score <= 0:
                continue
            scored.append(
                {
                    "uri": uri,
                    "speaker": speaker,
                    "text": text,
                    "created_at": self._normalize_text(row.get("created_at")),
                    "tags": tags,
                    "score": score,
                    "hit_count": overlap,
                    "has_substring": has_substring > 0,
                }
            )

        scored.sort(key=lambda row: (float(row.get("score", 0.0)), row.get("created_at", "")), reverse=True)
        top_rows = scored[:top_k]
        contexts = [
            {
                "uri": row["uri"],
                "context_type": "message",
                "score": float(row["score"]),
                "abstract": row["text"][:1000],
            }
            for row in top_rows
        ]
        query_id = self.store.record_retrieval(
            query=query,
            contexts=contexts,
            source="memory_lab_query",
            prompt_included=True,
            metadata={"top_k": top_k, "dataset_filter": dataset_filter, "results": len(top_rows)},
        )
        return {
            "query_id": query_id,
            "query": query,
            "count": len(scored),
            "return_count": len(top_rows),
            "results": [
                {
                    "uri": row["uri"],
                    "speaker": row["speaker"],
                    "score": row["score"],
                    "hit_count": row["hit_count"],
                    "has_substring": row["has_substring"],
                    "created_at": row["created_at"],
                    "text": row["text"],
                    "tags": row["tags"],
                }
                for row in top_rows
            ],
        }

    def _import_locomo(self, limit: int, *, task_id: str | None = None) -> dict[str, Any]:
        source_path = _repo_root() / "benchmark" / "locomo" / "data" / "locomo10.json"
        if not source_path.exists():
            raise HTTPException(status_code=404, detail=f"locomo file missing: {source_path}")
        try:
            rows = json.loads(source_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=500, detail=f"failed to parse locomo json: {exc}") from exc
        if not isinstance(rows, list):
            raise HTTPException(status_code=400, detail="invalid locomo format")

        created: list[dict[str, Any]] = []
        imported = 0
        skipped = 0
        if task_id:
            self._update_import_task(task_id, status="running", total=limit)
        if limit <= 0:
            if task_id:
                self._update_import_task(task_id, status="running", imported=0, skipped=0, created_count=0)
            return {"dataset": "locomo", "requested": limit, "imported": 0, "skipped": 0, "created": []}
        for row in rows:
            if imported >= limit:
                break
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            sample_id = str(row.get("sample_id", row.get("id", "unknown")))
            conversation = row.get("conversation")
            if not isinstance(conversation, Mapping):
                skipped += 1
                continue
            for session_key in conversation.keys():
                if not str(session_key).startswith("session_") or str(session_key).endswith("_date_time"):
                    continue
                turns = conversation.get(session_key)
                if not isinstance(turns, list) or not turns:
                    continue
                for turn_index, turn in enumerate(turns, start=1):
                    if not isinstance(turn, Mapping):
                        continue
                    text = self._normalize_text(turn.get("text"))
                    if not text:
                        continue
                    speaker = self._normalize_text(turn.get("speaker") or "dataset-importer")
                    dia_id = self._normalize_text(turn.get("dia_id"))
                    normalized_session = str(session_key)
                    turn_ref = dia_id or f"{normalized_session}:{turn_index}"
                    tag_items = [
                        "locomo",
                        f"sample:{sample_id}",
                        f"{normalized_session}:{turn_index}",
                    ]
                    if dia_id:
                        tag_items.append(f"dia_id:{dia_id}")
                    created.append(
                        self._append_memory_item(
                            text=text,
                            speaker=speaker or "dataset-importer",
                            tags=",".join(tag_items),
                            source="memory_lab_dataset_locomo",
                            uri_prefix=f"memory-lab://locomo/{_safe_name(sample_id)}/{normalized_session}",
                            source_uri=f"memory-lab://locomo/{_safe_name(sample_id)}/{normalized_session}/{_safe_name(turn_ref)}",
                            metadata={
                                "dataset": "locomo",
                                "sample_id": sample_id,
                                "session": normalized_session,
                                "turn": turn_index,
                                "dia_id": dia_id,
                            },
                        )
                    )
                    imported += 1
                    if task_id:
                        self._update_import_task(
                            task_id,
                            imported=imported,
                            skipped=skipped,
                            created_count=len(created),
                            last_item=f"{sample_id}:{normalized_session}:{turn_index}",
                        )
                    if imported >= limit:
                        break
                if imported >= limit:
                    break
        if task_id:
            self._update_import_task(task_id, status="running", imported=imported, skipped=skipped, created_count=len(created))
        return {
            "dataset": "locomo",
            "requested": limit,
            "imported": imported,
            "skipped": skipped,
            "created": created,
        }

    def _import_streambench(self, limit: int, *, task_id: str | None = None) -> dict[str, Any]:
        source_path = _repo_root() / "benchmark" / "streambench" / "data" / "hotpotqa_distract_test_sample.jsonl"
        if not source_path.exists():
            raise HTTPException(status_code=404, detail=f"streambench file missing: {source_path}")

        created: list[dict[str, Any]] = []
        imported = 0
        skipped = 0
        if task_id:
            self._update_import_task(task_id, status="running", total=limit)
        for line in source_path.read_text(encoding="utf-8").splitlines():
            if imported >= limit:
                break
            if not line.strip():
                skipped += 1
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            question = self._normalize_text(row.get("question"))
            if not question:
                skipped += 1
                continue
            sample_id = str(row.get("id", "sample"))
            context = row.get("context", {})
            title = ""
            if isinstance(context, Mapping):
                titles = context.get("title", [])
                if isinstance(titles, list) and titles:
                    first = str(titles[0]) if titles else ""
                    title = first
            text = question
            if title:
                text = f"{text} | title: {title}"
            context_type = row.get("type", "")
            if context_type:
                text = f"{text} | type: {context_type}"
            created.append(
                self._append_memory_item(
                    text=text,
                    speaker="dataset-importer",
                    tags=f"streambench,id:{_safe_name(sample_id)}",
                    source="memory_lab_dataset_streambench",
                    uri_prefix=f"memory-lab://streambench/{_safe_name(sample_id)}",
                    metadata={"dataset": "streambench", "sample_id": sample_id},
                )
            )
            imported += 1
            if task_id:
                self._update_import_task(
                    task_id,
                    imported=imported,
                    skipped=skipped,
                    created_count=len(created),
                    last_item=sample_id,
                )
        if task_id:
            self._update_import_task(task_id, status="running", imported=imported, skipped=skipped, created_count=len(created))
        return {"dataset": "streambench", "requested": limit, "imported": imported, "skipped": skipped, "created": created}

    def _import_evomemory(self, limit: int, *, task_id: str | None = None) -> dict[str, Any]:
        source_dir = _repo_root() / "benchmark" / "evomemory" / "data"
        if not source_dir.exists():
            raise HTTPException(status_code=404, detail=f"evomemory dir missing: {source_dir}")
        data_files = sorted(source_dir.glob("*.json"))
        if not data_files:
            raise HTTPException(status_code=404, detail=f"evomemory json missing under {source_dir}")

        created: list[dict[str, Any]] = []
        imported = 0
        skipped = 0
        if task_id:
            self._update_import_task(task_id, status="running", total=limit)
        for data_path in data_files:
            if imported >= limit:
                break
            try:
                rows = json.loads(data_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(rows, list):
                skipped += 1
                continue
            for index, row in enumerate(rows, start=1):
                if imported >= limit:
                    break
                if not isinstance(row, Mapping):
                    skipped += 1
                    continue
                question = self._normalize_text(row.get("question", "") or row.get("goal", ""))
                if not question:
                    skipped += 1
                    continue
                answer = self._normalize_text(row.get("answer"))
                category = self._normalize_text(row.get("category", "") or row.get("type", ""))
                text = question
                if answer:
                    text = f"{text} | label: {answer}"
                if category:
                    text = f"{text} | category: {category}"
                created.append(
                    self._append_memory_item(
                        text=text,
                        speaker="dataset-importer",
                        tags=f"evomemory,{data_path.stem},idx:{index}",
                        source="memory_lab_dataset_evomemory",
                        uri_prefix=f"memory-lab://evomemory/{_safe_name(data_path.stem)}/{index}",
                        metadata={"dataset": "evomemory", "file": data_path.name, "row": index},
                    )
                )
                imported += 1
                if task_id:
                    self._update_import_task(
                        task_id,
                        imported=imported,
                        skipped=skipped,
                        created_count=len(created),
                        last_item=f"{data_path.name}:{index}",
                    )
        if task_id:
            self._update_import_task(task_id, status="running", imported=imported, skipped=skipped, created_count=len(created))
        return {"dataset": "evomemory", "requested": limit, "imported": imported, "skipped": skipped, "created": created}

    def run_dream(self, payload: DreamIn) -> dict[str, Any]:
        from openviking.retrieve.memory_dream import DreamConfig, DreamEngine

        config = DreamConfig.from_env()
        config.max_clusters = payload.max_clusters
        config.memory_cleaning = payload.mode in {"all", "memory"}
        config.memory_consolidation = payload.mode in {"all", "memory"}
        config.experience_abstraction = payload.mode in {"all", "memory"}
        config.skill_evolution = payload.mode in {"all", "skills"}
        config.todo_discovery = payload.mode in {"all", "todos"}
        config.risk_prediction = payload.mode == "all"
        config.proactive_suggestions = payload.mode == "all"
        report = DreamEngine(self.workspace, config=config).run(limit_events=payload.limit_events)
        return {
            "mode": payload.mode,
            "summary": report.get("summary", {}),
            "report": str((self.store.root / "dream" / "latest_report.json").resolve()),
            "run_id": report.get("run_id"),
            "proposals": report.get("proposals", {}),
            "proactive_suggestions": report.get("proactive_suggestions", []),
        }

    def _dream_files(self) -> dict[str, str]:
        root = self.store.root / "dream"
        names = [
            "latest_report.json",
            "memory_cleaning.json",
            "memory_consolidation.json",
            "experience_cards.json",
            "skill_proposals.json",
            "todo_cards.json",
            "risk_cards.json",
            "proactive_suggestions.json",
            "apply_plan.json",
        ]
        return {name: str((root / name).resolve()) for name in names if (root / name).exists()}


def create_app(workspace: Path | None = None) -> FastAPI:
    lab = MemoryLab(workspace or _default_workspace())
    app = FastAPI(title="OpenViking Memory Lab")

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return HTML

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return lab.state()

    @app.post("/api/messages")
    def add_message(payload: MessageIn) -> dict[str, Any]:
        return lab.add_message(payload)

    @app.post("/api/seed")
    def seed(payload: SeedIn) -> dict[str, Any]:
        return lab.seed_examples(payload.count)

    @app.post("/api/import_dataset")
    def import_dataset(payload: DatasetIn) -> dict[str, Any]:
        return lab.import_dataset_async(payload)

    @app.get("/api/import_progress/{job_id}")
    def import_progress(job_id: str) -> dict[str, Any]:
        return lab.import_status(job_id)

    @app.post("/api/query_memory")
    def query_memory(payload: QueryIn) -> dict[str, Any]:
        return lab.query_memory(payload)

    @app.post("/api/ask_memory")
    def ask_memory(payload: QueryIn) -> dict[str, Any]:
        return lab.query_memory(payload)

    @app.post("/api/switch_workspace")
    def switch_workspace(payload: WorkspaceIn) -> dict[str, Any]:
        nonlocal lab
        target = Path(payload.workspace).expanduser()
        if not target.is_absolute():
            target = _repo_root() / target
        lab = MemoryLab(target.resolve())
        return lab.state()

    @app.post("/api/dream")
    def dream(payload: DreamIn) -> dict[str, Any]:
        return lab.run_dream(payload)

    return app


def _default_workspace() -> Path:
    configured = os.environ.get("OPENVIKING_MEMORY_LAB_WORKSPACE")
    if configured:
        return Path(configured)
    return _repo_root() / "result" / "memory_lab_workspace"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=_default_workspace())
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser.parse_args()


def main() -> int:
    import uvicorn

    args = parse_args()
    uvicorn.run(create_app(args.workspace), host=args.host, port=args.port, log_level="info")
    return 0


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>OpenViking Memory Lab</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f6f7f9;
      --panel: #ffffff;
      --ink: #16202a;
      --muted: #647181;
      --line: #d9dee5;
      --accent: #176b87;
      --accent-strong: #0d536a;
      --warn: #a05616;
      --good: #23704a;
      --shadow: 0 1px 2px rgba(22, 32, 42, 0.08);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: Inter, "Segoe UI", Arial, sans-serif;
      font-size: 14px;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 16px 24px;
      border-bottom: 1px solid var(--line);
      background: #fff;
      position: sticky;
      top: 0;
      z-index: 2;
    }
    h1 { margin: 0; font-size: 18px; font-weight: 650; }
    main {
      display: grid;
      grid-template-columns: minmax(320px, 420px) minmax(0, 1fr);
      gap: 16px;
      padding: 16px;
      min-height: calc(100vh - 64px);
    }
    section { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; box-shadow: var(--shadow); min-width: 0; }
    .left, .right { display: flex; flex-direction: column; gap: 16px; min-width: 0; }
    .section-head {
      padding: 12px 14px;
      border-bottom: 1px solid var(--line);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    h2 { margin: 0; font-size: 14px; font-weight: 650; }
    .body { padding: 14px; }
    label { display: block; color: var(--muted); font-size: 12px; margin-bottom: 6px; }
    input, textarea, select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 6px;
      padding: 9px 10px;
      font: inherit;
      color: var(--ink);
      background: #fff;
    }
    textarea { min-height: 132px; resize: vertical; line-height: 1.45; }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
    .controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    button {
      border: 1px solid var(--accent);
      background: var(--accent);
      color: #fff;
      border-radius: 6px;
      padding: 8px 11px;
      font: inherit;
      font-weight: 600;
      cursor: pointer;
      min-height: 36px;
    }
    button.secondary { color: var(--accent-strong); background: #eef7fa; }
    button.ghost { color: var(--ink); background: #fff; border-color: var(--line); }
    button:disabled { opacity: .55; cursor: not-allowed; }
    .status {
      color: var(--muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 50vw;
    }
    .metrics {
      display: grid;
      grid-template-columns: repeat(4, minmax(120px, 1fr));
      gap: 10px;
    }
    .metric {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px;
      background: #fbfcfd;
      color: var(--ink);
    }
    .metric button.metric-btn {
      all: unset;
      cursor: pointer;
      display: block;
      width: 100%;
      color: var(--ink);
    }
    .metric-btn.active-overview {
      border-color: #8ed1ff;
      background: #eef7fa;
    }
    .metric:hover,
    .metric button.metric-btn:hover {
      border-color: #bcdde7;
    }
    .metric b { display: block; font-size: 20px; margin-bottom: 4px; }
    .metric b,
    .metric span { color: var(--ink); }
    .metric span { font-size: 12px; color: var(--muted); }
    .tabs {
      display: flex;
      gap: 4px;
      padding: 8px;
      border-bottom: 1px solid var(--line);
      overflow-x: auto;
    }
    .tab {
      border-color: transparent;
      background: transparent;
      color: var(--muted);
      min-height: 32px;
      white-space: nowrap;
    }
    .tab.active {
      background: #eef7fa;
      color: var(--accent-strong);
      border-color: #bcdde7;
    }
    .section-tools {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 8px;
      align-items: center;
    }
    .segmented {
      display: inline-flex;
      background: #f2f6fa;
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
    }
    .segment {
      border: none;
      background: transparent;
      color: var(--muted);
      padding: 6px 10px;
      font-size: 12px;
      min-height: 28px;
      border-right: 1px solid var(--line);
    }
    .segment:last-child { border-right: none; }
    .segment.active {
      color: var(--accent-strong);
      background: #fff;
      font-weight: 700;
    }
    .list {
      display: grid;
      gap: 8px;
      max-height: 420px;
      overflow: auto;
    }
    .item {
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 10px;
      background: #fff;
    }
    .item small { color: var(--muted); display: block; margin-bottom: 4px; overflow-wrap: anywhere; }
    .item p { margin: 0; line-height: 1.45; overflow-wrap: anywhere; }
    pre {
      white-space: pre-wrap;
      margin: 0;
      max-height: 520px;
      overflow: auto;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: #101820;
      color: #e8eef4;
      padding: 12px;
      line-height: 1.45;
      font-size: 12px;
    }
    .detail-view {
      margin: 0;
      max-height: 520px;
      overflow: auto;
      white-space: pre-wrap;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: #fff;
      color: var(--ink);
      padding: 10px;
      line-height: 1.45;
      font-size: 13px;
    }
    .detail-view.muted {
      color: var(--muted);
    }
    .hint { color: var(--muted); font-size: 12px; line-height: 1.5; }
    .import-progress {
      margin-top: 8px;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: #fbfcfd;
      padding: 8px 10px;
      display: none;
    }
    .import-progress .progress-track {
      margin: 6px 0 2px;
    }
    .import-progress progress {
      width: 100%;
      height: 12px;
      display: block;
    }
    .import-progress .progress-text {
      color: var(--ink);
      font-size: 12px;
      line-height: 1.4;
      margin-top: 4px;
      overflow-wrap: anywhere;
    }
    .import-progress.visible { display: block; }
    .path { overflow-wrap: anywhere; color: var(--muted); }
    .pill {
      display: inline-flex;
      align-items: center;
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 2px 8px;
      font-size: 12px;
      color: var(--muted);
      margin-right: 4px;
      margin-top: 5px;
    }
    .todo-item {
      display: inline-flex;
      align-items: center;
      border: 1px solid var(--line);
      border-radius: 999px;
      padding: 4px 10px;
      margin: 2px 6px 4px 0;
      background: #f5f8fb;
      color: #10334b;
      cursor: pointer;
      width: fit-content;
      max-width: 100%;
    }
    .todo-item.active {
      background: #e5f1ff;
      border-color: #6fb4f7;
    }
    .todo-group {
      margin-top: 6px;
    }
    .todo-group small {
      color: var(--muted);
      display: block;
      margin-bottom: 4px;
    }
    .todo-list {
      margin: 6px 0 0;
      padding-left: 20px;
      color: var(--ink);
    }
    .todo-list li {
      margin-bottom: 6px;
      line-height: 1.45;
      overflow-wrap: anywhere;
    }
    @media (max-width: 920px) {
      main { grid-template-columns: 1fr; }
      .metrics { grid-template-columns: repeat(2, minmax(120px, 1fr)); }
      header { align-items: flex-start; flex-direction: column; }
      .status { max-width: 100%; }
    }
  </style>
</head>
<body>
  <header>
    <h1>OpenViking Memory Lab</h1>
    <div class="status" id="status">Initializing</div>
  </header>
  <main>
    <div class="left">
      <section>
        <div class="section-head"><h2>Message Input</h2><button class="ghost" id="refreshBtn" title="Refresh data">Refresh</button></div>
        <div class="body">
          <div class="row">
            <div><label for="speaker">Speaker</label><input id="speaker" value="user"></div>
            <div><label for="tags">Tags</label><input id="tags" placeholder="project,todo,risk"></div>
          </div>
          <label for="message">Message Content</label>
          <textarea id="message" placeholder="Example: Need to verify the retry policy tomorrow."></textarea>
          <div class="controls" style="margin-top: 10px">
            <button id="sendBtn" title="Send message and record to workspace">Send</button>
            <button class="secondary" id="seedBtn" title="Insert sample messages">Seed Samples</button>
          </div>
          <p class="hint">Each message is written to the test workspace and logs retrieval access; keywords like need / todo / risk may trigger lightweight TODO candidates.</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Dataset Import</h2></div>
        <div class="body">
          <div class="row">
            <div>
               <label for="dataset">Dataset</label>
              <select id="dataset">
                <option value="locomo">LoCoMo</option>
                <option value="streambench">StreamBench</option>
                <option value="evomemory">Evo-Memory</option>
              </select>
            </div>
            <div><label for="datasetLimit">Import Limit</label><input id="datasetLimit" type="number" min="1" max="200" value="5"></div>
          </div>
          <div class="controls">
            <button id="importDatasetBtn" title="Import sample examples from selected dataset">Import dataset examples</button>
          </div>
          <div class="import-progress" id="importProgressPanel">
            <div class="progress-track">
              <progress id="importProgress" value="0" max="1"></progress>
            </div>
            <p class="progress-text" id="importProgressText">Ready</p>
          </div>
          <p class="hint">Defaults: LoCoMo locomo10.json, StreamBench hotpotqa_distract_test_sample.jsonl, Evo-Memory data/*.json</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Workspace</h2></div>
        <div class="body">
          <div class="row">
            <div><label for="workspaceInput">Workspace Path</label><input id="workspaceInput" value="result/memory_lab_workspace_locomo"></div>
            <div><label for="workspacePreset">Preset</label><select id="workspacePreset"></select></div>
          </div>
          <div class="controls">
            <button id="switchWorkspaceBtn" class="secondary" title="Switch workspace by path">Switch Workspace</button>
            <button id="switchPresetBtn" class="ghost" title="Switch to selected preset workspace">Switch Preset</button>
          </div>
          <p class="hint">Switch to different workspaces and inspect Dream outputs, while keeping each dataset's memory data separate.</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Dream Controls</h2></div>
        <div class="body">
          <div class="row">
            <div><label for="limitEvents">Event Limit</label><input id="limitEvents" type="number" min="0" max="5000" value="200"></div>
            <div><label for="maxClusters">Cluster Limit</label><input id="maxClusters" type="number" min="1" max="200" value="20"></div>
          </div>
          <div class="controls">
            <button id="dreamAll">Run Full Dream</button>
            <button class="secondary" id="dreamMemory">Run Memory Evolution</button>
            <button class="secondary" id="dreamSkills">Run Skill Evolution</button>
            <button class="secondary" id="dreamTodos">Run TODO Mining</button>
          </div>
          <p class="hint">Dream actions only produce draft reports and candidates, and do not directly overwrite long-term memories.</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Ask Memory</h2></div>
        <div class="body">
          <label for="queryText">Issue a memory query</label>
          <textarea id="queryText" placeholder="Example: What did Alice and Bob discuss about billing migration?"></textarea>
          <div class="row">
            <div><label for="topK">Top K</label><input id="topK" type="number" min="1" max="50" value="5"></div>
            <div><label for="queryFilter">Dataset Filter</label><input id="queryFilter" placeholder="locomo / streambench / evomemory (optional)"></div>
          </div>
          <div class="controls">
            <button id="queryMemoryBtn" title="Run a direct memory recall query">Ask Memory</button>
          </div>
          <div class="detail-view muted" style="margin-top: 10px;">
            <pre id="queryResult" class="mono">No query yet.</pre>
          </div>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Messages</h2></div>
        <div class="body"><div class="list" id="messages"></div></div>
      </section>
    </div>
    <div class="right">
      <section>
        <div class="section-head"><h2>Conversation Overview</h2></div>
        <div class="body">
          <div class="metrics" id="overviewMetrics"></div>
          <p class="path" id="workspace"></p>
          <div class="detail-view" style="margin-top: 10px;">
            <div class="section-tools">
              <div class="segmented" id="overviewModeSwitch">
                <button class="segment active" data-mode="text" type="button">Text</button>
                <button class="segment" data-mode="json" type="button">Raw JSON</button>
              </div>
            </div>
            <pre id="overviewContent" class="mono"></pre>
          </div>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>Dream Overview</h2></div>
        <div class="tabs" id="tabs"></div>
        <div class="body">
          <div class="section-tools">
            <div class="segmented" id="tabModeSwitch">
              <button class="segment active" data-mode="text" type="button">Summary</button>
              <button class="segment" data-mode="json" type="button">Raw JSON</button>
            </div>
          </div>
          <div id="jsonView" class="detail-view"></div>
        </div>
      </section>
    </div>
  </main>
  <script>
    const state = {
      data: {},
      active: "latest_dream",
      activeOverviewCard: "messages",
      overviewMode: "text",
      tabMode: "text",
      queryResult: null,
      importJobId: null,
      importPolling: null
    };
    const overviewCards = [
      ["messages", "Messages"],
      ["todo_candidates", "TODO Candidates（原始）"],
      ["access_log", "Access Events"],
      ["memory_stats", "Memories"],
      ["query_patterns", "Query Patterns"]
    ];
    const tabs = [
      ["latest_dream", "Dream Report"],
      ["dream_changes", "Memory Changes"],
      ["experience_cards", "Experience Cards"],
      ["skill_candidates", "Skill Candidates"],
      ["todo_cards", "Dream TODOs"],
      ["risk_cards", "Risk Cards"],
      ["clusters", "Clusters"]
    ];
    const $ = (id) => document.getElementById(id);
    const safe = (value) => String(value ?? "");
    function setStatus(text) {
      $("status").textContent = text;
    }

    function escapeHtml(text) {
      return safe(text).replace(/[&<>"']/g, ch => (
        { "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[ch]
      ));
    }

    function escapeHtmlAttr(value) {
      return safe(value).replace(/"/g, "&quot;");
    }

    function asCount(value) {
      if (Array.isArray(value)) return value.length;
      if (!value || typeof value !== "object") return 0;
      if (value.memories) return Object.keys(value.memories).length;
      if (value.patterns) return Object.keys(value.patterns).length;
      if (value.skills) return Object.keys(value.skills).length;
      return Object.keys(value).length;
    }

    function truncate(text, maxLen) {
      const s = safe(text);
      return s.length > maxLen ? `${s.slice(0, maxLen)}...` : s;
    }

    function toJson(value) {
      return JSON.stringify(value, null, 2);
    }

    function formatImportLabel(progress) {
      if (!progress) {
        return "Import not started";
      }
      const dataset = progress.dataset || "dataset";
      const status = (progress.status || "unknown");
      const imported = Number(progress.imported || 0);
      const total = Number(progress.total || 0);
      const skipped = Number(progress.skipped || 0);
      const createdCount = Number(progress.created_count || 0);
      const last = String(progress.last_item || "").trim();
      const totalLabel = total > 0 ? `${imported}/${total}` : `${imported}`;
      const suffix = last ? ` | last: ${last}` : "";
      return `${dataset} import (${status}) ${totalLabel} imported, skipped=${skipped}, created=${createdCount}${suffix}`;
    }

    function renderImportProgress(progress) {
      const panel = $("importProgressPanel");
      const bar = $("importProgress");
      const text = $("importProgressText");
      if (!progress) {
        panel.classList.remove("visible");
        bar.value = 0;
        text.textContent = "";
        return;
      }
      panel.classList.add("visible");
      const imported = Number(progress.imported || 0);
      const total = Number(progress.total || 0);
      bar.max = total > 0 ? total : 1;
      bar.value = Math.min(Math.max(imported, 0), bar.max);
      text.textContent = formatImportLabel(progress);
      if (progress.status === "failed" && progress.error) {
        text.textContent = `${text.textContent} | error: ${progress.error}`;
      }
    }

    function clearImportPolling() {
      if (state.importPolling) {
        clearInterval(state.importPolling);
      }
      state.importPolling = null;
    }

    async function pollImportProgress(jobId) {
      if (!jobId) return;
      const progress = await api(`/api/import_progress/${jobId}`);
      renderImportProgress(progress);
      if (progress.status === "running") {
        return;
      }
      clearImportPolling();
      state.importJobId = null;
      $("importDatasetBtn").disabled = false;
      if (progress.status === "failed") {
        setStatus(`Import failed: ${progress.error || "unknown error"}`);
      } else if (progress.status === "done") {
        const result = progress.result || {};
        setStatus(`Import ${result.dataset || ""} done: imported=${result.imported || 0}, skipped=${result.skipped || 0}`);
        await refresh();
      }
    }

    function overviewPayload(key) {
      const raw = state.data.raw_inputs || {};
      if (key === "messages") return raw.messages || [];
      if (key === "todo_candidates") return raw.todo_candidates || [];
      if (key === "access_log") return raw.access_log || [];
      if (key === "memory_stats") return raw.memory_stats || [];
      if (key === "query_patterns") return raw.query_patterns || [];
      return [];
    }

    function dreamPayload(key) {
      const dream = state.data.latest_dream || {};
      const proposals = dream.proposals || {};
      if (key === "latest_dream") return dream;
      if (key === "dream_changes") return {
        memory_cleaning: proposals.memory_cleaning || [],
        memory_consolidation: proposals.memory_consolidation || []
      };
      if (key === "experience_cards") return proposals.experience_cards || [];
      if (key === "skill_candidates") return proposals.skill_proposals || [];
      if (key === "todo_cards") return proposals.todo_cards || [];
      if (key === "risk_cards") return proposals.risk_cards || [];
      if (key === "clusters") return dream.clusters || [];
      return {};
    }

    function asOverviewCount(key, value, summary) {
      if (key === "memory_stats") return asCount(value || {});
      return asCount(value);
    }

    function renderWorkspaceInfo() {
      const d = state.data;
      $("workspace").textContent = d.workspace ? `Workspace: ${d.workspace}` : "";
      const presets = d.workspace_presets || [];
      const presetDom = $("workspacePreset");
      const keep = presetDom.value;
      presetDom.innerHTML = presets.map(path => `<option value="${escapeHtmlAttr(path)}">${escapeHtml(path)}</option>`).join("");
      if (presets.includes(keep)) {
        presetDom.value = keep;
      } else if (presets.length > 0) {
        presetDom.value = presets[0];
      }
      if (!$("workspaceInput").value && d.workspace) {
        $("workspaceInput").value = d.workspace;
      }
    }

    function buildOverviewPayloadCount(key) {
      const raw = state.data.raw_inputs || {};
      const payload = overviewPayload(key);
      if (key === "memory_stats") {
        return asCount(raw.memory_stats || {});
      }
      return asCount(payload);
    }

    function renderOverviewMetrics() {
      if (!state.activeOverviewCard || !overviewPayload(state.activeOverviewCard).length && state.activeOverviewCard !== "memory_stats") {
        state.activeOverviewCard = "messages";
      }
      const rows = overviewCards.map(([key, label]) => ({
        key,
        label,
        value: buildOverviewPayloadCount(key)
      }));
      $("overviewMetrics").innerHTML = rows.map(row => `
        <button class="metric metric-btn${state.activeOverviewCard === row.key ? " active-overview" : ""}" type="button" data-overview="${row.key}">
          <b>${row.value}</b><span>${escapeHtml(row.label)}</span>
        </button>
      `).join("");
      document.querySelectorAll("#overviewMetrics .metric-btn").forEach(btn => {
        btn.onclick = () => {
          state.activeOverviewCard = btn.dataset.overview || "messages";
          renderOverviewContent();
        };
      });
    }

    function renderOverviewTextPayload(key, payload) {
      if (key === "messages") {
        if (!payload.length) return "当前无原始消息。";
        return payload.map((item, idx) => {
          const header = `${idx + 1}. ${item.created_at || ""} | ${item.speaker || ""} | ${item.uri || ""}`;
          const tags = Array.isArray(item.tags) ? item.tags.join(", ") : "";
          return `${header}
文本：${truncate(item.text || "", 280)}
标签：${tags}`;
        }).join("\n\n");
      }
      if (key === "todo_candidates") {
        if (!payload.length) return "当前无待办候选记录。";
        return payload.map((item, idx) => `${idx + 1}. ${truncate(item.trigger_text || item.task || item.todo_id || "", 260)} | source=${item.source || ""} | confidence=${item.confidence ?? ""}`).join("\n");
      }
      if (key === "access_log") {
        if (!payload.length) return "当前无访问事件记录。";
        return payload.map((item, idx) => `${idx + 1}. [${item.event || ""}] ${item.timestamp || ""} | uri=${item.uri || ""} | query=${truncate(item.query || "", 180)}`).join("\n");
      }
      if (key === "memory_stats") {
        if (!payload.length) return "当前无记忆统计。";
        return payload.map((item, idx) => {
          const uri = item.uri || "";
          const score = `access=${item.access_count || 0}, utility=${item.utility_q || 0}, neg=${item.negative_feedback || 0}`;
          return `${idx + 1}. ${uri}
摘要：${truncate(item.abstract || "", 240)}
指标：${score}`;
        }).join("\n\n");
      }
      if (key === "query_patterns") {
        if (!payload.length) return "当前无查询模式统计。";
        return payload.map((item, idx) => `${idx + 1}. ${item.pattern}
count=${item.query_count || 0}, last=${item.last_query || ""}`)
          .join("\n");
      }
      return "Unknown category.";
    }

    function renderOverviewContent() {
      const key = state.activeOverviewCard || overviewCards[0][0];
      const payload = overviewPayload(key);
      if (state.overviewMode === "json") {
        $("overviewContent").textContent = toJson(payload);
        return;
      }
      $("overviewContent").textContent = renderOverviewTextPayload(key, payload);
    }

    function renderOverviewModeSwitch() {
      const active = state.overviewMode;
      const buttons = document.querySelectorAll("#overviewModeSwitch .segment");
      buttons.forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.mode === active);
        btn.onclick = () => {
          state.overviewMode = btn.dataset.mode || "text";
          renderOverviewContent();
          renderOverviewModeSwitch();
        };
      });
    }

    function formatDreamSummary(dream) {
      if (!dream || !Object.keys(dream).length) return "当前无 Dream 结果。";
      const proposals = dream.proposals || {};
      const clusters = Array.isArray(dream.clusters) ? dream.clusters : [];
      const queryPatterns = clusters.filter(c => c.cluster_type === "query_pattern");
      const experience = clusters.filter(c => c.cluster_type === "experience_route");
      const taskCount = clusters.filter(c => c.cluster_type === "task_intent" || c.cluster_type === "question_type").length;
      const lines = [
        `Run ID: ${dream.run_id || ""}`,
        `Time: ${dream.timestamp || ""}`,
        `Input count: events=${dream.input_counts?.events || 0}, memories=${dream.input_counts?.memories || 0}, patterns=${dream.input_counts?.query_patterns || 0}, skill_traces=${dream.input_counts?.skill_traces || 0}, clusters=${dream.input_counts?.clusters || 0}`,
        `聚类命中: 共 ${clusters.length} 个，查询式聚类 ${queryPatterns.length} 个，任务/问题聚类 ${taskCount} 个`,
        `提取项: memory_cleaning=${(proposals.memory_cleaning || []).length}, memory_consolidation=${(proposals.memory_consolidation || []).length}, experience_cards=${(proposals.experience_cards || []).length}, skill_proposals=${(proposals.skill_proposals || []).length}, todo_cards=${(proposals.todo_cards || []).length}, risk_cards=${(proposals.risk_cards || []).length}`,
        "",
        "重点结论:",
        `- 本次Dream围绕 ${Math.max(0, clusters.length)} 个聚类进行梳理，建议优先关注 query/pattern 与 task 维度。`,
        `- 识别到 ${queryPatterns.length} 个重复查询模式，形成 experience 与 risk 线索。`,
        `- 新增整合候选：${(proposals.memory_consolidation || []).length} 条（可用于生成摘要记忆）`,
        `- 新增风险候选：${(proposals.risk_cards || []).length} 条（建议人工复核后归档）`
      ];
      return lines.join("\n");
    }

    function formatChangeRows(rows) {
      if (!rows.length) return "当前无可应用变更提案。";
      return rows.map((item, idx) => {
        const uri = item.uri || item.proposal_id || "";
        const action = item.action || "";
        const reasons = Array.isArray(item.reasons) ? item.reasons.join(", ") : "";
        const summary = item.summary_seed || item.why_now || item.title || "";
        return `${idx + 1}. ${uri}
动作: ${action}
说明: ${truncate(summary, 220)}${reasons ? `
原因: ${reasons}` : ""}`;
      }).join("\n\n");
    }

    function renderDreamChanges() {
      const dream = state.data.latest_dream || {};
      const proposals = dream.proposals || {};
      const cleaning = proposals.memory_cleaning || [];
      const consolidation = proposals.memory_consolidation || [];
      const rows = [
        `整合候选：${consolidation.length}`,
        `降低权重候选：${cleaning.filter((x) => String(x.action || "").includes("downweight")).length}`,
        `删除/抑制候选：${cleaning.filter((x) => String((x.reasons || []).join(",")).includes("already_suppressed") || String((x.reasons || []).join(",")).includes("duplicate_abstract")).length}`
      ].join("\n");
      return `${rows}\n\n---\n\n整合明细:\n${formatChangeRows(consolidation)}\n\n---\n\n低权重明细:\n${formatChangeRows(cleaning)}`;
    }

    function renderExperienceCards() {
      const cards = ((state.data.latest_dream || {}).proposals || {}).experience_cards || [];
      if (!cards.length) return "当前无 Experience 提取结果。";
      return cards.map((card, index) => {
        const evidence = Array.isArray(card.evidence?.support_examples)
          ? card.evidence.support_examples.join("；")
          : JSON.stringify(card.evidence || {}).replace(/^{|}$/g, "");
        return `${index + 1}. ${card.experience_id || card.scope || "exp"}
触发条件: ${truncate(card.trigger || "", 180)}
策略: ${Array.isArray(card.strategy) ? card.strategy.join(" | ") : ""}
有效性: ${card.confidence || 0}
证据: ${truncate(evidence, 240)}`;
      }).join("\n\n");
    }

    function renderSkillCandidates() {
      const cards = ((state.data.latest_dream || {}).proposals || {}).skill_proposals || [];
      if (!cards.length) return "当前无 Skill Candidate。";
      return cards.map((card, index) => {
        const steps = Array.isArray(card.recommended_steps) ? card.recommended_steps.slice(0, 6).join(" -> ") : "";
        return `${index + 1}. ${card.skill_name || card.proposal_id || "skill"}
行为: ${card.action || ""}
调用: ${card.call_count || 0}, 成功: ${card.success_count || 0}, 失败: ${card.failure_count || 0}
成功率: ${card.success_rate || 0}
置信度: ${card.confidence || 0}
建议步骤: ${truncate(steps, 180)}`;
      }).join("\n\n");
    }

    function renderTodoCardsText() {
      const cards = ((state.data.latest_dream || {}).proposals || {}).todo_cards || [];
      if (!cards.length) return "当前无 Dream TODO 结果。";
      return cards.map((card, index) => {
        const sources = Array.isArray(card.evidence_uris) ? card.evidence_uris.slice(0, 4).join("、") : "";
        return `${index + 1}. ${card.todo_id || "todo"}
任务: ${truncate(card.task || "", 260)}
状态: ${card.status || ""}
置信度: ${card.confidence || 0}
证据URI: ${truncate(sources, 200)}
是否待复核: ${(card.offline_review && card.offline_review.needs_user_or_artifact_confirmation) ? "是" : "否"}`;
      }).join("\n\n");
    }

    function renderRiskCards() {
      const cards = ((state.data.latest_dream || {}).proposals || {}).risk_cards || [];
      if (!cards.length) return "当前无风险卡片。";
      return cards.map((card, index) => {
        return `${index + 1}. ${card.risk_id || "risk"}
标题: ${truncate(card.title || "", 180)}
严重性: ${card.severity || "medium"}
关联: ${card.linked_uri || card.source_uri || ""}
建议: ${truncate(card.recommended_action || "", 220)}
依据: ${truncate(card.why_now || "", 240)}
置信度: ${card.confidence || 0}`;
      }).join("\n\n");
    }

    function renderClusterSummary() {
      const clusters = (state.data.latest_dream || {}).clusters || [];
      if (!clusters.length) return "当前无簇信息。";
      const byType = {};
      for (const c of clusters) {
        const type = c.cluster_type || "unknown";
        byType[type] = (byType[type] || 0) + 1;
      }
      const header = `当前共 ${clusters.length} 个簇。按类型: ${Object.entries(byType).map(([k, v]) => `${k}=${v}`).join("，")}`;
      const lines = clusters.slice(0, 20).map((cluster, index) => `${index + 1}. ${cluster.cluster_id || ""} | ${cluster.cluster_type || ""} | seed=${truncate(cluster.seed || "", 120)}`);
      return `${header}\n${lines.join("\n")}`;
    }

    function renderOverview() {
      renderOverviewModeSwitch();
      renderOverviewMetrics();
      renderOverviewContent();
      renderWorkspaceInfo();
    }

    function renderTabContent() {
      const panel = $("jsonView");
      if (!panel) return;
      if (state.tabMode === "json") {
        const data = dreamPayload(state.active);
        panel.textContent = toJson(data);
        return;
      }
      if (state.active === "latest_dream") {
        panel.textContent = formatDreamSummary(state.data.latest_dream || {});
        return;
      }
      if (state.active === "dream_changes") {
        panel.textContent = renderDreamChanges();
        return;
      }
      if (state.active === "experience_cards") {
        panel.textContent = renderExperienceCards();
        return;
      }
      if (state.active === "skill_candidates") {
        panel.textContent = renderSkillCandidates();
        return;
      }
      if (state.active === "todo_cards") {
        panel.textContent = renderTodoCardsText();
        return;
      }
      if (state.active === "risk_cards") {
        panel.textContent = renderRiskCards();
        return;
      }
      if (state.active === "clusters") {
        panel.textContent = renderClusterSummary();
        return;
      }
      panel.textContent = toJson(dreamPayload(state.active));
    }

    function renderQueryResult() {
      const result = state.queryResult;
      const panel = $("queryResult");
      if (!panel) return;
      if (!result) {
        panel.textContent = "No query yet.";
        return;
      }
      const items = Array.isArray(result.results) ? result.results : [];
      const header = [
        `query_id: ${result.query_id || ""}`,
        `query: ${result.query || ""}`,
        `matches: ${result.count || 0}, returned: ${result.return_count || 0}`,
        ""
      ];
      if (!items.length) {
        panel.textContent = `${header.join("\n")}No matched memory found.`;
        return;
      }
      const body = items.map((item, index) => {
        const tags = Array.isArray(item.tags) ? item.tags.join(", ") : "";
        return `${index + 1}. score=${item.score || 0} | hit=${item.hit_count || 0} | speaker=${item.speaker || ""} | uri=${item.uri || ""} | time=${item.created_at || ""}\ntext: ${truncate(item.text || "", 280)}\n${tags ? `tags: ${tags}` : ""}`;
      });
      panel.textContent = `${header.join("\n")}${body.join("\n\n")}`;
    }

    function renderTabModeSwitch() {
      document.querySelectorAll("#tabModeSwitch .segment").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.mode === state.tabMode);
        btn.onclick = () => {
          state.tabMode = btn.dataset.mode || "text";
          renderTabContent();
          renderTabModeSwitch();
        };
      });
    }

    function renderTabs() {
      $("tabs").innerHTML = tabs.map(([key, label]) => `
        <button class="tab ${state.active === key ? "active" : ""}" data-key="${key}" type="button">${escapeHtml(label)}</button>
      `).join("");
      document.querySelectorAll(".tab").forEach((btn) => {
        btn.onclick = () => {
          state.active = btn.dataset.key || "latest_dream";
          renderTabContent();
          renderTabs();
        };
      });
    }

    function todoCandidates() {
      return Array.isArray(state.data.todo_candidates) ? state.data.todo_candidates : [];
    }

    function todoCards() {
      return ((state.data.latest_dream || {}).proposals || {}).todo_cards || [];
    }

    function indexTodoCandidatesByMessage() {
      const map = new Map();
      todoCandidates().forEach((item, index) => {
        const uri = String(item.source_uri || "").trim();
        if (!uri) return;
        const list = map.get(uri) || [];
        list.push({ item, index });
        map.set(uri, list);
      });
      return map;
    }

    function matchTodoCards(candidate) {
      const cards = todoCards();
      if (!candidate) return cards;
      const sourceUri = String(candidate.source_uri || "").trim();
      const triggerText = String(candidate.trigger_text || "").trim();
      const sourceType = String(candidate.source || "").trim().toLowerCase();
      const filtered = cards.filter((card) => {
        const evidenceUris = Array.isArray(card.evidence_uris) ? card.evidence_uris.map((uri) => String(uri || "")) : [];
        const task = String(card.task || "").trim();
        const cardSourceUri = String(card.source_uri || "").trim();
        const cardSourceEvent = String(card.source_event || "").trim().toLowerCase();
        return !!(
          (sourceUri && (cardSourceUri === sourceUri || evidenceUris.includes(sourceUri))) ||
          (triggerText && (task.includes(triggerText) || (triggerText.includes(task) && task.length > 30))) ||
          (sourceType && cardSourceEvent === sourceType)
        );
      });
      return filtered.length ? filtered : cards;
    }

    function renderTodoCandidateButtonsFromMessage(itemUri) {
      const grouped = indexTodoCandidatesByMessage();
      const candidates = grouped.get(itemUri) || [];
      if (!candidates.length) return "";
      const buttons = candidates.map(({ item, index }) => {
        const text = String(item.trigger_text || item.todo_id || "todo candidate").trim();
        const short = truncate(text, 72);
        const active = state.selectedTodoCandidate === index ? " active" : "";
        return `<button class="todo-item${active}" data-todo-index="${index}" type="button">${escapeHtml(short)}</button>`;
      }).join("");
      return `<div class="todo-group"><small>This message triggered TODO candidates:</small><div>${buttons}</div></div>`;
    }

    function renderMessages() {
      const messages = (state.data.messages || []).slice().reverse();
      $("messages").innerHTML = messages.length ? messages.map((item) => `
        <div class="item">
          <small>${item.created_at || ""} | ${item.speaker || ""} | ${item.uri || ""}</small>
          <p>${escapeHtml(item.text || "")}</p>
          ${(item.tags || []).map(tag => `<span class="pill">${escapeHtml(tag)}</span>`).join("")}
          ${renderTodoCandidateButtonsFromMessage(item.uri || "")}
        </div>
       `).join("") : `<p class="hint">No messages.</p>`;
      document.querySelectorAll(".todo-item").forEach((btn) => {
        btn.onclick = () => {
          const candidateIndex = Number(btn.dataset.todoIndex);
          if (Number.isInteger(candidateIndex) && candidateIndex >= 0 && candidateIndex < todoCandidates().length) {
            state.selectedTodoCandidate = candidateIndex;
            $("jsonView").textContent = matchTodoCards(todoCandidates()[candidateIndex]).map((card) => card.task || card.todo_id).join("\n");
            state.active = "todo_cards";
            renderTabs();
            renderTabContent();
          }
        };
      });
    }

    function render() {
      renderOverview();
      renderMessages();
      renderQueryResult();
      renderTabs();
      renderTabModeSwitch();
      renderTabContent();
    }

    async function api(path, options = {}) {
      const response = await fetch(path, {
        headers: { "Content-Type": "application/json" },
        ...options
      });
      if (!response.ok) throw new Error(await response.text());
      return response.json();
    }

    async function refresh() {
      state.data = await api("/api/state");
      render();
      setStatus(`Refreshed ${new Date().toLocaleTimeString()}`);
    }

    async function sendMessage() {
      const payload = {
        speaker: $("speaker").value,
        tags: $("tags").value,
        text: $("message").value
      };
      setStatus("Sending message");
      await api("/api/messages", { method: "POST", body: JSON.stringify(payload) });
      $("message").value = "";
      await refresh();
    }

    async function runQueryMemory() {
      const payload = {
        query: $("queryText").value || "",
        top_k: Number($("topK").value || 5),
        dataset_filter: $("queryFilter").value || ""
      };
      if (!payload.query.trim()) {
        throw new Error("query text is required");
      }
      setStatus("Running memory query");
      const result = await api("/api/ask_memory", { method: "POST", body: JSON.stringify(payload) });
      state.queryResult = result;
      renderQueryResult();
      setStatus(`Query done: returned ${result.return_count || 0} entries`);
    }

    async function seed() {
      setStatus("Seeding sample data");
      await api("/api/seed", { method: "POST", body: JSON.stringify({ count: 5 }) });
      await refresh();
    }

    async function importDataset() {
      const payload = { dataset: $("dataset").value, limit: Number($("datasetLimit").value || 5) };
      clearImportPolling();
      state.importJobId = null;
      renderImportProgress(null);
      setStatus(`Importing ${payload.dataset}`);
      const result = await api("/api/import_dataset", { method: "POST", body: JSON.stringify(payload) });
      if (!result.job_id) {
        throw new Error("no job id returned");
      }
      state.importJobId = result.job_id;
      $("importDatasetBtn").disabled = true;
      await pollImportProgress(result.job_id);
      if (!state.importJobId) {
        return;
      }
      state.importPolling = setInterval(() => {
        pollImportProgress(result.job_id).catch((error) => {
          clearImportPolling();
          setStatus(`Import polling failed: ${error.message}`);
        });
      }, 700);
      setStatus(`Import started: ${result.dataset} (${result.job_id})`);
    }

    async function switchWorkspaceByPath() {
      const target = $("workspaceInput").value.trim();
      if (!target) {
        setStatus("No workspace provided.");
        return;
      }
      setStatus(`Switching workspace: ${target}`);
      const result = await api("/api/switch_workspace", { method: "POST", body: JSON.stringify({ workspace: target }) });
      $("workspaceInput").value = result.workspace || target;
      await refresh();
    }

    async function switchWorkspaceByPreset() {
      const target = $("workspacePreset").value;
      if (!target) {
        setStatus("No preset selected.");
        return;
      }
      setStatus(`Switching workspace to preset: ${target}`);
      await api("/api/switch_workspace", { method: "POST", body: JSON.stringify({ workspace: target }) });
      await refresh();
    }

    async function dream(mode) {
      setStatus(`Running ${mode} dream`);
      const payload = {
        mode,
        limit_events: Number($("limitEvents").value || 0),
        max_clusters: Number($("maxClusters").value || 20)
      };
      await api("/api/dream", { method: "POST", body: JSON.stringify(payload) });
      await refresh();
    }

    $("sendBtn").onclick = () => sendMessage().catch(err => setStatus(`Send failed: ${err.message}`));
    $("queryMemoryBtn").onclick = () => runQueryMemory().catch(err => setStatus(`Query failed: ${err.message}`));
    $("seedBtn").onclick = () => seed().catch(err => setStatus(`Seed failed: ${err.message}`));
    $("importDatasetBtn").onclick = () => importDataset().catch(err => {
      clearImportPolling();
      $("importDatasetBtn").disabled = false;
      setStatus(`Import failed: ${err.message}`);
    });
    $("switchWorkspaceBtn").onclick = () => switchWorkspaceByPath().catch(err => setStatus(`Switch failed: ${err.message}`));
    $("switchPresetBtn").onclick = () => switchWorkspaceByPreset().catch(err => setStatus(`Switch failed: ${err.message}`));
    $("dreamAll").onclick = () => dream("all").catch(err => setStatus(`Dream failed: ${err.message}`));
    $("dreamMemory").onclick = () => dream("memory").catch(err => setStatus(`Memory dream failed: ${err.message}`));
    $("dreamSkills").onclick = () => dream("skills").catch(err => setStatus(`Skill dream failed: ${err.message}`));
    $("dreamTodos").onclick = () => dream("todos").catch(err => setStatus(`TODO dream failed: ${err.message}`));
    refresh().catch(err => setStatus(`Initialize failed: ${err.message}`));
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())


# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Small local UI for testing memory evolution and Dream mode."""

from __future__ import annotations

import argparse
import json
import os
import sys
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

    def state(self) -> dict[str, Any]:
        latest_report = _read_json(self.store.root / "dream" / "latest_report.json", {})
        preset_root = self.workspace.parent
        presets = [
            preset_root / "memory_lab_workspace",
            preset_root / "memory_lab_workspace_locomo",
            preset_root / "memory_lab_workspace_streambench",
            preset_root / "memory_lab_workspace_evomemory",
        ]
        return {
            "workspace": str(self.workspace),
            "messages": _read_jsonl(self.messages_path),
            "memory_stats": _read_json(self.store.stats_path, {"memories": {}}),
            "access_log": _read_jsonl(self.store.access_log_path),
            "query_stats": _read_json(self.store.query_stats_path, {}),
            "skill_traces": _read_json(self.store.skill_trace_path, {}),
            "todo_candidates": _read_jsonl(self.store.root / "dream" / "todo_candidates.jsonl"),
            "latest_dream": latest_report,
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

    def _import_locomo(self, limit: int) -> dict[str, Any]:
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
        for row in rows[:limit]:
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            sample_id = str(row.get("sample_id", row.get("id", "unknown")))
            qa_rows = row.get("qa")
            if not isinstance(qa_rows, list) or not qa_rows:
                skipped += 1
                continue
            for qa_index, qa_row in enumerate(qa_rows, start=1):
                if not isinstance(qa_row, Mapping):
                    continue
                question = str(qa_row.get("question", "") or "").strip()
                if not question:
                    continue
                answer = str(qa_row.get("answer", "") or "").strip()
                evidence = qa_row.get("evidence", [])
                text = question
                if answer:
                    text = f"{text} | answer: {answer}"
                if isinstance(evidence, list) and evidence:
                    text = f"{text} | evidence refs: {evidence[:3]}"
                created.append(
                    self._append_memory_item(
                        text=text,
                        speaker="dataset-importer",
                        tags=f"locomo,sample:{sample_id},qa:{qa_index}",
                        source="memory_lab_dataset_locomo",
                        uri_prefix=f"memory-lab://locomo/{_safe_name(sample_id)}",
                        metadata={"dataset": "locomo", "sample_id": sample_id, "qa_index": qa_index},
                    )
                )
                imported += 1
        return {
            "dataset": "locomo",
            "requested": limit,
            "imported": imported,
            "skipped": skipped,
            "created": created[:limit],
        }

    def _import_streambench(self, limit: int) -> dict[str, Any]:
        source_path = _repo_root() / "benchmark" / "streambench" / "data" / "hotpotqa_distract_test_sample.jsonl"
        if not source_path.exists():
            raise HTTPException(status_code=404, detail=f"streambench file missing: {source_path}")

        created: list[dict[str, Any]] = []
        imported = 0
        skipped = 0
        for line in source_path.read_text(encoding="utf-8").splitlines():
            if imported >= limit:
                break
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(row, Mapping):
                skipped += 1
                continue
            question = str(row.get("question", "") or "").strip()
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
        return {"dataset": "streambench", "requested": limit, "imported": imported, "skipped": skipped, "created": created}

    def _import_evomemory(self, limit: int) -> dict[str, Any]:
        source_dir = _repo_root() / "benchmark" / "evomemory" / "data"
        if not source_dir.exists():
            raise HTTPException(status_code=404, detail=f"evomemory dir missing: {source_dir}")
        data_files = sorted(source_dir.glob("*.json"))
        if not data_files:
            raise HTTPException(status_code=404, detail=f"evomemory json missing under {source_dir}")

        created: list[dict[str, Any]] = []
        imported = 0
        skipped = 0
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
                question = str(row.get("question", "") or row.get("goal", "") or "").strip()
                if not question:
                    skipped += 1
                    continue
                answer = str(row.get("answer", "") or "").strip()
                category = str(row.get("category", "") or row.get("type", "") or "").strip()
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
        return lab.import_dataset(payload)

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
    }
    .metric b { display: block; font-size: 20px; margin-bottom: 4px; }
    .metric span { color: var(--muted); font-size: 12px; }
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
      border-radius: 8px;
      border: 1px solid var(--line);
      background: #fff;
      color: var(--ink);
      padding: 10px;
      line-height: 1.45;
      font-size: 13px;
    }
    .hint { color: var(--muted); font-size: 12px; line-height: 1.5; }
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
        <div class="section-head"><h2>Messages</h2></div>
        <div class="body"><div class="list" id="messages"></div></div>
      </section>
    </div>
    <div class="right">
      <section>
        <div class="section-head"><h2>Workspace Overview</h2></div>
        <div class="body">
          <div class="metrics" id="metrics"></div>
          <p class="path" id="workspace"></p>
        </div>
      </section>
      <section>
        <div class="tabs" id="tabs"></div>
        <div class="body">
          <div id="jsonView" class="detail-view"></div>
        </div>
      </section>
    </div>
  </main>
  <script>
    const state = { data: {}, active: "latest_dream", selectedTodoCandidate: null };
    const tabs = [
      ["latest_dream", "Dream Report"],
       ["memory_stats", "Memory Stats"],
      ["todo_candidates", "TODO Candidates"],
      ["skill_traces", "Skill Trace"],
      ["access_log", "Access Log"],
      ["query_stats", "Query Stats"],
      ["dream_files", "File Paths"]
    ];
    const $ = id => document.getElementById(id);

    function setStatus(text) { $("status").textContent = text; }
    function asCount(value) {
      if (Array.isArray(value)) return value.length;
      if (!value || typeof value !== "object") return 0;
      if (value.memories) return Object.keys(value.memories).length;
      if (value.patterns) return Object.keys(value.patterns).length;
      if (value.skills) return Object.keys(value.skills).length;
      return Object.keys(value).length;
    }
    function renderMetrics() {
      const d = state.data;
      const summary = (d.latest_dream && d.latest_dream.summary) || {};
      const rows = [
        ["Messages", (d.messages || []).length],
        ["Memories", asCount(d.memory_stats)],
        ["TODO Candidates", (d.todo_candidates || []).length + (summary.todo_cards || 0)],
        ["Skill Candidates", summary.skill_proposals || 0],
        ["Memory Consolidated", (summary.memory_cleaning || 0) + (summary.memory_consolidation || 0)],
        ["Experience Cards", summary.experience_cards || 0],
        ["Risk Cards", summary.risk_cards || 0],
        ["Access Events", (d.access_log || []).length]
      ];
      $("metrics").innerHTML = rows.map(([label, value]) => `<div class="metric"><b>${value}</b><span>${label}</span></div>`).join("");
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
        const short = text.length > 72 ? `${text.slice(0, 72)}...` : text;
        const active = state.selectedTodoCandidate === index ? " active" : "";
        return `<button class="todo-item${active}" data-todo-index="${index}" type="button">${escapeHtml(short)}</button>`;
      }).join("");
       return `<div class="todo-group"><small>This message triggered TODO candidates:</small><div>${buttons}</div></div>`;
    }
    function renderTodoCandidatesPanel() {
      const candidates = todoCandidates();
      if (!candidates.length) {
        return `<p class="hint">No TODO candidates triggered yet.</p>`;
      }
      if (state.selectedTodoCandidate === null || !candidates[state.selectedTodoCandidate]) {
        state.selectedTodoCandidate = 0;
      }
      const selected = candidates[state.selectedTodoCandidate];
      const selectedText = String(selected.trigger_text || selected.todo_id || "").trim();
      const buttons = candidates.map((item, index) => {
        const text = String(item.trigger_text || item.todo_id || "").trim();
        const short = text.length > 72 ? `${text.slice(0, 72)}...` : text;
        const active = state.selectedTodoCandidate === index ? " active" : "";
        return `<button class="todo-item${active}" data-todo-index="${index}" type="button">${escapeHtml(short)}</button>`;
      }).join("");
      const cards = matchTodoCards(selected).map((card) => {
        const task = String(card.task || "").trim();
        const short = task.length > 500 ? `${task.slice(0, 500)}...` : task;
        const score = typeof card.confidence === "number" ? ` Confidence: ${card.confidence}` : "";
        return `<li><b>${escapeHtml(card.todo_id || "todo")}</b>${escapeHtml(score)}<br/>${escapeHtml(short)}</li>`;
      }).join("");
      return `<div class="todo-group"><small>TODO candidates (click to switch):</small><div>${buttons}</div></div><div class="todo-group"><small>Dream synthesized TODO list:</small><ul class="todo-list">${cards || "<li>No TODO synthesis items.</li>"}</ul></div><div class="todo-group"><small>Current selected:</small><div>${escapeHtml(selectedText || "Not selected")}</div></div>`;
    }
    function renderMessages() {
      const messages = (state.data.messages || []).slice().reverse();
      $("messages").innerHTML = messages.length ? messages.map(item => `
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
            state.active = "todo_candidates";
            render();
          }
        };
      });
    }
    function renderTabs() {
      $("tabs").innerHTML = tabs.map(([key, label]) => `<button class="tab ${state.active === key ? "active" : ""}" data-key="${key}">${label}</button>`).join("");
      document.querySelectorAll(".tab").forEach(btn => btn.onclick = () => {
        state.active = btn.dataset.key;
        render();
      });
    }
    function renderJson() {
      if (state.active === "todo_candidates") {
        $("jsonView").innerHTML = renderTodoCandidatesPanel();
        return;
      }
      $("jsonView").textContent = JSON.stringify(state.data[state.active] || {}, null, 2);
    }
    function render() {
      renderMetrics();
      renderMessages();
      renderTabs();
      renderJson();
    }
    function escapeHtml(text) {
      return text.replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
    }
    function escapeHtmlAttr(value) {
      return String(value).replace(/"/g, "&quot;");
    }
    async function api(path, options = {}) {
      const response = await fetch(path, {
        headers: {"Content-Type": "application/json"},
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
      const payload = {speaker: $("speaker").value, tags: $("tags").value, text: $("message").value};
      setStatus("Sending message");
      await api("/api/messages", {method: "POST", body: JSON.stringify(payload)});
      $("message").value = "";
      await refresh();
    }
    async function seed() {
      setStatus("Seeding sample data");
      await api("/api/seed", {method: "POST", body: JSON.stringify({count: 5})});
      await refresh();
    }
    async function importDataset() {
      const payload = {dataset: $("dataset").value, limit: Number($("datasetLimit").value || 5)};
      setStatus(`Importing ${payload.dataset}`);
      const result = await api("/api/import_dataset", {method: "POST", body: JSON.stringify(payload)});
      setStatus(`Importing ${payload.dataset}`);
      await refresh();
    }
    async function switchWorkspaceByPath() {
      const target = $("workspaceInput").value.trim();
      if (!target) {
        setStatus("No workspace provided.");
        return;
      }
      setStatus(`Switching workspace: ${target}`);
      const result = await api("/api/switch_workspace", {method: "POST", body: JSON.stringify({workspace: target})});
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
      await api("/api/switch_workspace", {method: "POST", body: JSON.stringify({workspace: target})});
      await refresh();
    }
    async function dream(mode) {
      setStatus(`Running ${mode} dream`);
      const payload = {
        mode,
        limit_events: Number($("limitEvents").value || 0),
        max_clusters: Number($("maxClusters").value || 20)
      };
      await api("/api/dream", {method: "POST", body: JSON.stringify(payload)});
      await refresh();
    }
    $("sendBtn").onclick = () => sendMessage().catch(err => setStatus(`Send failed: ${err.message}`));
    $("seedBtn").onclick = () => seed().catch(err => setStatus(`Seed failed: ${err.message}`));
    refresh().catch(err => setStatus(`Initialize failed: ${err.message}`));
    $("importDatasetBtn").onclick = () => importDataset().catch(err => setStatus(`Import failed: ${err.message}`));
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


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
from typing import Any, Mapping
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
    return kept.strip("-")[:80] or "message"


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
        }

    def add_message(self, payload: MessageIn) -> dict[str, Any]:
        text = payload.text.strip()
        if not text:
            raise HTTPException(status_code=400, detail="message text is required")

        from openviking.retrieve.memory_dream import capture_todo_candidate

        message_id = f"msg-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
        uri = f"memory-lab://message/{_safe_name(message_id)}"
        tags = [item.strip() for item in payload.tags.split(",") if item.strip()]
        message = {
            "id": message_id,
            "uri": uri,
            "created_at": _utc_now(),
            "speaker": payload.speaker.strip() or "user",
            "text": text,
            "tags": tags,
        }
        _write_jsonl(self.messages_path, message)
        query_id = self.store.record_retrieval(
            query=text,
            contexts=[
                {
                    "uri": uri,
                    "context_type": "message",
                    "score": 1.0,
                    "abstract": text[:1000],
                }
            ],
            source="memory_lab_message",
            prompt_included=True,
            metadata={"message_id": message_id, "tags": tags},
        )
        todo = capture_todo_candidate(
            self.workspace,
            source_text=text,
            source_uri=uri,
            source="memory_lab_message",
            metadata={"message_id": message_id, "speaker": message["speaker"], "tags": tags},
        )
        return {"message": message, "query_id": query_id, "todo_candidate": todo}

    def seed_examples(self, count: int) -> dict[str, Any]:
        samples = [
            MessageIn(text="Alice and Bob are working on the billing migration. Need to verify the retry policy tomorrow.", tags="project,billing"),
            MessageIn(text="The last retrieval picked an old distractor memory. Mark this as a failure case for relationship QA.", tags="failure,retrieval"),
            MessageIn(text="When a user asks about people relationships, first find co-mentioned names, then verify evidence before answering.", tags="skill,relationship"),
            MessageIn(text="The API key rotation is due next week and could block deployment if nobody checks the staging secret.", tags="risk,todo"),
            MessageIn(text="For repeated StreamBench-style questions, avoid trusting the first context when supporting facts point elsewhere.", tags="experience,streambench"),
        ]
        created = [self.add_message(samples[index % len(samples)]) for index in range(count)]
        return {"created": created}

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
    section {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: var(--shadow);
      min-width: 0;
    }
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
    <div class="status" id="status">初始化中</div>
  </header>
  <main>
    <div class="left">
      <section>
        <div class="section-head"><h2>发起消息</h2><button class="ghost" id="refreshBtn" title="刷新状态">刷新</button></div>
        <div class="body">
          <div class="row">
            <div><label for="speaker">角色</label><input id="speaker" value="user"></div>
            <div><label for="tags">标签</label><input id="tags" placeholder="project,todo,risk"></div>
          </div>
          <label for="message">消息内容</label>
          <textarea id="message" placeholder="例如：Need to verify the retry policy tomorrow."></textarea>
          <div class="controls" style="margin-top: 10px">
            <button id="sendBtn" title="写入消息并记录一次检索访问">发送并存储</button>
            <button class="secondary" id="seedBtn" title="写入几条内置样例">加入样例</button>
          </div>
          <p class="hint">消息会写入测试 workspace，同时记录 retrieval access；像 need / todo / 需要 这样的内容会触发轻量 todo candidate 捕获。</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>触发整理</h2></div>
        <div class="body">
          <div class="row">
            <div><label for="limitEvents">事件上限</label><input id="limitEvents" type="number" min="0" max="5000" value="200"></div>
            <div><label for="maxClusters">Cluster 上限</label><input id="maxClusters" type="number" min="1" max="200" value="20"></div>
          </div>
          <div class="controls">
            <button id="dreamAll">全部 Dream</button>
            <button class="secondary" id="dreamMemory">记忆整理</button>
            <button class="secondary" id="dreamSkills">Skill 整理</button>
            <button class="secondary" id="dreamTodos">Todo 发掘</button>
          </div>
          <p class="hint">这些按钮只生成报告和候选，不会自动改写长期资产。</p>
        </div>
      </section>
      <section>
        <div class="section-head"><h2>消息列表</h2></div>
        <div class="body"><div class="list" id="messages"></div></div>
      </section>
    </div>
    <div class="right">
      <section>
        <div class="section-head"><h2>当前存储概览</h2></div>
        <div class="body">
          <div class="metrics" id="metrics"></div>
          <p class="path" id="workspace"></p>
        </div>
      </section>
      <section>
        <div class="tabs" id="tabs"></div>
        <div class="body">
          <pre id="jsonView">{}</pre>
        </div>
      </section>
    </div>
  </main>
  <script>
    const state = { data: {}, active: "latest_dream" };
    const tabs = [
      ["latest_dream", "Dream 报告"],
      ["memory_stats", "记忆统计"],
      ["todo_candidates", "Todo 捕获"],
      ["skill_traces", "Skill Trace"],
      ["access_log", "访问日志"],
      ["query_stats", "Query 统计"],
      ["dream_files", "文件路径"]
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
        ["消息", (d.messages || []).length],
        ["记忆条目", asCount(d.memory_stats)],
        ["Todo 候选", (d.todo_candidates || []).length + (summary.todo_cards || 0)],
        ["Skill 候选", summary.skill_proposals || 0],
        ["记忆整理", (summary.memory_cleaning || 0) + (summary.memory_consolidation || 0)],
        ["经验卡片", summary.experience_cards || 0],
        ["风险卡片", summary.risk_cards || 0],
        ["访问事件", (d.access_log || []).length]
      ];
      $("metrics").innerHTML = rows.map(([label, value]) => `<div class="metric"><b>${value}</b><span>${label}</span></div>`).join("");
      $("workspace").textContent = d.workspace ? `Workspace: ${d.workspace}` : "";
    }
    function renderMessages() {
      const messages = (state.data.messages || []).slice().reverse();
      $("messages").innerHTML = messages.length ? messages.map(item => `
        <div class="item">
          <small>${item.created_at || ""} · ${item.speaker || ""} · ${item.uri || ""}</small>
          <p>${escapeHtml(item.text || "")}</p>
          ${(item.tags || []).map(tag => `<span class="pill">${escapeHtml(tag)}</span>`).join("")}
        </div>
      `).join("") : `<p class="hint">还没有消息。</p>`;
    }
    function renderTabs() {
      $("tabs").innerHTML = tabs.map(([key, label]) => `<button class="tab ${state.active === key ? "active" : ""}" data-key="${key}">${label}</button>`).join("");
      document.querySelectorAll(".tab").forEach(btn => btn.onclick = () => {
        state.active = btn.dataset.key;
        render();
      });
    }
    function renderJson() {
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
      setStatus(`已刷新 ${new Date().toLocaleTimeString()}`);
    }
    async function sendMessage() {
      const payload = {speaker: $("speaker").value, tags: $("tags").value, text: $("message").value};
      setStatus("正在写入消息");
      await api("/api/messages", {method: "POST", body: JSON.stringify(payload)});
      $("message").value = "";
      await refresh();
    }
    async function seed() {
      setStatus("正在加入样例");
      await api("/api/seed", {method: "POST", body: JSON.stringify({count: 5})});
      await refresh();
    }
    async function dream(mode) {
      setStatus(`正在运行 ${mode} dream`);
      const payload = {
        mode,
        limit_events: Number($("limitEvents").value || 0),
        max_clusters: Number($("maxClusters").value || 20)
      };
      await api("/api/dream", {method: "POST", body: JSON.stringify(payload)});
      state.active = mode === "todos" ? "latest_dream" : "latest_dream";
      await refresh();
    }
    $("sendBtn").onclick = () => sendMessage().catch(err => setStatus(`写入失败：${err.message}`));
    $("seedBtn").onclick = () => seed().catch(err => setStatus(`样例失败：${err.message}`));
    $("refreshBtn").onclick = () => refresh().catch(err => setStatus(`刷新失败：${err.message}`));
    $("dreamAll").onclick = () => dream("all").catch(err => setStatus(`Dream 失败：${err.message}`));
    $("dreamMemory").onclick = () => dream("memory").catch(err => setStatus(`记忆整理失败：${err.message}`));
    $("dreamSkills").onclick = () => dream("skills").catch(err => setStatus(`Skill 整理失败：${err.message}`));
    $("dreamTodos").onclick = () => dream("todos").catch(err => setStatus(`Todo 发掘失败：${err.message}`));
    refresh().catch(err => setStatus(`初始化失败：${err.message}`));
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())

# Memory Self-Evolution Design

This document tracks the incremental design for memory self-evolution in OpenViking.
Update it before changing code in this area.

## Goals

- Record how memories are retrieved and whether they help downstream answers.
- Feed memory access and feedback signals back into retrieval ranking.
- Consolidate frequently co-accessed memories into higher-level summaries.
- Promote repeated successful workflows into draft skills.
- Keep intermediate benchmark artifacts so retrieval and evolution behavior is inspectable.
- Give every evolution strategy an explicit switch so ablations can compare behavior with and without that strategy.

## Non-Goals

- Do not replace the existing extraction, vector search, graph retrieval, or skill processor.
- Do not require model training for the first version.
- Do not mutate memory body text just because a memory was accessed.

## Architecture

### 1. Evolution Store

Add a lightweight JSONL/JSON store under the configured OpenViking workspace:

- `evolution/access_log.jsonl`: append-only retrieval and feedback events.
- `evolution/memory_stats.json`: per-memory access, feedback, utility, and co-access stats.
- `evolution/drafts/`: generated consolidation summaries and draft skills.

The store is deliberately file-based so it works with local benchmarks and is easy to inspect.

### 2. Retrieval Feedback

Hook into `VikingFS.find/search` after candidate retrieval:

- record query text, candidate URIs, raw semantic score, context type, and rank;
- update access counters and co-access counts for returned memories;
- compute a utility-adjusted score from semantic score, access hotness, and feedback utility;
- keep the original semantic score in metadata when possible.

The first version uses deterministic scoring, inspired by MemRL-style utility filtering but without training.

### 3. Feedback API

Add a small internal API/module that scripts and judges can call after a response:

- positive/negative feedback by query and memory URI;
- judge-correct/judge-wrong feedback for benchmark rows;
- optional free-text reason.

This updates `utility_q` and success counters in `memory_stats.json`.

### 4. Consolidation

Add an offline consolidation script/module:

- find memories that are repeatedly co-accessed;
- create inspectable summary drafts;
- mark stale/low-utility memories as consolidation candidates, not automatic deletes;
- write results to `evolution/drafts/consolidations/*.md`.

The first version can use extractive summaries and URIs. Later versions can call LLM merge prompts.

### 5. Skill Promotion

Add an offline skill promoter:

- cluster repeated successful query patterns;
- produce draft `SKILL.md` files under `evolution/drafts/skills/`;
- keep them as drafts unless explicitly added through `SkillProcessor`.

This avoids silently changing agent behavior during benchmarks.

### 6. Benchmark Scripts

Add dataset-specific scripts:

- `benchmark/streambench/run_streambench_evolution.py`
- `benchmark/evomemory/run_evomemory_evolution.py`

Each script should save:

- imported sessions;
- retrieval traces;
- raw answers;
- judge/feedback events;
- evolution stats snapshots.

## Implementation Order

1. Add `MemoryEvolutionStore` and deterministic utility scoring.
2. Hook retrieval recording and utility rerank into `VikingFS`.
3. Add feedback recording helpers and judge-script integration points.
4. Add consolidation draft generator.
5. Add draft skill generator.
6. Add StreamBench/EvoMemBench dataset fetch and smoke scripts.
7. Add strategy switches, forgetting/downweighting, query-route stats, and skill trace stats.
8. Add full dataset downloaders and ablation experiment runners.

## Strategy Switches

All switches are environment variables. `OPENVIKING_MEMORY_EVOLUTION_DISABLE=1` still disables every memory-evolution side effect.

| Strategy | Switch | Default | Effect |
| --- | --- | --- | --- |
| Access tracking | `OPENVIKING_MEMORY_EVOLUTION_TRACK_ACCESS` | `1` | Record retrieval events, access counts, and co-access counts. |
| Feedback learning | `OPENVIKING_MEMORY_EVOLUTION_FEEDBACK` | `1` | Update utility from judge/user feedback. |
| Utility rerank | `OPENVIKING_MEMORY_EVOLUTION_RERANK` | `1` | Adjust retrieval ordering with utility and hotness. |
| Forget/downweight | `OPENVIKING_MEMORY_EVOLUTION_FORGETTING` | `0` | Suppress low-utility memories by score penalty instead of deleting them. |
| Query route stats | `OPENVIKING_MEMORY_EVOLUTION_ROUTE_STATS` | `1` | Track which retrieval source worked for each query pattern. |
| Skill trace stats | `OPENVIKING_MEMORY_EVOLUTION_SKILL_TRACE` | `1` | Track repeated successful skill/workflow calls for later skill consolidation. |
| Write-through persistence | `OPENVIKING_MEMORY_EVOLUTION_WRITE_THROUGH` | `1` | Persist stats after every update; benchmark batch runs can disable and call `flush()`. |

For experiments, benchmark runners should write the active switch values into their output summaries.

## Module 1: Evolution Store

Files:

- `openviking/retrieve/memory_evolution.py`

Public surface:

- `MemoryEvolutionStore(workspace)`
- `record_retrieval(query, contexts, source, metadata)`
- `record_feedback(query_id, uri, signal, reason)`
- `rerank_contexts(contexts)`
- `snapshot()`

Scoring:

```text
utility_q = smoothed positive feedback - smoothed negative feedback
hotness = log1p(access_count) / log1p(access_count + 10)
final_score = semantic_score + 0.10 * utility_q + 0.05 * hotness
```

Stats are intentionally stored outside memory files in `evolution/memory_stats.json`.
The retrieval hook will call this module in a later commit.

## Module 2: Retrieval Hook

Files:

- `openviking/storage/viking_fs.py`

Hook points:

- graph fast path in `find`;
- vector path in `find`;
- graph fast path in `search`;
- vector aggregate path in `search`.

Behavior:

- Use a lazy `MemoryEvolutionStore` rooted at `OPENVIKING_EVOLUTION_WORKSPACE`, AGFS path, or `.openviking_evolution`.
- If `OPENVIKING_MEMORY_EVOLUTION_DISABLE=1`, skip all evolution side effects.
- Record all returned contexts.
- Rerank memories/resources/skills within each result group using utility/hotness adjusted scores.
- Never fail the search request if evolution recording fails.

## Module 3: Feedback CLI

Files:

- `benchmark/memory_evolution/record_feedback.py`

Purpose:

- Let benchmark and judge scripts update `memory_stats.json` without importing server internals.
- Support direct feedback from CSV rows or explicit URI lists.
- Keep feedback events in `evolution/access_log.jsonl` for auditability.

The first version accepts `--workspace`, `--query`, `--query-id`, `--uris`, `--signal`, and `--reason`.

## Module 4: Consolidation Drafts

Files:

- `benchmark/memory_evolution/generate_consolidation_drafts.py`

Purpose:

- Mine `memory_stats.json` for memories that are repeatedly co-accessed.
- Generate human-readable consolidation candidates under `evolution/drafts/consolidations/`.
- Preserve raw URIs, access counts, feedback counts, utility scores, and abstracts so the draft can be audited.
- Do not delete, merge, or rewrite memories automatically.

The first version uses deterministic extractive drafts. A later LLM merge pass can read these drafts and produce higher-level summary memories.

## Module 5: Draft Skill Promotion

Files:

- `benchmark/memory_evolution/generate_skill_drafts.py`

Purpose:

- Read `evolution/access_log.jsonl` and group repeated successful query patterns.
- Generate draft skills under `evolution/drafts/skills/<skill-name>/SKILL.md`.
- Include trigger examples, supporting memory URIs, and a conservative workflow.
- Keep generated skills disabled until a human reviews and installs them.

The first version promotes only patterns that meet minimum query and success thresholds. It is intended for workflows such as repeated relationship questions over memory, not for one-off facts.

## Module 6: Evolution Benchmark Harnesses

Files:

- `benchmark/streambench/run_streambench_evolution.py`
- `benchmark/evomemory/run_evomemory_evolution.py`
- `benchmark/streambench/data/hotpotqa_distract_test_sample.jsonl`
- `benchmark/evomemory/data/*.json`

Purpose:

- Run small inspectable smoke cases from evolution-oriented datasets.
- Save per-example inputs, retrieved memory traces, raw bot answers, expected answers, feedback events, and evolution snapshots.
- Keep dataset-specific shaping in separate scripts so LoCoMo remains unchanged.
- Allow `--limit` and `--dry-run` so tests can run without large cost or a live bot.

The first StreamBench harness targets the HuggingFace `appier-ai-research/StreamBench` `hotpotqa_distract` split because it contains explicit context, question, and answer fields. The first Evo-Memory harness targets the small JSON tasks from the `zhaosnw/evo_mem` repository.

## Module 7: Strategy Switches and Forgetting

Files:

- `openviking/retrieve/memory_evolution.py`
- `openviking/storage/viking_fs.py`

Purpose:

- Centralize strategy toggles in `EvolutionConfig`.
- Keep access tracking, feedback learning, rerank, route stats, skill trace stats, and forgetting independently ablatable.
- Treat forgetting as reversible suppression: low-utility memories get an `effective_weight`, `suppressed` marker, and score penalty, but their source files are not deleted.
- Record query-pattern route performance so later retrieval can decide whether graph, vector, or hybrid paths are best for a recurring request type.
- Record skill/workflow trace success so repeated trajectories can be consolidated into improved draft skills.

The first forgetting rule triggers only when a memory has enough negative evidence and low utility. This is closer to "deprioritize until revalidated" than irreversible deletion.

For high-volume benchmark streams, `EvolutionConfig.write_through=False` keeps stats in memory and flushes at the end. Runtime services should keep write-through enabled so abrupt process exits do not lose feedback.

## Module 8: Route and Skill Trace Tools

Files:

- `benchmark/memory_evolution/record_skill_trace.py`
- `benchmark/memory_evolution/analyze_route_stats.py`
- `benchmark/memory_evolution/generate_skill_drafts.py`

Purpose:

- Record repeated skill/workflow trajectories with success or failure signals.
- Generate route recommendations from query-pattern feedback, such as preferring graph, vector, or hybrid retrieval for a recurring query family.
- Let skill draft generation incorporate successful trajectory steps, not only query text.

Switches:

- `OPENVIKING_MEMORY_EVOLUTION_ROUTE_STATS=0` disables query route stats.
- `OPENVIKING_MEMORY_EVOLUTION_SKILL_TRACE=0` disables skill trace stats.

The first implementation is deterministic and inspectable. It does not rewrite installed skills; it emits drafts and route reports for ablation runs.

## Module 9: Dataset Download and Ablation Experiments

Files:

- `benchmark/streambench/download_streambench.py`
- `benchmark/evomemory/download_evomemory.py`
- `benchmark/memory_evolution/run_ablation_simulation.py`

Purpose:

- Download full StreamBench splits from HuggingFace into ignored local JSONL files.
- Download/copy the Evo-Memory benchmark JSON files into an ignored local data directory.
- Run deterministic ablation experiments with and without evolution strategies.
- Use dataset feedback as supervision:
  - StreamBench `supporting_facts.title` is positive evidence; distractor context is negative when ranked above support.
  - Evo-Memory `answer`, `category`, and `type` are task feedback labels for repeated workflow/memory patterns.
- Save experiment records that show each trigger:
  - positive/negative feedback update;
  - memory suppression/downweighting;
  - co-access consolidation candidate;
  - route recommendation;
  - skill trace and draft skill generation.

The offline ablation does not replace online bot evaluation. It gives a cheap, deterministic way to compare retrieval/ranking evolution before spending API budget.

## Module 10: Dataset-Specific Strategy Ablation

Files:

- `benchmark/memory_evolution/run_strategy_ablation.py`
- `docs/experiments/memory-evolution-strategy-ablation-zh.md`

Purpose:

- Build one common strategy matrix across LoCoMo, StreamBench, and Evo-Memory.
- Evaluate every strategy independently rather than only comparing baseline with all strategies enabled.
- Record explicit evolution events:
  - retrieval access and co-access;
  - positive/negative feedback;
  - utility rerank score movement;
  - memory suppression/downweighting;
  - route recommendation generation;
  - skill trace aggregation and draft generation.
- Produce a Chinese report that explains where each strategy helps, where it does not, and why.

Dataset shaping:

- LoCoMo:
  - `qa[].evidence` maps to observation evidence ids such as `D1:3`.
  - observation facts with matching evidence are positive memory candidates.
  - non-matching observations and summaries are distractors.
- StreamBench:
  - `supporting_facts.title` marks positive context memories.
  - other HotpotQA contexts are distractors.
- Evo-Memory:
  - `category`, `type`, and `answer` labels define reusable workflow memories.
  - repeated labels are expected to benefit more from feedback and skill-trace evolution.

Strategy matrix:

| Name | Feedback | Rerank | Forgetting | Route Stats | Skill Trace |
| --- | --- | --- | --- | --- | --- |
| `baseline` | off | off | off | off | off |
| `feedback_only` | on | off | off | off | off |
| `rerank_only` | off | on | off | off | off |
| `feedback_rerank` | on | on | off | off | off |
| `feedback_rerank_forgetting` | on | on | on | off | off |
| `route_stats_only` | off | off | off | on | off |
| `skill_trace_only` | off | off | off | off | on |
| `full` | on | on | on | on | on |

`feedback_only`, `route_stats_only`, and `skill_trace_only` may not directly improve retrieval ranking in the same run. Their value is visible in stored supervision signals and generated artifacts.

## Module 11: DSPy Integration Proposal

Files:

- `docs/memory-self-evolution-design.md`
- `benchmark/memory_evolution/export_dspy_training_data.py`

Purpose:

- Analyze whether `D:\xin\Project\dspy` can be used as an optimizer layer for memory and skill evolution.
- Map OpenViking evolution artifacts to DSPy concepts:
  - access/feedback logs -> train/eval examples;
  - skill traces -> DSPy module inputs/outputs;
  - route recommendations -> optimizer search space;
  - consolidation drafts -> candidate generated demonstrations or instructions;
  - benchmark metrics -> DSPy metric functions.

Implementation should remain opt-in. The first step is a design-only proposal unless a later task explicitly asks to wire the local DSPy package into runtime code.

Proposed bridge artifacts:

- `dspy_train.jsonl`: examples derived from successful feedback and skill traces.
- `dspy_eval.jsonl`: held-out examples for LoCoMo/StreamBench/Evo-Memory metrics.
- `dspy_blueprint.json`: optimizer search space and metric definitions.

The bridge should read existing evolution outputs and avoid importing DSPy by default. A later runner can set `PYTHONPATH=D:\xin\Project\dspy` and consume the exported files using the local DSPy package.

## Module 12: Dream Mode

Files:

- `openviking/retrieve/memory_dream.py`
- `benchmark/memory_evolution/run_dream.py`

Purpose:

- Run a full offline "dream" pass over memory, feedback, trace, route, todo, and risk signals.
- Produce inspectable proposals for memory cleaning, memory consolidation, experience abstraction, skill generation/optimization, todo discovery, and risk prediction.
- Support multiple analyzers: deterministic rules for cheap tests, and LLM analyzers for higher-quality abstraction when enabled.
- Keep mutation behind explicit apply policies. The implementation can generate complete proposals, but source memories and installed skills are not changed unless auto-apply is enabled and validations pass.

Configuration:

| Capability | Switch | Default | Output |
| --- | --- | --- | --- |
| Dream mode | `OPENVIKING_DREAM_ENABLE` | `1` | Enables the offline runner. |
| Memory cleaning | `OPENVIKING_DREAM_MEMORY_CLEANING` | `1` | `memory_cleaning_proposals.json` |
| Memory consolidation | `OPENVIKING_DREAM_MEMORY_CONSOLIDATION` | `1` | `consolidation_proposals.json` |
| Experience abstraction | `OPENVIKING_DREAM_EXPERIENCE_ABSTRACTION` | `1` | `experience_cards.json` |
| Skill generation/optimization | `OPENVIKING_DREAM_SKILL_EVOLUTION` | `1` | `skill_proposals.json` and draft `SKILL.md` files |
| Todo discovery | `OPENVIKING_DREAM_TODO_DISCOVERY` | `1` | `todo_cards.json` |
| Risk prediction | `OPENVIKING_DREAM_RISK_PREDICTION` | `1` | `risk_cards.json` |
| Analyzer backend | `OPENVIKING_DREAM_ANALYZER` | `deterministic` | `deterministic`, `llm`, or `hybrid` |
| LLM refinement | `OPENVIKING_DREAM_LLM_REFINE` | `0` | Refines deterministic clusters/proposals with an LLM. |
| Max cluster size | `OPENVIKING_DREAM_MAX_CLUSTER_SIZE` | `20` | Bounds per-cluster context sent to analyzers. |
| Max clusters | `OPENVIKING_DREAM_MAX_CLUSTERS` | `50` | Bounds dream pass size for tests and scheduled runs. |
| Proactive suggestions | `OPENVIKING_DREAM_PROACTIVE_SUGGESTIONS` | `1` | `proactive_suggestions.json` |
| Eval before apply | `OPENVIKING_DREAM_REQUIRE_EVAL` | `1` | Requires validation before auto apply. |
| Auto apply | `OPENVIKING_DREAM_AUTO_APPLY` | `0` | Reserved; first version never mutates source memories. |

Output layout:

```text
<workspace>/evolution/dream/
  dream_runs.jsonl
  latest_report.json
  reports/<run_id>.json
  memory_cleaning_proposals.json
  consolidation_proposals.json
  experience_cards.json
  skill_proposals.json
  todo_cards.json
  risk_cards.json
  proactive_suggestions.json
  apply_plan.json
```

Implementation notes:

- Memory cleaning is driven by negative feedback, suppression, low utility, missing abstracts, and duplicate abstracts.
- Consolidation is driven by co-access pairs and high-access memory groups.
- Experience cards are generated from recurring query patterns, high positive feedback, and repeated route/skill traces.
- Skill proposals are generated from `skill_traces.json` and successful repeated query patterns.
- Todo discovery in the deterministic MVP is keyword/pattern based over recent queries and abstracts.
- Risk prediction is based on repeated negative feedback, suppressed memories, stale open todos, and failed skill traces.
- All artifacts include evidence URIs or source fields so a later LLM pass can explain or refine them without scanning the full memory store.
- The production path is `collect -> cluster -> analyze -> validate -> propose -> optional apply`.
- The low-cost test path uses the same pipeline with `OPENVIKING_DREAM_ANALYZER=deterministic`, small `--limit`, and auto-apply disabled.

## Module 13: Dream Clustering and Todo Capture

Files:

- `openviking/retrieve/memory_dream.py`
- `openviking/storage/viking_fs.py`

Purpose:

- Add the multi-view clustering discussed for heterogeneous memories:
  - keyword/topic clusters;
  - entity/person/project clusters;
  - task-intent clusters;
  - question-type clusters;
  - co-access clusters;
  - feedback-competition clusters;
  - timeline-window clusters;
  - graph/community clusters over the co-access graph;
  - skill-trace clusters.
- Add the six experience abstraction routes:
  - task experience;
  - question-type experience;
  - failure-mode experience;
  - success-path experience;
  - entity/domain experience;
  - contrastive success-vs-failure experience.
- Add lightweight todo capture at memory-write time. This is separate from Dream's offline todo review:
  - online/lightweight path records `todo_candidates.jsonl` when written memory content contains task/deadline/blocker language;
  - offline Dream reads candidates, deduplicates, links evidence, and emits `todo_cards.json`.

Configuration:

| Capability | Switch | Default |
| --- | --- | --- |
| Todo capture on memory write | `OPENVIKING_DREAM_TODO_CAPTURE_ON_WRITE` | `1` |
| Keyword clusters | `OPENVIKING_DREAM_CLUSTER_KEYWORD` | `1` |
| Entity clusters | `OPENVIKING_DREAM_CLUSTER_ENTITY` | `1` |
| Task clusters | `OPENVIKING_DREAM_CLUSTER_TASK` | `1` |
| Question clusters | `OPENVIKING_DREAM_CLUSTER_QUESTION` | `1` |
| Co-access clusters | `OPENVIKING_DREAM_CLUSTER_COACCESS` | `1` |
| Feedback-competition clusters | `OPENVIKING_DREAM_CLUSTER_FEEDBACK` | `1` |
| Timeline clusters | `OPENVIKING_DREAM_CLUSTER_TIMELINE` | `1` |
| Graph/community clusters | `OPENVIKING_DREAM_CLUSTER_GRAPH` | `1` |
| Skill clusters | `OPENVIKING_DREAM_CLUSTER_SKILL` | `1` |

The write-time todo capture must stay cheap: no LLM, no vector search, and no mutation to the original memory. It only appends an auditable candidate with evidence URI and confidence.

## Module 14: Dream Package Refactor

Files:

- `openviking/retrieve/memory_dream/__init__.py`
- `openviking/retrieve/memory_dream/config.py`
- `openviking/retrieve/memory_dream/utils.py`
- `openviking/retrieve/memory_dream/todo.py`
- `openviking/retrieve/memory_dream/clusters.py`
- `openviking/retrieve/memory_dream/proposals.py`
- `openviking/retrieve/memory_dream/cleaning.py`
- `openviking/retrieve/memory_dream/consolidation.py`
- `openviking/retrieve/memory_dream/experience.py`
- `openviking/retrieve/memory_dream/skills.py`
- `openviking/retrieve/memory_dream/todo_cards.py`
- `openviking/retrieve/memory_dream/risks.py`
- `openviking/retrieve/memory_dream/proactive.py`
- `openviking/retrieve/memory_dream/engine.py`

Purpose:

- Replace the single large `memory_dream.py` module with a package.
- Keep public imports stable: `from openviking.retrieve.memory_dream import DreamConfig, DreamEngine, capture_todo_candidate`.
- Put common types/configuration in small shared modules.
- Keep each core capability isolated:
  - `clusters.py` builds multi-view dream clusters;
  - `proposals.py` aggregates capability-specific proposal builders;
  - `cleaning.py`, `consolidation.py`, `experience.py`, `skills.py`, `todo_cards.py`, `risks.py`, and `proactive.py` each implement one Dream capability;
  - `todo.py` handles write-time lightweight todo capture;
  - `engine.py` orchestrates collect -> cluster -> propose -> persist.
- Preserve deterministic behavior and low-cost tests while keeping LLM/hybrid analyzer extension points in the config.

# Memory Evolution Ablation - 2026-05-21

## Inputs

- StreamBench full download: `benchmark/streambench/full_data/`
  - Main offline run used `hotpotqa_distract__test.jsonl` with 1500 cases.
  - All HuggingFace configs/splits were downloaded locally and ignored by git.
- Evo-Memory full download: `benchmark/evomemory/full_data/`
  - 105 cases across AIME, AlfWorld, BabyAI, GPQA Diamond, MMLU-Pro, and ToolBench.
- Experiment record: `result/memory_evolution_ablation_full/experiment_record.json`

## Compared Settings

Baseline:

- access tracking on;
- feedback learning off;
- utility rerank off;
- forgetting off;
- route stats off;
- skill trace off.

Evolution:

- access tracking on;
- feedback learning on;
- utility rerank on;
- forgetting on;
- route stats on;
- skill trace on;
- write-through off during the batch run, then flushed at the end.

## Feedback Use

- StreamBench HotpotQA:
  - `supporting_facts.title` was treated as positive retrieval evidence.
  - Distractor contexts ranked above support were treated as negative evidence.
- Evo-Memory:
  - `answer`, `category`, and `type` were used as workflow/memory feedback labels.
  - Repeated task patterns generated skill traces.

## Metrics

| Metric | Baseline | Evolution | Delta |
| --- | ---: | ---: | ---: |
| Cases | 1605 | 1605 | 0 |
| Top-1 relevant rate | 0.183178 | 0.226791 | +0.043613 |
| MRR | 0.427084 | 0.449778 | +0.022694 |

## Trigger Summary

- Feedback updates: 1605 cases.
- Suppressed/downweighted memories: 2.
- Co-access consolidation candidates: 28.
- Query route patterns: 1604.
- Skill traces: 31.

## Interpretation

The offline evolution run improved top-1 ranking and MRR. The gain is modest because most StreamBench HotpotQA entities are one-off, so feedback has limited opportunity to accumulate across repeated cases. Evo-Memory contributes more repeated workflow labels, which is why skill traces are visible even in this mixed run.

Forgetting triggered only when the same low-utility memory collected enough negative feedback. This is expected because the implementation treats forgetting as reversible suppression, not deletion.

Generated artifacts to inspect:

- `result/memory_evolution_ablation_full/evolution_workspace/evolution/memory_stats.json`
- `result/memory_evolution_ablation_full/evolution_workspace/evolution/query_stats.json`
- `result/memory_evolution_ablation_full/evolution_workspace/evolution/skill_traces.json`
- `result/memory_evolution_ablation_full/evolution_workspace/evolution/drafts/`

## Next Experiment Ideas

- Run online bot evaluation with `OPENVIKING_EVOLUTION_WORKSPACE` pointed to the same workspace as the server process.
- Add a real route selector that reads query route recommendations before choosing graph/vector/hybrid retrieval.
- Add an LLM consolidation pass that reads draft consolidation candidates and writes reviewed summary memories.
- Add skill installation gating, where repeated successful draft skills can be promoted only after a human review or a held-out benchmark improves.

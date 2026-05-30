# Memory Lab (Overview + Dream Tabs) Design

## Current behavior status
- LoCoMo import should only read `conversation` turns from `benchmark/locomo/data/locomo10.json`.
- LoCoMo `question` fields are **not** used for memory ingestion.
- Memory query is a dedicated test API entry where user issues a manual question and inspects retrieved memories.

## Data import
- `POST /api/import_dataset`
  - `dataset=locomo`: import each session turn text from `conversation` as individual memory units.
  - `dataset=streambench`: import sampled examples from streambench sample file.
  - `dataset=evomemory`: import sampled examples from local evomemory json files.

## Memory query APIs
- `POST /api/query_memory`
  - Input: `query`, optional `top_k`, optional `dataset_filter`.
- `POST /api/ask_memory`
  - Alias endpoint, same payload and output behavior as `query_memory`.
- Response:
  - `query_id`, `query`, `count`, `return_count`, `results` (sorted by score).
  - Each result includes `uri`, `speaker`, `score`, `hit_count`, `has_substring`, `created_at`, `text`, `tags`.
- Side effect:
  - A retrieval event is written by `MemoryEvolutionStore.record_retrieval`.

## UI placement
- Keep existing Dream controls.
- Add an explicit user query section **directly under Dream Controls**:
  - Test query textarea
  - Top-K
  - Dataset filter
  - `Run Memory Query` button
  - result panel for latest query output
- This section is used for testing retrieval only; dataset QA fields are not used here.

## Verification
- Confirm LoCoMo import count is controlled by `limit`.
- Verify query returns only memories from imported raw turns.
- Verify repeated questions can be run repeatedly without affecting ingested corpus.

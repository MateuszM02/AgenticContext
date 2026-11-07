---
id: mem_7bafb47e7908
created: "2026-10-24T15:52:36.075Z"
last_retrieved: "2026-10-24T15:52:36.075Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [preference, style, testing]
emotional_valence: neutral
schema_fit: 0.5
source: cli
outcome_score: null
outcome_positive: 0
outcome_negative: 0
conflicts_with: []
pinned: false
confidence: verified
parents: []
starred: false
trace_outcome: null
source_session_id: null
kind: distilled
scope: null
owner: null
artifact_ref: null
valid_from: "2026-10-24T15:52:36.075Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Keep changes compact and limit long test runs

MateuszM02 dislikes large line counts (asked to cut ~4000 added lines) and long series of eval/benchmark runs. Prefer compact code that keeps only what measurably helps, few high-value regression tests, and one final eval run rather than repeated grids. Local-only AI (no cloud LLM calls); model choices offered as small/balanced/best profiles with best as default, GPU when available.

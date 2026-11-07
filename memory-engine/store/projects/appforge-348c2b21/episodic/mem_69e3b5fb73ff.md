---
id: mem_69e3b5fb73ff
created: "2026-10-24T15:52:36.023Z"
last_retrieved: "2026-10-24T15:52:36.023Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pitfall, mcp, stdout, reporadar]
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
valid_from: "2026-10-24T15:52:36.023Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

RepoRadar's logger writes to stdout directly, bypassing the console redirect

upstream/src/lib/logger.ts uses process.stdout.write for info lines, which would put non-JSON lines on the MCP stdio channel. scripts/build-reporadar.mjs rewrites process.stdout.write -> process.stderr.write in upstream files at bundle time; tests/reporadar-shim.test.ts checks the bundle. Fixed in 0.1.6.

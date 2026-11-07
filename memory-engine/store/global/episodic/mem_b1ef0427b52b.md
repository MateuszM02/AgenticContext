---
id: mem_b1ef0427b52b
created: "2026-11-07T21:41:04.568Z"
last_retrieved: "2026-11-07T21:41:04.568Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pitfall, claude-code, mcp, connectors, agensi]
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
valid_from: "2026-11-07T21:41:04.568Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

deniedMcpServers is a hard block, not "off by default"

To keep a connector (for example Agensi) off by default but easy to turn on, don't use deniedMcpServers: only a settings edit undoes it, and the user objected to it.

- **Desktop app:** follows the claude.ai connector toggle (claude.ai/customize/connectors).
- **Terminal:** shows a disabled connector as needsAuth, with no tools and no instructions, and `/mcp` connects it. `claude mcp list` can still say "Connected", so check a real session instead.

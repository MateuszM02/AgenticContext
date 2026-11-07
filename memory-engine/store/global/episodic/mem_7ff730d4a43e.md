---
id: mem_7ff730d4a43e
created: "2026-11-07T21:41:04.371Z"
last_retrieved: "2026-11-07T21:41:04.371Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pitfall, claude-code, skills, sync]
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
valid_from: "2026-11-07T21:41:04.371Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Standalone claude.ai skills sync without their scripts/ folder

Skills uploaded on their own to the claude.ai account reach Claude Code with only SKILL.md, not scripts/. If a skill needs scripts (for example check-repo/health.py or find-repo/search.py), ship it inside an account plugin's skills/ folder, and delete the standalone copy so the skill isn't listed twice.

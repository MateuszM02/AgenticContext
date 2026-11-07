---
id: mem_d1252a9ff5ce
created: "2026-11-01T21:06:08.078Z"
last_retrieved: "2026-11-01T21:06:08.078Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [decision]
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
valid_from: "2026-11-01T21:06:08.078Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Repo-finder pack: two skills only; a workflow-only skill whose trigger overlaps another is never picked

2026-11-01, commit 014af41. Dropped reuse-before-build: it had no script and its trigger ("about to build something") was already in find-repo's description, so agents always chose find-repo; its depend/fork/borrow/build advice is now one line in find-repo's answer step. Kept check-repo: find-repo calls it to confirm projects added from memory and to compare the shortlist, and it has its own requests ("is X maintained?", "A vs B"). README rewritten in the Agensi listing style (About, How the search works, skills, Who it is for, How it is built, Results, Known limitations, FAQ).

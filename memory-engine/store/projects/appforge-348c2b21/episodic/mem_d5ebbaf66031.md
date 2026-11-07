---
id: mem_d5ebbaf66031
created: "2026-11-02T18:51:18.458Z"
last_retrieved: "2026-11-02T18:51:18.458Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson]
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
valid_from: "2026-11-02T18:51:18.458Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Repo-finder: measure each search group's unique finds before cutting; rule searches stay, topic lookups go

2026-11-02, commit ff3f2e6 (MateuszM02/Agensi). From cached answers on all 60 needs (282 of 317 right projects fetched), right projects only one group finds: rule searches from the user's words 56 (7.1 calls/request), rounds 2-3 25 (6.7), agent words 24 (4.9), agent topics 20 (3.4), topic lookups 3 (5.6 incl. 3.4 REST). Per template, unique finds: main word by stars 13, quoted phrases 6, plain two-word 2; three-word, multi-word by stars, "alternative to X", x2y names 0. Removing the lookups and the zero templates, and not re-searching an agent topic: live result 27.7 -> 20.1 calls per request, fetched 5 lost / 1 gained, 300-line recall unchanged or better (main 84.6 -> 85.2, niche 88.3 = 88.3, niche top 60 65 -> 75). The cache-based estimate (rounds 2-3 held fixed) predicted -4 projects and 20.0 calls: such estimates are reliable here. Harness: --agent-from <tag> reuses earlier agent words so no model is asked; hide claude from PATH to make sure. Pools made before an instruction change keep their old agent answers (fetch skips existing pools).

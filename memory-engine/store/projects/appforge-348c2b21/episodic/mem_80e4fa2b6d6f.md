---
id: mem_80e4fa2b6d6f
created: "2026-11-02T19:19:22.959Z"
last_retrieved: "2026-11-02T19:19:22.959Z"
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
valid_from: "2026-11-02T19:19:22.959Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Refactor the repo-finder scripts safely: byte-identical output on cached answers

2026-11-02, MateuszM02/Agensi commit b47f676. To prove a search.py refactor changes nothing, load the old version (git show HEAD:...) and the new one as modules, point both gh() at the harness's cached GitHub answers only (no network), and compare build_queries, collect() pools, search counts and render(select()) text for all 60 gold needs (16 s). health.py: run old and new on the same 5 repos live and cmp the output. Agensi's free python-best-practice-checker skill (load with get_skill, run its scripts/python-audit.py unchanged from a temp file, then delete) took search.py from C to B; its "+=" check flags list extends and float sums. Readability (type hints, docstrings, compiled regexes, named helpers) grew the scripts from ~25 to ~32 KB, past Agensi's 20 KB per-script guideline for search.py (23.6 KB).

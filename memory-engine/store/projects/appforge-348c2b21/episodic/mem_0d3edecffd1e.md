---
id: mem_0d3edecffd1e
created: "2026-10-30T21:25:25.912Z"
last_retrieved: "2026-10-30T21:25:25.912Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [fact, agensi, skill, repo_search]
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
valid_from: "2026-10-30T21:25:25.912Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Light repo-finder skill pack prototype lives in agensi/repo-finder (Oct 2026)

agensi/repo-finder in the AppForge repo is an Agensi-ready SKILL.md pack: find-repo (scripts/search.py, Python standard library, gh api only, prints ~300 candidates for the agent to judge), check-repo (scripts/health.py, health and risk flags for 1-5 repos), and reuse-before-build (workflow only). Lessons from building it: several GitHub GraphQL searches in one request return HTTP 502, so send one search per call, ten in parallel. Windows consoles need sys.stdout.reconfigure(encoding="utf-8"). Discovered topics must have every word from the need and more than one word (single words like whole, block, model are too broad). Word matching needs light stemming (blocker/block, scraper/scrape) and an ads -> ad/adblock synonym: pi-hole moved from position 570 to 31. Order releases by CREATED_AT DESC, because the default order is not by date. Smoke test: RSS reader 6/6, ads 3/4, scraping 5/6, transcription 6/7, wordy leaderboard request 1/6. Not yet published; no full 50-prompt eval of the Python script.

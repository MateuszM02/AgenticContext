---
id: mem_63e2fec5e403
created: "2026-10-24T15:52:35.846Z"
last_retrieved: "2026-10-24T15:52:35.846Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [decision, reporadar, repo_search, architecture]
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
valid_from: "2026-10-24T15:52:35.846Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

repo_search uses AppForge's own pipeline on top of unedited RepoRadar modules

RepoRadar's runSearch assumes a cloud LLM writes the GitHub queries; in NO_LLM_MODE its heuristic searched "app converts pdf" and returned junk (baseline nDCG@10 0.27). AppForge now runs RepoRadar/headless/pipeline.ts: LLM-free fetch (fetch.ts: stoplist, synonyms, "X to Y" phrases, GitHub topics, paged GraphQL, 500-2000 repos) -> MiniLM embedding gate -> cross-encoder -> upstream enrichment + listwise prompt on a local LLM (openai-local.ts, node-llama-cpp; the `openai` import is redirected there, dummy OPENROUTER_API_KEY only flips upstream's switch). Upstream files stay unedited. Quality check: node scripts/eval-search.mjs over tests/search-gold.json.

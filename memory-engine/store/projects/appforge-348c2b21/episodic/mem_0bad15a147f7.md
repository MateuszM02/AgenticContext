---
id: mem_0bad15a147f7
created: "2026-10-27T19:34:11.425Z"
last_retrieved: "2026-10-27T19:34:11.425Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, repo_search, fetch, topics, performance]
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
valid_from: "2026-10-27T19:34:11.425Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

repo_search second fetch round: pick topics by popularity blend and topic similarity, start early

Topics counted over the 30 most-similar repos gave noise (c, data, svg, devops, near-duplicate spellings) and nothing for "transcribe audio": small exact-name repos have few curated topics. Counting over the 30 best by the shortlist blend (0.65 similarity + popularity), at least 2 repos each, dropping spelling variants of searched topics, and keeping the more need-like half by the topic name's own embedding raised best from 0.68 to 0.70 (worst prompt 0.17 -> 0.25, pool recall 0.81 -> 0.86, shortlist ceiling 0.86 -> 0.91); transcribe +0.15, JS charts +0.14, Notion +0.11, RSS -0.11 (rsshub topic). Starting round 2 from round 1's first pages (fetchPool onFirstPages) changed no nDCG and hid it behind the further pages: live best search 71 s -> 51 s together with the reranker prefix reuse and preloading the models during the fetch. The final top 10 come from shortlist positions up to 148 (small's third reserved for the most-starred, positions 100-149), so keep K=150. About 22 s of every search is GitHub (fetch plus upstream's evidence query).

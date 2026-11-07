---
id: mem_01bbfb83db4b
created: "2026-10-24T15:52:35.969Z"
last_retrieved: "2026-10-24T15:52:35.969Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pitfall, eval, performance]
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
valid_from: "2026-10-24T15:52:35.969Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Timing runs are wrong when another session runs models on the same machine

The first cascade eval showed 30 s embedding and 35 s reranking; in isolation they took 2.2 s (2000 MiniLM embeddings) and 2.8 s (60 mxbai-base reranks). Another session was benchmarking 4B LLMs at the same time. Measure speed only on an idle machine, and separate GitHub time (README GraphQL fetch was 28 s of a "rerank" stage) from model time.

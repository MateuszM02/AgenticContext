---
id: mem_22b2d2ff96de
created: "2026-10-27T19:34:11.367Z"
last_retrieved: "2026-10-27T19:34:11.367Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, repo_search, performance, reranker, node-llama-cpp]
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
valid_from: "2026-10-27T19:34:11.367Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Speeding up node-llama-cpp GGUF reranking: reuse the shared prefix; parallel contexts do not help

node-llama-cpp's LlamaRankingContext.rankAll scores documents one at a time and erases the whole context before each, so Qwen3-Reranker's ~75-token instruction plus the query is recomputed for every document (repo texts are only ~31 tokens). Evaluating the shared prefix once (context._getEvaluationInput, _sequence.evaluateWithoutGeneratingNewTokens, then erase from the prefix end per document and read _llamaContext._ctx.getEmbedding) cut 150 documents from 19.3 s to 12.6 s (4B) and from 4.8 s to 3.7 s (0.6B) on an RX 6800. The scores are not identical: up to 0.06 apart, on CPU too, because llama.cpp's ranking lets prefix tokens see the document. nDCG on the 20-prompt eval was unchanged (best 0.70, worst prompt 0.25 -> 0.32). Running 2 or 4 ranking contexts in parallel gave no speedup, because the GPU serializes them. Implemented in RepoRadar/headless/encoders.ts with a fallback to rankAll; APPFORGE_RERANK_PREFIX=off disables it.

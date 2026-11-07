---
id: mem_15b9891b8dec
created: "2026-10-27T20:36:34.968Z"
last_retrieved: "2026-10-27T20:36:34.968Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, repo_search, reranker, zerank, eval]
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
valid_from: "2026-10-27T20:36:34.968Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

zerank rerankers via yes-logit: zerank-1-small matches Qwen3-4B, zerank-2 ties it (Oct 2026)

zeroentropy/zerank-1-small (1.7B) and zerank-2 (4B), both Apache-2.0 Qwen3 fine-tunes, score with sigmoid(logit("Yes")/5) after a Qwen chat prompt (system = query, user = document, then <|im_start|>assistant). Their GGUFs (keisuke-miyako Q4_K_M) have no llama.cpp rank head, so encoders.ts runs them in a plain causal context with prefix reuse (exact) and reads the logit via controlledEvaluate. Results on the 20-prompt eval at rerankWeight 0.35: zerank-2 (pool 2000) 0.74 vs Qwen3-Reranker-4B 0.70 (+0.04 +- 0.05, not significant; traps 0 vs 2; same 11.5 s and 2.5 GB). zerank-1-small (pool 1000) 0.69 vs Qwen3-0.6B 0.61 (+0.08 +- 0.07) and level with the 4B; both a Qwen3-4B judge and a zerank-2 judge prefer it to the 0.6B. It takes 8.9 s per 150 repos. Judges favour their own family, so use two judges from different families. Pool 2000 vs 1000 gave identical top 10s on 18 of 20 prompts with zerank-1-small. Not runnable: the Ettin rerankers (sentence-transformers head modules are missing from ONNX/GGUF), Prism-Qwen3.5-0.8B; R3-rerank-0.6b was weak (0.58 on 3 prompts).

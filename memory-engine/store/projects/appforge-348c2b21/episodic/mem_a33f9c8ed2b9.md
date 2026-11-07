---
id: mem_a33f9c8ed2b9
created: "2026-10-27T20:14:23.526Z"
last_retrieved: "2026-10-27T20:14:23.526Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pitfall, repo_search, eval, reranker]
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
valid_from: "2026-10-27T20:14:23.526Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

nDCG on sparse labels hid a reranker that lets famous unrelated repos in; judge precision too

With its raw scores, gte-reranker-modernbert-base scored a higher nDCG than Qwen3-Reranker-0.6B on the 20-prompt eval (0.64 vs 0.61), but Qwen3-Reranker-4B judged 23% of its top 10 off-topic (codex and oh-my-zsh for a Kubernetes TUI need, hugo for a Notion alternative), against 6% for the 0.6B. nDCG rewards labelled answers near the top and barely penalizes unlabelled junk in the other slots. A spot-check confirmed the judge's verdicts. Paired per-prompt differences of +-0.03 nDCG between rerankers were noise (95% CI +-0.07, sign test p=0.8); only Qwen3-4B vs 0.6B was clear (+0.09 +- 0.05, 14/18, p=0.03). Always report judged precision (on-topic / off-topic share of the top 10) and paired statistics next to nDCG. Scratchpad judge.mjs (Qwen3-4B judge; same family as the 0.6B, so biased toward it).

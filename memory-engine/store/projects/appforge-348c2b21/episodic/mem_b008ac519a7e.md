---
id: mem_b008ac519a7e
created: "2026-11-01T18:25:26.918Z"
last_retrieved: "2026-11-01T18:25:26.918Z"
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
valid_from: "2026-11-01T18:25:26.918Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Repo-finder skill: model-free filter + PRF + names tier; 5k-token list, same recall

2026-11-01, commits b1b8067 + c9b0f9d (pushed). search.py drops lists/tutorials/courses (regex on name, description, topics; exempt when the need says list/track/resource...), adds the 12 words the 50 best matches share to BM25 (pseudo-relevance feedback, weight 0.4), prints 100 full lines (description 70 chars, 2 topics) + 200 names-and-stars: ~5.0k tokens, vs 11.9k originally. Offline harness scripts/eval-repo-finder.py (cached gh answers, even prompts tune, odd held out). Held-out: gold in list 0.71 -> 0.74. Isolated Sonnet on the 150+150 version (7k tokens): nDCG@10 0.83 -> 0.85 (14 wins, 4 losses), input 18.2k -> 11.7k tokens; the 100+200 version holds the same repos but was not model-judged (the user ran out of usage). Costs per field: full line ~40 tokens (35 with desc 70/2 topics), names-only entry ~7. List length matters more than format: 150 entries keep 0.69 of gold, 200 0.72, 300 0.74. What did not help: phrase bonus (hurt), "A to B" direction penalty, other field weights, dropping the most-starred share (hurt), a 3,000 pool (under 1 gold repo in 50 needs for ~10 s more).

---
id: mem_b6e77ff3e41d
created: "2026-10-30T18:32:14.278Z"
last_retrieved: "2026-10-30T18:32:14.278Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, repo_search, fetch, eval]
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
valid_from: "2026-10-30T18:32:14.278Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Don't gate the most-starred shortlist slots by similarity; topic-based anchors are neutral overall

Small profile, 50-prompt eval (Oct 2026). Restricting the most-starred third of the 150 shortlist to the more similar quarter of the pool raised judged precision (on-topic 64% -> 80%, off-topic 11% -> 2%) but cut nDCG by 0.145 +- 0.056 (36 of 50 prompts worse): famous right answers often have short or vague descriptions (uhabits, the right habit tracker), so the starred slots must not depend on similarity. Reverted. Ordering query anchors by GitHub topicality (a word is generic when topic:word, plural included, covers under 0.5% of the repos that mention it AND under 3,000 repos; git has 68k topic repos at a 0.0049 share, so it must stay specific) fixed "keeps track of ... LLMs" (keep -> llm) and helped rust HTTP (+0.17) and pandas alternative (+0.15). But other prompts lost as much (finances -0.33, web to PDF -0.34, home automation -0.27): -0.018 +- 0.026 overall, i.e. neutral. Judged precision and nDCG can move in opposite directions, so watch both.

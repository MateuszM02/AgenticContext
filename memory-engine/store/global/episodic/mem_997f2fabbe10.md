---
id: mem_997f2fabbe10
created: "2026-10-28T18:54:04.272Z"
last_retrieved: "2026-10-28T18:54:04.272Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, browser, shopping, research]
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
valid_from: "2026-10-28T18:54:04.272Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Shopping research with AppForge browser: compact sources that work

Price/hardware comparison research:
- Price aggregators: Python urllib with a desktop browser User-Agent often works without a browser; check JSON-LD product metadata (`lowPrice`, `highPrice`, `offerCount`) and watch for fallback results when a category has no match.
- Review/benchmark sites: static pages are often fetchable with urllib; inspect paginated specs/pros/cons directly.
- Web search: HTML search endpoints through a browser give compact results; plain urllib hits CAPTCHAs after 2-3 queries. Do not solve CAPTCHAs.
- Retailers with dynamic spec panels: use the manufacturer spec page when snapshot drawers do not expand.
- Tier-list search boxes: search by series name rather than brand+series, and wait for async table hydration before reading.

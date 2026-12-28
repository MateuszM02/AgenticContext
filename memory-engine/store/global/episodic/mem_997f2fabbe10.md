---
id: mem_997f2fabbe10
created: "2026-10-28T18:54:04.272Z"
last_retrieved: "2026-10-28T18:54:04.272Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [lesson, browser, shopping, psu, x-kom, ceneo]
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

Price/hardware comparison research (e.g., PSU benchmarks & aggregators):
- Ceneo: Python urllib with a desktop browser User-Agent works without the browser. Search URL ceneo.pl/<Category>;szukaj-<words+joined>;0112-0.htm sorts cheapest first. Each listing row has data-productid, data-Price and data-product-name. A product page /<id> carries JSON-LD with lowPrice, highPrice and offerCount (number of shops). When a category has no match, Ceneo falls back to all categories (cosmetics etc.), which means the item is not sold.
- hwbusters.com: fetchable with urllib. The tier list is at /best_picks/best-atxv3-pcie5-ready-psus-picks-hardware-busters/. Reviews are /psus/<slug>/ with numbered pages; the last page has Pros/Cons and page 1 has Warranty/Cooling.
- Web search: html.duckduckgo.com through the AppForge stealth browser gives compact results. Plain urllib to it hits a CAPTCHA after 2-3 queries. Do not solve the CAPTCHA.
- x-kom: price filter params work, but its spec panel does not expand in snapshots, so use the manufacturer spec page instead.
- psutierlist.org: its search box matches series names, not brand+series. Wait for the data to load (the list shows 0/0 until then).

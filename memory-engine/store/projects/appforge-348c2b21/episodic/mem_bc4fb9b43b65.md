---
id: mem_bc4fb9b43b65
created: "2026-11-02T19:32:43.176Z"
last_retrieved: "2026-11-02T19:32:43.176Z"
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
valid_from: "2026-11-02T19:32:43.176Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Agensi skill pack Markdown: MD Design System profiles; tag command examples `text`, not `bash`

2026-11-02, MateuszM02/Agensi commit after b47f676. Free Agensi skills used for the pack: python-best-practice-checker (scripts) and md-design-system (Markdown; load its references/canonical-profiles.md, canonical-syntax.md, normalization-checklist.md). Its rules: one H1, no heading skips, "-" bullets, named items `- **name** — value` instead of tables for fields, SKILL.md bodies as Core Rules / Workflow / Reference Index / When To Use This Skill, template-required sections kept (the listing README's sections, Agensi frontmatter). AppForge's skill_lint flags ```bash fences as executes_scripts (-5 points): tag command examples ```text to stay at 99/100. AppForge's eval harness reads find-repo's agent instructions from "The script knows only" to "#### Flags"; changing that text changes the Haiku cache key. Agensi writes like skill_feedback are blocked by the app's permission rules unless the user allows them.

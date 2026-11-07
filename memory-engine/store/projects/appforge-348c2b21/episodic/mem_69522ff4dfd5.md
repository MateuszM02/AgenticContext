---
id: mem_69522ff4dfd5
created: "2026-10-30T21:03:52.738Z"
last_retrieved: "2026-10-30T21:03:52.738Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [fact, agensi, skills, distribution]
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
valid_from: "2026-10-30T21:03:52.738Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

Agensi.io skill marketplace: what a skill package may contain (Oct 2026)

agensi.io sells SKILL.md skills (single skill, a pack of 2-50 skills, or bundles), delivered to buyers' agents through its MCP connector (mcp.agensi.io); creators keep 70%. Only SKILL.md and text files reach the buyer: up to 200 text files and 6M characters per listing. A ZIP may be at most 50 MB and 1,000 files. It may not bundle dependencies (list them in requirements.txt or package.json) or contain executables (exe, dll, so, wasm, jar...). Plugins, hooks, slash commands and MCP server settings cannot be sold: for an MCP server, sell a skill that teaches agents to use it and list the server under "Needs access to". Scripts are allowed: the buyer's agent writes each one unchanged to a temporary file, runs it and deletes it, so every script must be self-contained (data inside the script, no reading other package files), with under about 20 KB of logic each. An 8-point scan (file structure, file types, dangerous commands, secrets, environment variables read near network calls, network access audit, obfuscation, prompt injection) is followed by human review. Frontmatter fields: name, description, plus summary, version, tags, keywords, use_cases, docs_url.

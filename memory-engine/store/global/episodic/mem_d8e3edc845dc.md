---
id: mem_d8e3edc845dc
created: "2026-11-02T20:39:09.775Z"
last_retrieved: "2026-11-02T20:39:09.775Z"
retrieval_count: 0
strength: 1
half_life_days: 365
layer: episodic
tags: [pattern, testing, haiku, skills, repo-finder]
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
valid_from: "2026-11-02T20:39:09.775Z"
superseded_by: null
extracted_from: null
dag_level: 0
dag_parent_id: null
origin_project: ""
---

End-to-end skill test on Haiku: claude -p in an empty folder with only .claude/skills

2026-11-02. Put SKILL.md and scripts in <tmp>/.claude/skills/<name>/ and run `git init` in it. Run with CLAUDE_CODE_DISABLE_AUTO_MEMORY=1:
`claude -p "/find-repo <need>" --model claude-haiku-5-5 --setting-sources project --strict-mcp-config --mcp-config '{"mcpServers":{}}' --no-session-persistence --tools "Bash,Read,Skill" --allowedTools "Bash(python *)" "Bash(gh *)" "Read" "Skill" --output-format stream-json --verbose`
That loads only the project skills: no user skills, CLAUDE.md, memory or MCP. Then delete the folder. Read the tool calls from the stream-json with PYTHONIOENCODING=utf-8, because the Windows console is cp1250 and crashes on the check mark gh prints.
Bookmark example on Repo Finder 1.1: 6 turns, about 65 s, about 88k input tokens (mostly cache reads), about 4k output. It ran 21 searches over 1,619 repos and gave good picks (karakeep, linkwarden, ArchiveBox, wallabag, linkding, shiori, omnom).
Quirks seen:
- A compound `gh auth status && python ... > file` is refused under these allowedTools ("Contains simple_expansion"); the agent retries with single commands.
- Haiku put a project name (singlefile) into --also, against the skill's rule.

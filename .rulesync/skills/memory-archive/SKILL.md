---
name: memory-archive
description: Lessons and decisions from AppForge memory. Use for Claude Code setup (plugins, hooks, skills, MCP scopes, startup context), repo_search, rerankers, the repo-finder skills, Agensi packaging, Haiku skill tests, or shopping research in Poland, or when the user refers to an earlier finding.
---

Read `references/INDEX.md`, which has one line per entry: kind, title, file. Open only the entries that match the task.

This is a read-only snapshot taken when `install.py` last ran, so verify claims against current code. Use the live shared `agent-memory` CLI (`APPFORGE_MEMORY_DIR` or `~/backup321/common/agentic-memory`) across Claude, Antigravity, and Gemini without enabling an MCP server:

- `agent-memory recall "<query>"` — BM25 + strength-ranked search
- `agent-memory read <id>` — read full memory entry
- `agent-memory write --kind <preference|lesson|decision|fact|pattern|pitfall> --title "<title>" --body "<body>"` (merges `>=0.85` duplicates)
- `agent-memory update <id> [--title ...] [--body ...]` / `agent-memory feedback <id> (--helpful|--wrong)` / `agent-memory forget <id>`
- `agent-memory consolidate` — merge near-duplicates and archive entries past limits (`stats` shows counts)
- `agent-memory sync` — reconcile `backup321` `*.conflict*` files and rebuild `INDEX.md`

Project-specific facts can also go to native auto memory, and shared rules to `.rulesync/rules/global.md`.

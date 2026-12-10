---
name: memory-archive
description: Lessons and decisions from AppForge memory. Use for Claude Code setup (plugins, hooks, skills, MCP scopes, startup context), repo_search, rerankers, the repo-finder skills, Agensi packaging, Haiku skill tests, or shopping research in Poland, or when the user refers to an earlier finding.
---

Read `references/INDEX.md`, which has one line per entry: kind, title, file. Open only the entries that match the task.

This is a read-only snapshot of the live store, taken when install.py last ran, so check a claim against the current code before relying on it. When AppForge MCP is unavailable, use `agent-memory` (installed by `install.py`) to read and write the shared `APPFORGE_MEMORY_DIR` store directly across Claude, Antigravity, and Gemini. New project facts go to native auto memory, and new general rules go to `.rulesync/rules/global.md` in the AgenticContext repo.

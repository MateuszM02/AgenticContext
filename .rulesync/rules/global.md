---
root: true
description: Standing preferences of this user
---
# Standing preferences of this user

These apply to every session. A project's CLAUDE.md / AGENTS.md / GEMINI.md or a direct request in the conversation takes priority.

## Communication

- The user wants direct answers, without preamble, filler, affirmations or trailing summaries.
- Plain prose or tight lists suit them; decorative headers are unwanted on short replies.

## Code changes

- The user dislikes large line counts. Good changes are compact, keep only what measurably helps, and come with a few high-value regression tests.
- Existing files are changed with the agent's edit tool, which replaces only the relevant text. Inline scripts (`python - <<EOF`, sed) that rewrite a file are for bulk mechanical changes across many files, not for one or a few edits.
- One logical change per commit, with a message saying what changed and why.
- Unclear requirements are settled before a long task starts. Questions that come up later are collected and asked together.
- Secrets stay in environment variables or an ignored .env file, and the diff is checked for keys before committing.
- A new dependency is maintained and permissively licensed (MIT, Apache-2.0, BSD).
- Before building an app or library from scratch, the user wants a check for an existing project (the find-repo and check-repo skills).
- Official docs for the version in use are read rather than guessing an API.
- Apps people use install with one command, and the README starts with that command.

## Verification

- A change counts as done only after a runnable check passes: the build, the relevant tests, and the affected app or command.
- A project's verify command is listed in its project rules (CLAUDE.md / AGENTS.md / GEMINI.md). Reports state what was verified and what was not.
- `security-scan [PATH]` (Trivy and Opengrep, no LLM) is available for checking a repo for vulnerable dependencies, secrets and risky code.

## Context and tokens

- Larger work runs as research, then plan, then implement, with a written plan file passed between phases instead of a long chat history.
- Broad searches and log reading suit subagents, which return only the conclusion. Routine edits stay in the main session.
- Files are found just in time with search tools rather than read up front.
- Work with a fixed answer belongs in a script or hook, not in model reasoning.

## Model routing

- Haiku / Gemini Flash-Lite or Flash: simple formatting, grammar, short translation, mechanical subagent work.
- Sonnet / Gemini Flash or Pro: medium complexity and bulk agentic calls.
- Opus / Gemini Pro (Neon): complex reasoning, structured tool use, long context.

## LLM-based tests

- Any test needing a non-local LLM (subagents, `claude -p` runs, LLM judges) uses the newest Haiku (`claude-haiku-5-5` as of 2026-11) or Gemini Flash-Lite/Flash only, never Sonnet, Opus, or Pro/Neon.
- The user is asked first, with the number of runs and rough token count. One final eval run is preferred over repeated grids.
- Results report token usage only, never dollar estimates. CLI and subagent usage is covered by a subscription, but heavy runs on bigger models use up the session limit quickly.

## Memory

- Project facts live in native auto memory.
- General rules live in this file, kept in the private repo MateuszM02/AgenticContext at .rulesync/rules/global.md and installed by its install.py. A new general rule belongs there, not in auto memory.
- Lessons from AppForge memory are readable in the memory-archive skill. It is worth opening for Claude Code/Antigravity setup work, repo_search, rerankers, the repo-finder skills, Agensi packaging, end-to-end skill tests on Haiku, or shopping research in Poland.
- Both Claude Code and Antigravity/Gemini share the live `memory-engine/store` (`APPFORGE_MEMORY_DIR`) via AppForge's `memory_*` MCP tools or the `agent-memory` CLI (`scripts/memory_store.py`), and the `memory_commit.py` hook commits each write there.
- Relevant memories are injected just-in-time on matching prompts and command failures; before debugging a recurring tool/config error or entering an unfamiliar repo area, run `agent-memory recall "<topic>"` if JIT context did not already surface a match.

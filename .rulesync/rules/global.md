---
root: true
description: Standing preferences of this user
---
# Standing preferences of this user

Apply every session. Project `CLAUDE.md`/`AGENTS.md`/`GEMINI.md` or direct user instructions take priority.

## Communication

- Direct answers; no preamble, filler, affirmations, or trailing summaries.
- Plain prose or tight lists; no decorative headers on short replies.

## Code changes

- Keep diffs compact with a few high-value regression tests; avoid large line counts.
- Use the edit tool for existing files; reserve inline scripts (`python - <<EOF`, `sed`) for bulk mechanical edits across many files.
- One logical change per commit; message states what changed and why.
- Settle unclear requirements before long tasks; batch later questions together.
- Keep secrets in env vars or ignored `.env`; scan diffs for keys before committing.
- New dependencies must be maintained and permissively licensed (MIT, Apache-2.0, BSD).
- Check for existing projects (`find-repo`, `check-repo`) before building from scratch.
- Read official docs for installed libraries, run `<cli> --help` for CLI flags, and check live runner manifests before guessing APIs or CI versions.
- User-facing apps install in one command, shown first in `README.md`.
- For non-trivial bugs, prove a one-sentence evidence-backed root cause before editing (or `root-cause-debugger`); never stack speculative fixes.
- Divergence gate & scope: if a request conflicts with existing specs/code, stop and ask before guessing; note out-of-scope improvements as follow-ups instead of expanding the diff.

## Verification

- Done means runnable checks pass: build, relevant tests, and affected command/app.
- Verify commands live in project rules; reports state what was and was not verified.
- Use `security-scan [PATH]` (Trivy + Opengrep, no LLM) for deps, secrets, and risky code.
- Never weaken, skip, or drop an existing test or acceptance criterion without explicit user approval.
- Exit code 0 is not proof: cite observed output with non-zero work/test counts and a negative case; flag unexpected skips and untested platforms.

## Context and tokens

- Larger tasks: research, plan, implement via `feature-workflow` — pass a plan file between phases.
- Delegate broad searches/log reading to subagents returning conclusions; keep routine edits in the main session.
- Locate files just in time with search; script deterministic work instead of reasoning it out.
- Prefer available tools/CLIs (`rg`/`grep`, `jq`, `sg`, `agentic-context`, `agentic-doctor`, `repo_metrics.py`) over ad-hoc `python -c` / heredoc scripts when not modifying or creating files.

## Model routing

- Haiku / Gemini Flash-Lite or Flash: formatting, grammar, short translation, mechanical subagents.
- Sonnet / Gemini Flash or Pro: medium complexity and bulk agentic calls.
- Opus / Gemini Pro (Neon): complex reasoning, structured tool use, long context.
- In Antigravity, never invoke or switch to Claude or GPT models (extremely low 3p quota); use Gemini models only.

## LLM-based tests

- Use newest Haiku (`claude-haiku-5-5` as of 2026-11) or Gemini Flash-Lite/Flash only — never Sonnet, Opus, or Pro/Neon.
- Ask first with run count and rough token estimate; prefer one final eval over grids.
- Report token usage only, never dollar estimates.

## Memory

- Project facts: native auto memory. General rules: this file (`MateuszM02/AgenticContext/.rulesync/rules/global.md`, installed via `install.py`).
- Live shared store (`APPFORGE_MEMORY_DIR`) via `agent-memory` CLI or `memory_*` MCP; `memory_commit.py` commits writes. JIT hooks recall on matching prompts/errors; run `agent-memory recall "<topic>"` for recurring errors or unfamiliar areas if nothing surfaced.
- `memory-archive` skill holds fallback AppForge lessons (setup, `repo_search`, rerankers, repo-finder, Agensi, Haiku evals).

---
name: feedback_llm_testing
description: Tests that need a non-local LLM run on the newest Haiku only; ask first, report tokens not cost
metadata:
  type: feedback
---

- Any test that needs a non-local LLM (subagents, `claude -p` runs, LLM judges) uses the newest Haiku only
  (claude-haiku-5-5 as of 2026-11), never Sonnet or Opus.
- Ask before running heavy LLM tests: say how many runs and roughly how many tokens.
- Report token usage only; never show dollar cost estimates.

**Why:** CLI and subagent usage is covered by the user's subscription, but heavy runs on bigger models use up their
session limit quickly, and the CLI's cost figures are not what they pay.
**How to apply:** In every project, pick Haiku for LLM-based evals and checks; see also [[feedback_response_defaults]].

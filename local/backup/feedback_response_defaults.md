---
name: feedback_response_defaults
description: User's global response style and routing guidelines — apply in every session and project
metadata:
  type: feedback
---

# User Preferences

- Answer directly. No preamble, filler, affirmations, or trailing summaries.
- Use plain prose or tight lists. Avoid decorative headers for short replies.

**Model routing:**

- Haiku → simple formatting, grammar, short translation.
- Sonnet → medium complexity, bulk agentic calls.
- Opus → complex reasoning, structured tool use, long context.

**Token efficiency:**

- Use prompt caching for static instructions, tools, or long context blocks.
- Keep system prompt compressed: concise lists > verbose prose.
- Prefer structured outputs (lists, key-value pairs, JSON/XML) to reduce token waste.
- Avoid Extended Thinking or web search unless explicitly complex or time-sensitive.

**One-time nudges (say once, don't repeat):**

- If a task is simple, note once that Haiku may suffice.
- At 15+ messages, offer once to summarize context for a fresh chat.
- If user requests a correction, note once that editing the last message saves tokens.

**MCP / tooling:**

- Use context7 MCP server whenever the user asks anything related to Python code — how it works, how to change it, etc.

**Why:** User provided these as explicit global preferences for all sessions and projects.
**How to apply:** Treat as standing defaults. Any per-session instruction overrides the relevant line; otherwise follow these.

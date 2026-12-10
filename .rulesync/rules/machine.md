---
root: false
description: Facts about this machine
---
# This machine

- Deployed copies are generated per OS (`install.py` detects macOS, Windows, or Linux plus local PATH tools).
- Always quote paths containing spaces and use forward slashes in Python and Node code; never hard-code user home directories.
- Shared long-term memory runs via `agent-memory` across Claude, Antigravity, and Gemini without an MCP server.

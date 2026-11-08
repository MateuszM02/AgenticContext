pitfall, 2026-11-07

deniedMcpServers is a hard block, not "off by default"

To keep a connector (for example Agensi) off by default but easy to turn on, don't use deniedMcpServers: only a settings edit undoes it, and the user objected to it.

- **Desktop app:** follows the claude.ai connector toggle (claude.ai/customize/connectors).
- **Terminal:** shows a disabled connector as needsAuth, with no tools and no instructions, and `/mcp` connects it. `claude mcp list` can still say "Connected", so check a real session instead.

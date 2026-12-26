# memory-engine

AppForge-compatible Markdown memory store (not wired into the plugin).

- `store/`: fallback/seed memory store and schema used when syncing across machines via `backup321` (`~/backup321/common/agentic-memory`). `APPFORGE_MEMORY_DIR` (or `BACKUP321_COMMON_DIR`, or `localRoot/common/agentic-memory` from `backup321`'s `config.json`) overrides this location so Claude Code, Antigravity, and Gemini share one live store without using GitHub PRs. `hippo.db` is ignored/invalidated whenever Markdown files update so AppForge rebuilds it cleanly.
- The vendored TypeScript engine copy (`memory/`) was removed in `v1.5.0`; Python runtime logic lives in `agentic/memory/` and `scripts/memory_store.py`.

## Store upkeep

- New machine: `install.sh` (macOS/Linux) or `install.ps1` (Windows) sets `APPFORGE_MEMORY_DIR` (preferring `<backup321 localRoot>/common/agentic-memory` when `common/` exists) and installs `agent-memory`.
- `agent-memory sync` merges `backup321` `*.conflict*` files (`INDEX.md.conflict*`, `stats.json.conflict*`, `mem_*.md.conflict*`) without dropping distinct edits, invalidates stale `hippo.db*`, and rebuilds `INDEX.md`. The `session_end.py` hook runs this automatically at session end / stop.
- `agent-memory consolidate` merges near-duplicate entries (`>= 0.85` token overlap) and archives evicted low-strength entries to `archive/<yyyy-mm>.md`.
- `agent-memory stats` prints counts and the active store path; if the store is inside a git repo, `memory_commit.py` commits mutations after MCP writes or `agent-memory` CLI runs.
- Each AppForge start rewrites the timestamp line in `INDEX.md`. When that is the only change, there is nothing to commit.
- After store changes, run `python install.py` (or `python3 install.py`) if you want to refresh the fallback `memory-archive/references/INDEX.md` snapshot.

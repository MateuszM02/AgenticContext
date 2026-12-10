# memory-engine

AppForge's memory: the live store, plus a preserved copy of the engine code. Not wired into the plugin.

- `memory/`: tracked files from MateuszM02/AppForge at commit `c261b31f9d79e5dafc68e19eb0d673eec7b32112`. It compiles only with AppForge's root `tsconfig.json`, so it does not run on its own.
- `memory/upstream/`: hippo-memory, MIT, Copyright (c) 2026 Keith So. See `memory/UPSTREAM.md`.
- `LICENSE`, `THIRD_PARTY_NOTICES.md`: from AppForge.
- `store/`: fallback memory store, plus schema used when syncing across machines via `backup321` (`~/backup321/common/agentic-memory`). `APPFORGE_MEMORY_DIR` (or `BACKUP321_COMMON_DIR`, or `localRoot/common/agentic-memory` from `backup321`'s `config.json`) overrides this location so Claude Code, Antigravity, and Gemini share one live store without using GitHub PRs. `hippo.db` is ignored/invalidated whenever Markdown files update so AppForge rebuilds it cleanly.

## Store upkeep

- New machine: `install.sh` (macOS/Linux) or `install.ps1` (Windows) sets `APPFORGE_MEMORY_DIR` (preferring `<backup321 localRoot>/common/agentic-memory` when `common/` exists) and installs `agent-memory`.
- `agent-memory sync` merges `backup321` `*.conflict*` files (`INDEX.md.conflict*`, `stats.json.conflict*`, `mem_*.md.conflict*`) without dropping distinct edits, invalidates stale `hippo.db*`, and rebuilds `INDEX.md`. The `session_end.py` hook runs this automatically at session end / stop.
- `agent-memory consolidate` merges near-duplicate entries (`>= 0.85` token overlap) and archives evicted low-strength entries to `archive/<yyyy-mm>.md`.
- `agent-memory stats` prints counts and the active store path; if the store is inside a git repo, `memory_commit.py` commits mutations after MCP writes or `agent-memory` CLI runs.
- Each AppForge start rewrites the timestamp line in `INDEX.md`. When that is the only change, there is nothing to commit.
- After store changes, run `python install.py` (or `python3 install.py`) if you want to refresh the fallback `memory-archive/references/INDEX.md` snapshot.

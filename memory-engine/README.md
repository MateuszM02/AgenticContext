# memory-engine

AppForge's memory: the live store, plus a preserved copy of the engine code. Not wired into the plugin.

- `memory/`: tracked files from MateuszM02/AppForge at commit `c261b31f9d79e5dafc68e19eb0d673eec7b32112`. It compiles only with AppForge's root `tsconfig.json`, so it does not run on its own.
- `memory/upstream/`: hippo-memory, MIT, Copyright (c) 2026 Keith So. See `memory/UPSTREAM.md`.
- `LICENSE`, `THIRD_PARTY_NOTICES.md`: from AppForge.
- `store/`: the live AppForge memory and its only copy, shared by Claude Code, Antigravity, and Gemini models. AppForge 0.5.0+ and the `agent-memory` CLI (`scripts/memory_store.py`) read and write it through `APPFORGE_MEMORY_DIR`, which points here. `hippo.db` is git-ignored: it is a search index that AppForge rebuilds from the Markdown files when missing (and `agent-memory` invalidates stale `hippo.db*` files on mutation so AppForge stays in sync).

## Store upkeep

- New machine: the one-command setup in the main README (`install.sh` on macOS, `install.ps1` on Windows) sets `APPFORGE_MEMORY_DIR` and installs `agent-memory`. By hand:
  - macOS / Linux (`~/.zshrc`): `export APPFORGE_MEMORY_DIR="$HOME/AgenticContext/memory-engine/store"`
  - Windows (PowerShell, then restart apps): `powershell -NoProfile -Command "[Environment]::SetEnvironmentVariable('APPFORGE_MEMORY_DIR', (Join-Path $env:USERPROFILE 'Pulpit\MateuszM02\AgenticContext\memory-engine\store'), 'User')"`
- The `memory_commit.py` hook in `hooks/` commits the store after each `memory_write`, `memory_update` or `memory_forget` (in both Claude Code and Antigravity). Recalls and feedback also change strengths; those changes ride along with the next write's commit. Push the repo yourself.
- `appforge memory path` (or `agent-memory stats`) prints the folder in use.
- Each AppForge start rewrites the timestamp line in `INDEX.md`. When that is the only change, there is nothing to commit.
- After committing store changes, run `python install.py` (or `python3 install.py`) so the `memory-archive` skill picks them up.
- Pull before writing on another machine: two machines writing between commits can conflict in `INDEX.md` and `stats.json`.

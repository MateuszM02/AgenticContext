# memory-engine

AppForge's memory: the live store, plus a preserved copy of the engine code. Not wired into the plugin.

- `memory/`: tracked files from MateuszM02/AppForge at commit `c261b31f9d79e5dafc68e19eb0d673eec7b32112`. It compiles only with AppForge's root `tsconfig.json`, so it does not run on its own.
- `memory/upstream/`: hippo-memory, MIT, Copyright (c) 2026 Keith So. See `memory/UPSTREAM.md`.
- `LICENSE`, `THIRD_PARTY_NOTICES.md`: from AppForge.
- `store/`: the live AppForge memory and its only copy. AppForge 0.5.0+ reads and writes it through the user environment variable `APPFORGE_MEMORY_DIR`, which points here. `hippo.db` is git-ignored: it is a search index that AppForge rebuilds from the Markdown files when it is missing.

## Store upkeep

- New machine: the one-command setup in the main README sets the variable. By hand, run this, then restart the apps that launch AppForge (Claude desktop, VS Code, terminals):
  `powershell -NoProfile -Command "[Environment]::SetEnvironmentVariable('APPFORGE_MEMORY_DIR', (Join-Path $env:USERPROFILE 'Pulpit\MateuszM02\claude-global\memory-engine\store'), 'User')"`
- The `memory_commit.py` hook in `hooks/` commits the store after each `memory_write`, `memory_update` or `memory_forget`. Recalls and feedback also change strengths; those changes ride along with the next write's commit. Push the repo yourself.
- `appforge memory path` prints the folder AppForge is using. If it shows `%LOCALAPPDATA%\AppForge\memory`, the variable is missing in that process.
- Each AppForge start rewrites the timestamp line in `INDEX.md`. When that is the only change, there is nothing to commit.
- After committing store changes, run `python install.py` so the memory-archive skill picks them up.
- Pull before writing on another machine: two machines writing between commits can conflict in `INDEX.md` and `stats.json`.

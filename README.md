# AgenticContext

Shared rules, skills, subagents, hooks, MCP configs, and long-term memory for **Claude Code**, **Google Antigravity (IDE & CLI)**, **GPT Codex**, **GitHub Copilot**, and **Cursor** — installed with one command per OS.

## Install

Requires Git, GitHub CLI (`gh`), Python 3.10+, and Node 22.22+ (`install.sh` installs missing tools via Homebrew on macOS; `install.ps1` installs Git, `gh`, Python, Node, and Claude Code via winget on Windows).

**macOS / Linux:**

```bash
gh repo clone MateuszM02/AgenticContext "$HOME/AgenticContext" && bash "$HOME/AgenticContext/install.sh"
```

*(If `gh` is not installed yet on macOS: `brew install gh && gh auth login -w -p https` first.)*

**Windows (PowerShell):**

```powershell
$ErrorActionPreference = 'Stop'; winget install -e --id Git.Git; winget install -e --id GitHub.cli; $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User'); gh auth login -w -p https; gh repo clone MateuszM02/AgenticContext "$HOME\AgenticContext"; powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\AgenticContext\install.ps1"
```

## Quick Commands

| Command | Purpose |
| --- | --- |
| `agentic-context status [--json]` | Show version, memory store, target configs, and git hook state |
| `agentic-context doctor [--fix] [--json]` | Check rules, JSON/TOML configs, hooks, memory, and lockfile; `--fix` repairs safe drift |
| `agentic-context budget [--bench] [--json]` | Measure startup token footprint and hook latency across all 5 agents |
| `agentic-context usage [--refresh] [--json]` | Show cached subscription quota remaining (`agy`, `claude`, `codex`, `cursor`) |
| `agentic-context harden-repo [REPO\|--all] [--dry-run] [--json]` | Protect default branch, lock Actions token to `read`, disable auto-merge, and enable secret scanning on public repos |
| `agentic-context tools [list\|enable\|disable]` | Inspect or toggle optional plugins (`cbm`, `fast-anything`, `egm`) and MCPs (`chrome-devtools`, `mcpls`, `context7`) |
| `agentic-context env [list\|edit\|set\|reset]` | View or edit managed env var paths (`AGENTIC_CONTEXT_DIR`, `CLAUDE_GLOBAL_DIR`, `APPFORGE_MEMORY_DIR`, `AGENTIC_LOCAL_GUARDS_FILE`) via default or OS file explorer |
| `agentic-context update [--dry-run] [--force]` | Pull updates, re-run `install.py`, and print delta notes from `CHANGELOG.md` |
| `agentic-context memory recall "<query>"` | Query the shared Markdown memory store (`write`, `update`, `sync`, `consolidate`) |
| `agentic-context scan [PATH] [--all]` | Run offline Trivy + Opengrep scan (`security-scan`) |
| `agentic-context uninstall [--yes]` | Revert configs, hooks, launchers, and caches safely |

## Table of Contents

- [What `install.py` configures](#what-installpy-configures)
- [Local customization](#local-customization)
- [Update and uninstall](#update-and-uninstall)
- [Layout](#layout)
- [Other agents](#other-agents)
- [Hooks](#hooks)
- [Code navigation](#code-navigation)
- [Security scan](#security-scan)
- [Dependencies](#dependencies)
- [Known gaps](#known-gaps)
- [License](#license)

## What `install.py` configures

- Regenerates the `memory-archive` skill from `memory-engine/store` and installs pinned, non-deprecated npm packages (`rulesync`, language servers) into `node_modules/`.
- Sets `AGENTIC_CONTEXT_DIR`, `CLAUDE_GLOBAL_DIR` (compat alias), `APPFORGE_MEMORY_DIR`, and `AGENTIC_LOCAL_GUARDS_FILE` (Windows user env or managed block in `~/.zshrc` / `~/.bashrc`) and adds `~/.local/bin` to `PATH`. On first install (or update when a new env var is missing locally), interactive runs prompt for each unconfigured variable with its default shown in parentheses or the OS-native file explorer (`--defaults`/`-y` accepts defaults; `--reconfigure-env` re-prompts all; `agentic-context env edit` changes them later).
- Installs pinned `rtk` (Apache-2.0 edition), `trivy`, `opengrep`, `mcpls`, and `codebase-memory-mcp` binaries into `~/.local/bin` (Windows, macOS, Linux `x86_64`/`arm64`, SHA-256 checked when published), Opengrep rules into `~/.cache/agentic-context/opengrep-rules`, shell completions (`zsh`, `bash`, `pwsh`), and launchers for `agentic-context`, `agentic-doctor`, `agent-memory`, `security-scan`, `ai-text-detect`, `web-research`, and both language servers.
- Runs [rulesync](https://github.com/dyoshikawa/rulesync) across `claudecode`, `antigravity-ide`, `antigravity-cli`, `codexcli`, `copilot`, `copilotcli`, and `cursor`, preserving user-owned `mcpServers`, non-managed hooks, and permissions.
- Configures `mcpls` and `context7` for non-Antigravity agents (Antigravity uses Marketplace plugins). `chrome-devtools` MCP is opt-in (`agentic-context tools enable chrome-devtools`) and Antigravity plugins `cbm`, `fast-anything`, and `egm` install disabled by default (0 startup tokens).
- Removes tracked retired items (`RETIRED_SKILLS` / `RETIRED_AGENTS`) despite `rulesync` using `"delete": false`, merges `claude/settings.json`, and installs enabled Claude Code plugins.

After installing, restart Claude Code and Antigravity (or run `source ~/.zshrc`), sign in to `agensi` via `/mcp`, and paste `chat/preferences.md` into claude.ai profile preferences.

## Local customization

Keep personal folder names and private terms out of git by storing them in `~/.config/agentic-context/local-guards.json` (override path with `AGENTIC_LOCAL_GUARDS_FILE`; preserved across updates and uninstalls):

```json
{
  "live_data_allowed_subdirs": ["Personal/Docs"],
  "private_terms": ["internal-codename"],
  "private_allowlist_repos": [],
  "private_allowlist_strings": []
}
```

- `live_data_allowed_subdirs`: extra writable subpaths under `~/backup321/common/` (only `agentic-memory` is allowed by default).
- `private_terms`: literal case-insensitive terms that trigger a privacy-leak `ask` warning on edits to non-ignored files in any git repo.
- `private_allowlist_repos` / `private_allowlist_strings`: opt-out repos or intentional example strings. You can also add `privacy-ok` on a specific line or set `AGENTIC_ALLOW_PRIVATE_DETAILS=1`.
- Optional per-repo `.agentic-scope.json` (`{"allowed_paths": ["src/**/*.py", "docs/"], "mode": "ask"}`; override path with `AGENTIC_SCOPE_FILE` or bypass with `AGENTIC_ALLOW_OUT_OF_SCOPE=1`): keeps edits inside planned paths and self-protects the scope file (`0` overhead when absent).

## Update and uninstall

To update, run `agentic-context update` (`--dry-run` previews, `--force` discards local repo edits), or rerun `install.sh` / `install.ps1` / `python3 install.py` after `git pull`. Installers refuse deprecated npm packages in `package-lock.json` and only pick non-deprecated runtime formulas.

Uninstall removes managed configs, rules, skills, subagents, hooks, completions, launchers, and caches. It asks before removing shared CLI tools or tracked Homebrew/winget packages (`Enter` = yes; never blocks non-interactive stdin) and preserves user MCP servers, hooks, memory store, Marketplace plugins, and the repo folder itself.

- **Any folder:** `agentic-context uninstall` (`--yes` or `AGENTIC_CONTEXT_AUTO_UNINSTALL=1` skips prompts)
- **macOS / Linux:** `bash uninstall.sh` (`--yes`, `--keep-tools`, `--keep-node-modules`, `--keep-system-deps`)
- **Windows:** `powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1` (`-Yes`, `-KeepTools`, `-KeepNodeModules`, `-KeepSystemDeps`)
- **Python only:** `python3 uninstall.py` (`--keep-tools`, `--keep-node-modules`, `--home DIR`)

## Layout

| Path | Holds | Deploys to |
| --- | --- | --- |
| `install.sh`, `install.ps1`, `install.py` | Per-OS bootstrappers and cross-platform installer (writes install manifest) | `~/.local/state/agentic-context/install-manifest.json` |
| `uninstall.sh`, `uninstall.ps1`, `uninstall.py` | Uninstallers reverting env vars, configs, launchers, caches, `node_modules/`, and tracked system deps | |
| `agentic/` | Modular Python core (`common`, `security`, `yaml_frontmatter`, `rules_gen`, `ai_text`, `ai_text_patterns`, `budget`, `usage`, `usage_providers`, `repo_harden`, `tools_mgr`, `cli_commands`, `doctor_checks`, `guard/`, `memory/`, `plugin/`, `installer/` incl. `hooks_sync.py`) | |
| `.rulesync/rules/` | Always-on `global.md` (< 6,000 chars) and generated OS `machine.md` (<= 15 lines) | `~/.claude/`, `~/.gemini/`, `~/.codex/AGENTS.md`, `~/.copilot/instructions/`, `~/.cursor/rules/` |
| `.rulesync/skills/` | 13 skills (`check-repo`, `cross-os-cli-kit`, `feature-workflow`, `find-repo`, `frontend-design`, `localhost-web-ui`, `memory-archive`, `readme-craft`, `repo-architect`, `sqlite-sync-safe`, `subscription-cli-llm`, `testing-workflow`, `upgrade-loop`) | `~/.claude/skills/`, `~/.gemini/*/skills/`, `~/.agents/skills/`, `~/.copilot/skills/`, `~/.cursor/skills/` |
| `.rulesync/subagents/` | 14 shared subagents (`adversarial-verifier`, `ai-detector`, `cross-os-auditor`, `eval-regression-analyst`, `fast-explorer`, `repo-optimizer`, `repro-fixture-engineer`, `root-cause-debugger`, `security-auditor`, `skill-plugin-packager`, `state-and-sync-auditor`, `text-humanizer`, `web-researcher`, `web-ui-verifier`) | `~/.claude/agents/`, `~/.gemini/config/agents/`, `~/.codex/agents/`, `~/.copilot/agents/`, `~/.cursor/agents/` |
| `.rulesync/permissions.jsonc`, `.aiignore` | Cross-agent secret-read and destructive-command deny rules and ignore list | `permissions.deny` in Claude / AGY CLI; `~/.gemini/.geminiignore` |
| `.rulesync/mcp.jsonc`, `hooks.jsonc` | Shared MCP (`agensi`) and 7-target hook registrations | Agent MCP configs and hooks JSON |
| `hooks/` | `dispatch.py` (+ `_dispatch_guards.py`, `_scope_guard.py`, `_hook_io.py`), `pretool.py`, `commit_guard.py`, `agy_guard.py`, `hook_adapter.py`, `memory_recall.py`, `memory_commit.py`, `session_start.py`, `session_end.py`, `verify_stop.py`, `drift_notify.py`, `worktree_setup.py`, `precompact.py`, `git_precommit.py`, `quiet.py`, split hook tests | `~/.config/agentic-context/git-hooks/` (`--with-git-hook`) |
| `scripts/` | CLI entrypoints (`agentic_cli.py`, `doctor.py`, `scan.py`, `memory_store.py`, `web_research.py`, `ai_text_detect.py`, `statusline.py`, `build_plugin.py`, `build_archive.py`, `update_deps.py`, `sync_chat_prefs.py`) and test/parity suites (incl. `test_usage.py`, `test_harden_repo.py`) | `~/.local/bin/` launchers |
| `completions/` | Tab completions for `zsh`, `bash`, and `pwsh` | `~/.local/share/agentic-context/completions/` |
| `claude/settings.json`, `chat/preferences.md` | Claude-only settings and claude.ai chat-safe rule copy | `~/.claude/settings.json`; pasted by hand |
| `memory-engine/store/` | Fallback/seed Markdown memory store (synced hosts auto-use `~/backup321/common/agentic-memory`) | |
| `package.json`, `package-lock.json`, `deps.json` | Exact versions and backup SHA-256 digests for external tools | |

## Other agents

Rules, skills, and MCP configs compile via `rulesync` to each runtime's native format (`CLAUDE.md`, `GEMINI.md`, `AGENTS.md`, `~/.agents/skills/`, agent MCP files). Because hooks differ per agent, `hooks/dispatch.py` runs `PreToolUse` (fail-closed, exit `2`) and `Stop` (fail-open, exit `0`) in-process across all 5 runtimes, while `hooks/hook_adapter.py` bridges `PostToolUse` and `SessionStart` payloads for Codex, Copilot, and Cursor. All agents share the same `APPFORGE_MEMORY_DIR` store and `~/.local/bin` launchers.

## Hooks

Verify after any change (or run `agentic-doctor`):

```bash
python3 -I hooks/test_hooks.py && python3 -I hooks/test_new_hooks.py && python3 -I scripts/test_usage.py && python3 -I scripts/test_harden_repo.py && python3 -I scripts/test_modular.py && python3 -I scripts/test_ecosystem.py && python3 -I scripts/test_ai_text.py && python3 -I scripts/verify_parity.py && python3 -I scripts/verify_improvements.py && python3 -I scripts/verify_7_9.py && python3 -I scripts/verify_10_15.py
```

<details>
<summary>All hook scripts and triggers</summary>

- `dispatch.py` (`PreToolUse` + `Stop`, all 5 agents): runs `agentic.guard` (same fail-closed rules as `pretool.py`), write-hygiene lint, live `backup321` data-dir guard (extended via `local-guards.json`), opt-in `.agentic-scope.json` scope-lock guard, privacy-leak `ask` warnings on non-ignored repo edits (all text extensions, public and private repos), `commit_guard`, and `agy_guard` in one Python VM (~85-105 ms median). On `Stop`, runs `verify_stop.evaluate()` first and skips `session_end.evaluate()` reflection/watermark on fail or timeout.
- `pretool.py` (standalone self-protected guard): denies secrets, destructive shell commands, pipe-to-shell downloads, force pushes, `--no-verify`, and edits to live guard/hook files (`AGENTIC_ALLOW_SELF_EDIT=1` overrides). Fails closed (`exit 2`).
- `commit_guard.py` (on `git commit`): enforces manifest version parity, opt-in app version bumps, `CHANGELOG.md` headings, BOM/CRLF/syntax lint on `.sh`/`.ps1`/`completions/`, check-only `ruff`/`actionlint` when installed, and staged `+` diff privacy-leak `ask` warnings.
- `agy_guard.py`: blocks invalid `agy --mode default` / legacy Gemini `<=3` slugs and asks before launching LLM eval harnesses (`AGENTIC_ALLOW_LLM_EVAL=1` overrides).
- `git_precommit.py` (optional `--with-git-hook`): checks noreply email, secret paths, and staged diffs on manual terminal commits.
- `rtk hook claude` (`PreToolUse`, Claude Code): compresses `git`, `grep`, `cat`, `ls`, `npm`, `tsc`, `pytest`, and `gh` output via [RTK](https://github.com/rtk-ai/rtk).
- `precompact.py` (`PreCompact`, Claude Code): preserves active plan/state paths, verify commands, decisions, and dirty git files in compaction summaries.
- `session_start.py` (`SessionStart`, all 5 agents): injects secret-scanned handoff files, top active-project memory snippets, up to 2 global titles, installed subagent directory, a 1-line pointer to on-demand CLIs and disabled plugins, and low-quota caution notices (`0` tokens when healthy; `warn <= 25%`, `critical <= 10%`).
- `memory_recall.py` (`PreInvocation` / `UserPromptSubmit` / `PostToolUseFailure`): threshold-gated BM25 recall injecting `0..10` memories (`AGENTIC_JIT_MAX_MEMORIES`, `AGENTIC_JIT_MIN_SCORE`) on matching prompts or up to 3 `pitfall` entries on failure, plus mid-session subscription quota caution alerts (independent of JIT recall; resets when quota recovers). Deduplicated per conversation with 0-token silence on misses.
- `memory_commit.py` (`PostToolUse`): commits git-tracked memory stores after MCP or `agent-memory` CLI mutations.
- `session_end.py` (`SessionEnd` / `Stop`): flushes retrieval-hit counters, merges `*.conflict*` files, rebuilds `INDEX.md`, commits store changes, and prompts memory reflection only after edits or >=2 command/search calls.
- `verify_stop.py` (`Stop` / `TaskCompleted`): runs change-gated offline tests only when source files changed (capped at 2 blocks per 60s; skips subagents and temp dirs).
- `hook_adapter.py`: translates native payloads and responses for Codex, Copilot, and Cursor.
- `drift_notify.py` (`PostInvocation`, Antigravity): zero-token inline user notice for conflict files, drifted dependency clones, stale manifests, and outdated lockfiles (300s TTL, deduped per conversation).
- `worktree_setup.py` (`WorktreeCreate`, Claude Code): prepares new worktrees cleanly (fail-open).

</details>

## Code navigation

Claude Code uses `typescript-lsp` and `pyright-lsp` from `claude-plugins-official` backed by local `node_modules/` launchers. Antigravity, Codex, Copilot, and Cursor use `mcpls` pointing at the same language servers. TypeScript stays on major version 5 because TypeScript 7 has no `tsserver`.

## Security scan

`security-scan [PATH] [--all]` runs Trivy (lockfile CVEs, secrets, misconfigurations) and Opengrep (code patterns) without any LLM. Default mode prints Opengrep `ERROR` rules; `--all` adds `WARNING`. `node_modules` and `__pycache__` are skipped. Exit codes: `0` clean, `1` findings, `2` scanner failure.

## Dependencies

| Tool | Source | License |
| --- | --- | --- |
| `rulesync` | npm, pinned in `package-lock.json` | MIT |
| `typescript-language-server`, `typescript`, `pyright` | npm, pinned in `package-lock.json` | MIT, Apache-2.0, MIT |
| `rtk` (Apache-2.0 edition) | `rtk-ai/rtk` release, pinned in `deps.json` | Apache-2.0 |
| `trivy` | `aquasecurity/trivy` release, pinned in `deps.json` | Apache-2.0 |
| `opengrep` | `opengrep/opengrep` release, pinned in `deps.json` | LGPL-2.1 |
| `opengrep-rules` | `opengrep/opengrep-rules` commit in `deps.json` | LGPL-2.1 with Commons Clause |
| `mcpls` | `bug-ops/mcpls` release, pinned in `deps.json` | Apache-2.0 |
| `codebase-memory-mcp` | `DeusData/codebase-memory-mcp` release, pinned in `deps.json` | MIT |
| `typescript-lsp`, `pyright-lsp` | `anthropics/claude-plugins-official` | Anthropic |

Pinned files (`node_modules`, Windows + macOS/Linux `arm64`/`x86_64` tool binaries, and `opengrep-rules`) are mirrored on this repo's [`deps` release](https://github.com/MateuszM02/AgenticContext/releases/tag/deps) and SHA-256 verified against `deps.json`. Run `python3 scripts/update_deps.py` to test, bump, and republish backups (`--keep` re-tests and republishes current pins).

## Known gaps

- `check-repo` and `find-repo` come from the companion Agensi repo (`../Agensi` or `AGENSI_DIR`); copy `repo-finder/skills/<name>/` manually if the build warns about missing source.
- Inside the Agensi repo, its local-scope `agensi` MCP overrides the global one.
- Cloud sessions and claude.ai chat do not load local hooks or files; chat uses `chat/preferences.md`.
- Binary auto-downloads cover Windows (`x86_64`), macOS (`arm64`/`x86_64`), and Linux (`x86_64`/`arm64`).

## License

Licensed under the [Apache License, Version 2.0](LICENSE.md) (`Copyright 2026 MateuszM02`): free to use, modify, and redistribute with attribution, while requiring notice of changes and prohibiting claiming ownership or using the author's name/trademarks as endorsement.

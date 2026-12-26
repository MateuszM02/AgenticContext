# AgenticContext

Personal cross-agent setup for **Claude Code**, **Google Antigravity (IDE & CLI)**, **GPT Codex**, **GitHub Copilot**, **Cursor**, and **Gemini** models: shared rules, skills, MCP servers, hooks, tools, and long-term memory kept in open formats and installed per user.

## Install on macOS

With [Homebrew](https://brew.sh) installed (`install.sh` installs missing `git`, `gh`, `python`, and `node`, signs you in to GitHub, clones this repo, and runs `install.py`):

```bash
gh repo clone MateuszM02/AgenticContext "$HOME/AgenticContext" && bash "$HOME/AgenticContext/install.sh"
```

*(If `gh` is not installed yet: `brew install gh && gh auth login -w -p https` first, then run the command above.)*

## Install on Linux

With `git`, `gh`, Python 3.10+, and Node 22.22+ installed (`install.sh` verifies prerequisites, signs you in to GitHub, installs pinned `x86_64`/`arm64` binaries into `~/.local/bin`, and runs `install.py`):

```bash
gh repo clone MateuszM02/AgenticContext "$HOME/AgenticContext" && bash "$HOME/AgenticContext/install.sh"
```

## Install on a new Windows PC

In PowerShell (installs Git and the GitHub CLI, signs you in, clones this private repo, runs `install.ps1`):

```powershell
$ErrorActionPreference = 'Stop'; winget install -e --id Git.Git; winget install -e --id GitHub.cli; $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User'); gh auth login -w -p https; gh repo clone MateuszM02/AgenticContext "$HOME\Pulpit\MateuszM02\AgenticContext"; powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\Pulpit\MateuszM02\AgenticContext\install.ps1"
```

## What `install.py` configures

`install.ps1` (Windows) and `install.sh` (macOS/Linux) ensure prerequisites (`Git`, `gh`, `Python 3.10+`, `Node 22.22+`), pull the repo, and run `install.py`, which:

- regenerates the `memory-archive` skill from `memory-engine/store`;
- installs the pinned npm tools (`rulesync`, language servers) into `node_modules/`;
- sets `AGENTIC_CONTEXT_DIR` (this folder), `CLAUDE_GLOBAL_DIR` (backward-compatible alias), and `APPFORGE_MEMORY_DIR` (the memory store) — via Windows user environment variables on Windows or a managed block in `~/.zshrc` / `~/.bashrc` on macOS/Linux — and adds `~/.local/bin` to `PATH`;
- installs pinned `RTK` (Apache-2.0 edition), `Trivy`, `Opengrep`, `mcpls`, and `codebase-memory-mcp` binaries into `~/.local/bin` (Windows, macOS, and Linux `x86_64`/`arm64`, SHA-256 verified when upstream digest is published), Opengrep's rules into `~/.cache/agentic-context/opengrep-rules`, zsh/bash/PowerShell tab autocompletion scripts into `~/.local/share/agentic-context/completions/`, and launchers in `~/.local/bin` for the two language servers, `agentic-context` (`scripts/agentic_cli.py`), `security-scan` (`scripts/scan.py`), `agent-memory` (`scripts/memory_store.py`), `agentic-doctor` (`scripts/doctor.py`), `ai-text-detect` (`scripts/ai_text_detect.py`), and `web-research` (`scripts/web_research.py`);
- runs [rulesync](https://github.com/dyoshikawa/rulesync) to write rules, skills, subagents, MCP servers, and hooks for `claudecode`, `antigravity-ide`, `antigravity-cli`, `codexcli`, `copilot`, `copilotcli`, and `cursor`;
- configures `mcpls` (using local `pyright-langserver`/`typescript-language-server`), installs `web-research` (`trafilatura` + `ddgs`), `codebase-memory-mcp`, `fast-anything`, `skillspector`, and `egm` (Antigravity plugins `cbm`, `fast-anything`, `egm` ship disabled by default for 0 startup tokens); wires `context7` MCP for non-Antigravity agents (avoiding double-loading with Antigravity Marketplace plugins; `chrome-devtools` is opt-in via `agentic-context tools enable chrome-devtools`);
- preserves existing user-configured `mcpServers` (JSON/JSONC-safe) and non-`rulesync` hooks across all 5 agents, merges `claude/settings.json` into `~/.claude/settings.json`, and installs the Claude Code plugins it enables.

Afterwards: restart Claude Code and Antigravity (IDE/CLI) — or `source ~/.zshrc` in open macOS terminals — sign in to `agensi` via `/mcp` in Claude Code or MCP settings in Antigravity, and paste `chat/preferences.md` into claude.ai profile preferences.

To update a machine, run `agentic-context update` (`--dry-run` previews, `--force` discards local edits) — or rerun `install.ps1` (Windows), `install.sh` (macOS), or `python3 install.py` after `git pull`. It only rewrites what changed and prints release notes from `CHANGELOG.md`. Installers only pick non-deprecated dependency versions (`node`/`python` on Homebrew, `Python.Python.3.14` / `OpenJS.NodeJS.LTS` on winget) and refuse deprecated npm packages in `package-lock.json`.

## Uninstall

Always removes AgenticContext configs, rules, skills, subagents, hooks, completions, launchers, and caches. Asks first (`Enter` = yes) before removing shared CLI tools (`rtk`, `trivy`, `opengrep`, `mcpls`, `codebase-memory-mcp`, `web-research`, optional CLIs) and tracked Homebrew/winget packages. Never deletes user-owned MCP servers/hooks, shared memory store, Antigravity Marketplace plugins, or the repo folder.

- **From any folder**: `agentic-context uninstall` (or `agentic-context uninstall --yes` / `AGENTIC_CONTEXT_AUTO_UNINSTALL=1` to skip prompts).
- **macOS / Linux**: `bash uninstall.sh` (`--yes`, `--keep-tools`, `--keep-node-modules`, `--keep-system-deps`).
- **Windows**: `powershell -NoProfile -ExecutionPolicy Bypass -File .\uninstall.ps1` (`-Yes`, `-KeepTools`, `-KeepNodeModules`, `-KeepSystemDeps`).
- **Python only**: `python3 uninstall.py` (`--keep-tools`, `--keep-node-modules`, `--home DIR`).

## Layout

| Path | Holds | Becomes (Claude Code / Antigravity) |
|---|---|---|
| `install.sh`, `install.ps1`, `install.py` | Per-OS bootstrappers and cross-platform installer (writes install manifest) | `~/.local/state/agentic-context/install-manifest.json` |
| `uninstall.sh`, `uninstall.ps1`, `uninstall.py` | Uninstallers reverting env vars, configs, launchers, caches, `node_modules/`, and tracked system deps | |
| `agentic/` | Modular Python core (`common`, `security`, `yaml_frontmatter`, `rules_gen`, `guard/`, `memory/`, `plugin/`, `installer/`) | |
| `.rulesync/rules/global.md` | Always-on rules, written as facts ("The user prefers…"), under 6,000 characters | `~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md` |
| `.rulesync/rules/machine.md` | OS-specific shell and PATH facts generated during `install.py` (15 lines at most) | `~/.claude/rules/machine.md`, `~/.gemini/config/rules/machine.md` |
| `.rulesync/skills/` | Agent Skills (`SKILL.md` folders); descriptions under 300 characters | `~/.claude/skills/`, `~/.gemini/config/skills/`, `~/.gemini/antigravity-cli/skills/` |
| `.rulesync/subagents/` | Shared cross-agent subagents (`adversarial-verifier`, `security-auditor`, `fast-explorer`, `ai-detector`, `text-humanizer`, `cross-os-auditor`, `repro-fixture-engineer`, `eval-regression-analyst`, `web-ui-verifier`, `skill-plugin-packager`, `web-researcher`, `repo-optimizer`, `state-and-sync-auditor`) | `~/.claude/agents/`, `~/.gemini/config/agents/`, `~/.codex/agents/`, `~/.copilot/agents/`, `~/.cursor/agents/` |
| `.rulesync/permissions.jsonc`, `.aiignore` | Cross-agent secret read/destructive bash deny rules and ignore patterns | `permissions.deny` in Claude / Antigravity CLI, `~/.gemini/.geminiignore` |
| `.rulesync/mcp.jsonc` | MCP servers for every agent (agensi) | `mcpServers` in `~/.claude.json` and `~/.gemini/config/mcp_config.json` |
| `.rulesync/hooks.jsonc` | Hook registrations for `claudecode`, `antigravity-ide`, and `antigravity-cli` | `hooks` in `~/.claude/settings.json` and `~/.gemini/config/hooks.json` |
| `scripts/build_plugin.py` | Packages & validates Antigravity plugin bundle (`install.py --antigravity-plugin`) | `~/.gemini/config/plugins/agentic-context/` |
| `scripts/statusline.py`, `scripts/doctor.py` | Zero-token Claude statusline (`free%`, `5h`/`7d` limits) and `agentic-doctor` (`--fix` auto-repair) | `statusLine` in Claude settings; `~/.local/bin/agentic-doctor` |
| `scripts/agentic_cli.py`, `completions/` | Unified `agentic-context` CLI (`update`, `version`, `status`, `doctor`, `budget`, `tools`, `memory`, `scan`, `sync-prefs`, `build-plugin`, `install`, `uninstall`, `completion`) and zsh/bash/PowerShell tab completions | `~/.local/bin/agentic-context`, `~/.local/share/agentic-context/completions/` |
| `scripts/sync_chat_prefs.py` | Checks/syncs `chat/preferences.md` against `.rulesync/rules/global.md` | |
| `hooks/` | Hook scripts (`dispatch.py`, `pretool.py`, `commit_guard.py`, `agy_guard.py`, `hook_adapter.py`, `memory_recall.py`, `precompact.py`, `session_start.py`, `session_end.py`, `verify_stop.py`, `drift_notify.py`, `worktree_setup.py`, `memory_commit.py`, `git_precommit.py`, `quiet.py`) | `~/.config/agentic-context/git-hooks/` (`--with-git-hook`) |
| `claude/settings.json` | Claude-only settings rulesync doesn't manage (skill visibility, env, LSP plugins) | merged into `~/.claude/settings.json` |
| `chat/preferences.md` | Chat-safe copy of the rules for claude.ai, where hooks and files don't reach | pasted by hand |
| `memory-engine/` | Default fallback/seed memory store; synced machines auto-use `~/backup321/common/agentic-memory` when present | |
| `scripts/memory_store.py` | Shared `agent-memory` CLI (`recall`, `read`, `write`, `update`, `feedback`, `forget`, `consolidate`, `sync`, `stats`) with BM25, decay, dedupe, and `backup321` conflict merge | `~/.local/bin/agent-memory` |
| `scripts/ai_text_detect.py`, `agentic/ai_text.py` | Offline bilingual (EN/PL) stylometric AI-writing detector CLI (`ai-text-detect`) used by `ai-detector` and `text-humanizer` | `~/.local/bin/ai-text-detect` |
| `scripts/web_research.py` | Keyless web search (`ddgs`) + non-LLM HTML-to-clean-text extraction (`trafilatura`) CLI used by `web-researcher` | `~/.local/bin/web-research` |
| `package.json`, `package-lock.json`, `deps.json` | Exact versions of the outside tools, and the names and checksums of their backup copies | |
| `scripts/scan.py` | The `security-scan` command (see Security scan) | |
| `scripts/update_deps.py` | Moves the pins to newer versions, tests them and publishes the backups (see Dependencies) | |
| `scripts/build_archive.py` | Regenerates `.rulesync/skills/memory-archive/references/` (don't edit those by hand) and warns when check-repo or find-repo differ from their Agensi source | |
| `scripts/verify_parity.py` | Parity & regression verification suite for Claude + Antigravity/Gemini | |
| `scripts/test_modular.py` | Unit & edge-case tests covering `agentic/` modules and CLIs | |
| `local/project-CLAUDE.template.md` | Template for a project's `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` | |

rulesync owns `hooks` and `mcpServers` in the Claude files and leaves every other key alone; `install.py` preserves existing unmanaged `mcpServers` and non-rulesync Antigravity hook groups across regenerations. With `"delete": false` it never removes files it didn't write, so `install.py` and `uninstall.py` explicitly delete tracked `RETIRED_SKILLS`/`RETIRED_AGENTS` entries (any other removed skill must be deleted by hand).

## Other agents

Rules, skills and MCP use open formats: rulesync turns them into each agent's own files (`AGENTS.md`, `GEMINI.md`, `~/.agents/skills/`, `~/.gemini/config/`, its MCP config). `rulesync.jsonc` enables all 7 targets out of the box: `claudecode`, `antigravity-ide`, `antigravity-cli`, `codexcli`, `copilot`, `copilotcli`, and `cursor`. Hooks have no single standard across all agents: `hooks/dispatch.py` runs `PreToolUse` (fail-closed) and `Stop` (fail-open) in-process natively across all 5 runtimes, and `hooks/hook_adapter.py` bridges `PostToolUse`/`SessionStart` payloads for Codex, Copilot, and Cursor. All runtimes share the same memory store (`APPFORGE_MEMORY_DIR`) via AppForge MCP or the `agent-memory` CLI, and share the same `~/.local/bin` launchers.

## Hooks

Test after any change: `python3 -I hooks/test_hooks.py && python3 -I hooks/test_new_hooks.py && python3 -I scripts/test_modular.py && python3 -I scripts/test_ecosystem.py && python3 -I scripts/test_ai_text.py && python3 -I scripts/verify_parity.py && python3 -I scripts/verify_improvements.py && python3 -I scripts/verify_7_9.py && python3 -I scripts/verify_10_15.py` (or run `agentic-doctor`).

- `dispatch.py` (`PreToolUse` + `Stop`, all 5 agents): unified in-process dispatcher. On `PreToolUse` it runs `agentic.guard` (same fail-closed rules as `pretool.py`), `commit_guard`, and `agy_guard` in a single Python VM (~85–105 ms vs ~200–420 ms serial). On `Stop` it runs `verify_stop.evaluate()` first and skips `session_end.evaluate()` reflection/watermark when tests fail or time out (fail-open).

- `pretool.py` (PreToolUse, Claude Code & Antigravity): denies secrets in writes, commands, MCP writes and pending commits or pushes; reads of secret files; edits/deletes to `pretool.py` and live agent settings/hooks (`AGENTIC_ALLOW_SELF_EDIT=1` overrides); pipe-to-shell downloads (`curl|sh`, `irm|iex`); recursive deletes of roots, home or variable paths; force push, `reset --hard`, `clean -f`, discarding all changes; commits with `--no-verify`, `--author` or another email; overwriting benchmark `results/*.json`. It fails closed (`exit 2`). On POSIX it routes known noisy commands through `quiet.py`, and on Antigravity bridges remaining shell commands through `rtk rewrite` (`# raw` skips rewriting).
- `commit_guard.py` (PreToolUse on `git commit`, Claude Code & Antigravity): checks version parity across mirrored manifests (`package.json` + `plugin.json`, `VERSION` + `pyproject.toml`), enforces opt-in app version bumps when declared (`.agentic-version-gate`, `AGENTIC_REQUIRE_VERSION_BUMP=1`, or repo rules doc; `AGENTIC_SKIP_VERSION_GATE=1` skips), and lints staged `.sh`/`.bash`/`.zsh`/`.ps1` and `completions/` scripts for BOM, CRLF, and syntax errors.
- `agy_guard.py` (PreToolUse, Claude Code & Antigravity): blocks invalid `agy --mode default` / `"agentMode": "default"` and legacy Gemini `<=3` slugs in Antigravity commands/provider code (allowing upgrade maps and `# legacy-slug-ok`), and asks before launching LLM eval harnesses (`AGENTIC_ALLOW_LLM_EVAL=1` bypasses).
- `git_precommit.py` (optional `--with-git-hook`): enforces `MateuszM02` noreply email, blocks staged secret file paths, and scans staged diffs on manual terminal `git commit` calls.
- `rtk hook claude` (PreToolUse, Claude Code): [RTK](https://github.com/rtk-ai/rtk) compresses git, grep, cat, ls, `npm run`, tsc, pytest and gh output. `rtk gain` shows the savings. Telemetry stays off unless `rtk telemetry enable` is run.
- `precompact.py` (PreCompact, Claude Code): reminds compaction summaries to keep active plan/state paths, verification commands, decisions, and dirty git files.
- `session_start.py` (SessionStart, Claude Code & Antigravity): injects secret-scanned workspace handoff files (`.agentic-handoff.md` / `HANDOFF.md`), a compact memory-index pointer with inline snippets for top active-project pitfalls/decisions and up to 2 global titles, a dynamically discovered directory of installed subagents, and a 1-line pointer to installed on-demand CLIs and disabled Antigravity plugins.
- `memory_recall.py` (PreInvocation on Antigravity; UserPromptSubmit/beforeSubmitPrompt + PostToolUseFailure on Claude, Codex, Copilot, Cursor): precision-gated Just-In-Time BM25 recall injecting up to 2 matching memories (<=220 chars each) on prompt topics or 1 `pitfall` on command failure; deduplicated per conversation, emits 0 tokens on non-matching turns, and records debounced retrieval hits.
- `memory_commit.py` (PostToolUse, Claude Code & Antigravity): commits a git-tracked memory store after MCP memory writes or `agent-memory` CLI mutations (`write`, `update`, `forget`, `feedback`, `consolidate`, `sync`).
- `session_end.py` (SessionEnd on Claude Code, Stop on Antigravity): flushes debounced retrieval-count hits, reconciles `backup321` `*.conflict*` files, invalidates stale `hippo.db*`, rebuilds `INDEX.md`, commits non-index store changes, and prompts memory reflection only after edits or >=2 command/search calls.
- `verify_stop.py` (Stop, Claude Code & Antigravity): change-gated test check that runs only on dirty source files (never subagents, `fullyIdle=false`, or temp dirs; capped at 2 blocks per 60s), auto-detecting `.agentic-verify.json`, `uv`/`.venv` pytest, `hooks/test_hooks.py`, `npm test`, `cargo test`, or `go test`.
- `hook_adapter.py` (PreToolUse/PostToolUse/SessionStart/Stop, Codex, GitHub Copilot, Cursor): translates native payloads and responses so all three runtimes share the same Python hook scripts without duplicating guard logic.
- `drift_notify.py` (PostInvocation, Antigravity): zero-token inline user notice (`metadata.user_markdown`) for `*.conflict*` files, drifted `dependencies/` or `vendor/` sibling clones, stale `.rulesync/`/`hooks/` vs `install-manifest.json`, and outdated lockfiles (deduplicated per conversation).

## Code navigation

The `typescript-lsp` and `pyright-lsp` plugins from `claude-plugins-official` give Claude go-to-definition and references. Their servers run from `node_modules/` through the launchers in `~/.local/bin`. TypeScript stays on major version 5, because TypeScript 7 has no `tsserver` for the language server to use.

## Security scan

`security-scan [PATH] [--all]` checks a folder without any LLM: Trivy for vulnerable dependencies (from lockfiles), secrets and misconfigurations, then Opengrep for risky code patterns. By default Opengrep shows only ERROR-level rules; `--all` adds WARNING, which is mostly audit-level noise. `node_modules` is skipped. It exits 1 when anything is found and 2 when a scanner fails. Expect false positives from Opengrep, such as `subprocess.run` with a fixed argument list.

## Dependencies

| Tool | Source | Licence |
|---|---|---|
| rulesync | npm, pinned in `package-lock.json` | MIT |
| typescript-language-server, TypeScript, pyright | npm, pinned in `package-lock.json` | MIT, Apache-2.0, MIT |
| RTK, Apache-2.0 edition | GitHub release of rtk-ai/rtk, pinned in `deps.json` | Apache-2.0 |
| Trivy | GitHub release of aquasecurity/trivy, pinned in `deps.json` | Apache-2.0 |
| Opengrep | GitHub release of opengrep/opengrep, pinned in `deps.json` | LGPL-2.1 |
| opengrep-rules (bash, dockerfile, javascript, python, typescript) | opengrep/opengrep-rules at the commit in `deps.json` | LGPL-2.1 with Commons Clause (no selling) |
| typescript-lsp, pyright-lsp | anthropics/claude-plugins-official | Anthropic |
| hippo-memory | copied into `memory-engine/memory/upstream` | MIT |

Every pinned file also lives on this repo's private [`deps` release](https://github.com/MateuszM02/AgenticContext/releases/tag/deps): a zip of `node_modules/` named after the lockfile's hash, the three tool binaries and the rule YAML. Tool downloads are checked against the SHA-256 digest GitHub records for each release file. `install.py` uses the backups when npm, a release or the rules repo can't be reached, after checking them against `deps.json`, so a deleted or private upstream doesn't stop a new install.

To update: `python scripts/update_deps.py` takes the newest versions (TypeScript within major 5), keeps the current pin for anything it can't fetch, runs the hook tests, a sandbox install, a start-up check of both language servers and a `security-scan` of a planted AWS key and `shell=True` call with the new tools and rules, restores the old pins if any of that fails, and otherwise uploads the new backups and rewrites `deps.json`. Then commit `package.json`, `package-lock.json` and `deps.json`, and run `python install.py`. `--keep` only re-tests and re-publishes the current pins. Old backups stay on the release, so older commits still install.

## Known gaps

- `check-repo` and `find-repo` come from the repo-finder pack in MateuszM02/Agensi; when the build warns, copy `repo-finder/skills/<name>/` from there.
- In the Agensi project its own local-scope `agensi` server takes precedence over the user-level one.
- Cloud sessions and claude.ai chat get none of this; chat gets `chat/preferences.md`.
- Automated binary downloads for `rtk`, `trivy`, `opengrep`, `mcpls`, and `codebase-memory-mcp` support Windows (`x86_64`), macOS (`arm64`/`x86_64`), and Linux (`x86_64`/`arm64`).

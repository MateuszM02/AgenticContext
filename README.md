# claude-global

Personal coding-agent setup: rules, skills, MCP servers and hooks, kept in open formats and installed per user.

## Install on a new Windows PC

In PowerShell (installs Git and the GitHub CLI, signs you in, clones this private repo, runs `install.ps1`):

```powershell
winget install -e --id Git.Git; winget install -e --id GitHub.cli; $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User'); gh auth login -w -p https; gh repo clone MateuszM02/claude-global "$HOME\Pulpit\MateuszM02\claude-global"; powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\Pulpit\MateuszM02\claude-global\install.ps1"
```

`install.ps1` installs what is missing with winget (Git, GitHub CLI, Python 3.13, Node LTS, Claude Code; some may ask for admin rights), pulls the repo and runs `install.py`, which:

- regenerates the memory-archive skill from `memory-engine/store`;
- sets the user variables `CLAUDE_GLOBAL_DIR` (this folder) and `APPFORGE_MEMORY_DIR` (the memory store);
- installs the pinned npm tools (rulesync, the language servers) into `node_modules/`; RTK (Apache-2.0 edition), Trivy and Opengrep into `~/.local/bin`; Opengrep's rules into `~/.cache/claude-global/opengrep-rules`; and launchers in `~/.local/bin` for the two language servers, `security-scan` (`scripts/scan.py`), and `agent-memory` (`scripts/memory_store.py`);
- runs [rulesync](https://github.com/dyoshikawa/rulesync) to write rules, skills, MCP servers and hooks for each agent in `rulesync.jsonc` (`claudecode`, `antigravity-ide`, `antigravity-cli`);
- preserves existing user-configured MCP servers and non-rulesync Antigravity hooks, merges `claude/settings.json` into `~/.claude/settings.json`, and installs the Claude Code plugins it enables.

Afterwards: restart Claude Code and Antigravity (IDE/CLI), sign in to `agensi` via `/mcp` in Claude Code or MCP settings in Antigravity, and paste `chat/preferences.md` into claude.ai profile preferences.

To update a machine, rerun `install.ps1` (or `python install.py` after `git pull`). It only rewrites what changed.

## Layout

| Path | Holds | Becomes (Claude Code / Antigravity) |
|---|---|---|
| `.rulesync/rules/global.md` | Always-on rules, written as facts ("The user prefers…"), under 6,000 characters | `~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md` |
| `.rulesync/rules/machine.md` | Shell and PATH facts, 15 lines at most | `~/.claude/rules/machine.md`, `~/.gemini/config/rules/machine.md` |
| `.rulesync/skills/` | Agent Skills (`SKILL.md` folders); descriptions under 300 characters | `~/.claude/skills/`, `~/.gemini/config/skills/`, `~/.gemini/antigravity-cli/skills/` |
| `.rulesync/mcp.jsonc` | MCP servers for every agent (agensi) | `mcpServers` in `~/.claude.json` and `~/.gemini/config/mcp_config.json` |
| `.rulesync/hooks.jsonc` | Hook registrations for `claudecode`, `antigravity-ide`, and `antigravity-cli` | `hooks` in `~/.claude/settings.json` and `~/.gemini/config/hooks.json` |
| `hooks/` | Hook scripts (`pretool.py`, `memory_commit.py`, `quiet.py`), supporting both Claude and Antigravity payloads | |
| `claude/settings.json` | Claude-only settings rulesync doesn't manage (skill visibility, env, LSP plugins) | merged into `~/.claude/settings.json` |
| `chat/preferences.md` | Chat-safe copy of the rules for claude.ai, where hooks and files don't reach | pasted by hand |
| `memory-engine/` | The live AppForge memory store and a copy of its engine; see its README | |
| `scripts/memory_store.py` | Shared `agent-memory` CLI for reading/writing `memory-engine/store` across Claude, Antigravity, and Gemini | `~/.local/bin/agent-memory` |
| `package.json`, `package-lock.json`, `deps.json` | Exact versions of the outside tools, and the names and checksums of their backup copies | |
| `scripts/scan.py` | The `security-scan` command (see Security scan) | |
| `scripts/update_deps.py` | Moves the pins to newer versions, tests them and publishes the backups (see Dependencies) | |
| `scripts/build_archive.py` | Regenerates `.rulesync/skills/memory-archive/references/` (don't edit those by hand) and warns when check-repo or find-repo differ from their Agensi source | |
| `scripts/verify_parity.py` | Parity & regression verification suite for Claude + Antigravity/Gemini | |
| `local/project-CLAUDE.template.md` | Template for a project's `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` | |
| `reports/`, `research_notes/` | Research behind the hooks | |

rulesync owns `hooks` and `mcpServers` in the Claude files and leaves every other key alone; `install.py` preserves existing unmanaged `mcpServers` and non-rulesync Antigravity hook groups across regenerations. With `"delete": false` it never removes skills it didn't write, so a skill removed from `.rulesync/skills/` must also be deleted from `~/.claude/skills/`, `~/.gemini/config/skills/`, and `~/.gemini/antigravity-cli/skills/` by hand.

## Other agents

Rules, skills and MCP use open formats: rulesync turns them into each agent's own files (`AGENTS.md`, `GEMINI.md`, `~/.agents/skills/`, `~/.gemini/config/`, its MCP config). `rulesync.jsonc` enables `claudecode`, `antigravity-ide`, and `antigravity-cli` out of the box; to add another agent, add its target (`codexcli`, `copilot`, `copilotcli`, `cursor`, `opencode`, …) and rerun the install. Hooks have no single standard across all agents: `hooks/pretool.py` and `hooks/memory_commit.py` detect both Claude Code (`tool_name`/`tool_input`) and Antigravity (`toolCall`) payloads automatically. Both runtimes share the same memory store (`APPFORGE_MEMORY_DIR`) via AppForge MCP or the `agent-memory` CLI, and share the same `~/.local/bin` launchers (`typescript-language-server`, `pyright-langserver`, `security-scan`, `agent-memory`).

## Hooks

Test after any change: `python -I hooks/test_hooks.py` (and `python -I scripts/verify_parity.py` for full parity checks).

- `pretool.py` (PreToolUse, Claude Code & Antigravity): denies secrets in writes, commands, MCP writes and pending commits or pushes; reads of secret files; recursive deletes of roots, home or variable paths; force push, `reset --hard`, `clean -f`, discarding all changes; commits with `--no-verify`, `--author` or another email; overwriting benchmark `results/*.json`. It fails closed: an error in the script exits 2 and blocks every matched tool call until fixed. If the script file is missing, the hook is skipped instead. It also reroutes the noisy commands RTK leaves alone (`npm test`/`ci`/`install`, `node --test`, the AppForge smoke script, `py -m pytest`) through `quiet.py`, which prints a summary and keeps the full log in `%TEMP%/claude-logs` (or `/tmp/claude-logs`); `# raw` in a command skips that. The tests fail if RTK and `quiet.py` would both rewrite a command.
- `rtk hook claude` (PreToolUse, Claude Code): [RTK](https://github.com/rtk-ai/rtk) compresses git, grep, cat, ls, `npm run`, tsc, pytest and gh output. `rtk gain` shows the savings. Telemetry stays off unless `rtk telemetry enable` is run.
- `memory_commit.py` (PostToolUse, Claude Code & Antigravity): commits the memory store after each `memory_write`, `memory_update` or `memory_forget`. It never pushes.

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

Every pinned file also lives on this repo's private [`deps` release](https://github.com/MateuszM02/claude-global/releases/tag/deps): a zip of `node_modules/` named after the lockfile's hash, the three tool binaries and the rule YAML. Tool downloads are checked against the SHA-256 digest GitHub records for each release file. `install.py` uses the backups when npm, a release or the rules repo can't be reached, after checking them against `deps.json`, so a deleted or private upstream doesn't stop a new install.

To update: `python scripts/update_deps.py` takes the newest versions (TypeScript within major 5), keeps the current pin for anything it can't fetch, runs the hook tests, a sandbox install, a start-up check of both language servers and a `security-scan` of a planted AWS key and `shell=True` call with the new tools and rules, restores the old pins if any of that fails, and otherwise uploads the new backups and rewrites `deps.json`. Then commit `package.json`, `package-lock.json` and `deps.json`, and run `python install.py`. `--keep` only re-tests and re-publishes the current pins. Old backups stay on the release, so older commits still install.

## Known gaps

- `check-repo` and `find-repo` come from the repo-finder pack in MateuszM02/Agensi; when the build warns, copy `repo-finder/skills/<name>/` from there.
- In the Agensi project its own local-scope `agensi` server takes precedence over the user-level one.
- Cloud sessions and claude.ai chat get none of this; chat gets `chat/preferences.md`.
- `install.ps1` is Windows-only. `install.py` also runs elsewhere, but prints the RTK and environment-variable steps instead of doing them.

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
- installs RTK (Apache-2.0 edition) and the language servers for the LSP plugins;
- runs [rulesync](https://github.com/dyoshikawa/rulesync) to write rules, skills, MCP servers and hooks for each agent in `rulesync.jsonc`;
- merges `claude/settings.json` into `~/.claude/settings.json` and installs the Claude Code plugins it enables.

Afterwards: restart the agents, run `/mcp` in Claude Code and sign in to agensi, and paste `chat/preferences.md` into claude.ai profile preferences.

To update a machine, rerun `install.ps1` (or `python install.py` after `git pull`). It only rewrites what changed.

## Layout

| Path | Holds | Becomes (Claude Code) |
|---|---|---|
| `.rulesync/rules/global.md` | Always-on rules, written as facts ("The user prefers…"), under 6,000 characters | `~/.claude/CLAUDE.md` |
| `.rulesync/rules/machine.md` | Shell and PATH facts, 15 lines at most | `~/.claude/rules/machine.md` |
| `.rulesync/skills/` | Agent Skills (`SKILL.md` folders); descriptions under 300 characters | `~/.claude/skills/` |
| `.rulesync/mcp.jsonc` | MCP servers for every agent (agensi) | `mcpServers` in `~/.claude.json` |
| `.rulesync/hooks.jsonc` | Hook registrations, under `claudecode` | `hooks` in `~/.claude/settings.json` |
| `hooks/` | Hook scripts, found through `CLAUDE_GLOBAL_DIR` | |
| `claude/settings.json` | Claude-only settings rulesync doesn't manage (skill visibility, env, LSP plugins) | merged into `~/.claude/settings.json` |
| `chat/preferences.md` | Chat-safe copy of the rules for claude.ai, where hooks and files don't reach | pasted by hand |
| `memory-engine/` | The live AppForge memory store and a copy of its engine; see its README | |
| `scripts/build_archive.py` | Regenerates `.rulesync/skills/memory-archive/references/` (don't edit those by hand) and warns when check-repo or find-repo differ from their Agensi source | |
| `local/` | Project `CLAUDE.md` template, and the retired `~/.claude/memory` files in `backup/` | |
| `reports/`, `research_notes/` | Research behind the hooks | |

rulesync owns `hooks` and `mcpServers` in the Claude files and leaves every other key alone. With `"delete": false` it never removes skills it didn't write, so a skill removed from `.rulesync/skills/` must also be deleted from `~/.claude/skills/` by hand.

## Other agents

Rules, skills and MCP use open formats: rulesync turns them into each agent's own files (`AGENTS.md`, `~/.agents/skills/`, its MCP config). To add an agent, add its target to `rulesync.jsonc` (`codexcli`, `copilot`, `copilotcli`, `cursor`, `opencode`, …) and rerun the install. Hooks have no common standard, and the scripts read Claude Code's tool names and payloads, so they stay under `claudecode` until ported.

## Hooks

Test after any change: `python -I hooks/test_hooks.py`.

- `pretool.py` (PreToolUse): denies secrets in writes, commands, MCP writes and pending commits or pushes; reads of secret files; recursive deletes of roots, home or variable paths; force push, `reset --hard`, `clean -f`, discarding all changes; commits with `--no-verify`, `--author` or another email; overwriting benchmark `results/*.json`. It fails closed: an error in the script blocks every matched tool call until fixed. If the script file is missing, the hook is skipped instead. It also reroutes the noisy commands RTK leaves alone (`npm test`/`ci`/`install`, `node --test`, the AppForge smoke script, `py -m pytest`) through `quiet.py`, which prints a summary and keeps the full log in `%TEMP%/claude-logs`; `# raw` in a command skips that. The tests fail if RTK and `quiet.py` would both rewrite a command.
- `rtk hook claude` (PreToolUse): [RTK](https://github.com/rtk-ai/rtk) compresses git, grep, cat, ls, `npm run`, tsc, pytest and gh output. `rtk gain` shows the savings. Telemetry stays off unless `rtk telemetry enable` is run.
- `memory_commit.py` (PostToolUse, async): commits the memory store after each AppForge `memory_write`, `memory_update` or `memory_forget`. It never pushes.

## Code navigation

The `typescript-lsp` and `pyright-lsp` plugins from `claude-plugins-official` give Claude go-to-definition and references. `install.py` pins `typescript-language-server` 5 and TypeScript 5: version 6 of the server needs Node 22.22+, and TypeScript 7 has no `tsserver` for it to use.

## Known gaps

- `check-repo` and `find-repo` come from the repo-finder pack in MateuszM02/Agensi; when the build warns, copy `repo-finder/skills/<name>/` from there.
- In the Agensi project its own local-scope `agensi` server takes precedence over the user-level one.
- Cloud sessions and claude.ai chat get none of this; chat gets `chat/preferences.md`.
- `install.ps1` is Windows-only. `install.py` also runs elsewhere, but prints the RTK and environment-variable steps instead of doing them.

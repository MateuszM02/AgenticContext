# claude-global

Personal Claude setup. This repo is a plugin marketplace added to the claude.ai account, so the `global` plugin syncs to Claude Code on every signed-in machine.

## Where things go

Check top to bottom and use the first row that fits.

| # | Layer | Holds | Home | Budget |
|---|---|---|---|---|
| 1 | Deterministic | Must happen every time, needs no reasoning | `local/hooks/` via user settings while they change, `plugins/global/hooks/` once stable; repo rules in the repo's `.claude/settings.json` | No context unless the hook outputs text |
| 2 | Always-on rules | General rules for every session | `plugins/global/context/global-rules.md` | 6,000 characters (hook cap 10,000) |
| 3 | On-demand knowledge | Workflows and reference material | Account skill if it must reach chat, otherwise `plugins/global/skills/` | Description under 300 characters, SKILL.md is a router |
| 4 | Isolated work | Noisy search, log reading, review | `plugins/global/agents/`, model pinned | Returns a summary only |
| 5 | Machine facts | Shell and PATH quirks | `~/.claude/CLAUDE.md`, from `local/machine-CLAUDE.md` | 15 lines |
| 6 | Machine settings | Model, effort, skill visibility | `~/.claude/settings.json` (plugins can't set these) | |
| 7 | Project | Commands, path-scoped rules, project MCP | Repo `CLAUDE.md` from `local/project-CLAUDE.template.md`, `.claude/rules/`, local-scope MCP | 60 lines, must have a verify command |
| 8 | Learned project facts | What Claude picks up while working | Native auto memory | First 200 lines load |

## Where MCP servers go

Claude Code loads only tool names at startup; schemas load on first use. A server's own instructions still load every session.

| Reach | Home | Add with |
|---|---|---|
| Everywhere, including chat (remote servers only) | claude.ai connectors | claude.ai/customize/connectors |
| Claude Code and Cowork on every signed-in machine | `plugins/global/.mcp.json`, then re-upload the zip | Edit the file |
| This machine, all projects | `~/.claude.json`, top-level `mcpServers` | `claude mcp add -s user` |
| One project, private | `~/.claude.json`, under the project's path | `claude mcp add -s local` |
| One project, shared with the repo | `.mcp.json` in the repo root | `claude mcp add -s project` |

Prefer the narrowest row that covers where the server is needed. AppForge and Agensi are at project-private scope.

## Rules for editing

- Write `global-rules.md` as facts ("The user prefers…"). Hook docs warn that imperative text can trigger prompt-injection defenses.
- Keep `chat/preferences.md` in step with it. Paste it into claude.ai profile preferences after a change, because hooks do not run in chat.
- After changing the plugin or the memory store, run `py local/build-plugin.py --open`, commit the regenerated archive, and drag the selected `dist/global-plugin.zip` onto the claude.ai plugins page it opens. claude.ai has no upload API for personal plugins (the Plugins API is Enterprise-only and read-mostly), so this step stays manual unless the repo is connected as a synced marketplace. The build also warns when `check-repo` or `find-repo` differ from their Agensi source.
- `plugin.json` has no `version`, so with a marketplace each pushed commit counts as a new version.
- Sync needs Claude Code v2.1.273 or later and runs at startup.

## Contents

- `plugins/global/`: the plugin. `agents/` is an empty slot.
- `plugins/global/skills/memory-archive/`: AppForge memories not covered by the rules, generated from `memory-engine/store` by the build. Don't edit `references/` by hand.
- `memory-engine/store/`: the live AppForge memory, its only copy, found through the `APPFORGE_MEMORY_DIR` user variable. `memory-engine/memory/` is an unmodified copy of the engine code. See its README for setup and upkeep.
- `local/`: files the account can't carry, plus the retired `~/.claude/memory` files in `backup/`. Merge `settings.fragment.json` into `~/.claude/settings.json`.
- `local/hooks/`: user-level hooks, registered by `settings.fragment.json` (they need `python` on PATH). Test them with `python -I local/hooks/test_hooks.py` after any change.
  - `pretool.py` (PreToolUse): denies secrets in writes, commands, MCP writes and pending commits or pushes; reads of secret files; recursive deletes of roots, home or variable paths; force push, `reset --hard`, `clean -f`, discarding all changes; commits with `--no-verify`, `--author` or another email; overwriting benchmark `results/*.json`. It fails closed (`onFailure: block`), so a broken script blocks every tool call until fixed. It also reroutes the noisy commands RTK leaves alone (`npm test`/`ci`/`install`, `node --test`, the AppForge smoke script, `py -m pytest`) through `quiet.py`, which prints a summary and keeps the full log in `%TEMP%/claude-logs`; adding `# raw` to a command skips that. The tests fail if RTK and `quiet.py` would both rewrite a command.
  - `rtk hook claude` (PreToolUse, Bash): [RTK](https://github.com/rtk-ai/rtk), Apache-2.0 edition (`rtk-oss-x86_64-pc-windows-msvc.zip` from its releases, `rtk.exe` in `~/.local/bin`), compresses git, grep, cat, ls, `npm run`, tsc, pytest and gh output. `rtk gain` shows the savings. Telemetry stays off unless `rtk telemetry enable` is run.
- Code navigation: the `typescript-lsp` and `pyright-lsp` plugins from `claude-plugins-official` (user scope) give Claude go-to-definition and references. They need `npm i -g typescript-language-server@5 typescript@5 pyright`; `typescript-language-server` 6 needs Node 22.22+, and TypeScript 7 has no `tsserver` for it to use.
  - `memory_commit.py` (PostToolUse, async): commits the memory store after each AppForge `memory_write`, `memory_update` or `memory_forget`. It never pushes.
- `reports/`, `research_notes/`: the research behind the hooks.

## Known gaps

- `check-repo` and `find-repo` live in the plugin because the standalone account skills sync without their `scripts/`. Their source is the repo-finder pack in MateuszM02/Agensi; when the build warns, copy `repo-finder/skills/<name>/` from there.
- The Agensi connector is off by default, not blocked. Desktop sessions follow its claude.ai toggle; turn it on at claude.ai/customize/connectors when needed. Terminal sessions list it as needing sign-in and load none of its tools until you connect it in `/mcp`. The Agensi project also has its own local-scope `agensi` server. Don't use `deniedMcpServers` for this: it is a hard block that needs a settings edit to undo.
- Cloud sessions get account skills only, not the injected rules.

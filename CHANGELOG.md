# Changelog

## 1.5.1
- Merged `cross-os-installer-auditor` and `powershell-compat-auditor` into `.rulesync/subagents/cross-os-auditor.md` (read-only `haiku`/`flash` with shell access for `.sh`/`.ps1` parity, 3-shell completions, and live `pwsh` AST/PS 5.1 checks).
- Folded unique stack checks from `.rulesync/skills/security-triage/` (`--` separator, `302` SSRF redirect hops, PowerShell `& $exe @args`, ZipSlip `GetFullPath` + trailing separator, Trivy offline caveat, license/history checks) into `.rulesync/subagents/security-auditor.md` and removed the duplicate `security-triage` skill.
- Added `RETIRED_SKILLS`/`RETIRED_AGENTS` cleanup (`clean_retired_customizations`) in `agentic/installer/config.py` and `agentic/installer/uninstall.py` so `install.py` and `uninstall.py` remove retired items despite `rulesync` using `delete: false`.
- Unified `Stop` hooks through `hooks/dispatch.py --event stop` across all 5 agents (calls `verify_stop.evaluate()` first and skips `session_end.evaluate()` reflection/watermark on failing or timed-out tests; keeps standalone `verify_stop.py` and `session_end.py` CLIs intact).
- Changed `chrome-devtools` MCP to opt-in by default in `agentic/installer/ecosystem.py` (re-enable anytime with `agentic-context tools enable chrome-devtools`), saving ~700 Turn-1 tokens on Claude, Codex, Copilot, and Cursor.

## 1.5.0
- Hardened `hooks/dispatch.py` with in-process write hygiene lint (blocks hardcoded user home paths, unguarded Python 3.10+ syntax in `AgenticContext` 3.9 dirs, and repo-local `.agentic-lint.json` rules), live `backup321` personal-data-dir guard (allowing `common/agentic-memory`), expanded `_MCP_WRITE_RE`, and stderr logging instead of silent `except Exception: pass`.
- Hardened `hooks/commit_guard.py` to track `cd <dir>` across command segments, read working-tree files on chained `git add && git commit`, check `VERSION`/`pyproject.toml`/`src/*/__init__.py` parity + matching `## X.Y.Z` `CHANGELOG.md` heading, and run check-only `ruff`/`actionlint` when installed.
- Cut dead vendored `memory-engine/memory/` TS copy (~4.9 MB) and stale research dumps (`reports/Useful Claude Code hooks.md`, `research_notes/Useful Claude Code hooks/`); shortened `memory-archive` description and defaulted it to `name-only` in Claude settings.
- Optimized hot paths: `session_start.py` short-circuits subagents (`agentId`), supports `AGENTIC_DISABLE_AGENTS_HINT=1`, caps agent descriptions at 90 chars, and lists new optional CLIs; `hook_adapter.py` runs `memory_commit.py` in-process and fast-returns on non-shell/non-memory calls; `memory_commit.py` supports `PowerShell`; `drift_notify.py` adds a 300s TTL gate; `jit_recall` loads only `global/` + matching project folders.
- Reordered `stop` hooks across all 5 agents so `verify_stop.py` runs before `session_end.py`, removed Copilot `postToolUseFailure` wildcard matcher warning, added PowerShell `tests/*.tests.ps1` detection to `verify_stop.py`, added root `.loop-state*.md` + verify hint to `precompact.py`, switched `agentic/plugin/builder.py` to `read_version()`, fixed `budget.py` Codex `.agents/skills` / Cursor rules / unreadable MCP reporting, rendered OS `machine.md` into `~/.codex/AGENTS.md`, and cleaned Cursor rules on uninstall.
- Pinned `haiku`/`flash` on `security-auditor` and `ai-detector`, added 2 read-only `haiku`/`flash` subagents (`powershell-compat-auditor`, `state-and-sync-auditor`), added 5 cross-repo skills (`cross-os-cli-kit` with `check_cli_parity.py`, `sqlite-sync-safe`, `subscription-cli-llm`, `localhost-web-ui`, `security-triage`), and fixed missing `:-` empty-word fallback in `completions/_agentic-context`.
- Integrated permissive optional CLIs (`ruff`, `sqlite-utils`, `ast-grep-cli`/`sg`, `mcp2cli`, `actionlint`, `hurl`, `agent-browser`) across `ecosystem.py`, `uninstall.py`, `tools_mgr.py`, and `doctor.py`; added Claude `WorktreeCreate` (`hooks/worktree_setup.py`) and `TaskCompleted` (`verify_stop.py`) hooks plus regression tests.

## 1.4.0
- Added precision-gated Just-In-Time (JIT) memory recall (`agentic/memory/recall.py` + `hooks/memory_recall.py`): pure-Python BM25 with EN/PL stopword filtering, per-conversation dedup, secret filtering, and strict threshold gate (**0%** false positives / 0 tokens on routine prompts, **~131 tok** avg on real matches).
- Wired `hooks/memory_recall.py` across all 5 agents: Antigravity `PreInvocation` (prompt + `invocationNum > 1` transcript error pitfall lookup), Claude/Copilot/Cursor `UserPromptSubmit`/`beforeSubmitPrompt` + `PostToolUseFailure` error lookup, and Codex `UserPromptSubmit`.
- Added debounced retrieval-hit tracking (`record_recall_hits` / `flush_recall_hits`) across `agent-memory recall`/`read` and JIT injections, flushed automatically in `session_end.py` and `agent-memory sync` so `retrieval_count`, `last_retrieved`, and decay scoring work in practice.
- Upgraded `session_start.py` to prioritize top 3 active-project `pitfall`/`decision` entries with short inline body snippets + IDs, trim global startup titles from 4 to 2, and check `buffer`/`semantic` dir mtimes in `INDEX.md` fast-path.
- Tightened `session_end.py` Stop reflection to require >=1 file edit or >=2 command/search calls (skipping pure Q&A and single-command lookups), added a concise recall trigger rule to `.rulesync/rules/global.md`, and cleaned up redundant `scan.py` branch + dead `cur_root_keys` assignment in `config.py`.

## 1.3.0
- Added unified in-process PreToolUse dispatcher (`hooks/dispatch.py`) collapsing 3–6 serial Python subprocesses per tool call into one VM across all 5 agents (~2–5x faster: AGY 200→104 ms, Claude 185→87 ms, Codex/Copilot/Cursor ~420→85 ms).
- Added `agentic-context budget [--bench] [--json]` (`agentic/budget.py`) measuring startup token footprint and hook latency across all 5 agents, and `agentic-context tools [list|enable|disable]` (`agentic/tools_mgr.py`) toggling optional plugins and MCP servers.
- Extended `agentic-doctor` with deep 5-agent checks: TOML validation (`codex/config.toml` & `mcpls.toml`), `web-research` venv import check, `.rulesync/skills/**/__pycache__` drift check (`--fix`), `PermissionError` resilience, and 5-agent `dispatch.py` live smoke tests.
- Fixed Windows PS 5.1 UTF-8 BOM crashes (`install.ps1`, `uninstall.ps1`, `read_json`), null User `Path`/PS quote escaping, Codex TOML Windows path escaping, non-MCP `config.toml` section preservation, stale MCP path refresh, `uninstall --keep-tools` preserving `web-research`, `claude_plugins=[]` fallback, `update_deps.py` 5-tool tracking, Zsh `_describe` inline arrays, stale memory `KINDS` in completions, offline Trivy `--skip-db-update` retry, `web-research` SSRF/5MB cap, `install.sh` piped/keg-only handling, and duplicate `"What's new:"` output.
- Added Linux `x86_64`/`arm64` auto-install for all 5 pinned binaries in `deps.py`, full completion parity across zsh/bash/PowerShell (including `budget`, `tools`, `ai-text-detect`, `web-research`), and updated `README.md` + root `AGENTS.md`.
- Optimized `session_start.py` (`INDEX.md` fast-path + target-aware agent dirs), `session_end.py` (chunked backwards tail scan), atomic `XDG_STATE_HOME` state writes, `quiet.py` lazy log pruning, lazy CLI imports, `hooks/_hook_io.py`, parameterized managed block helpers, and decomposed `validator.py:validate_plugin` / `agentic_cli.py:cmd_update`.

## 1.2.1
- Added `upgrade-loop` global skill (`.rulesync/skills/upgrade-loop/`): 2-phase full-repository verification and 4-wave `agentic-loop` optimization workflow with wave-boundary time-budget guards, atomic commits, `adversarial-verifier` gate, `references/wave-playbook.md`, and pure-stdlib `scripts/repo_metrics.py` (`--compare` Markdown deltas).

## 1.2.0
- Expanded `rulesync` and installer/uninstaller support to 5 coding agents: **Claude Code**, **Google Antigravity (IDE & CLI)**, **GPT Codex**, **GitHub Copilot**, and **Cursor** (via `hooks/hook_adapter.py`).
- Added project-independent lifecycle hooks: `commit_guard.py` (manifest version sync, opt-in version bump, cross-OS shell lint), `agy_guard.py` (`agy` flag/slug checks + LLM eval confirmation), `verify_stop.py` (change-gated offline test runner), and `drift_notify.py` (zero-token `PostInvocation` drift notice).
- Added 7 specialized subagents: `cross-os-installer-auditor`, `repro-fixture-engineer`, `eval-regression-analyst`, `web-ui-verifier`, `skill-plugin-packager`, `web-researcher`, and `repo-optimizer`.
- Added `repo-architect` orchestrator skill (`scripts/audit_layout.py`, greenfield/brownfield guides) and local non-LLM `web-research` CLI (`trafilatura` + `ddgs`).
- Packaged ecosystem MCPs and tools in `install.py` / `deps.json` (`mcpls`, `codebase-memory-mcp`/`cbm`, `fast-anything`, `skillspector`, `egm` disabled by default; `context7` and `chrome-devtools` configured for non-Antigravity agents) plus compact 1-line `SessionStart` pointer for on-demand tools.
- Upgraded `uninstall.sh`, `uninstall.ps1`, and `uninstall.py` to JobFinder-style interactive confirmation (`Enter` = yes, `-y`/`--yes`, `AGENTIC_CONTEXT_AUTO_UNINSTALL=1`, never blocks non-interactively) and added `agentic-context uninstall` + completions.

## 1.1.0
- Added unified `agentic-context` CLI (`help`, `version`, `update`, `status`, `doctor`, `memory`, `scan`, `sync-prefs`, `build-plugin`, `install`, `completion`).
- Added `update` (`--dry-run`, `--force`) and `version` commands with install-manifest mismatch detection and delta release notes.
- Added `status` dashboard (`--json`) reporting memory store path/entries/conflicts, config/plugin status, and git hook state.
- Added `agentic-doctor --fix` auto-remediation and consistent aligned help formatting across `agentic-context`, `agent-memory`, `agentic-doctor`, and `security-scan`.
- Added zsh, bash, and PowerShell tab autocompletion wired into `install.py` and reverted cleanly by `uninstall.py`.

## 1.0.0
- Modularized `agentic/` core, shared cross-agent Claude/Antigravity/Gemini rules/hooks/memory (`agent-memory`, `agentic-doctor`, `security-scan`), and platform installers/uninstallers.

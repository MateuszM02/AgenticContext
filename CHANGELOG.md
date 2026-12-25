# Changelog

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

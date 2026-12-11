# Changelog

## 1.1.0
- Added unified `agentic-context` CLI (`help`, `version`, `update`, `status`, `doctor`, `memory`, `scan`, `sync-prefs`, `build-plugin`, `install`, `completion`).
- Added `update` (`--dry-run`, `--force`) and `version` commands with install-manifest mismatch detection and delta release notes.
- Added `status` dashboard (`--json`) reporting memory store path/entries/conflicts, config/plugin status, and git hook state.
- Added `agentic-doctor --fix` auto-remediation and consistent aligned help formatting across `agentic-context`, `agent-memory`, `agentic-doctor`, and `security-scan`.
- Added zsh, bash, and PowerShell tab autocompletion wired into `install.py` and reverted cleanly by `uninstall.py`.

## 1.0.0
- Modularized `agentic/` core, shared cross-agent Claude/Antigravity/Gemini rules/hooks/memory (`agent-memory`, `agentic-doctor`, `security-scan`), and platform installers/uninstallers.

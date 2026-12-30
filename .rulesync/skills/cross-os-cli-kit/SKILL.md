---
name: cross-os-cli-kit
description: "Expert cross-OS CLI contract: version/CHANGELOG sync, manifest-driven update/uninstall, 3-shell completions, PS 5.1/POSIX installers, and parity checks."
---
# Cross-OS CLI Kit

Standard engineering contract for personal desktop CLIs targeting macOS, Linux, and Windows (PowerShell 5.1 + 7).

## 1. Single Version Source & Release Notes
- Align `VERSION`, `pyproject.toml`, `package.json`, `src/*/__init__.py`, and plugin manifests (`plugin.json`); read `VERSION` dynamically at runtime instead of hardcoding version literals.
- Require a matching `## X.Y.Z` heading in `CHANGELOG.md` on every bump so `update` can print delta release notes between `manifest.version` and `HEAD`.
- Record an install manifest (`~/.local/state/<app>/install-manifest.json` storing `version`, `commit`, `branch`, `repo_dir`, `bin_files`, `optional_clis`, `cache_dirs`, `shell_profile`). Warn in `status`/`version` when the installed manifest differs from the repo checkout.

## 2. Lifecycle Command Contract
- `version [--json]`: repo version, git commit/branch, and install-manifest drift warning.
- `doctor [--home DIR] [--fix] [--json]`: read-only health check returning exit `0` (`ok`/`warn`) or `1` (`fail`); `--fix` repairs only safe, reversible drift (never overwrites user config or deletes data).
- `update [--dry-run] [--force]`: `--dry-run` shows pending commits/notes without mutating; `--force` requires explicit flag before discarding local repo edits; re-run installer silently (`--quiet-notes`) and print delta `CHANGELOG.md` notes once.
- `uninstall [-y|--yes] [--keep-tools] [--keep-node-modules] [--home DIR]`: ask before removing shared tools/system deps (`Enter` = yes, never block non-interactive stdin); **never** delete user data, databases, credentials, non-managed hooks/MCPs, or the repo folder itself.

## 3. 3-Shell Completions & Installer Hazards
Read [references/installers-and-completions.md](references/installers-and-completions.md) for concrete `zsh`/`bash`/`pwsh` templates, piped `curl | bash` guards, Homebrew keg-only `PATH`, and Windows PS 5.1 UTF-8 / null-`Path` fixes. Key traps:
- **zsh bare TAB**: always write `local cur="${words[CURRENT]:-}"` and `local prev="${words[CURRENT-1]:-}"` — unguarded indexing breaks or throws under `set -u` when completing an empty trailing arg.
- **Line endings & BOM**: `.sh`, `.bash`, `.zsh`, and `completions/*` must be **LF-only with zero UTF-8 BOM**; PowerShell 5.1 `Out-File -Encoding UTF8` adds BOM (breaks Unix tools & `claude -p`).
- **Windows `User` `Path`**: `[Environment]::GetEnvironmentVariable('Path', 'User')` returns `$null` on clean profiles; guard before `-split ';'` and quote single quotes in generated PS strings.
- **No deprecated deps**: refuse deprecated npm packages in `package-lock.json` and pin maintained permissive-license (MIT/Apache-2.0/BSD) dependencies only.

## 4. Automated Parity Gate
Run the zero-LLM checker before committing CLI, installer, completion, or release changes:

```bash
python3 -I "$AGENTIC_CONTEXT_DIR/.rulesync/skills/cross-os-cli-kit/scripts/check_cli_parity.py" .
```

Also pair with `cross-os-auditor` (static `.sh`/`.ps1` parity + live `pwsh` AST syntax check), `root-cause-debugger` (cross-OS/PS 5.1/BOM regressions), and `feature-workflow` / `testing-workflow` for multi-file CLI changes.

## Reference Index
- [references/installers-and-completions.md](references/installers-and-completions.md) — `zsh`/`bash`/`pwsh` completion snippets, piped `install.sh` + Homebrew keg-only PATH, PS 5.1 BOM-free file writes, ZipSlip/TarSlip-safe extraction, and README one-liner checklist.

---
name: cross-os-cli-kit
description: Cross-OS CLI checklist and parity checker for VERSION/CHANGELOG sync, 3-shell completions, and safe installers/uninstallers.
---
# Cross-OS CLI Kit

Standard contract for personal desktop CLIs across macOS, Linux, and Windows.

## Checklist
1. **Single version source**: keep `VERSION`, `pyproject.toml`, `src/*/__init__.py`, and plugin manifests aligned; add a matching `## X.Y.Z` heading in `CHANGELOG.md` for every bump.
2. **Lifecycle commands**: provide `version`, `doctor`, `update` (`--dry-run` / `--force` printing release notes), and clean `uninstall` preserving user data and non-managed config.
3. **3-shell tab completions (`zsh`, `bash`, `pwsh`)**:
   - In `zsh`, always handle empty current word (`cur="${words[CURRENT]:-}"`) on bare TAB before filtering flags/subcommands.
   - Quote all paths and avoid hardcoding user home directories.
   - Ship LF-only line endings with no UTF-8 BOM on `.sh`, `.bash`, `.zsh`, and `completions/*`.
4. **One-command install**: start `README.md` with working macOS/Linux (`.sh`) and Windows (`.ps1`) one-liners matching real script paths and flags.

## Automated Check
Run the zero-LLM checker before committing CLI/completion/release changes:

```bash
python3 -I "$AGENTIC_CONTEXT_DIR/.rulesync/skills/cross-os-cli-kit/scripts/check_cli_parity.py" .
```

# AgenticContext

Cross-agent source (`rulesync`, hooks, skills, subagents, MCP, shared memory) installed for Claude Code, Google Antigravity (IDE & CLI), GPT Codex, GitHub Copilot, and Cursor.

## Layout

- `agentic/` — modular Python core (`common`, `security`, `yaml_frontmatter`, `rules_gen`, `ai_text`, `ai_text_patterns`, `budget`, `usage`, `usage_providers`, `repo_harden`, `tools_mgr`, `cli_commands`, `doctor_checks`, `guard/`, `memory/`, `plugin/`, `installer/` incl. `hooks_sync.py`)
- `hooks/` — `dispatch.py` (+ `_dispatch_guards.py`, `_scope_guard.py`; unified in-process `PreToolUse` + `Stop` dispatcher for all 5 agents), `_hook_io.py`, `pretool.py` (self-protected standalone guard), `commit_guard.py`, `agy_guard.py`, `hook_adapter.py`, `memory_recall.py` (JIT prompt/error recall), `session_start.py`, `session_end.py`, `verify_stop.py`, `drift_notify.py`, `worktree_setup.py`, `memory_commit.py`, `precompact.py`, `git_precommit.py`, `quiet.py`, split tests (`test_new_hooks.py`, `_test_guard_hooks.py`, `_test_lifecycle_hooks.py`)
- `.rulesync/` — rules (`global.md`, `machine.md`), 13 skills (incl. `feature-workflow`, `readme-craft`), 14 subagents (incl. `cross-os-auditor`, `root-cause-debugger`), `hooks.jsonc`, `mcp.jsonc`, `permissions.jsonc`, `.aiignore`
- `scripts/` — CLI entrypoints (`agentic_cli.py`, `doctor.py`, `scan.py`, `memory_store.py`, `web_research.py`, `ai_text_detect.py`, `statusline.py`, `update_deps.py`, `build_plugin.py`, `build_archive.py`, `sync_chat_prefs.py`) and split verification suites (`_test_modular_core.py`, `_test_modular_cli.py`, `_test_ecosystem_roundtrip.py`)
- `completions/` — zsh, bash, and PowerShell argument completers
- `memory-engine/store/` — fallback/seed Markdown memory store (vendored TS engine removed in `v1.5.0`)

## Verify

```sh
python3 -I hooks/test_hooks.py && python3 -I hooks/test_new_hooks.py && python3 -I scripts/test_usage.py && python3 -I scripts/test_harden_repo.py && python3 -I scripts/test_modular.py && python3 -I scripts/test_ecosystem.py && python3 -I scripts/test_ai_text.py && python3 -I scripts/verify_parity.py && python3 -I scripts/verify_improvements.py && python3 -I scripts/verify_7_9.py && python3 -I scripts/verify_10_15.py
```

Also run `python3 -I scripts/doctor.py` and `python3 -I scripts/build_plugin.py --out /tmp/ac-plug --validate && rm -rf /tmp/ac-plug`.
For selective runs matching CI, use `python3 -I scripts/run_tests.py --changed HEAD` (or `--all`). `.github/workflows/ci.yml` runs automatically on `main` (required `ci-gate` check) and manually on other branches via `gh workflow run ci.yml --ref <branch>`.

## Rules & Pitfalls

- **Frozen tests**: Do not edit `hooks/test_hooks.py`, `scripts/verify_parity.py`, `scripts/verify_improvements.py`, `scripts/verify_7_9.py`, or `scripts/verify_10_15.py`.
- **Self-protection**: `hooks/pretool.py` and `agentic/guard/*.py` are protected by live `PreToolUse` (`AGENTIC_ALLOW_SELF_EDIT=1` required from the host; never bypass a deny).
- **Python 3.9 compatibility**: `scripts/` and `.rulesync/skills/*/scripts/*.py` run on macOS `/usr/bin/python3` (3.9); use `from __future__ import annotations`, no backslashes in f-string expressions, and guard 3.10+ stdlib imports (`tomllib`).
- **Release parity**: Keep `VERSION` and `CHANGELOG.md` in sync (`agentic/plugin/builder.py` reads `VERSION` dynamically).
- **No bytecode in skills**: Run skill scripts with `python3 -B` so `skillspector` stays free of `SC8`/`SC9` warnings.
- **Windows defaults**: Preserve BOM-free UTF-8 writes in `install.ps1` and `read_json(..., encoding="utf-8-sig")`.

---
name: upgrade-loop
description: Run a 2-phase full-repo audit and agentic-loop upgrade across correctness, security, tokens, time complexity, and structure with atomic commits and before/after metrics. Use when auditing or optimizing a repo across multiple axes.
---
# Upgrade Loop

Run a comprehensive, verifiable repository audit and multi-wave optimization using `agentic-loop` discipline: **OBSERVE → ACT → CHECK → VERIFY → RECORD → DECIDE**.

## Default 2-Phase Flow

Always run **Phase 1** first and pause for explicit user approval (selected waves + time budget) before modifying any file.

### Phase 1: Read-Only Multi-Axis Audit & Wave Proposal

1. **Mechanical checks (zero LLM):**
   - Run `python3 scripts/repo_metrics.py <repo_path> [--src SUBDIR] --with-layout-audit --json` (use `python` on Windows; reports LOC, oversized files, Python AST cyclomatic complexity, duplicate function names, layout hygiene).
   - Run `security-scan <repo_path>` (Trivy + Opengrep; note if Trivy DB is offline).
   - Run `mcpls` diagnostics (`get_diagnostics`) on the largest/hottest source files if available.
   - Check project memory with `agent-memory recall "<repo_name>" --scope all --limit 10`.
2. **Parallel read-only subagents:**
   - `repo-optimizer`: ranked audit across code clarity, module structure, algorithmic Big-O complexity, LLM token usage & latency, and security.
   - `fast-explorer`: module inventory, import graph, largest functions, and lazy/circular imports.
   - `cross-os-auditor`: only if the repo ships `.sh`/`.ps1` installers, PowerShell libs, or shell completions.
   - `root-cause-debugger`: when isolating non-trivial or flaky P0 bugs (or after a failed fix retry in Phase 2).
   - `plan-critic`: optional pre-mortem check on the proposed waves before starting Phase 2.
3. **Spot-check directly:** Open the exact lines cited for every P0/P1 finding before proposing it so no stale or unverified claim enters the plan.
4. **Present 4 ranked atomic waves** (see `references/wave-playbook.md`) and pause to ask the user:
   - Which waves to execute (or all 4)
   - Hard wall-clock time cap (e.g., 30 min)
   - Any protected/out-of-scope paths (e.g., user data, output folders, vendored clones; optionally enforce with `.agentic-scope.json`)

### Phase 2: `agentic-loop` Wave Execution

Read and follow the `agentic-loop` skill contract before making edits.

1. **Pre-flight & baseline (before Wave 1):**
   - Record `start_epoch` and `deadline_epoch = start_epoch + budget_sec`.
   - Confirm `git status -sb` is clean on the current branch.
   - Capture baseline metrics to scratch: `python3 scripts/repo_metrics.py <repo_path> --test-cmd "<offline test cmd>" --with-layout-audit --json --out <scratch>/before.json`.
   - If the repo has LLM prompts, scrapers, or hot loops, write a deterministic zero-LLM scratch benchmark (`bench_<repo>.py`) outputting JSON merged into baseline/after comparisons.
   - Initialize durable disk state (`<scratch>/loop-state-<repo>-opt.md`) with frozen contract, protected paths, deadline epoch, and baseline numbers. Never write secrets into state files.
2. **Wave-boundary execution (never abort mid-wave):**
   - Execute waves in order: **Wave 1** (correctness, security, dead code) → **Wave 2** (token/API & wall-clock latency) → **Wave 3** (Big-O & hot loops) → **Wave 4** (structure, clarity, repo hygiene).
   - **Time guard before starting each wave:** read current epoch (`python3 -c "import time; print(int(time.time()))"`, or `[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()` in PowerShell) and check `remaining = deadline_epoch - now` against the wave-boundary guard in `references/wave-playbook.md`. If remaining time is below the guard, do **not** start the next wave — jump straight to Phase 3 and report `BUDGET HALT 🛑`.
   - Before refactoring any module, grep tests for imported/monkeypatched symbols and log assertions. Add offline regression tests (or use `repro-fixture-engineer`) for every bug fix and optimization.
   - Never weaken or delete existing tests, never touch protected/user-data paths, never run live LLM/network calls in tests, and never auto-push unless asked.
   - After a wave passes the full test suite (and layout/security checks when relevant), make **one atomic commit** on the current branch and append metrics/hash to the state file. Revert cleanly if a wave still fails after 1 fix retry (`max_no_progress = 1`) and halt.

### Phase 3: Maker-Checker & Before-vs-After Report

1. Re-run `repo_metrics.py` (`--out <scratch>/after.json`), domain benchmark (if used), `security-scan`, and the project's health/doctor check.
2. Invoke `adversarial-verifier` (read-only) to audit `<base_sha>..HEAD`, test integrity, security, concurrency/cache isolation, and protected-path compliance. If `VERDICT: REJECTED` and budget allows, fix every MAJOR finding in one commit, re-verify, and re-run the verifier until `VERDICT: APPROVED`.
3. Generate the comparison table: `python3 scripts/repo_metrics.py --compare <scratch>/before.json <scratch>/after.json`.
4. Update the state file and `agent-memory`, then report concisely:
   - Honest final status: `SUCCESS ✅` (all selected waves + `VERDICT: APPROVED`) or `BUDGET HALT 🛑` / `BLOCKED 🛑`.
   - Elapsed time vs cap, commit hashes on current branch (explicitly noting pushed vs not pushed).
   - **Before vs. After** Markdown table (runtime microbenchmarks, token/call counts, LOC, largest file, max CC, tests passed, layout warnings, security findings).
   - If live runs were skipped, provide an explicit **Estimated Live-Run Savings** section labeling all assumptions as estimates.

## Reference Index

- `scripts/repo_metrics.py` — pure-stdlib zero-LLM metrics & `--compare` Markdown table generator.
- `references/wave-playbook.md` — 4-wave checklists, time-budget guards, domain benchmark hooks, and contract-safety pitfalls.

# Upgrade Loop — Wave Playbook & Guardrails

## Standard 4-Wave Checklists

### Wave 1 — Correctness, Security & Dead Code (Low Risk)
- Normalization/identity bugs (e.g., regexes stripping `+`/`#`, inconsistent URL normalization across modules).
- Logic bugs in diagnostics/status paths (e.g., reused `ok` boolean masking an earlier failure).
- Input & boundary security: enforce `http://`/`https://` schemes on scraped/LLM URLs, escape shell/PowerShell quotes, add `Host`/`Origin`/`Content-Type` checks on localhost HTTP servers (handling malformed/empty `Host` and missing `Content-Type` on non-empty mutating requests).
- Guard process-group kills against `ProcessLookupError`; remove verified unused imports, dead constants, duplicate returns, and obsolete files.
- Add offline regression tests for every bug fix and security guard.

### Wave 2 — Token Usage, API Cost & Wall-Clock Latency (Highest ROI)
- Replace repeated verbose JSON keys in LLM batch lists with compact headered tables (pipe/TSV) while preserving 1-item-per-line parsing contracts.
- Balance batch remainders (avoid tiny trailing batches) and scale intermediate tournament quotas based on batch count.
- Deduplicate profile/policy context sent to LLMs — **critical:** if stripping raw config JSON, ensure every non-mandatory filter value remains visible in the text summary so neither LLM loses active preferences.
- Strip legal/RODO/GDPR/cookie boilerplate before description length caps.
- Replace echoed metadata in strong-model JSON outputs with short integer IDs and hydrate canonical fields deterministically in Python.
- Make schema/column discovery incremental (send only unseen columns) and filter obvious non-content URLs (`/login`, `/privacy`, static assets) before link-discovery prompts.
- Parallelize independent I/O or scraping stages with bounded `ThreadPoolExecutor`, deterministic result ordering, and fast `stop_event` propagation on fatal errors.

### Wave 3 — Algorithmic Big-O & Hot Loops
- Replace nested `O(C × R × K)` scans with single-pass `O(R × K)` collectors and early exit.
- Pre-index records once before extracting multiple fields (`O(R × (K + M))`).
- Precompile module-level regexes and add per-run compiled rule/profile + lazy per-item folded-field views.
- Use zero-copy `json.JSONDecoder().raw_decode(text, start)` instead of slicing `text[start:]`.
- Short-circuit cheap exact matches before scanning/casefolding full record bodies.
- Cache static JSON/config reads in memory keyed by `(path, mtime_ns, size)` — **critical:** guard cache reads/writes with a lock and return `copy.deepcopy()` snapshots whenever callers run concurrently.
- Reuse precomputed reports/results inside preview/estimator endpoints so work runs once per request.

### Wave 4 — Code Clarity, Structure & Repo Hygiene
- Extract large inline HTML/CSS/JS string literals into static asset files (keep byte-for-byte parity when tests assert markup).
- Split oversized modules (> 500 LOC) cleanly by responsibility (parsers, model/config, engine) and re-export symbols from the original module so zero imports break.
- Consolidate duplicated stdlib helpers (`atomic_write_text`, `norm_url`, `fold_text`, key normalization) into a small shared `utils.py`. (Do not replace `mkstemp` calls that intentionally create unique timestamped files.)
- Replace `ModuleType` attribute monkey-patching with an explicit `reload_config()` method.
- Decompose high-complexity dispatchers and check runners (`dispatch_request`, `run_doctor`, `run_update`) into cohesive helpers.
- Fix `audit_layout.py` warnings: add concise `AGENTS.md` (with verify command & pitfalls) and ignore `.env` / `.env.*` in `.gitignore`.
- **Domain routing**: see **Specialist Subagents & Domain Skills Routing** in `../SKILL.md` to pull in the matching skill/subagent for cross-OS (`cross-os-cli-kit`/`cross-os-auditor`/`ci-cd-workflows`), security & state (`security-auditor`/`sqlite-sync-safe`/`state-and-sync-auditor`), web UI (`frontend-design`/`localhost-web-ui`/`web-ui-verifier`), packaging (`skill-plugin-packager`), research/evals (`web-researcher`/`subscription-cli-llm`/`eval-regression-analyst`), docs/prose (`readme-craft`/`ai-detector`/`text-humanizer`), or reuse (`find-repo`/`check-repo`).
- **Diff-simplification pass (`feature-workflow` Stage 4: Diff Simplify) before Phase 3**: review `git diff` and strip speculative abstractions, dead code, unnecessary wrappers/indirection, duplicated helpers, noisy comments, and leftover debug residue (`print`, stray temp files).

## Time-Budget Guard Table

Given total budget `T` seconds (`deadline_epoch = start_epoch + T`), check `remaining = deadline_epoch - now` (`python3 -c "import time; print(int(time.time()))"` or `[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()` in PowerShell) **before** starting each wave (never abort mid-wave):

| Transition | Minimum `remaining` required | Example for `T = 30 min` |
| --- | --- | --- |
| Before Wave 2 | `max(300s, 0.20 * T)` | `>= 360s` (6 min) |
| Before Wave 3 | `max(300s, 0.20 * T)` | `>= 360s` (6 min) |
| Before Wave 4 | `max(420s, 0.25 * T)` | `>= 450s` (7.5 min) |
| Final verify + `adversarial-verifier` | Reserved inside guards above | Always completes cleanly |

If `remaining` is below the guard, stop starting new waves, run Phase 3 on the already-committed waves, and report `BUDGET HALT 🛑` honestly.

## Domain Benchmark Hook (Zero-LLM)

When a repo contains LLM prompts, scrapers, pipelines, or hot paths, create `<scratch>/bench_<repo>.py` (pure stdlib, offline, monkeypatched LLM/network calls) outputting flat JSON keys that merge cleanly with `repo_metrics.py --compare`:
- Prompt token estimates (`round(len(text) / 3.8)` for mixed EN/PL/JSON; also record raw chars and call/round counts).
- Expected output token estimates when slimming strong-model schemas.
- Median of 3–5 runs (ms) for each hot function on realistic synthetic inputs.

## Contract-Safety Checklist (Check Before Editing)
- Grep `tests/` for exact log strings, batch sizes, prompt literals, and monkeypatched module attributes.
- Keep unit-testable pure routers (e.g., `dispatch_request(method, path, body)`) decoupled from HTTP header validation in the socket handler.
- Never modify user data directories, generated output folders, external synced folders, or vendored nested git clones.
- Keep `dependencies = []` (or permissively licensed, maintained deps only when strictly requested).
- Do not push commits unless the user explicitly asks.
- **Security-relevant audit trigger (Phase 3 / `adversarial-verifier`)**: explicitly flag and audit any diff that runs shell/subprocess commands, handles untrusted input, modifies a guard/gate, touches secrets, crosses a trust boundary, or alters plugin/skill lookup — or record a concrete reason why audit was skipped.

## Live-Run Savings Estimation Checklist (When Live Calls Are Omitted)
- Read the user's real config read-only (board/source count, batch/limit settings, active cache size).
- Scale only from measured offline ratios (chars/tokens, calls/rounds, CPU ms).
- Explicitly separate **measured offline numbers** from **estimated live numbers**, listing every assumption (per-source scrape latency, filter survival rate, output tokens/sec, rate limits/CPU saturation).

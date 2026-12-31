# Brownfield Repository Improvement Workflow

1. **Baseline & Map (read-only):**
   - Run `python3 scripts/audit_layout.py <repo_path>` for deterministic structural findings.
   - Use `mcpls` (diagnostics/references) or `cbm` (`customization://cbm`) to map callers and change blast radius before moving code.
   - Search existing agent skills via `agentic-context skills search "<topic>"` when `skills-hub` is installed.
2. **Tri-Axis Audit:**
   - Delegate to `repo-optimizer` to produce a ranked table covering **time**, **tokens**, and **security**.
   - Delegate to `cross-os-auditor` if the repo ships `.sh`/`.ps1` installers, PowerShell libs, or shell completions.
3. **Plan Atomic Changes:**
   - Keep one logical refactor per commit. Never mix structural moves with behavioral changes.
   - Avoid splitting files under ~400–500 LOC unless cohesion clearly improves.
4. **Lock Behavior Before Refactoring:**
   - Use `repro-fixture-engineer` to add characterization or regression tests covering public CLI/API contracts and known edge cases (offline, zero live LLM calls).
5. **Execute & Verify:**
   - Apply minimal edits, run the repo's verify command + `security-scan .` + `audit_layout.py`.
   - Finish with `adversarial-verifier` (`VERDICT: APPROVED`) before merging or pushing.

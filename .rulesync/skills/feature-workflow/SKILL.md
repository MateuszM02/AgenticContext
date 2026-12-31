---
name: feature-workflow
description: >-
  Structured 5-stage feature workflow: read-only research with divergence gate,
  spec-gated AC-N plan, vertical TDD build, diff simplify, and validation.
---
# Feature Workflow

Lightweight delivery loop for non-trivial features and multi-file changes (no mandatory tracking folders or ceremony). Skip this workflow for trivial typo or one-line edits.

## 5 Stages (In Order)

1. **Research (read-only; no code changes)**
   - Preflight `git status -sb`, branch, and dirty files; avoid mixing unrelated features on one branch.
   - Check for prior work / existing helpers before building new code (`find-repo`, `check-repo`, codebase grep, `web-researcher` for external docs, `agentic-context skills search` if `skills-hub` is installed).
   - Run `<cli> --help`, inspect live CI/runner manifests, and check `agentic-context impact <paths>` before guessing flags, versions, or frozen-test contracts.
   - Map every file to edit plus **one hop** of callers and dependencies both ways (delegate broad surveys to `fast-explorer`); read entry points, adjacent modules, and existing tests.
   - Run the **Divergence Gate**: if the request conflicts with existing specs, docs, or code, **stop and ask** before guessing.
   - Ask only **FAR** questions (**F**actual, **A**ctionable, **R**elevant) — batch them together.

2. **Spec-Gated Plan (no code)**
   - Produce 5 compact sections (see [references/spec-and-validation.md](references/spec-and-validation.md)):
     1. **Implementation Spec**: files to create/change, public contracts, types, import directions, error flow.
     2. **Scope**: both **In Scope** and **Out Of Scope** (required).
     3. **Success Criteria**: `AC-N` entries in Given/When/Then passing the 4-point Spec Gate.
     4. **Tests**: must-have tests, coverage areas, deferred items with reasons, test command (never left empty).
     5. **Decisions**: key choice + brief rationale (write an ADR if architectural).
   - Pause for explicit confirmation whenever work is large, ambiguous, or touches contracts/security. Silence is not approval.
   - Run `plan-critic` (read-only) before implementing high-risk plans to catch frozen-test conflicts, unverified CLI/CI assumptions, precedence bugs, and cross-OS traps.
   - Optional: create a temporary `.agentic-scope.json` (`{"allowed_paths": [...], "mode": "ask"}`) to keep edits strictly inside agreed paths.

3. **Vertical Implement**
   - Work in small vertical slices (~2–3 files each). Run independent slices in parallel subagents when safe.
   - Follow **TDD by default** via `testing-workflow` (failing test → minimal code → green → refactor). If TDD does not fit (spike, thin glue, exploratory UI), state why; must-have tests are still required before done.
   - Match agreed types, signatures, and contracts exactly. Record out-of-scope temptations as follow-ups instead of expanding the diff.

4. **Diff Simplify**
   - Inspect `git diff` and strip speculative abstractions, dead code, unnecessary wrappers/indirection, duplication, noisy comments, and leftover debug residue.
   - Check LOC/CC regressions with `upgrade-loop` (`scripts/repo_metrics.py`) when touching complex modules.

5. **Validate**
   - Run must-have tests and quote observed output (`exit 0` + non-zero work/test count + negative case + executed platform).
   - Verify every `AC-N` has direct evidence; flag any skip or unverified platform explicitly.
   - Trigger a security audit (`security-auditor` / `security-scan`) if the diff is **security-relevant** (runs commands, handles untrusted input, modifies a guard/gate, touches secrets, crosses a trust boundary, or alters plugin/skill lookup).
   - Call `adversarial-verifier` before finishing or merging major changes.
   - Remove any temporary `.agentic-scope.json` created for this task before finishing (or ensure it is git-ignored).

## Bug Fixes & Changed Requirements

- **Non-trivial or flaky bugs**: follow the 6-step evidence-first protocol in [references/debug-protocol.md](references/debug-protocol.md) (delegate read-only isolation to `root-cause-debugger`, then build the failing repro via `repro-fixture-engineer`).
- **Mid-flight requirement changes**: follow the Course-Correction checklist in [references/spec-and-validation.md](references/spec-and-validation.md) before patching.

## Domain Skills & Specialist Auditors

- Cross-OS & CI: `cross-os-cli-kit`, `cross-os-auditor`, `ci-cd-workflows`
- Web UI & localhost dashboards: `frontend-design`, `localhost-web-ui`, `web-ui-verifier`
- Persistence, sync & LLM CLIs: `sqlite-sync-safe`, `state-and-sync-auditor`, `subscription-cli-llm`, `eval-regression-analyst`
- Repo structure, bundles & docs: `repo-architect`, `skill-plugin-packager`, `readme-craft`, `ai-detector`, `text-humanizer`

## Reference Index

- [references/spec-and-validation.md](references/spec-and-validation.md) — Spec Gate, Divergence Gate, Security Trigger, ADR template, and Course-Correction protocol.
- [references/debug-protocol.md](references/debug-protocol.md) — 6-step root-cause debugging loop (`REPRODUCE → OBSERVE → HYPOTHESIZE → ISOLATE → CONFIRM → FIX`).

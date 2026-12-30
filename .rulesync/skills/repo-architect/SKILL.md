---
name: repo-architect
description: >-
  Orchestrate end-to-end repository creation or structural refactoring: layout
  planning, reuse checks, cross-OS installers, agent rules, test harnesses, and
  verification gates.
---
# Repo Architect

Use this skill when designing a brand-new repository from scratch or improving the layout, tooling, and engineering hygiene of an existing repository.

## Choose the Workflow

1. **New repository (greenfield):** Read `references/greenfield.md`. Start with the reuse gate (`find-repo` / `check-repo`) before scaffolding anything new.
2. **Existing repository (brownfield):** Read `references/brownfield.md`. Run the deterministic layout audit first:

```text
python3 scripts/audit_layout.py <repo_path> [--json]
```

## Core Principles

- **Mechanical checks before reasoning:** Always run `scripts/audit_layout.py` before proposing structural changes.
- **Keep repos lean:** Modular folders, one logical change per commit, offline deterministic tests, zero speculative abstractions.
- **Cross-OS first:** Parallel `.sh` and `.ps1` installers/uninstallers, README starting with a one-command install, and a documented verify command in `AGENTS.md` / `CLAUDE.md` / `GEMINI.md`.
- **GitHub defaults:** Immediately after `gh repo create`, run `agentic-context harden-repo` to protect the default branch, lock Actions tokens to `read`, disable auto-merge, and enable secret scanning/push protection on public repos.
- **Delegate cleanly:** Pair with `feature-workflow` (1-hop research, Divergence Gate, `AC-N` Spec Gate, Diff Simplify), `upgrade-loop` (metrics/waves), `testing-workflow`, `ci-cd-workflows`, `cross-os-cli-kit`, `readme-craft`, `root-cause-debugger` (brownfield/flaky bugs), `repro-fixture-engineer` (tests first), `repo-optimizer` (time/tokens/security), `security-auditor`, `cross-os-auditor` (installer & PS 5.1/7 parity), `state-and-sync-auditor` + `sqlite-sync-safe` (persistence), `skill-plugin-packager` (skill/plugin bundles), `frontend-design` + `localhost-web-ui` + `web-ui-verifier` (web UIs), `subscription-cli-llm` (CLI LLM wrappers), and `adversarial-verifier` (final gate).

## Reference Index

- `scripts/audit_layout.py` — deterministic repo layout & hygiene checker (zero LLM).
- `references/greenfield.md` — end-to-end workflow and blueprints for new repos.
- `references/brownfield.md` — safe refactoring workflow for existing repos.

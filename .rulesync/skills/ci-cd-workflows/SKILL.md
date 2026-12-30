---
name: ci-cd-workflows
description: Selective 3-OS GitHub Actions playbook for Linux, Windows, and macOS with ci-gate and runner pitfalls.
---
# CI/CD Workflows (3-OS GitHub Actions)

Playbook for fast, free-tier-friendly, selective GitHub Actions pipelines across `ubuntu-latest`, `windows-latest`, and `macos-latest`.

## Core Contract
1. **Selective detection (`detect` job)**: compute changed files once via a shared repo script (e.g. `scripts/run_tests.py --plan`) with fail-safe fallback to `full=true` on unknown files, zero-SHA first pushes, or `workflow_dispatch` with `full=true`.
2. **Mandatory `ci-gate` aggregator (`if: always()`)**: require `ci-gate` (not individual matrix jobs) in branch protection so cleanly skipped path-filtered jobs never block merges.
3. **Least privilege & concurrency**: set `permissions: { contents: read }`; cancel stale PR/feature runs, never cancel `main`.
4. **Conditional dependency installs**: gate `actions/setup-node` + `npm ci` behind `needs_node == 'true'` so pure-Python/docs changes skip Node setup.
5. **Trigger scope**: automatic runs on `main` (`push`/`pull_request`); manual runs on other branches via `workflow_dispatch` (`gh workflow run ci.yml --ref <branch>`) using `git merge-base origin/main HEAD`.

## Runner Preflight Rules
Read [references/github-actions-3os.md](references/github-actions-3os.md) before writing or modifying workflows. Always verify live runner versions (`actions/python-versions` `versions-manifest.json`), keep Unix scripts LF-only via `.gitattributes`, avoid Windows `System32\bash.exe` WSL stubs, and inspect failures via `gh api --allow-escape-sequences .../logs`.

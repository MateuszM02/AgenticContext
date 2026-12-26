---
name: testing-workflow
description: "Strict Red-Green-Refactor TDD, offline unit/contract tests, hurl HTTP suites, and agent-browser E2E web testing workflow."
---
# Testing Workflow

Use when writing features, fixing bugs, or setting up test suites across Python, JS/TS, PowerShell, and HTTP/web apps.

## 1. Red -> Green -> Refactor Loop
1. **Red**: write a focused failing test describing the desired behavior (or reproducing the bug). Run it and confirm it fails for the expected reason.
2. **Green**: implement the smallest change that makes the test pass.
3. **Refactor**: clean up duplication or naming only while tests stay green, then re-run the affected suite.

## 2. Tool Routing
- **Unit & regression tests**: `pytest` (Python), stdlib `unittest`, `pwsh -NoProfile -File tests/*.tests.ps1` (PowerShell), `npm test` (JS/TS).
- **HTTP API contract tests**: `hurl` plain-text `.hurl` files for FastAPI/stdlib HTTP endpoints (status, JSON shape, error codes).
- **Headless browser E2E**: `agent-browser` (compact text refs, isolated temp data dir) against a local test server; always tear the server down in `finally`/trap so no orphan process remains.
- **Minimal bug repros**: delegate offline fixture creation to `repro-fixture-engineer`.
- **LLM/eval comparisons**: delegate regression analysis to `eval-regression-analyst` (Haiku/Flash-only for non-local LLM runs; ask the user first with run count and rough token estimate).

## 3. Anti-Flake & Isolation Rules
- Zero external network calls and zero live paid LLM calls in unit/CI tests (use local fixtures, fake HTTP/CLI stubs, or recorded payloads).
- Never mutate live personal data directories during tests; point state/DB/config paths at a temporary directory.
- Keep tests deterministic: control clocks, random seeds, temp dirs, and env vars; restore mutated env/files.
- Never use arbitrary `sleep` for synchronization — poll readiness endpoints or await explicit conditions with bounded timeouts.

## 4. Test Quality Checklist
- Test observable behavior and contracts, not private implementation details or brittle internal mocks.
- Cover boundary cases, invalid inputs, error paths, and reload/persistence roundtrips.
- Keep fixtures minimal and readable; prefer parameterized cases over copy-pasted test bodies.

---
name: testing-workflow
description: "Expert Red-Green-Refactor TDD, edge-case attack matrix, property-based/contract/E2E testing, mocking gates, and mutation-kill audits."
---
# Expert Testing Workflow

Every test exists to catch a specific production break. Two governing laws:

```text
1. Every test names the break it catches (a bug, not a design decision).
2. Every test exercises the real thing (mock only slow/external system boundaries).
```

Violating the letter of the loop produces confirmation-bias suites that pass while bugs ship.

## 1. The Iron Law & Vertical Slices

```text
NO PRODUCTION CODE WITHOUT A WATCHED-FAILING TEST FIRST
```

Work in **vertical tracer-bullet slices** (one seam -> one test -> one minimal implementation -> repeat), never horizontal bulk dumps of imagined tests written before understanding the code.

1. **RED**: Write one focused failing test through a public seam describing *what* happens, not *how*.
2. **Verify RED (mandatory)**: Run that exact test and confirm:
   - it **fails** (assertion mismatch), not errors (syntax/import typo);
   - the failure message proves the missing behavior or bug.
   - Passed immediately? You are testing existing behavior — fix or delete the test.
3. **GREEN**: Write the smallest real code to pass this test. No speculative branches or premature abstractions.
4. **Verify GREEN**: Run the test plus impacted suite — all green, zero skipped/xfailed silently.
5. **REFACTOR**: Clean duplication or naming only while tests stay green, then re-run.

## 2. Pre-Test Seam & Edge-Case Gate

Before writing tests, list:
1. **Public seams under test** (CLI command + exit code + stdout/stderr, HTTP route + status + JSON schema, library function return/error contract, DB/store roundtrip, user-visible browser flow). Never test private helpers or upstream framework mechanics.
2. **Break each test catches** (one line: *"catches off-by-one when page_size == total"* or *"catches raw SQLite copy losing WAL frames"*).
3. **Independent expected value** (hand-derived literal, worked example, or spec fixture — never recomputed with the production function or shared helper).
4. **Edge-case attack sweep** — read [references/edge-case-matrix.md](references/edge-case-matrix.md) and check every applicable dimension:
   - Numeric, pagination & off-by-one (`0`, `-1`, `n-1/n/n+1`, `NaN`/`Inf`, float precision)
   - Strings, Unicode, encoding & cross-OS paths (`""`, whitespace, PL/DE/CJK/RTL/ZWNJ/emoji, UTF-8 BOM `\ufeff`, CRLF/LF, spaces/quotes, case-sensitive vs case-insensitive FS)
   - Collections, schemas & malformed payloads (`[]`, 1 item, duplicates, wrong types, missing/extra keys, truncated JSON, oversized input)
   - State, time, persistence & concurrency (empty/corrupt DB, partial atomic write, lock contention, `*.conflict*` sync files, stale cache invalidation, TTL/DST/UTC/leap-day, duplicate retry idempotency)
   - Security & trust boundaries (path traversal `../`/ZipSlip, shell/SQL metacharacters, SSRF loopback/metadata IPs, `Host`/`Origin` CSRF, secret redaction in HTML/JSON/logs, `401`/`403`/`429`)

## 3. Technique Selector (Match Tool to Risk)

| Risk / Surface | Expert Technique |
| --- | --- |
| Branching logic, parsers, validators, formatters | Parameterized boundary tables (`pytest.mark.parametrize`, `unittest.subTest`, `pwsh *.tests.ps1`, `test.each`) with literal `want` values |
| Wide input space (parsers, serializers, redactors, normalizers, calculators, state machines) | **Property-based testing** (`Hypothesis` in Python, `fast-check` in TS): round-trip `decode(encode(x)) == x`, idempotency `f(f(x)) == f(x)`, crash-freedom/no-secret-leak, differential oracle vs naive reference. Pin every shrunk counterexample as a permanent regression case. |
| CLI, subprocess, file/SQLite stores | Real temp dir (`tmp_path`/`TemporaryDirectory`), real SQLite DB, real subprocess invocation checking exit code + files + stderr; fake stub executables on `PATH` only for external tools/LLMs |
| HTTP / FastAPI / localhost dashboards | Declarative `hurl` `.hurl` suites (status, headers, JSON assertions, 400 rollback, CSRF/bad-`Host`, secret absence) |
| Web UI / interactive flows | `agent-browser` or Playwright against an ephemeral server + isolated temp data dir + guaranteed teardown in `finally`/`trap`; assert rendered roles/states, reload persistence, **0 console errors**, and **0 failed network calls** |
| Reported bug | Delegate unclear/flaky root causes to `root-cause-debugger` first (Steps 1–5), then build the minimal offline fixture + failing repro with `repro-fixture-engineer` (Step 6) before editing production code |
| LLM / prompt / ranking pipelines | Offline recorded fixtures only in unit tests; use `eval-regression-analyst` for benchmark diffs (Haiku/Flash-only; ask user first with run count and rough token estimate) |

See [references/edge-case-matrix.md](references/edge-case-matrix.md) for concrete `Hypothesis`, `fast-check`, `hurl`, and `agent-browser` patterns.
For cross-OS fixtures in Python tests, reuse `agentic/test_helpers.py` (`make_fake_cli`, `init_test_git`, `init_test_bare_git`, `FakeWinPath`), run `agentic-context lint-os .` (catches `COS006`/`COS007` test traps), and run single-line mutant probes with `scripts/mutation_check.py`. Pair with `ci-cd-workflows` (3-OS GitHub Actions), `web-ui-verifier` (live localhost UI checks), `cross-os-auditor` (installer/PS 5.1+7 checks), and `state-and-sync-auditor` (WAL/conflict/atomic-write checks).

## 4. Mocking Gate & Anti-Patterns

Read [references/mocking-and-anti-patterns.md](references/mocking-and-anti-patterns.md) whenever adding a mock, spy, or test helper. Non-negotiables:
- **Mock system boundaries only** (network, external APIs, clock/randomness, paid CLIs) — never internal modules or collaborators you own.
- **Keep side effects real**: if duplicate detection reads a config write, mock the transport below it, not the method that writes config.
- **Mirror complete real shapes**: partial mocks hide integration breaks when downstream code reads an omitted field.
- **Ban mirror assertions, change detectors, mock-existence checks, source-text greps, horizontal dumps, test-only methods on production classes, and arbitrary `sleep`.**

## 5. A Green Test Can Lie (Anti-False-Green Rules)

- **Exit code 0 is not proof**: assert the tested path actually executed (files scanned > 0, collected test count > 0, expected artifact/row produced).
- **Mandatory negative case**: break the input (malformed payload, unauthorized request, missing field) and assert failure is actually reported.
- **Skip hygiene**: skip conditions must cover *all* dependencies of the target (not just one binary). Treat a high or unexpected skip count as a finding, and explicitly state which platforms/OSes were executed.
- **No silent weakening**: never weaken, skip, or drop a must-have test or acceptance criterion without explicit user approval and a recorded reason.
- **Real output only**: quote observed command output and never fabricate timestamps or run summaries (use `date '+%Y-%m-%d %H:%M'` when recording timestamps).

## 6. Mandatory Mutation-Kill Audit (Before Claiming Done)

Mentally mutate the production code you changed. Confirm **at least one test fails** for every realistic mutant:

- [ ] **Relational flip**: `<` -> `<=`, `>` -> `>=`, `==` -> `!=`
- [ ] **Branch inversion**: `if cond` -> `if not cond` or early return
- [ ] **Dropped side effect**: remove DB/file write, cache invalidation, `fsync`/`os.replace`, or cleanup
- [ ] **Default / empty return**: return `[]`, `None`, `{}`, `0`, or `True`
- [ ] **Dropped guard/validation**: remove zero/empty/null/auth/path-traversal/secret check
- [ ] **Swapped args or wrong constant**: swap two params, shift timeout/limit by ±1
- [ ] **Broken idempotency / retry**: call operation twice on same input or after partial failure

Any surviving mutant marks an unprotected behavior — add one targeted literal test (or strengthen the assertion) to kill it, or delete dead code if the mutation is unreachable.

## 7. Isolation & Determinism Floor

- Zero external network calls and zero live paid LLM calls in unit/CI tests.
- Never touch live user data directories; override state/config/DB paths to a temp dir.
- Control clocks, seeds, env vars, and working directories; restore all overrides on teardown.
- Replace fixed `sleep()` calls with bounded readiness/condition polling.
- When modifying scripts/CLIs, execute them against controlled inputs — never prove behavior by grepping source text.

## Reference Index

- [references/edge-case-matrix.md](references/edge-case-matrix.md) — domain-by-domain edge-case tables + `Hypothesis`, `fast-check`, `hurl`, and `agent-browser` recipes.
- [references/mocking-and-anti-patterns.md](references/mocking-and-anti-patterns.md) — `Bad` vs `Good` examples for tautologies, mock drift, change detectors, slicing, and smell checklist.

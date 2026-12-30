# Evidence-First 6-Step Debug Protocol

> **One Rule:** No production fix is proposed until the root cause can be stated in **one sentence**, backed by concrete evidence that explains **all** observed symptoms.

Skip straight to a fix only for genuinely obvious defects (typo, visible off-by-one). For non-trivial, intermittent, or cross-module bugs, follow steps 1–6 in order. If the main conversation gets cluttered or starts guessing, delegate steps 1–5 to the read-only `root-cause-debugger` subagent.

## Step 1 — REPRODUCE
- Run the exact failing command and keep raw output.
- Repeat to confirm determinism and minimize the input/steps.
- **Intermittent / flaky?** Characterize the flake first (failure rate over N runs, timing/order/concurrency sensitivity, environment differences) before theorizing.

## Step 2 — OBSERVE
- Read full error messages, stack traces, and logs — never skim just the last line.
- Check version, branch, `git status`, config, env vars, and actual inputs.
- Add temporary targeted instrumentation only if facts are missing (remove before finishing).
- **No theories yet.**

## Step 3 — HYPOTHESIZE
- List 2–4 **falsifiable** hypotheses ordered by likelihood.
- For each, write what observation would **confirm** it and what would **disprove** it.

## Step 4 — ISOLATE
- Halve the search space (`git bisect`, binary-search the input, toggle half the pipeline/config).
- Change **one variable at a time** so signal is never conflated.
- Re-check logs/values after each single change.

## Step 5 — CONFIRM
- State the root cause in **one sentence** with an evidence chain (`file:line` + raw command/log output).
- Verify it explains **every** symptom — if a symptom does not fit, return to Step 3.

## Step 6 — FIX (Regression Test First)
1. Write a minimal offline regression test reproducing the bug (delegate to `repro-fixture-engineer` when appropriate).
2. Run it against the unmodified code and **watch it FAIL** on the matching assertion (not a syntax/import typo).
3. Apply the **smallest** fix addressing the confirmed root cause (no speculative cleanup in the same diff).
4. Run the regression test and confirm it passes (plus assert non-zero work executed).
5. Re-run the original reproduction command and surrounding test suite.
6. **Still broken?** Revert the failed guess and return to Step 3 — **never stack guesses**.

## Required Handoff (When Done)
- One-sentence root cause + evidence chain (`file:line`, raw output)
- Minimal fix diff summary
- Failing-before / passing-after test proof (including platform executed)

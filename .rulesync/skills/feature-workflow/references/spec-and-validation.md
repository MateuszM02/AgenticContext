# Spec Gate, Divergence Gate, ADRs & Course Correction

Consult during **Research**, **Plan**, **Validate**, or when requirements shift mid-implementation.

## 1. Divergence Gate (Research Stage)

Stop and ask the user **before planning or editing** whenever the request conflicts with existing code, docs, tests, or prior decisions. Present the conflict clearly with 4 concrete options:

1. Follow the new request (update conflicting docs/tests explicitly).
2. Update the spec/design first, then implement.
3. Build what the existing spec/code specifies instead.
4. Stop / clarify.

Also record unknowns with **impact** and **how to resolve** so guesses never masquerade as facts.

## 2. The 4-Point Spec Gate (Plan Stage)

Every acceptance criterion must pass all 4 checks before implementation starts:

1. Has a stable ID (`AC-1`, `AC-2`, ...).
2. Has at least one **executable assertion** (command, HTTP call, function call, or UI flow).
3. `Then` is concrete enough to decide **pass/fail objectively** from observed output.
4. When derived from a ticket/issue/spec, links its source ID and never drops a required criterion without a recorded decision.

```text
Good: AC-1 — Given a valid JSON payload, When POST /webhooks is called,
      Then status is 202 and one row appears in RetryQueue.
Bad : AC-1 — Given a request, When POST /webhooks is called,
      Then the request is handled properly.
```

## 3. Mandatory Plan Template (Compact)

```markdown
### Implementation Spec
- Files to create/modify, public types/signatures, import directions, execution/error flow.

### Scope
- **In Scope:** ...
- **Out Of Scope:** ... (temptations found later go to Follow-Ups, not the diff)

### Success Criteria
- **AC-1:** Given ..., When ..., Then ...

### Tests
- **Must-have:** ... (exact command, framework, negative case)
- **Full coverage areas:** ...
- **Deferred (with reason):** ...

### Decisions
- Choice — concise rationale.
```

## 4. Security-Relevant Audit Trigger (Validate Stage)

Treat a change as **security-relevant** (run `security-auditor` / `security-scan` or record a concrete reason why not) if it does any of:

- Executes shell or subprocess commands.
- Parses or handles untrusted/external input (HTTP, files, archives, CLI args, scraped HTML).
- Modifies an auth check, permission rule, hook, guard, or merge gate.
- Touches secrets, tokens, credentials, or `.env` handling.
- Crosses a trust boundary (network, localhost server, IPC, user/admin boundary).
- Alters plugin, skill, or dynamic module discovery/loading.

## 5. Lightweight ADR Template (Architectural Decisions)

Use inline in PR/commit notes or `docs/adr/NNN-slug.md` when a decision is hard to reverse:

```markdown
# ADR-NNN: <Title>
- **Status:** Accepted | Superseded
- **Context:** What constraint or problem forced a choice?
- **Decision:** What we chose (one paragraph).
- **Alternatives considered:** Option A (rejected: ...), Option B (rejected: ...).
- **Consequences:** Trade-offs, migrations, or follow-ups.
```

## 6. Mid-Flight Course Correction

When a requirement changes during implementation:

1. Pause editing immediately.
2. Map **every affected artifact** (plan/spec `AC-N`, code modules, tests, docs, README/CHANGELOG).
3. Propose minimal updates to each affected artifact together (never silently mutate criteria).
4. Resume coding only after confirming the revised scope and updated `AC-N` / test plan.

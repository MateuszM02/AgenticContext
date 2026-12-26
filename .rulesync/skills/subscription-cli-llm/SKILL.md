---
name: subscription-cli-llm
description: "Wrapper contract for local subscription CLIs (claude, codex, agy): env stripping, tier slugs, BOM piping, and mock tests."
---
# Subscription CLI LLM Wrappers

Standard pattern for calling local `claude`, `codex`, or `agy` CLIs instead of paid API keys.

## Contract
1. **Strip API key env vars**: remove `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY` from the subprocess env so calls bill the user's subscription, never a metered key.
2. **CLI flags & model tiers**:
   - Use current non-legacy model slugs (never hardcode obsolete Gemini `<= 3` slugs).
   - Verify exact CLI flags (e.g., avoid unsupported `--mode default` on `agy`; check `--help` on the installed version).
   - Route cheap tasks/evals to Haiku / Flash-Lite / Flash; ask the user with run count + rough token estimate before launching heavy LLM eval runs.
3. **Cross-OS stdin encoding**: on PowerShell/Windows, pipe UTF-8 *without* BOM (e.g., `[System.Text.UTF8Encoding]::new($false)`) so `claude -p` does not choke on `\ufeff`.
4. **Health probe & timeouts**: expose an auth/availability check for `doctor` (fast `--version`/status flag, no billable prompt) and enforce explicit subprocess timeouts.
5. **Resilience & checkpoints**: catch CLI failures into a typed error (`LLMError`), persist progress checkpoints atomically after each batch so long runs resume cleanly, and track token usage (never dollar estimates).
6. **Offline tests**: mock subprocess execution with deterministic fixture outputs; never hit live CLIs in unit/CI test suites.

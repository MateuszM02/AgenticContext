# Greenfield Repository Workflow

1. **Reuse Gate (before writing code):**
   - Run `find-repo` for the core need and `check-repo` on the top 2–3 candidates.
   - Prefer maintained, permissively licensed (`MIT`, `Apache-2.0`, `BSD`) libraries or CLIs over rebuilding from scratch.
   - Check for reusable agent skills via `agentic-context skills search "<topic>"` when `skills-hub` is installed.
2. **Design & Spec Review:**
   - Draft a compact `DESIGN.md` or plan with explicit goal, non-goals, public CLI/API contract, and acceptance checks.
   - Optionally enable `egm` (`customization://egm`) for a fresh-eyes critique before scaffolding.
3. **Minimal Modular Layout:**
   - **Python (`uv`):** `pyproject.toml`, `src/<pkg>/`, `tests/`, `install.sh`, `install.ps1`, `uninstall.sh`, `uninstall.ps1`, `README.md`, `AGENTS.md`.
   - **TypeScript / Node:** `package.json`, `src/`, `tests/`, `tsconfig.json`, `README.md`, `AGENTS.md`.
   - **Rust / Go:** `Cargo.toml` or `go.mod`, `src/` or `cmd/`+`internal/`, `tests/` or `*_test.go`, `README.md`, `AGENTS.md`.
   - Add `.gitignore` (ignoring `.env*`, build artifacts, local data, caches) and `.env.example` if config uses env vars.
4. **One-Command Install & Agent Rules:**
   - Put the one-command install at the very top of `README.md`.
   - Keep `AGENTS.md` (or `CLAUDE.md`/`GEMINI.md`) concise with the exact offline verify command, version-bump rule (if applicable), and protected files.
5. **Verification & GitHub Hardening Gate:**
   - Add offline deterministic regression tests (`tests/`) with zero network or paid LLM calls.
   - Run `scripts/audit_layout.py .`, the project test command, `security-scan .`, and `cross-os-auditor` (if installers exist) plus `adversarial-verifier`.
   - After creating the GitHub remote (`gh repo create`), run `agentic-context harden-repo` so default-branch protection, `read`-only Actions permissions, `auto_merge: false`, and public secret scanning/push protection are applied immediately.

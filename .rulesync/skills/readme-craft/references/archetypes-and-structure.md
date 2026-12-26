# README Archetypes, Drift Checklist & GFM Craft

Synthesized from MIT-licensed upstream standards:
- `oil-oil/beautify-github-readme` — first-screen test, `Value -> Proof -> Install -> Outcomes`, privacy defaults, SVG validation.
- `RichardLitt/standard-readme` — canonical section order, short-description discipline, TOC requirement, zero broken links, linted examples.
- `github/awesome-copilot` (`skills/create-readme`) — full-workspace inspection, GFM admonitions, restrained emojis, omitting empty boilerplate.

## 1. Archetype Blueprints

### A. CLI / Desktop App
1. **Title + 1-line description** (< 120 chars, matches manifest/GitHub description).
2. **Install** (one-command install per OS right at the top; minimal prerequisites in 1 sentence).
3. **Quickstart / Common Commands** (3–8 real commands verified against `--help`, with expected output if helpful).
4. **Update & Uninstall** (explicit flags, what is removed vs preserved).
5. **Configuration / Flags** (table of env vars or config keys inside `<details>` if > 8 rows).
6. **Troubleshooting / Known Gaps** (real failure modes and exact fixes).
7. **License** (only if a `LICENSE` file exists — omit empty boilerplate).

### B. Library / SDK (`standard-readme` order)
1. **Title** (matches package/repo name) + optional **Banner** / **Badges** (max 4).
2. **Short Description** (< 120 chars) + brief 2–4 line context.
3. **Table of Contents** (required when > 120 lines; captures all `##` headings, omits Title & TOC).
4. **Install** (exact package manager command).
5. **Usage** (minimal runnable snippet that passes the repo's linter/typechecker).
6. **API** (compact signature table or link to generated docs).
7. **Maintainers / Contributing / License** (omit if covered cleanly by dedicated files or not applicable).

### C. Web App / Service
1. **Title + 1-line value** + screenshot or compact architecture Mermaid diagram (`flowchart LR`).
2. **Quickstart (Local / Docker)** (exact env copy + run command + health URL).
3. **Configuration** (`.env.example` keys, never real values).
4. **Architecture & Data Flow** (brief overview; push deep internals to `docs/`).
5. **Verification / Tests** (exact offline test command).
6. **Security / Deployment Notes** (bind address, auth requirements, backups).

### D. Personal Config / Tooling Monorepo
1. **Title + 1-line scope** (supported runtimes/OSes).
2. **Install** (macOS, Linux, Windows one-liners immediately visible above the fold).
3. **Quick Commands** (table mapping everyday tasks to real CLI invocations).
4. **Table of Contents** (when > 120 lines).
5. **What Installer Configures** (tight bullets: managed files, preserved user config, opt-in/default-off items).
6. **Update & Uninstall** (flags + safety guarantees).
7. **Layout** (compact table mapping top-level dirs/modules to deployed locations).
8. **Operational Sections** (Hooks, Security Scan, Dependencies + license table, Known Gaps). Put long enumerations inside `<details><summary>` blocks so the page stays scannable.

## 2. Existing-README Drift Checklist
When refreshing an existing README, audit every factual surface against live code:
- **CLI flags & subcommands**: run `--help` on every binary/CLI mentioned; delete removed flags, add new ones.
- **Paths & layout table**: verify every file/dir listed still exists and note renamed/merged modules or skills.
- **Counts & lists**: recount subagents, skills, hooks, test suites, and supported platforms.
- **Dependencies & licenses**: cross-check `package.json`, `pyproject.toml`, `deps.json`, and lockfiles; remove deleted vendored code rows.
- **Install / Uninstall blocks**: confirm script paths, flag names, and env var names match current `.sh`, `.ps1`, and `.py` entrypoints.
- **Internal `#anchors`**: verify every TOC/cross-section link matches its heading's GitHub slug.
- **Preserve working anchors & voice**: don't rename headings needlessly if external links or docs point to them.

## 3. GFM Craft Rules
- **Tables over walls of prose**: any list of >= 4 parallel items with 2+ attributes (command + purpose, path + role, tool + license) scans better as a table.
- **Progressive disclosure (`<details>`)**: wrap dense reference lists (10+ hooks, full env var matrix, long migration notes) in `<details><summary>...</summary>` with a blank line after `</summary>`.
- **GFM Alerts**: use `> [!NOTE]`, `> [!TIP]`, `> [!IMPORTANT]`, or `> [!WARNING]` sparingly for genuinely critical caveats; never nest or stack two alerts consecutively.
- **Badges**: max 4 on public repos (CI, latest release, license, supported runtime). Zero fake/vanity badges or external tracking shields on private repos.
- **Diagrams & images**: prefer Mermaid `flowchart`/`sequenceDiagram` (auto-adapts to GitHub light/dark) over static raster boxes. For custom SVGs, always include `viewBox` and `<title>`, and avoid `<script>` or `<foreignObject>`. Use `<picture>` with `prefers-color-scheme` when shipping light/dark PNGs.
- **No boilerplate padding**: omit empty `## Roadmap`, `## Acknowledgements`, or `## Star History` sections unless real content exists.

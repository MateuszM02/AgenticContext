---
name: readme-craft
description: "Expert README generation, refresh, and audit workflow: codebase grounding, archetype blueprints, anti-slop prose rules, and deterministic link/SVG/hygiene checker."
---
# README Craft

Generate, refresh, or audit `README.md` files that explain what a project does in five seconds and get a cold reader to a working first run with zero fluff, broken links, or invented flags.

## Workflow

### 1. Ground Every Claim in Real Code (Zero Hallucination)
Read the repository before drafting a line:
- Identity & version: `VERSION`, `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`, `LICENSE`, `CHANGELOG.md`.
- Real interface: run `--help` (or read `argparse`/`commander`/`clap` definitions), `install.sh`/`install.ps1`, `uninstall.*`, and CI workflows.
- Layout & conventions: directory tree, `AGENTS.md` / `CLAUDE.md` / `GEMINI.md`, and the existing `README.md` (if refreshing).
- Never invent flags, paths, metrics, badges, supported OSes, or license names not confirmed in the repo.

### 2. Pass the First-Screen Test & Choose an Archetype
Without scrolling, a new visitor must answer three questions:
1. **What is this?** (one plain sentence)
2. **What does it do for me?** (concrete outcome or compact proof)
3. **How do I run it first?** (shortest copy-paste command)

Default sequence:
```text
Value -> Proof -> Install & First Use -> Core Capabilities -> Operations (Update/Uninstall) -> Layout & Reference
```

Read [references/archetypes-and-structure.md](references/archetypes-and-structure.md) for section blueprints across **CLI / Desktop App**, **Library / SDK**, **Web App / Service**, and **Personal Config / Tooling Monorepo**, plus the existing-README drift checklist and GFM craft rules (`<details>`, alerts, Mermaid, badges).

### 3. Apply Anti-Slop, Privacy, and Diff-Respect Rules
Read [references/anti-slop-and-proof.md](references/anti-slop-and-proof.md) for concrete `Bad` vs `Good` rewrites and red flags. Core rules:
- **Zero hype adjectives**: cut `seamless`, `blazing-fast`, `robust`, `comprehensive`, `cutting-edge`, `leverages`, `empowers`, `effortless`, `game-changing`, `innovative`.
- **Minimal emojis & badges**: plain headings (no emoji prefixes on every `##`); max 4 meaningful badges on public repos (0 on private repos).
- **Privacy by default**: never leak personal home paths, private repo names/logs, raw transcripts, tokens, or unredacted benchmark dumps. Use `$HOME`, `~`, or `%USERPROFILE%`.
- **Modify with precision**: when updating an existing README, preserve accurate voice, working anchors, and user-chosen sections; fix drifted counts, stale tables, removed files, broken links, and outdated CLI flags.
- **Keep copyable commands in Markdown**, never trapped inside SVGs.

### 4. Run the Deterministic Audit Gate
Run the zero-LLM checker before finishing any README edit:

```bash
python3 -B "$AGENTIC_CONTEXT_DIR/.rulesync/skills/readme-craft/scripts/audit_readme.py" README.md
```

Pass `--json` for structured output or `--require-quickstart` for apps/CLIs. Fix every **error** (broken relative link or image, broken `#anchor`, invalid SVG, missing `alt`, leaked personal path, placeholder token) and review every **warning** (hype buzzwords, emoji-heading spam, long README missing TOC/`<details>`). When prose is long, also check it with `ai-text-detect README.md`.

## Reference Index
- [references/archetypes-and-structure.md](references/archetypes-and-structure.md) — 4 project archetypes, drift-audit checklist, GFM `<details>` / alert / Mermaid / badge rules, and MIT source attribution.
- [references/anti-slop-and-proof.md](references/anti-slop-and-proof.md) — `Bad` vs `Good` rewrites for pitches, installs, tables, and proof-before-claims.
- [scripts/audit_readme.py](scripts/audit_readme.py) — pure-stdlib Python 3.9 checker for links, GitHub `#anchor` slugs, SVG validity, `alt` text, leaked paths, placeholders, buzzwords, and emoji density.

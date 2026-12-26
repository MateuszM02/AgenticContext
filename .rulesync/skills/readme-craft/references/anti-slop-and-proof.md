# Anti-Slop Prose & Proof-Before-Claims

Every sentence in a README should earn its pixels with a concrete fact, command, file path, number, or tradeoff.

## 1. `Bad` vs `Good` Rewrites

### Opening Pitch
- **Bad**: "A powerful, comprehensive, cutting-edge cross-agent orchestration framework designed to seamlessly empower your AI coding workflows across today's ever-evolving ecosystem."
- **Good**: "Shared rules, skills, hooks, MCP configs, and long-term memory for Claude Code, Antigravity, Codex, Copilot, and Cursor — installed with one command."

### Proof Before Claims
- **Bad**: "Blazing-fast in-process execution ensures effortless performance and enterprise-grade reliability."
- **Good**: "One Python VM runs all PreToolUse guards in-process (`~85-105 ms` median vs `~200-420 ms` across serial subprocesses) and fails closed on unexpected errors (`exit 2`)."

### Feature List
- **Bad**:
  - **🚀 Seamless Sync**: Effortlessly synchronizes everything across your tools!
  - **🛡️ Robust Security**: Leverages advanced scanning for peace of mind!
- **Good**:
  - `security-scan [PATH] [--all]` — offline Trivy + Opengrep scan (no LLM; exits `1` on findings, `2` on scanner error).
  - `agent-memory sync` — merges cloud-sync `*.conflict*` files deterministically and refreshes `INDEX.md`.

### Install Block
- **Bad**: Six paragraphs of background philosophy, a 40-line architecture diagram, and an optional Docker subsection before the install command.
- **Good**: Short prerequisite note + copy-paste install command for each supported OS directly below the intro sentence.

### Caveats / Known Gaps
- **Bad**: Pretending every platform, edge case, or optional tool works automatically.
- **Good**: Short `## Known Gaps` bullets stating exact limitations (e.g., manual sign-in step, skipped target features, platform caveats).

## 2. Red-Flag Audit Checklist
- **Hype vocabulary**: `seamless`, `blazing-fast`, `robust`, `comprehensive`, `cutting-edge`, `leverage`, `empower`, `effortless`, `game-changing`, `innovative`, `revolutionary`, `holistic`, `synergy`, `unlock`, `elevate`, `streamline`, `supercharge`.
- **Emoji heading spam**: putting an emoji at the start of every `##` heading (`## ✨ Features`, `## 📦 Install`, `## 🔧 Usage`). Keep headings plain text.
- **Walls of prose**: any paragraph longer than 4 lines — split into tight bullets or a compact table.
- **Dead weight**: duplicated `CHANGELOG` content inside `README.md`, hardcoded version literals that drift on every release, or `TODO`/`TBD`/`YOUR_USERNAME` placeholders.
- **Leaked private context**: absolute home directory paths, private machine usernames, raw log excerpts, unredacted API keys, or internal-only hostnames.
- **Trapped text**: putting copyable commands or frequently updated version tables inside SVG/PNG images.

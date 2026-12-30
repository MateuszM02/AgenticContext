---
name: frontend-design
description: "Expert UI/UX design system: surface modes, two-pass anti-slop planning, typography/color craft floor, WCAG 2.2 hardening, and live render critique."
---
# Expert Frontend Design & UI Craft

Work as a design lead giving every product a distinct, unmistakable visual identity grounded in its subject matter, audience, and real content — never a templated AI layout.

**Two absolute rules:**
1. **The brief wins.** If the user pins an aesthetic, palette, typeface, or layout, honor it faithfully even if it matches a common pattern. Where the brief leaves an axis free, spend that freedom on a deliberate choice, never on an AI default.
2. **Refinement preserves; redesign replaces.** On refinement tasks, keep the incumbent identity, copy, and behavior outside scope. On redesigns, keep product truth and function, treat the old look as anti-reference, and replace the visual system cleanly instead of polishing a discarded look.

## Step 1: Classify the Surface Mode

Scale ambition and density to the **surface**, not the whole product:

| Mode | Examples | What Leads |
| --- | --- | --- |
| **Operate** | Dashboards, apps, settings, CLI-companion UIs, forms | Scanability, task speed, predictable hierarchy, calm surfaces, `tabular-nums`, keyboard ergonomics |
| **Read** | Docs, reports, articles, guides | Comprehension, `45–75ch` measure, clear typographic scale, quiet navigation |
| **Persuade** | Landing pages, pricing, launches | Distinct visual voice, bold focal moment, real subject imagery/demo, active CTAs |
| **Experience** | Portfolios, showcases, creative tools | The artifact itself leads; chrome recedes |

## Step 2: Mandatory Two-Pass Design Plan (Before Writing Code)

For any new UI surface or redesign, produce this short plan **before editing code**:

### Pass 1 — Compact System Plan
- **Subject & job**: 1 sentence naming audience, primary task, and surface mode.
- **Color (4–6 named semantic tokens)**: surface base, elevated surface, primary text, tinted secondary text (**tinted from the surface hue, never flat `#888` gray on colored/dark surfaces**), single primary accent, semantic status colors. Verify contrast ratios (`>= 4.5:1` body, `>= 3:1` large/UI).
- **Typography (1–2 intentional families)**: role, weight contrast, scale ratio, reading measure, fallback metrics. Avoid reaching for generic system display faces when a distinct identity is asked for.
- **Layout & alignment**: 1-sentence prose concept + compact ASCII wireframe + alignment choice (left/center). Encode hierarchy through space and alignment, not boxes around everything.
- **One authored focal moment**: spend boldness in **one** place; keep everything around it quiet and disciplined.

### Pass 2 — Anti-Slop Critique (Revise Before Coding)
Check Pass 1 against the default AI-slop clusters below. If any **unchosen** trait crept in, revise it and state what changed:
- Warm cream (`#F4F1EA`) + high-contrast serif + terracotta/clay accent (`#D97757`).
- Near-black (`#0B0B0B`) + single acid-green or vermilion accent.
- Identical rounded SaaS icon+heading+text card grids (and **never** nest cards inside cards).
- Hero-metric boilerplate (big number, tiny label, supporting stats, gradient wash).
- Chrome tells: ALL-CAPS eyebrow labels above every section, `01 / 02 / 03` markers on non-sequences, `A · B · C` middot meta strings, `WORD — fragment`, `→` appended to buttons/links, colored side-stripe borders on rounded boxes, decorative glassmorphism/gradient text, Unicode emoji standing in for icons, monospace as a "tech costume" for non-code/non-data labels, scattered fade-and-slide-up animations on every section.

Read [references/craft-and-anti-slop.md](references/craft-and-anti-slop.md) for mode playbooks, the full rejection table, semantic CSS token template, and copy guide.

## Step 3: Build to the Craft Floor

- **Typography**: `1rem`/`16px` ordinary body and mobile input floor (prevents iOS Safari auto-zoom on focus); `45–75ch` prose measure; `text-wrap: balance` on headings, `text-wrap: pretty` on body; `tabular-nums` on aligned numbers/tables; dark-mode 3-axis perceptual compensation (+line-height, slight +tracking, careful weight).
- **Spacing & depth**: tight groups, generous separation, **more space above a heading than below it**. Use offset soft shadows — never zero-offset colored glow halos or hard comic shadows outside a genuinely brutalist world.
- **Browser surfaces**: theme `::selection`, `caret-color`, `:focus-visible` (3:1 contrast), `text-underline-offset`, and scrollbars from the palette rather than shipping raw browser defaults.
- **Motion**: one deliberate moment or responsive state transition using exponential ease-out; honor `prefers-reduced-motion`.
- **Copy as design**: user vocabulary (not backend jargon), sentence case, active verb CTAs matching toast confirmations (`"Publish"` -> `"Published"`), actionable non-apologetic errors stating what happened + how to fix it, empty states inviting the next action.
- **CSS specificity hygiene**: avoid competing type/element rules that cancel margins or padding; use custom properties and consistent layout primitives.
- **Hardening & WCAG 2.2 AA**: read [references/hardening-and-a11y.md](references/hardening-and-a11y.md) for `min-width: 0` overflow fixes, 30–40% i18n text expansion (PL/DE), RTL/ZWNJ, extreme data (`0` & `1000+` items), all UI states (`hover`, `active`, `focus-visible`, `disabled`, `loading`, `empty`, `error`), semantic HTML/ARIA, keyboard nav, and `localhost-web-ui` security handoff for `127.0.0.1` apps.

## Step 4: Live Render Critique & Chanel Cut

A picture catches what source code hides. When the app runs:
1. Inspect live at **mobile (`~390px`)** and **desktop (`1280px–1440px`)** via `agent-browser` (compact DOM refs, screenshots, console/network errors), Chrome DevTools MCP (`take_snapshot`, `lighthouse_audit`), or `web-ui-verifier`.
2. Exercise keyboard-only navigation (`Tab`, `Shift+Tab`, `Enter`, `Space`, `Escape`), form validation errors, reload persistence, and zero horizontal overflow.
3. Apply the **Chanel Cut**: look at the rendered result and remove at least one unnecessary border, badge, shadow, divider, or wrapper that does not encode useful information.
4. Fix source issues in a single batch and re-verify before reporting done.

Pair with `feature-workflow` on multi-file UI+backend features (`AC-N` Spec Gate, optional `.agentic-scope.json`, `adversarial-verifier`) and `root-cause-debugger` for flaky async/UI regressions.

## Reference Index

- [references/craft-and-anti-slop.md](references/craft-and-anti-slop.md) — surface mode rules, AI-slop rejection table, CSS token & dark-mode template, motion & UX copy guide.
- [references/hardening-and-a11y.md](references/hardening-and-a11y.md) — extreme-input/i18n/overflow recipes, WCAG 2.2 AA `Bad` vs `Good` code patterns, UX critique rubric, and live audit workflow.

# Craft Floor, Modes & Anti-Slop Reference

## 1. Mode-Specific Playbooks

- **Operate (apps, dashboards, tools, settings)**:
  - Lead with the user's primary workflow/queue/table — not a marketing banner or giant KPI tiles.
  - Use calm neutral surfaces, subtle hairlines/spacing instead of heavy card borders, consistent action placement, and `font-variant-numeric: tabular-nums` on every column of prices, counts, dates, or scores.
  - Keep primary action singular per view/panel; co-locate context needed for one decision so users never bounce between tabs/modals.
- **Read (docs, reports, articles)**:
  - Constrain prose to `45–75ch`; tune line-height to width and script (serif needs slightly looser leading than sans).
  - Use paragraph spacing **or** first-line indent — never both (double-marking).
- **Persuade (landing, pricing, launch)**:
  - Open with the subject's most characteristic artifact (real UI, live interactive moment, concrete claim, authentic image) — not a hollow gradient hero with a generic tagline.
  - One memorable focal treatment; everything else restrained.
- **Experience (portfolios, showcases)**:
  - Let the work fill the viewport; keep chrome, labels, and navigation minimal and quiet.

## 2. Explicit AI-Slop Rejection Table

*(Only override when the user's brief explicitly requests the trait.)*

| Default Tell | Why It Reads Generated | Concrete Fix |
| --- | --- | --- |
| Warm cream `#F4F1EA` + serif + terracotta `#D97757` | Current default LLM palette clone | Derive 4–6 palette hexes from the actual product domain |
| Near-black `#0B0B0B` + acid-green/vermilion | Overused "edgy dev tool" cliché | Pick grounded surface hues with tuned neutral elevation |
| Identical rounded icon+title+text card grid | Boxes everything equally, kills hierarchy | Use lists, tables, open columns, or varied scale; **never nest cards** |
| Colored bar down one side of a rounded card | Default template callout habit | Use a subtle full border, tonal tint, or clean leading icon/label |
| ALL-CAPS eyebrow above every heading | Decorative chrome noise | Delete it; let the heading + spacing do the work |
| `01 / 02 / 03` markers on non-sequences | Fake structure | Only number true ordered steps or timelines |
| `A · B · C` middot meta / `WORD — fragment` / `→` on CTAs | Overused LLM copy ticks | Plain prose, separate tokens with space, clean verb CTAs |
| Gradient text or zero-offset neon glow halos | Distracting decoration | Use weight/size contrast and soft offset shadows |
| Glassmorphism / `backdrop-filter` everywhere | Visual haze with poor contrast | Reserve blur strictly for overlays/sticky bars where depth helps |
| Scattered fade-and-slide-up on every section | Cheap scroll gimmick | One authored moment on load or responsive state feedback only |
| Emoji / random Unicode glyphs as UI icons | Inconsistent weight & baseline | Use one consistent SVG icon set (`aria-hidden="true"`) |
| Flat `#888` gray text on tinted/dark surfaces | Washed-out, low contrast | Tint secondary text from surface/foreground hue, `>= 4.5:1` |
| Single accented word inside a headline | Template emphasis tick | Let the full headline carry weight and rhythm |

## 3. Semantic Token & Browser-Surface CSS Starter

```css
:root {
  /* Derive hues from the subject; keep roles semantic, not raw color names */
  --bg: #f6f7f9;
  --surface: #ffffff;
  --border: #dfe3ea;
  --fg: #18202c;
  --fg-muted: #4b5768;          /* tinted toward slate, >= 7:1 on --surface */
  --accent: #1d5b8c;
  --accent-fg: #ffffff;
  --focus: #1d5b8c;
  --shadow-sm: 0 1px 2px rgb(24 32 44 / 0.06), 0 1px 1px rgb(24 32 44 / 0.04);
  --shadow-md: 0 8px 24px -6px rgb(24 32 44 / 0.12);
}

[data-theme="dark"] {
  --bg: #11151b;
  --surface: #181e26;
  --border: #28313e;
  --fg: #e7ecf2;
  --fg-muted: #9aa7b8;          /* tinted, >= 6:1 on --surface */
  --accent: #68a9e0;
  --accent-fg: #0d1620;
  --focus: #86bdf0;
  /* Dark-mode perceptual compensation: slightly looser leading & tracking */
  line-height: 1.58;
  letter-spacing: 0.008em;
}

::selection { background: color-mix(in srgb, var(--accent) 24%, transparent); color: var(--fg); }
:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
body { background: var(--bg); color: var(--fg); caret-color: var(--accent); text-wrap: pretty; }
h1, h2, h3 { text-wrap: balance; margin-block-start: 1.6em; margin-block-end: 0.45em; } /* more above than below */
.num, table td[data-numeric] { font-variant-numeric: tabular-nums; }
a { text-underline-offset: 0.18em; }
```

**Optical alignment note**: When using `text-box: trim-both cap alphabetic` inside an `inline-flex` button, place it on an inner `<span style="display:block">`, never on the flex button itself (flex anonymous items ignore `text-box`), and judge mixed-case labels visually at shipped size.

## 4. Motion & Microcopy Discipline

- **Motion**: default to `cubic-bezier(0.22, 1, 0.36, 1)` (exponential ease-out), `150–260ms` for interactive feedback (drawer/expand/confirm). Always wrap non-essential motion in `@media (prefers-reduced-motion: no-preference)`.
- **UX Copy (`Bad` -> `Good`)**:
  - System jargon -> user language: `"Webhook config"` -> `"Notifications"`.
  - Vague CTA -> exact outcome: `"Submit"` -> `"Save changes"` / `"Publish"` (toast echoes `"Saved"` / `"Published"`).
  - Apologetic vague error -> actionable diagnosis: `"Oops! Something went wrong."` -> `"Could not save config: port must be 1–65535. Previous settings were kept."`
  - Dead empty state -> invitation: `"No data"` -> `"No saved offers yet. Run a search or adjust filters to populate this list."`
  - Never put `"Click here"` or redundant subtitles restating the heading.

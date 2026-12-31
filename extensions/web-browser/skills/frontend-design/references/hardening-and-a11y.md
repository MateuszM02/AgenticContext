# UI Hardening, WCAG 2.2 AA & Live Critique

Designs that work only with short English strings and happy-path data are not finished.

## 1. Layout & Extreme-Input Hardening

```css
/* Always allow flex/grid children to shrink below content width so long strings wrap/truncate instead of overflowing */
.flex-child, .grid-child { min-width: 0; }
.truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.line-clamp-3 { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.wrap-anywhere { overflow-wrap: anywhere; }

/* Fluid type + prevent iOS Safari auto-zoom on focused form inputs */
input, select, textarea { font-size: max(1rem, 16px); }
h1 { font-size: clamp(1.5rem, 1.2rem + 1.5vw, 2.5rem); }

/* Logical properties for automatic RTL support */
.panel { padding-inline: 1.25rem; margin-block-end: 1.5rem; }
```

Test every view against:
- **Text length**: empty `""`, 1 char, 120-char unbroken URL/filename/token, and **30–40% longer translations** (German/Polish). Never fix button widths (`w-24`) — use `padding-inline`.
- **Volume**: `0` items (actionable empty state), `1` item (no weird stretched grid), `1000+` items (pagination/virtualization/scroll performance).
- **Intl & numbers**: `Intl.NumberFormat(locale)` / `Intl.DateTimeFormat(locale)`; preserve ZWNJ (`U+200C`); use logical CSS properties (`inline-start`/`inline-end`).
- **Network & concurrency**: disable/guard submit button during in-flight `POST` to prevent double-submits; preserve user-typed inputs on `400`/`500`/offline errors; show explicit timeout/retry recovery.
- **Zero-CLS reserves**: set explicit `width`/`height` or `aspect-ratio` on images/charts/skeletons.

## 2. WCAG 2.2 AA Code Patterns

| Requirement | ❌ Bad | ✅ Good |
| --- | --- | --- |
| Icon-only button | `<button><svg>...</svg></button>` | `<button aria-label="Delete item"><svg aria-hidden="true">...</svg></button>` |
| Image alt | `<img src="chart.png">` | `<img src="chart.png" alt="CPU load peaked at 84% at 14:10">` (or `alt=""` if decorative) |
| Error state (not color alone) | `<input class="red-border">` | `<input aria-invalid="true" aria-describedby="p-err"><span id="p-err">Port must be 1–65535</span>` |
| Clickable container | `<div onClick={open}>Open</div>` | `<button type="button" onClick={open}>Open</button>` |
| Focus ring contrast (1.4.11) | `outline: none` | `:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }` (>= 3:1) |
| Contrast (1.4.3) | `#999` on `#fff` (2.8:1) | `>= 4.5:1` normal text, `>= 3:1` large (`>=18px` / `>=14px` bold) & UI borders |
| Live async status | silent text swap | `<div role="status" aria-live="polite">Saved</div>` (`role="alert"` for errors) |
| Tap targets (2.5.8) | tiny `16×16` icon hit area | `min-width: 2.5rem; min-height: 2.5rem` (40–44px comfortable) |

Helper for screen-reader-only labels:
```css
.visually-hidden {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0;
}
```

## 3. Quick UX Critique Rubric (Catch Before Shipping)

Check these 6 high-impact friction traps on the rendered page:
1. **Ambiguous primary action**: two equal-weight buttons compete — demote the secondary one.
2. **Context switch**: user must jump tabs/modals to gather info for one decision — co-locate it.
3. **Unnecessary modal**: interrupting user for a quick inline edit/filter — do it inline.
4. **Inconsistent verbs/patterns**: button says `"Save"` in one pane and `"Apply"` in another, toast says `"Updated"`.
5. **Missing status visibility**: async action gives no immediate pending/disabled/done feedback.
6. **Chanel Cut**: remove at least 1 redundant border, badge, shadow, or wrapper that encodes no information.

## 4. Live Verification Loop

1. Spin up the app on `127.0.0.1` using an isolated temp data directory (never live personal data).
2. Inspect at `390×844` (mobile) and `1280×800` / `1440×900` (desktop):
   - Use **`agent-browser`** CLI for compact DOM element refs, interactions, screenshots, reload persistence, and console/network checks.
   - Use **Chrome DevTools MCP** (`take_snapshot`, `lighthouse_audit`) for accessibility-tree & Core Web Vitals audits (pair with `a11y-debugging` / `debug-optimize-lcp`).
   - Delegate automated localhost route/validation/secret checks to **`web-ui-verifier`**.
3. Confirm: **0 horizontal overflow**, **0 console errors**, **0 failed API requests**, **working keyboard-only flow**, and **no leaked secrets** (pair with `localhost-web-ui` for `127.0.0.1` security).
4. Remember: automated score 100 != WCAG conformance — always exercise the primary flow with the keyboard and visually check focus + contrast.

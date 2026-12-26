---
name: frontend-design
description: "Design and build intentional, accessible web UIs with clear hierarchy, WCAG 2.2 semantics, states, and browser verification."
---
# Frontend Design & Web UI

Use when designing, building, or reviewing web UIs, dashboards, HTML/CSS templates, or frontend components.

## 1. Deliberate Aesthetic Direction
- Commit to a cohesive visual system matching the app's purpose: neutral surface hierarchy, one primary accent, semantic status colors, clear typography scale, and consistent 4/8px spacing rhythm.
- Avoid generic "AI slop" defaults (unmotivated purple gradients, excessive glass/shadows, cramped card grids, decorative clutter, uniform walls of bold bullets).
- Prefer compact scannable layouts with clear primary actions and honest empty/density balance for utility dashboards.

## 2. Accessibility & Interaction (WCAG 2.2)
- Use semantic HTML landmarks (`header`, `nav`, `main`, `section`, `footer`), logical heading order (`h1` -> `h2` -> `h3`), and native `<button>`/`<a>` elements instead of clickable `<div>`s.
- Guarantee keyboard navigation, logical tab order, and visible `:focus-visible` outlines.
- Meet `>= 4.5:1` contrast for body text (`>= 3:1` for large text/UI icons), `>= 40px` tap targets where practical, and respect `prefers-reduced-motion`.
- Label every form control explicitly (`<label for>` or `aria-label`), link errors with `aria-describedby`, and show clear inline validation copy.

## 3. Complete States & Responsiveness
- Design explicit **loading**, **empty**, **error**, and **success** states for every async view or form action.
- Preserve user input on failed submissions and display actionable recovery messages.
- Verify both narrow mobile (`~390px`) and desktop viewports with no horizontal overflow or clipped controls.

## 4. Performance, Security & Verification Handoff
- Keep JS/CSS lean, reserve explicit dimensions on images/containers to prevent layout shifts (CLS), and avoid unnecessary dependencies.
- For `127.0.0.1` dashboards/config UIs, follow `localhost-web-ui` (`Host`/`Origin` CSRF checks, atomic saves, write-only secrets).
- After building, verify rendered DOM, interactions, reload persistence, and console/API errors with `agent-browser` or the `web-ui-verifier` subagent (and `a11y-debugging`/`debug-optimize-lcp` when using Chrome DevTools MCP).

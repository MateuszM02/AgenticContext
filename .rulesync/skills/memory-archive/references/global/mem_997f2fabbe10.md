lesson, 2026-10-28

Shopping research with AppForge browser: compact sources that work

Price/hardware comparison research:
- Price aggregators: Python urllib with a desktop browser User-Agent often works without a browser; check JSON-LD product metadata (`lowPrice`, `highPrice`, `offerCount`) and watch for fallback results when a category has no match.
- Review/benchmark sites: static pages are often fetchable with urllib; inspect paginated specs/pros/cons directly.
- Web search: HTML search endpoints through a browser give compact results; plain urllib hits CAPTCHAs after 2-3 queries. Do not solve CAPTCHAs.
- Retailers with dynamic spec panels: use the manufacturer spec page when snapshot drawers do not expand.
- Tier-list search boxes: search by series name rather than brand+series, and wait for async table hydration before reading.

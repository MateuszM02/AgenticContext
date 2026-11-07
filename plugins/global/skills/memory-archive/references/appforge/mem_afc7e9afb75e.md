lesson, 2026-11-01

search.py (Agensi repo finder) 50-prompt check: 81% must in pool, 76% in 300 lines

2026-11-01, tests/search-gold.json, 3 searches at a time, 5 min in all. Must-have repos: 81% fetched, 76% in the top 300 (93% of the fetched ones), 71% top 150, 50% top 60, 28% top 10. Nice-to-have: 72% fetched, 64% top 300. 18 s per search on average (30 s at most), ~12k tokens per 300-line list, 0 errors, 5 traps in the top 300. Weak prompts are fetch misses of famous repos whose words differ from the need (vaultwarden, chart.js, ollama, polars, nvm, flutter, puppeteer, k6, docusaurus), so SKILL.md now tells the agent to add projects it knows fit and check them. Driver: score from cached outputs, print only the summary (cheap in tokens).

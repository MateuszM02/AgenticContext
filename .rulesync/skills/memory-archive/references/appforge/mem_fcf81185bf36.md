pitfall, 2026-10-24

Judge local LLMs on real repo_search requests, not short test prompts

Ministral-3-3B was as accurate as Qwen3.5-4B and faster (19.7 vs 22.5 s) on a short labelled listwise request, but in real searches (10 finalists with 900-char README excerpts) it took 55 s per pick against the 4B's 41 s and ranked worse. Prompt-reading speed differs a lot between model families (Qwen3-1.7B read at half Qwen3.5's speed). Confirm a model with one real eval run before deleting the one it replaces. Rejected so far: granite-4.0-h tiny/micro (kept traps), Qwen3-1.7B, Ministral-3-3B. Keyed (one property per repo) answers fix duplicates but make the model number repos in input order, losing the ranking.

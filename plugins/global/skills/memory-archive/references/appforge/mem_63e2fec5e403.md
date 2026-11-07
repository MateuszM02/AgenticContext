decision, 2026-10-24

repo_search uses AppForge's own pipeline on top of unedited RepoRadar modules

RepoRadar's runSearch assumes a cloud LLM writes the GitHub queries; in NO_LLM_MODE its heuristic searched "app converts pdf" and returned junk (baseline nDCG@10 0.27). AppForge now runs RepoRadar/headless/pipeline.ts: LLM-free fetch (fetch.ts: stoplist, synonyms, "X to Y" phrases, GitHub topics, paged GraphQL, 500-2000 repos) -> MiniLM embedding gate -> cross-encoder -> upstream enrichment + listwise prompt on a local LLM (openai-local.ts, node-llama-cpp; the `openai` import is redirected there, dummy OPENROUTER_API_KEY only flips upstream's switch). Upstream files stay unedited. Quality check: node scripts/eval-search.mjs over tests/search-gold.json.

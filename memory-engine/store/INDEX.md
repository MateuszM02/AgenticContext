# AppForge memory index

Generated 2026-11-07T21:53:01.327Z. 63 active memories (limit 500 entries / 5 MB).
Each line: [kind] title, id, strength (0-1), file. The format of the files is described in FORMAT.md.

## Global

- [lesson] Account-wide Claude Code rules: an uploaded plugin with a SessionStart hook | global:mem_93a3f53c535d | 1 | global/episodic/mem_93a3f53c535d.md
- [pitfall] Standalone claude.ai skills sync without their scripts/ folder | global:mem_7ff730d4a43e | 1 | global/episodic/mem_7ff730d4a43e.md
- [pitfall] Piping a slash command into claude -p from PowerShell fails because of the BOM | global:mem_0064dc25f180 | 1 | global/episodic/mem_0064dc25f180.md
- [pattern] Measure and cut Claude Code startup context | global:mem_5ba64072488d | 1 | global/episodic/mem_5ba64072488d.md
- [pitfall] deniedMcpServers is a hard block, not "off by default" | global:mem_b1ef0427b52b | 1 | global/episodic/mem_b1ef0427b52b.md
- [pitfall] Moving a plugin from user to local scope can remove its install record | global:mem_038a151e4985 | 1 | global/episodic/mem_038a151e4985.md
- [fact] Where MCP servers go, by reach | global:mem_2ff03559c604 | 1 | global/episodic/mem_2ff03559c604.md
- [fact] The user's global agent layer lives in MateuszM02/AgenticContext | global:mem_a1184430631e | 1 | global/episodic/mem_a1184430631e.md
- [preference] Ask before heavy LLM tests; report token usage only, never cost estimates | global:mem_3bd2962451e5 | 0.99 | global/episodic/mem_3bd2962451e5.md
- [pattern] End-to-end skill test on Haiku: claude -p in an empty folder with only .claude/skills | global:mem_d8e3edc845dc | 0.99 | global/episodic/mem_d8e3edc845dc.md
- [lesson] Shopping research with AppForge browser: compact sources that work | global:mem_997f2fabbe10 | 0.98 | global/episodic/mem_997f2fabbe10.md
- [preference] Keep changes compact and limit long test runs | global:mem_7bafb47e7908 | 0.97 | global/episodic/mem_7bafb47e7908.md
- [pattern] Check memory before starting a task | global:mem_71ff28f2fce5 | 0.95 | global/episodic/mem_71ff28f2fce5.md
- [pattern] Look for an existing project before building from scratch | global:mem_9a14652c9507 | 0.95 | global/episodic/mem_9a14652c9507.md
- [pattern] Look for a skill before doing a specialised job | global:mem_dd51a36c68db | 0.95 | global/episodic/mem_dd51a36c68db.md
- [lesson] Prefer maintained, permissively licensed dependencies | global:mem_fa48f2c2a9f7 | 0.95 | global/episodic/mem_fa48f2c2a9f7.md
- [lesson] Verify before saying a change is done | global:mem_655d280b3731 | 0.95 | global/episodic/mem_655d280b3731.md
- [lesson] Read the current docs instead of guessing an API | global:mem_bf4202fe43d4 | 0.95 | global/episodic/mem_bf4202fe43d4.md
- [pitfall] Windows paths and quoting | global:mem_d037f17ce815 | 0.95 | global/episodic/mem_d037f17ce815.md
- [pitfall] Never commit secrets | global:mem_fc8ab6eba49a | 0.95 | global/episodic/mem_fc8ab6eba49a.md
- [pattern] Keep changes small and reviewable | global:mem_1451027de610 | 0.95 | global/episodic/mem_1451027de610.md
- [pattern] Write down what was learned | global:mem_f355b5db9bef | 0.95 | global/episodic/mem_f355b5db9bef.md
- [pattern] Ask early, not mid-way | global:mem_607ed81dc6b6 | 0.95 | global/episodic/mem_607ed81dc6b6.md
- [pattern] Make install and run one command | global:mem_156b970e5eaa | 0.95 | global/episodic/mem_156b970e5eaa.md

## Project: appforge

- [lesson] search.py (Agensi repo finder) 50-prompt check: 81% must in pool, 76% in 300 lines | project:appforge-348c2b21:mem_afc7e9afb75e | 0.99 | projects/appforge-348c2b21/episodic/mem_afc7e9afb75e.md
- [lesson] Isolated test: find-repo skill 0.88 > Sonnet memory 0.81; gold set mostly rewards model memory | project:appforge-348c2b21:mem_b06766a5a42a | 0.99 | projects/appforge-348c2b21/episodic/mem_b06766a5a42a.md
- [lesson] Repo-finder skill: model-free filter + PRF + names tier; 5k-token list, same recall | project:appforge-348c2b21:mem_b008ac519a7e | 0.99 | projects/appforge-348c2b21/episodic/mem_b008ac519a7e.md
- [lesson] Rank fusion over GitHub's per-search positions lifts the top of the repo-finder list | project:appforge-348c2b21:mem_b9a1683901a4 | 0.99 | projects/appforge-348c2b21/episodic/mem_b9a1683901a4.md
- [lesson] One Haiku run per prompt is too noisy to compare repo-finder list versions; trust offline recall | project:appforge-348c2b21:mem_287cc8a80376 | 0.99 | projects/appforge-348c2b21/episodic/mem_287cc8a80376.md
- [lesson] Repo-finder refine round: pick topics by lift over the pool, allow the need's own words, search by stars | project:appforge-348c2b21:mem_740341eb2593 | 0.99 | projects/appforge-348c2b21/episodic/mem_740341eb2593.md
- [decision] Repo-finder pack: two skills only; a workflow-only skill whose trigger overlaps another is never picked | project:appforge-348c2b21:mem_d1252a9ff5ce | 0.99 | projects/appforge-348c2b21/episodic/mem_d1252a9ff5ce.md
- [lesson] GitHub GraphQL search: one search per request; deeper pages add nothing once refine runs | project:appforge-348c2b21:mem_69d69445c7d6 | 0.99 | projects/appforge-348c2b21/episodic/mem_69d69445c7d6.md
- [fact] The repo-finder skill pack lives in the private repo MateuszM02/Agensi, cloned next to AppForge | project:appforge-348c2b21:mem_c0345251def7 | 0.99 | projects/appforge-348c2b21/episodic/mem_c0345251def7.md
- [lesson] Agent-written one-word GitHub searches, as pure additions: +13 right projects, none lost, on all 60 needs | project:appforge-348c2b21:mem_f723a174485f | 0.99 | projects/appforge-348c2b21/episodic/mem_f723a174485f.md
- [lesson] Repo-finder: measure each search group's unique finds before cutting; rule searches stay, topic lookups go | project:appforge-348c2b21:mem_d5ebbaf66031 | 0.99 | projects/appforge-348c2b21/episodic/mem_d5ebbaf66031.md
- [lesson] Refactor the repo-finder scripts safely: byte-identical output on cached answers | project:appforge-348c2b21:mem_80e4fa2b6d6f | 0.99 | projects/appforge-348c2b21/episodic/mem_80e4fa2b6d6f.md
- [lesson] Agensi skill pack Markdown: MD Design System profiles; tag command examples `text`, not `bash` | project:appforge-348c2b21:mem_bc4fb9b43b65 | 0.99 | projects/appforge-348c2b21/episodic/mem_bc4fb9b43b65.md
- [fact] Agensi listing: update_skill uploads only files; tagline, description and other fields are edited on the website | project:appforge-348c2b21:mem_f840fe59315b | 0.99 | projects/appforge-348c2b21/episodic/mem_f840fe59315b.md
- [lesson] repo_search bottleneck after Qwen3-4B reranker is ordering, not recall | project:appforge-348c2b21:mem_189376d1cd97 | 0.98 | projects/appforge-348c2b21/episodic/mem_189376d1cd97.md
- [lesson] Qwen3 rerankers need a popularity-heavy blend; local LLM ordering hurts, filtering is neutral | project:appforge-348c2b21:mem_42cf7cc40211 | 0.98 | projects/appforge-348c2b21/episodic/mem_42cf7cc40211.md
- [lesson] Profile comparison on cached pools: rerankers and blend carry the gain, local LLM adds nothing | project:appforge-348c2b21:mem_2b99644e7f41 | 0.98 | projects/appforge-348c2b21/episodic/mem_2b99644e7f41.md
- [pitfall] repo_search variance comes from the fetch's generic queries and popular off-topic repos | project:appforge-348c2b21:mem_52cf9259af62 | 0.98 | projects/appforge-348c2b21/episodic/mem_52cf9259af62.md
- [decision] repo_search 0.3.0: no LLM, two-round fetch, reranker floor, cached eval (Oct 2026) | project:appforge-348c2b21:mem_17e3052e6f0a | 0.98 | projects/appforge-348c2b21/episodic/mem_17e3052e6f0a.md
- [lesson] Speeding up node-llama-cpp GGUF reranking: reuse the shared prefix; parallel contexts do not help | project:appforge-348c2b21:mem_22b2d2ff96de | 0.98 | projects/appforge-348c2b21/episodic/mem_22b2d2ff96de.md
- [lesson] repo_search second fetch round: pick topics by popularity blend and topic similarity, start early | project:appforge-348c2b21:mem_0bad15a147f7 | 0.98 | projects/appforge-348c2b21/episodic/mem_0bad15a147f7.md
- [lesson] Reranker candidates for repo_search (Oct 2026): gte-reranker-modernbert-base beats Qwen3-0.6B | project:appforge-348c2b21:mem_03c8556681fd | 0.98 | projects/appforge-348c2b21/episodic/mem_03c8556681fd.md
- [pitfall] repo_search misses leaderboard repos: generic verbs anchor queries, famous repos fill the starred slots | project:appforge-348c2b21:mem_81b143c518c5 | 0.98 | projects/appforge-348c2b21/episodic/mem_81b143c518c5.md
- [pitfall] nDCG on sparse labels hid a reranker that lets famous unrelated repos in; judge precision too | project:appforge-348c2b21:mem_a33f9c8ed2b9 | 0.98 | projects/appforge-348c2b21/episodic/mem_a33f9c8ed2b9.md
- [lesson] zerank rerankers via yes-logit: zerank-1-small matches Qwen3-4B, zerank-2 ties it (Oct 2026) | project:appforge-348c2b21:mem_15b9891b8dec | 0.98 | projects/appforge-348c2b21/episodic/mem_15b9891b8dec.md
- [decision] repo_search profiles in 0.4.0 (Oct 2026): gte / zerank-1-small / zerank-2, at most 1,000 repos | project:appforge-348c2b21:mem_873918888533 | 0.98 | projects/appforge-348c2b21/episodic/mem_873918888533.md
- [lesson] Don't gate the most-starred shortlist slots by similarity; topic-based anchors are neutral overall | project:appforge-348c2b21:mem_b6e77ff3e41d | 0.98 | projects/appforge-348c2b21/episodic/mem_b6e77ff3e41d.md
- [fact] Agensi.io skill marketplace: what a skill package may contain (Oct 2026) | project:appforge-348c2b21:mem_69522ff4dfd5 | 0.98 | projects/appforge-348c2b21/episodic/mem_69522ff4dfd5.md
- [lesson] Model-free repo pre-filter for a light skill: word match needs ~300 candidates to match the embedding shortlist | project:appforge-348c2b21:mem_2960e14f4439 | 0.98 | projects/appforge-348c2b21/episodic/mem_2960e14f4439.md
- [fact] Light repo-finder skill pack prototype lives in agensi/repo-finder (Oct 2026) | project:appforge-348c2b21:mem_0d3edecffd1e | 0.98 | projects/appforge-348c2b21/episodic/mem_0d3edecffd1e.md
- [decision] repo_search uses AppForge's own pipeline on top of unedited RepoRadar modules | project:appforge-348c2b21:mem_63e2fec5e403 | 0.97 | projects/appforge-348c2b21/episodic/mem_63e2fec5e403.md
- [lesson] Ranking repos: popularity weight and small models beat bigger rerankers | project:appforge-348c2b21:mem_015020755402 | 0.97 | projects/appforge-348c2b21/episodic/mem_015020755402.md
- [pitfall] Timing runs are wrong when another session runs models on the same machine | project:appforge-348c2b21:mem_01bbfb83db4b | 0.97 | projects/appforge-348c2b21/episodic/mem_01bbfb83db4b.md
- [pitfall] RepoRadar's logger writes to stdout directly, bypassing the console redirect | project:appforge-348c2b21:mem_69e3b5fb73ff | 0.97 | projects/appforge-348c2b21/episodic/mem_69e3b5fb73ff.md
- [pitfall] Judge local LLMs on real repo_search requests, not short test prompts | project:appforge-348c2b21:mem_fcf81185bf36 | 0.97 | projects/appforge-348c2b21/episodic/mem_fcf81185bf36.md
- [lesson] No 2B model beat Qwen3.5-2B for repo_search's listwise pick (Oct 2026) | project:appforge-348c2b21:mem_6b3516047466 | 0.97 | projects/appforge-348c2b21/episodic/mem_6b3516047466.md
- [lesson] repo_search bottleneck is the cross-encoder cut, not the LLM pick | project:appforge-348c2b21:mem_f29c065530a6 | 0.97 | projects/appforge-348c2b21/episodic/mem_f29c065530a6.md
- [lesson] Qwen3-Reranker raises repo_search's ceiling well above mxbai-v1 | project:appforge-348c2b21:mem_d0154a109a4e | 0.97 | projects/appforge-348c2b21/episodic/mem_d0154a109a4e.md
- [decision] repo_search model profiles as of 0.2.0 (Oct 2026) | project:appforge-348c2b21:mem_8f11314307f6 | 0.97 | projects/appforge-348c2b21/episodic/mem_8f11314307f6.md

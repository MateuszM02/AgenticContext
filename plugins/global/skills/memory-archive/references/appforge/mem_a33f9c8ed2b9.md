pitfall, 2026-10-27

nDCG on sparse labels hid a reranker that lets famous unrelated repos in; judge precision too

With its raw scores, gte-reranker-modernbert-base scored a higher nDCG than Qwen3-Reranker-0.6B on the 20-prompt eval (0.64 vs 0.61), but Qwen3-Reranker-4B judged 23% of its top 10 off-topic (codex and oh-my-zsh for a Kubernetes TUI need, hugo for a Notion alternative), against 6% for the 0.6B. nDCG rewards labelled answers near the top and barely penalizes unlabelled junk in the other slots. A spot-check confirmed the judge's verdicts. Paired per-prompt differences of +-0.03 nDCG between rerankers were noise (95% CI +-0.07, sign test p=0.8); only Qwen3-4B vs 0.6B was clear (+0.09 +- 0.05, 14/18, p=0.03). Always report judged precision (on-topic / off-topic share of the top 10) and paired statistics next to nDCG. Scratchpad judge.mjs (Qwen3-4B judge; same family as the 0.6B, so biased toward it).

pitfall, 2026-10-24

Timing runs are wrong when another session runs models on the same machine

The first cascade eval showed 30 s embedding and 35 s reranking; in isolation they took 2.2 s (2000 MiniLM embeddings) and 2.8 s (60 mxbai-base reranks). Another session was benchmarking 4B LLMs at the same time. Measure speed only on an idle machine, and separate GitHub time (README GraphQL fetch was 28 s of a "rerank" stage) from model time.

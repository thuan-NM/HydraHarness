---
name: retrieval-evaluation
description: Design or evaluate RAG and knowledge retrieval with grounded citations, baselines, ablation and held-out questions.
---

# retrieval-evaluation

Define corpus revision, query distribution, relevance labels and expected provenance. Separate canonical store from projections when lifecycle/consistency requires it; verify authorization and freshness at read boundary. Compare simple lexical/dense baselines before fusion; measure Recall@K, MRR, nDCG, latency and cost as appropriate. Split tuning/test sets by source/task family; avoid leakage. Evaluate extraction accuracy separately from admission rate, and retrieval from generation. Report query count, method, failure cases, per-stratum results and uncertainty. Use real evidence not LLM consensus for labels where possible. Do not overclaim improvement from tuning on test set.

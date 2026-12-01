---
name: performance-baseline
description: Optimize measured latency throughput cost or memory using a reproducible baseline and matched after measurement.
---

# performance-baseline

Define metric, workload, environment, concurrency, data size and correctness constraints. Capture baseline and profile bottleneck; separate provider time, queue delay, retrieval, CPU, IO and serialization if relevant. Change responsible layer only. Re-run same workload with repeated trials; report median/tail if sample supports it and variability. Preserve authorization, ordering, retry, cancellation, transactional semantics, accuracy and memory limits. Cache only with explicit freshness/invalidation. No benchmark claims from single unrepresentative run. Stop when target met or tradeoff documented.

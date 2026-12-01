---
name: agent-system-design
description: Design reliable LLM or multi-agent applications with structured contracts, durable state, evidence and model evaluation.
---

# agent-system-design

Before prompts define caller, inputs/outputs, structured schema, data classification, tool authority, errors and audit IDs. Keep deterministic checks and business rules outside LLM. Use orchestration only for real multi-step needs; model decisions are proposals. Set model call budget, deadlines, retry taxonomy, idempotency, checkpoint, cancellation and terminal outcomes; require fencing if stale workers can write. Separate queue delivery from authoritative state. Use isolated runtimes, least privilege and versioned artifacts. Plan recovery/replay and dependency invalidation. Treat model score as proxy; evaluate against independent ground truth, cost/latency and failure scenarios. Avoid provider-specific promises without checking capabilities. No model-generated output directly authorizes mutating actions.

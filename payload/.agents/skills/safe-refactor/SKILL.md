---
name: safe-refactor
description: Refactor existing code without changing behavior; use for extraction, modularization, consolidation or technical debt.
---

# safe-refactor

Define frozen behavior: APIs, serialized shape (including null/empty, order if contractual), status/errors, SQL/transaction semantics, state, permissions and data compatibility. Baseline with characterization/golden/integration tests before moving code; protect tests from edits. Map dependency and cross-module ownership, pilot a small slice, move one boundary at a time, keep intermediate builds valid. Do not fix unrelated known bugs or fill features inside pure refactor; create separate tasks. Compare same proof and existing data compatibility after changes. Architecture checks should enforce meaningful boundaries, not mere directory count. Stop when behavior matches and intended structure achieved. No claims of equivalence beyond tested observations.

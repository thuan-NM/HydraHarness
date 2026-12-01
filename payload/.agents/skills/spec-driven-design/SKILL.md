---
name: spec-driven-design
description: Create or reconcile SRS SAD SDD ADR and acceptance criteria for greenfield or brownfield work before implementation.
---

# spec-driven-design

Identify user, goal, external constraints, data classification and explicit non-goals. Separate confirmed facts, assumptions, unresolved decisions. Use templates in `.agents/templates/` and put approved docs in project paths. SRS: stable FR/NFR IDs, observable AC, failure behavior and edge cases. SAD: boundaries, data ownership, security, dependencies, failure/recovery and tradeoffs. SDD: contracts, state transitions, data schema, invariants, errors, test mapping. ADR only for material decisions; include alternatives and consequence. No invented business rules or placeholder claims marked approved. Brownfield: map code behavior separately from intended spec; categorize MATCH/DEVIATES/MISSING/UNKNOWN, preserve existing behavior in pure refactor. Ask only for decisions that block safe delivery. Get spec approval before implementation unless already explicitly authorized. Keep diagrams consistent with actual implementation; distinguish proposed and implemented.

---
name: evidence-review
description: Review a diff or design independently with exact source citations, concrete failure scenarios and executable evidence where possible.
---

# evidence-review

Read only approved scope and contracts. Examine correctness, security, data loss, concurrency, API/SQL compatibility, rollback and missing meaningful tests. Review changed callers and invariants, not formatting nits. Produce findings JSON matching `.agents/schemas/findings.schema.json`: stable ID, severity, relative path, one-based line, exact trimmed line, claim, failure scenario, evidence level. E1 = exact source; E2 = verified symbol/caller; E3 = control/data flow; E4 = reproducible scenario; E5 = independent fail before fix; E6 = pass after fix (not global proof). E2–E6 require artifact references. Citation validator proves location/hash only; judge claim separately. Keep uncertainty explicit; no guessed findings. Cross-exam with own source, ruling confirmed/refuted/unsure. Recheck original IDs and new regressions after fix. Read-only reviewer never modifies files or executes commands with side effects; host runs reproductions in sandbox. No author self-approval.

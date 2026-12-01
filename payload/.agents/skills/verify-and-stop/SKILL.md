---
name: verify-and-stop
description: Verify completed work against acceptance criteria without broadening scope; use for final gate, review-only or regression checks.
---

# verify-and-stop

Map each acceptance criterion to proof. Reuse results only for same inputs, revision and environment. Run focused checks then required integration/security gates; preserve raw exit status and skipped-test details. Check git diff and protected tests; distinguish pass/fail/skipped/blocked/not run. No editing unless fix authorized. Never make test weaker to get green. Stop once sufficient proof obtained; report exact command, status, coverage boundary and remaining risk.

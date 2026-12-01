---
name: surgical-patch
description: Fix a localized bug with reproduction and regression evidence, preserving all unrelated behavior.
---

# surgical-patch

Capture failing case; add regression test when feasible and show it fails before fix. Trace to responsible layer; change narrowest mechanism, not surface symptom. Preserve public contracts and user changes. Avoid renames, formatting, unrelated cleanup or new dependencies. Run regression test after fix and nearest gate. If root cause crosses boundaries or affects risky invariant, escalate L2. Stop once evidence demonstrates fix; if pre-fix reproduction unavailable, state that limitation.

# ADR-0003: All-or-nothing update with one escape

Status: proposed, revision 5

## Context
- Update must never overwrite user modifications.
- A partial update can mix skills from different versions, and those may contradict each other.

## Options
1. **All-or-nothing.** Any conflict aborts and writes nothing. `--keep` releases a path permanently.
2. **All-or-nothing plus `--skip-conflicts`.** Revision 2 had this. It conflicted with the transaction gate (CX-S2-017) and silently produced mixed versions.
3. **Apply the non-conflicting changes by default.** This silently produces mixed versions.
4. **Merge (diff3), or `.lardva-new` sidecar files.** Rejected by the non-goals.

## Decision and rationale
Option 1, with the rules in SDD §7.3. Every replace and delete obeys I1.

A conflict is resolved in one of three ways:
- restore the recorded content (`L = B`), for example with `git checkout`;
- `--keep <path>`;
- for an unrecorded file at a new upstream path, delete or move it.

## Consequences and verification
- One modified skill blocks the whole update, and the plan names it with the ways out. A user who customizes a skill on purpose keeps it with `--keep` once.
- `update` never adopts. A file equal to the new payload but not to `B` is still a conflict, because matching shipped bytes is not consent (Decision 3).
- Tests: one test per SDD §7.3 row, and a check that dry run equals apply.

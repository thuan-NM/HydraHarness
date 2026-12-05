# ADR-0005: Ownership rule, fixed roles and a snapshot history

Status: proposed, revision 5

## Context
- A record is a claim (D-A). A record entry for `src/main.py`, or one that reclassifies `PROJECT.md` as managed, must not cause damage.
- Legacy installs from `v1.0`, `ec78356` and PR #4 have no record. They must be adoptable with explicit confirmation.
- The owner rejected complicated development-version history management (OD-3).

## Options
1. **Trust the record.** Rejected.
2. **Require recorded bytes to be in the shipped history (`L ∈ K(p)`) for every replace and delete.** This was revision 2. It forces every payload change on `dev` to bump a version and add a history entry, and it still treats matching bytes as evidence of ownership, which D-A rejects.
3. **Fixed roles and an allowlist, an ownership rule built on local confirmation, and a small snapshot history used only where bytes must be recognized.**

## Decision and rationale
Option 3.
- **Fixed roles and allowlist (SDD §3.1):** `PROJECT.md` is always `user-config`. Context, runtime, the record and `.gitignore` can never be recorded. Only actionable paths must be in `P`, the current payload plus history. A recorded path outside `P` is an inert unknown entry, not an error.
- **Ownership rule I1:** a replace or delete needs all of these:
  - an ownership role;
  - a `managed` entry;
  - `L == B`;
  - a confirmed record.
- **`history.json` (SDD §10):** three legacy snapshots plus one per release. It is used for:
  - adoption (`L ∈ K(p)` identifies Lardva content, and only with `--adopt`);
  - the allowlist.

  It is added to only at a release. Installs from untagged commits that have a record stay updatable, because I1 does not consult history. A recorded path that is not in `P`, such as one only an untagged build had, is an inert unknown entry: reported and preserved, never written or deleted (SDD §4).

## Consequences and verification
- **A forged record:** without confirmation, it can only cause adds. With confirmation, it can delete unmodified allowlisted files it claims. That is an accepted limitation; the dry run lists every destructive action first.
- **Adopted files:** these are `managed` like any other. An unmodified adopted file is deleted by `uninstall`.
- **Tests:**
  - tampered records: a path outside `P`, `PROJECT.md` as managed, and a user file with its true hash without confirmation;
  - legacy adoption fixtures;
  - `gen_history.py --check` at release.

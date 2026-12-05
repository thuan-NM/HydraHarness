# ADR-0009: Plain `MAJOR.MINOR.PATCH` versions

Status: proposed, revision 5 (OD-3 approved: first packaged release is `2.0.0`)

## Context
- Versions must be compatible with both Semantic Versioning and Python packaging (PEP 440).
- Two features compare versions: the downgrade guard and the record's `lardva_version`.
- Existing tags: only `v1.0` (annotated, commit `d95d8c8`), locally and on `origin`. Verified on 2026-12-05.
- The unreleased `dev` changes include breaking changes to `context.py`.

## Options
1. **Pre-release suffixes** (`aN`, `rcN`, `.devN`). Their SemVer and PEP 440 spellings differ (CX-S2-019, CL-S1-13). They need per-commit history management, which OD-3 rejects.
2. **Plain `MAJOR.MINOR.PATCH`, no leading zeros.** This is identical and canonical under both standards.

## Decision and rationale
Option 2.
- The regex is `^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`. Versions compare as integer tuples.
- `__version__` changes only in release commits, and the tag is `vX.Y.Z`.
- Installs from `dev` between releases report the last released version. That is an accepted limitation; pinned tags are recommended.
- `2.0.0` is the first packaged release. MAJOR rises because of the breaking `context.py` changes and the new install lifecycle.

## Consequences and verification
- There is no pre-release channel in Phase 3. Dogfooding uses commits or tags.
- Tests:
  - the grammar accepts `2.0.0` and `10.20.30`;
  - it rejects `02.0.0`, `2.0`, `2.0.0rc1`, `2.0.0-rc.1` and `2.0.0+x`;
  - the ordering is numeric, so `2.10.0 > 2.9.0`;
  - the downgrade guard.

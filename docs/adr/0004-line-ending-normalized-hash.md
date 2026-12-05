# ADR-0004: Text hash for comparison, raw hash for recovery

Status: proposed, revision 5 (OD-4 asks for the distinction to be documented)

## Context
- The maintainer's machine uses `core.autocrlf=true`, and the repository has no `.gitattributes`. A teammate's Windows clone of a committed install gets CRLF files. Raw hashes would report every managed file as modified.
- Recovery must restore exactly what was there, and must never write over bytes Lardva did not write.

## Options
1. **One normalized hash everywhere.** Recovery could then overwrite a file whose only change is a CRLF conversion made after the transaction, which is a user change at the byte level.
2. **One raw hash everywhere.** Every `autocrlf` checkout would show as modified.
3. **Two hashes, each with one job.**

## Decision and rationale
Option 3 (SDD §2):
- **Text hash,** SHA-256 after `\r\n` → `\n`: used for record `sha256`, `K(p)`, status, update, uninstall, adoption and record confirmation.
- **Raw hash,** SHA-256 of the exact bytes: used for journal `before`/`after`, backup integrity, and every recovery decision.

The Lardva repository gets `.gitattributes` with `payload/** text eol=lf`, so builds ship LF bytes. `context.py` and `evidence.py` keep their own raw-byte hashing, which is a preserved contract.

## Consequences and verification
- A file that differs only in line endings counts as unmodified for update. It is rewritten with LF, and the plan says so.
- Recovery skips a target whose bytes changed in any way, line endings included.
- Tests:
  - an autocrlf clone reports `clean`;
  - normalization unit tests;
  - the payload is text-only with no lone `\r`;
  - recovery skips a CRLF-converted target.

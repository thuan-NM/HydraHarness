# ADR-0007: `lardva init` applies by default; `install.py` stays exactly as it is

Status: proposed, revision 5 (D-D approved)

## Context
- The approved experience is plain `lardva init`.
- `install.py` does a dry run unless `--apply` is given. It compares raw bytes, aborts before writing on any conflict, never overwrites, and writes no record.
- `tests/test_install.py` and the README depend on that.

## Options
1. **`install.py` delegates to the engine.** Revision 2 did this. It loosened the raw-byte comparison and implied adoption (CX-S2-009, CL-S2-05). Rejected by D-D.
2. **`install.py` unchanged and independent. The CLI owns ownership, adoption and the record.**
3. **Remove `install.py`.** This breaks the docs and the contributor workflow.

## Decision and rationale
Option 2.
- `install.py` keeps zero diff and writes no record.
- A project installed by `install.py` is a legacy install. `lardva init --adopt` takes ownership explicitly.
- The CLI applies by default and offers `--dry-run`. Its safety comes from all-or-nothing conflicts, local confirmation and an interruption journal. Like `install.py`, it installs every payload path.

## Consequences and verification
- There are two entry points with separate code. `install.py` is about 40 lines of frozen code.
- `tests/test_install.py` passes unchanged. A test also asserts that `install.py` is byte-identical to its pre-Phase-3 version.
- The README documents `uv tool install` first, then `install.py` as the from-clone fallback, then `lardva init --adopt` to manage such an install.

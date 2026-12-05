# ADR-0008: Interruption journal bound to local state; conservative recovery; no rollback

Status: proposed, revision 5 (Decision 1 removed completed-update rollback; S4 closure)

## Context
- Mutating commands touch up to about 70 files. Processes can be killed, and on Windows files can be locked.
- Interrupted `init`, `update` and `uninstall` need an idempotent, conservative recovery. It must never delete or overwrite user-created or user-modified content (Decision 3).
- Revision 3 also had a completed-update rollback. Review found that it could revoke a `--keep`, trust a record supplied by a journal, and lose its only journal to a failed retry (CL-S3-001, CX-S3-004, CX-S3-008). Decision 1 removed it.
- Review also found these gaps in recovery:
  - it could act on a journal or progress file committed to the repository (CX-S3-001, CX-S4-002);
  - it could delete a user's copy of an added file (CX-S3-003, CX-S4-001);
  - it could unlink a record the user had restored (CX-S4-006).

## Options
1. **Revision 3, patched.** This keeps the `complete` state, the rollback preconditions and the trust restore.
2. **A project-side journal and progress file, bound by a random id.** This was revision 4. A progress file in the project can still be supplied by the repository.
3. **The project-side journal and backups, with progress and the journal's hash in the existing per-user state file. Recovery never deletes a project file outside `.agent-runs/lardva/`, and restores only proven replacements and deletions. No rollback.**
4. **Cryptographic signing, or inode and identity tracking.** Rejected by the owner.
5. **No journal; rely on git.** Git is not required, and the work may be uncommitted.

## Decision and rationale
Option 3 (SDD §8).
- **Lock:** `fcntl.flock` or `msvcrt.locking` on `.agent-runs/lardva/lock`. The OS releases it when the process dies.
- **Binding and progress:** the per-user state file (ADR-0002) holds `txn = {journal: <raw hash>, done: <count>}`. `recover` uses a journal only if its raw hash matches, and it reads `done` only from that file. A repository can supply neither. This reuses the existing local trust mechanism; there is no new subsystem.
- **Safe publish:** adds, the `PROJECT.md` seed and the restore of a deleted file write a complete temp file, then `os.link` it to the target. That never replaces an existing file and never exposes partial content. Without hard-link support, the command fails safely.
- **Undo rule:**
  - A done `replace` exactly at `after` is restored from its backup.
  - A done `delete` whose target is absent is restored by safe publish.
  - Everything else is **preserved** and reported with its path, its expected hash and a manual step. That covers every `add`, the in-flight entry, changed targets and an unprovable record.
  - Recovery never deletes a project file outside `.agent-runs/lardva/`.
- **Backups:** fixed names `backup/<index>`. A restored record must validate.
- **Not journaled, never undone:** the appended `.gitignore` line and the `PROJECT.md` seed. Directories are never removed.
- **After success:** the journal and backups are deleted. Nothing remains to roll back.

## Consequences and verification
- **Leftovers:** recovery can leave added files behind, which is approved. After an interrupted `init`, `lardva init --adopt` can take ownership of them.
- **Manual cases:** preserved targets, an unreadable journal, and an unverified journal (report-only).
- **Guarantees:** process termination and I/O errors. Power loss is best effort.
- **Tests:**
  - every checkpoint in TEST-STRATEGY §4;
  - safe publish on all three OSes, including the no-overwrite and link-unsupported cases;
  - a kill during undo;
  - the lock is free after a kill;
  - a user edit after the kill;
  - a committed journal or progress file from another machine;
  - tampered entries and backups;
  - an invalid current record during `recover`.

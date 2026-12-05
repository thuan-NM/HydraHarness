# ADR-0002: Committed install record plus local ownership confirmation

Status: proposed, revision 5 (OD-4 and D-A approved)

## Context
- Update and uninstall must act on recorded ownership.
- Teammates need the same ownership view, so the record is committed (OD-4).
- A committed record can come from an untrusted repository or a merged pull request. The owner requires two things before a destructive operation on a record without established local ownership:
  - explicit confirmation;
  - the affected paths shown before that confirmation.

  There is no signing infrastructure and no external database.

## Options
1. **Committed record only.** This trusts any merged claim. Rejected by D-A.
2. **Committed record plus a marker in `.agent-runs/lardva/`.** The marker is git-ignored, but a repository can still force-commit it. D-A says git-ignored does not mean authenticated. Rejected.
3. **Committed record plus a per-user, per-project state file outside the project.** The file stores the text hash of the record that this machine last wrote or confirmed.
4. **Always ask with `--yes` for every destructive action.** This is stateless, but it puts friction on every routine `update`.

## Decision and rationale
Option 3 (SDD §4–§5).
- **The record:** `.agents/lardva.json`, deterministic, with no timestamps, absolute paths, user or host names, or credentials. It has three categories: `managed`, `user-config` and `external`. Entries whose path is outside the allowlist are inert unknown entries.
- **The state file:** one small JSON file per project in the per-user state directory, written atomically under the project lock. It is not a database, and a repository cannot write it. It also holds the raw hash and progress of a pending transaction (ADR-0008). A state directory that resolves inside the project is refused.
- **The rule:**
  - A replace or delete requires the current record's text hash to match the stored one.
  - Otherwise the command writes nothing. It lists every destructive action and prints a 12-character confirmation code. The code is derived from the canonical project path and the record's text hash. It is an explicit acknowledgment, not cryptographic authentication.
  - `--trust-record <code>` confirms exactly the record that was displayed, in this project. A record edited after that, or another checkout, does not match, and the command writes nothing.
  - Adds need no confirmation.
  - Recovery never confirms a record.

## Consequences and verification
- **Costs:** a fresh clone, a pull that changed the record, or a moved directory each cost one confirmation.
- **Privacy:** the state file holds an absolute path, but only on the user's machine.
- **Merge conflicts:** possible in the record. The deterministic format keeps them line-local, and recovery is `git checkout` of the record.
- **Tests:**
  - golden bytes;
  - privacy;
  - strict validation and unknown entries;
  - a clone without confirmation;
  - a committed fake confirmation has no effect;
  - `--trust-record` with a matching code, a stale one, and one from another checkout;
  - a state directory inside the project, reached directly or through a link.

# SRS — Phase 3: Portable Developer Kit

Status: draft, revision 5 (specification closure). It applies the owner decisions D-A to D-D, OD-1 to OD-4, the final scope reduction (Decisions 1–5) and the closure decisions on the S4 findings. The finding dispositions are in [SDD §13](SDD.md#13-finding-disposition).
Base: `dev` at `ec78356`. `install.py` and `tests/test_install.py` are identical there and at `2080dfe`, the head of PR #4. Implementation starts from `dev` after PR #4 merges (TASKS E0).
Related: [SAD](SAD.md), [SDD](SDD.md), [ADRs](adr/), [Threat model](THREAT-MODEL.md), [Test strategy](TEST-STRATEGY.md), [Epics](TASKS.md), [Release checklist](RELEASE-CHECKLIST.md).

## Product direction (approved)
The goal is a useful, safe, portable developer toolkit, not a general-purpose package manager. The design is public-first, and adoption is personal-first. The first users are the owner and their team, dogfooding on real projects.

```bash
uv tool install git+https://github.com/thuan-NM/Lardva.git@v2.0.0
cd my-project
lardva init
lardva doctor
lardva status
lardva update
lardva uninstall
```

Phase 4, `uv tool install lardva` from PyPI, is not part of this phase.

## Threat model and trust (D-A)
- Lardva is a local developer toolkit, not a security boundary. It assumes a trusted local workspace.
- It does not claim protection against arbitrary local filesystem tampering.
- It still validates everything it reads, because data can be wrong or can come from a repository:
  - A committed install record is a **claim**, not proof. Matching bytes never prove ownership.
  - A journal is **recovery data**, not authorization. It is used only if this machine created it.
  - A git-ignored file is not authenticated.
- Destructive actions on a record that has not been confirmed on this machine require explicit confirmation.

## Scope and actors
- **Developer:** runs `lardva` in a project they own, on Windows, Linux or macOS.
- **Teammate:** clones a project that is already Lardva-enabled, possibly with `core.autocrlf=true`.
- **Maintainer:** builds, tags and keeps `install.py` working.
- **AI agents:** read the installed payload. They do not run mutating commands without the user's authorization.

## Priorities
- **P0:**
  - packaging and bundled payload;
  - `init`, `status`, `doctor`;
  - ownership tracking;
  - safe `update` and `uninstall`;
  - conflict reporting;
  - interrupted-operation recovery (`recover`);
  - cross-platform CI;
  - installed-wheel smoke tests.
- **P1:**
  - explicit adoption of legacy installs;
  - structured JSON output.

The CLI is frozen at `init`, `update`, `uninstall`, `status`, `doctor`, `recover` and `--version` (Decision 2). Options exist only for ownership confirmation, adoption, keeping user files, dry runs and JSON output.

## Non-goals and out of scope
- PyPI or marketplace publishing, and artifact signing.
- Autonomous runtime orchestration, daemons, schedulers, databases, telemetry and ML routing.
- Cryptographic journal authentication, and advanced transaction infrastructure.
- **Rollback of any completed operation** (Decision 1). There is no `lardva rollback`, no completed-transaction history and no rollback trust restore. Earlier tracked files are restored with git or the user's own backups.
- Selecting provider adapter groups. `init` installs both, as `install.py` does.
- Re-adding a managed file the user deleted. It is reported as `missing`; git restores it.
- Automatic merging of instructions or of upstream changes into user-modified files.
- Installing, upgrading or configuring third-party tools. Executing provider CLIs.
- Network access from `lardva`. Only `uv` and `pipx` fetch the package and its build backend.
- Changing the `context.py` or `evidence.py` contracts.
- Managing `.agents/context/**` or `.agent-runs/**`, apart from Lardva's own `.agent-runs/lardva/`.
- Removing directories, or removing or rewriting `.gitignore` lines.

## Product invariants (Decision 5)
These are the release requirements. Only an unresolved violation of one of them blocks implementation.
1. The package installs correctly with `uv` or `pipx`.
2. All required payload resources are included.
3. A fresh installation works.
4. Existing user-owned files are preserved.
5. Update touches only confirmed, unchanged managed files.
6. Uninstall touches only confirmed, unchanged managed files.
7. Interrupted operations have a conservative recovery path.
8. Untrusted metadata cannot expand destructive authority.
9. Windows, Linux and macOS are supported and tested.
10. The existing context and evidence contracts remain compatible.

These are never acceptable: silent deletion of user data, ownership escalation, and path escapes.

## Definitions
- **Payload:** the files under `payload/`, bundled into the package.
- **Install record:** `.agents/lardva.json` (SDD §4).
- **Text hash / raw hash:** see SDD §2. The text hash is used for ownership and comparison. The raw hash is used for exact recovery.
- **K(p):** every text hash Lardva has shipped for `p`, according to `history.json` and the current payload.
- **Allowlist P:** the paths Lardva may ever manage (SDD §3.1).
- **Unknown entry:** a valid record entry whose path is not in `P`. It is reported and preserved, and never acted on (SDD §4).
- **Confirmed record:** a record whose text hash this machine stored after a Lardva write or `--trust-record <code>` (SDD §5).
- **Destructive action:** replacing or deleting an existing file.
- **Ownership rule (I1):** an existing file is replaced or deleted only if all of these hold:
  - it is in `P` with an ownership role;
  - it is recorded `managed`;
  - it is unmodified (`L == B`);
  - the record is confirmed.
- **Recovery vs rollback:** recovery undoes the proven part of an *incomplete* operation. Rollback of a *completed* operation is not provided.

## Functional requirements
Every AC is executable; see SDD §12.

### FR-001: Package and `lardva` command (P0)
- **AC-001a:** `uv tool install <checkout>` and `uv tool install git+<url>@<ref>` give a `lardva --version` that prints the version and exits 0.
- **AC-001b:** `pipx install <checkout>` gives a `lardva --version` that exits 0.
- **AC-001c:** The wheel contains every payload file byte-identical, including dot-directories, the 21 skills, the 21 Claude shims, `history.json` and `LICENSE`. It does not contain `docs/`, `tests/`, the top-level `scripts/` or `__pycache__`.
- **AC-001d:** The runtime imports only the standard library, enforced by a test. `requires-python >= 3.11`.
- **AC-001e:** With `payload/` moved away from the clone, the installed tool still completes `init` through `uninstall` (NFR-005).

### FR-002: `lardva init` (P0)
- **AC-002a:** In an empty or new directory, `lardva init`:
  - writes every payload file byte-identical, both adapter groups included;
  - seeds `.agents/PROJECT.md` as `user-config`;
  - writes the record and the local confirmation;
  - appends `/.agent-runs/` to `.gitignore` if absent;
  - exits 0.
- **AC-002b:** On any conflict, nothing is written, not even `.agents/` or `.agent-runs/`. Each conflicting path is listed with its reason, and the command exits 1. A conflict is any of:
  - foreign content at a payload path;
  - Lardva content without `--adopt`;
  - a link, junction, case alias or non-directory parent;
  - a `.gitignore` that is not a regular file.
- **AC-002c:** `--dry-run` prints the same plan and exit code, and writes nothing.
- **AC-002d:** With an existing record, `init` changes no file except a missing `.gitignore` line. It reports "already installed", names `lardva update` and exits 0. `--adopt` or `--keep` with a record is a usage error.
- **AC-002e:** removed in revision 4 (no `--provider`; Decision 2).
- **AC-002f (OD-1):** An existing `AGENTS.md` or `CLAUDE.md` with foreign content blocks `init`. `--keep <path>` records it as `external`. Lardva never adopts, overwrites or deletes it, and never merges instructions into it. Doctor warns when it has no pointer to `.agents/` and prints manual integration steps.

### FR-003: Explicit adoption of legacy installs (P1)
- **AC-003a:** For legacy installs made by `install.py` at `v1.0`, at `ec78356` and at the PR #4 merge, `lardva init --adopt`:
  - records each existing file whose text hash is in `K(p)` as `managed`, with B := L;
  - records `PROJECT.md` as `user-config`;
  - adds missing files;
  - rewrites nothing.

  Foreign content stays a conflict until `--keep` is given.
- **AC-003b:** Without `--adopt`, the same project gets exit 1, nothing is written, and the message names `--adopt`.
- **AC-003c:** `--adopt --dry-run` lists every path it would adopt.
- **AC-003d (D-D):** `install.py` and `tests/test_install.py` are byte-for-byte unchanged. `install.py` keeps all of these:
  - dry run by default;
  - byte-for-byte comparison;
  - no adoption;
  - no overwriting;
  - abort before writing on conflicts;
  - no install record.

### FR-004: `lardva status` (P0)
- **AC-004a:** On a clean install, every file is `clean` and the exit code is 0.
- **AC-004b:** After the user edits one managed file and deletes another, status reports `modified` and `missing` and exits 1.
- **AC-004c:** A fresh clone of a committed install made with `core.autocrlf=true` reports `clean` on every OS.
- **AC-004d:** Status reports these, with the next command or manual step:
  - a journal, verified or unverified (exit 1);
  - an unconfirmed record, with its confirmation code (info);
  - unknown record entries (exit 1);
  - a missing `.gitignore` line (info);
  - leftover `.lardva-*.tmp` files (info).
- **AC-004e:** Without a record, status reports "not installed" and exits 1.

### FR-005: `lardva update` (P0)
- **AC-005a:** An unmodified managed file is replaced when upstream changed, and deleted when upstream removed it. A new upstream path that is absent locally is added.
- **AC-005b:** Any conflict means exit 1 and nothing written. A conflict is:
  - a modified managed file, including one whose bytes equal the new payload;
  - or an unrecorded file at a new upstream path.

  `--keep <path>` releases a path as `external`.
- **AC-005c:** `user-config`, `external` and unknown entries, `.agents/context/**` and `.agent-runs/**` are never written. The one exception is Lardva's own `.agent-runs/lardva/`. Unknown entries are carried unchanged into the new record.
- **AC-005d:** A record whose `lardva_version` is newer than the package exits 3 without writing. This holds even when the newer record lists paths unknown to this package.
- **AC-005e:** `--dry-run` prints exactly the plan that is applied, and writes nothing.
- **AC-005f:** A missing managed file stays missing and is reported. `--keep` stops the report.
- **AC-005g:** A record-only change, such as a version bump, is applied as a transaction.

### FR-006: `lardva uninstall` (P0)
- **AC-006a:** Unmodified managed files are deleted, adopted ones included. Modified and unknown files are kept and listed, with exit 1.
- **AC-006b:** These are untouched:
  - `PROJECT.md`, `external` files, `.agents/context/**` and `.agent-runs/**`, except Lardva's own `.agent-runs/lardva/`;
  - the `/.agent-runs/` line in `.gitignore`, with a note that the user may remove it by hand;
  - directories.

  `.gitignore` is byte-identical before and after.
- **AC-006c:** The record and the local state file are removed.
- **AC-006d:** Notes about the retained line or leftover directories never change the exit code. A full uninstall exits 0.
- **AC-006e:** `--dry-run` writes nothing.
- **AC-006f:** A newer `lardva_version` exits 3 without writing.

### FR-007: Interrupted-operation recovery (P0)
Recovery restores only what it can prove it changed, and preserves everything else. User-data preservation takes precedence over restoring the exact pre-transaction tree.

"Tree" below means the regular files of the project, with their paths and raw hashes. It excludes:
- `.agent-runs/lardva/**`;
- retained empty directories;
- `.lardva-*.tmp` leftovers, which are asserted to be reported;
- the `.gitignore` line and the `PROJECT.md` seed done by `init`;
- reported preserved targets, added files included.

- **AC-007a:** An I/O error during the file operations triggers an in-process undo. Done replacements and deletions are restored. Added files are preserved and listed. Apart from those, the tree equals the tree before the command. No partial file is ever published.
- **AC-007b:** After a kill, no stale lock remains. Outcomes per checkpoint (TEST-STRATEGY §4):
  - **before the journal is published:** no journal exists, the tree is unchanged, and the next command runs normally.
  - **while the journal is pending:** `init`, `update` and `uninstall` exit 4 and name `lardva recover`. `recover` restores done replacements and deletions that are exactly at `after`. It preserves and reports every other entry: added files, the in-flight entry and the record when it is not provably restorable. Each gets its path, expected hash and manual step. Exit 1 if anything was preserved.
  - **after the journal is deleted:** the operation is complete. At most, the next destructive command asks for confirmation again.
- **AC-007c:** A kill during recovery leaves the journal. Running `lardva recover` again completes the undo.
- **AC-007d:** A target that the user changed after the interruption is preserved and reported, never written. Recovery still finishes, with exit 1.
- **AC-007e:** Recovery never deletes a project file outside `.agent-runs/lardva/`. A file at a planned add path is preserved whether Lardva or the user wrote it (CX-S3-003, CX-S4-001). After an interrupted `init`, `lardva init --adopt` can take ownership of shipped content.
- **AC-007f:** A journal whose raw hash does not match this machine's state, such as one committed to the repository, gets report-only recovery. `recover` writes nothing, lists the entries, gives the manual step and exits 1. Mutating commands exit 4.
- **AC-007g:** A progress or journal file supplied by the repository never marks an entry as done. Progress is read only from the per-user state file (CX-S4-002).
- **AC-007h:** A verified journal entry for `PROJECT.md`, an `external` file, a path outside the allowlist or `.gitignore`, or one with a wrong backup or an invalid backup record, is preserved.
- **AC-007i:** An invalid or newer current record does not block `recover`.
- **AC-007j:** `recover` never confirms a record and never runs git.
- **AC-007k:** `PROJECT.md` is seeded by safe publish (SDD §8.4). An existing `PROJECT.md` is never replaced, and a kill never leaves a partial one. On a filesystem without hard links, `init` fails safely and names the limitation. Verified on Windows, Linux and macOS.

### FR-008: Rollback of a completed update
Removed (Decision 1). There is no `lardva rollback`.

### FR-009: `lardva doctor` (P0)
- **AC-009a:** Doctor reports:
  - the Python version;
  - git availability and worktree presence;
  - record validity and a status summary;
  - confirmation state;
  - a journal, verified or unverified;
  - `.gitignore` coverage;
  - root-instruction pointers (OD-1);
  - context-manifest presence;
  - `claude` and `codex` on PATH.
- **AC-009b:** Doctor executes no program and no project file, and prints no environment values or file contents. A test puts stub `claude` and `codex` executables on PATH and asserts they are never run.
- **AC-009c:** Exit 0 when all checks are ok or info, and 1 on a warning, including a newer `lardva_version`. Exit 2 for an invalid record or a state directory inside the project. Exit 3 for a newer record schema.

### FR-010: Ownership confirmation (P0, D-A)
- **AC-010a:** In a fresh clone of a committed install, where this machine has no confirmation, a destructive `update` or `uninstall` behaves as follows:
  - it exits 1 and writes nothing;
  - it lists every destructive action;
  - it prints the confirmation code and names `--trust-record <code>`.

  An update that only adds files proceeds.
- **AC-010b:** With the matching `--trust-record <code>`, the command proceeds. A code that does not match exits 2 and writes nothing. That includes a code for a different record, and a code shown in another checkout of the same record.
  - After `update`, the confirmation is stored, so the next run needs no flag.
  - After `uninstall`, the record and the state file are gone, so nothing is stored.
- **AC-010e:** The confirmation code is derived from the canonical project path and the record's text hash (SDD §5). It is an acknowledgment, not cryptographic authentication.
- **AC-010f:** A state directory that resolves inside the project exits 2. This holds whether it is set directly, through `LARDVA_STATE_DIR`, or through a symlink, junction or alias.
- **AC-010c:** After the record changes outside Lardva, for example through `git pull`, destructive actions need confirmation again.
- **AC-010d:** Confirmation state is stored outside the project (SDD §5). A confirmation file committed to the repository has no effect.

### FR-011: Versions, history and license
- **AC-011a:** Versions are plain `MAJOR.MINOR.PATCH` without leading zeros (ADR-0009). The first packaged release is `2.0.0` (OD-3). `lardva --version` and the record's `lardva_version` show it.
- **AC-011b:** A record whose `schema` is newer than supported makes every command except `--version` and `recover` exit 3 without writing. The exception is a pending journal: it takes precedence, per SDD §6.2 rule 3.
- **AC-011c:** `history.json` contains the three legacy snapshots and one entry per release. `gen_history.py --check` passes at release.
- **AC-011d (OD-2):** `LICENSE` is MIT and `pyproject.toml` declares it. The README credits the external tools it references as separate projects under their own licenses.

## Non-functional requirements
- **NFR-001 Safety:**
  - Writes stay inside the root, except the per-user state file, which must resolve outside the root.
  - No link is followed, including in `.agent-runs/lardva/`, and `.git` is never touched.
  - Only allowlisted paths, the record and `.agent-runs/lardva/**` are written, plus one appended `.gitignore` line at `init`.
  - Proof: path and tampering tests on all three OSes.
- **NFR-002 Recoverability:** every mutating command completes, undoes itself, or leaves a journal. `lardva recover` resolves that journal conservatively. It restores only proven replacements and deletions, and it never deletes a project file outside `.agent-runs/lardva/`. Everything else is preserved and given a manual step. Manual action is also needed for an unreadable journal, or for one that this machine's state does not verify. This is guaranteed for process termination and I/O errors. Power loss is best effort.
- **NFR-003 Determinism and privacy:** the record is byte-deterministic. It contains no timestamps, absolute paths, user or host names, or credentials.
- **NFR-004 Portability:** CI passes on Ubuntu, Windows and macOS with Python 3.11 and 3.13, plus a packaging job that installs the built wheel.
- **NFR-005 Independence:** after `init`, the project works without the tool or the clone.
- **NFR-006 Minimal footprint:** stdlib-only runtime with five modules (`__init__`, `__main__`, `cli`, `engine`, `doctor`) plus `history.json`, and one build backend (`hatchling`).

## Accepted limitations (Decision 4)
- **Power loss:** recovery is best effort only, with no directory `fsync` on Windows.
- **Local tampering:** there is no protection against an attacker with arbitrary control of the local filesystem, including the per-user state directory.
- **Concurrent writers:** a writer that is not Lardva, acting between a re-check and the OS call, is not detected (SDD §8.4). Lardva supports a single writer.
- **Line endings:** a file that differs only in line endings counts as unmodified and is rewritten with LF on update.
- **Leftovers:** empty directories and the `.gitignore` line remain after uninstall. A kill can leave a `.lardva-*.tmp` file; status reports it. Recovery leaves added files behind (owner-approved for CX-S4-001).
- **Legacy adoption:** only known payload snapshots can be adopted, and only with `--adopt`. `--adopt` confirms every listed path at once; the dry run shows the list. An install with no record from an arbitrary untagged commit conflicts on unknown bytes until `--keep` or the user moves them. Pinned tags are recommended.
- **Manual recovery for ambiguous ownership:** in each of these cases Lardva writes nothing to the affected file. It reports the file and gives the manual step:
  - an added file from an interrupted transaction;
  - an operation that was in flight at a kill;
  - a target changed after an interruption;
  - an install record whose restore cannot be proven;
  - a journal that this machine's state does not verify, such as after a lost state directory or a project moved mid-transaction;
  - an unreadable journal.
- **Hard links:** safe publish needs hard-link support in the project's filesystem. Without it, `init` and update adds fail safely with a message.
- **No completed-operation rollback:** use git or your own backups.
- **A forged record after confirmation:** a user who confirms a record without reviewing the listed actions can lose unmodified allowlisted Lardva files that the record claims. The refusal and the dry run list every destructive action and the code first. In that same case, a backup in the git-ignored runtime directory holds the claimed file's content until the transaction ends (CX-S4-015).
- **Same version, different payload:** installs from `dev` between releases carry the last release version.

## Brownfield map
| Requirement | Current (`install.py` @2080dfe) | Classification |
|---|---|---|
| FR-001 | none; run from the clone | MISSING |
| FR-002 all-or-nothing, no overwrite | yes | MATCH, logic reused in the engine |
| FR-002 dry run | default in `install.py`; the CLI applies by default | DEVIATES by design (ADR-0007) |
| FR-002 `.gitignore` line | appended if absent | MATCH |
| FR-002 installs both adapter groups | yes | MATCH |
| Junction and case-alias detection | none | MISSING |
| FR-003–FR-011 | none | MISSING |
| `install.py` | — | UNCHANGED (D-D) |

## Owner decisions (resolved)
- **D-A:** trusted local workspace, validated inputs, and local confirmation (FR-010).
- **D-B, as narrowed by Decision 1:** interruption recovery only (FR-007). Completed-update rollback is deferred out of Phase 3.
- **D-C:** no `.gitignore` removal and no directory cleanup (FR-006).
- **D-D:** `install.py` unchanged (AC-003d).
- **OD-1:** conflicting root instructions block by default; `--keep`; doctor pointer check (AC-002f).
- **OD-2:** MIT.
- **OD-3:** `2.0.0`. Only tag `v1.0` exists today, at `d95d8c8`.
- **OD-4:** `.agents/lardva.json`, committed and deterministic. It is never sufficient on its own for a deletion.
- **Decision 2:** the CLI is frozen. `--provider` and `--restore` are removed.
- **Decisions 3–5:** recovery bound to this machine's state; unknown record entries are inert; product invariants as listed above.
- **Closure (S4):** recovery never deletes an added file; progress lives in per-user state; the confirmation code is project-bound; a state directory inside the project is refused; `PROJECT.md` is seeded by safe publish; the record has no recovery special case.

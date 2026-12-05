# SDD — Phase 3 Portable Developer Kit

Status: draft, revision 5 (specification closure). It applies owner Decisions 1–5 and the closure decisions on the S4 findings:
- completed-update rollback is removed;
- the CLI is frozen;
- recovery is bound to this machine's state, never deletes an added file, and preserves anything ambiguous;
- confirmation is bound to the project;
- unknown record entries are inert.

Every review finding is mapped in [§13](#13-finding-disposition). It implements the [SRS](SRS.md) and refines the [SAD](SAD.md).

## 1. Module layout (proposed)
```
pyproject.toml                 hatchling; [project.scripts] lardva = "lardva.cli:main"; license = "MIT"
LICENSE                        MIT (OD-2)
src/lardva/__init__.py         __version__ (single source; ADR-0009)
src/lardva/__main__.py         from lardva.cli import main; raise SystemExit(main())
src/lardva/cli.py              argparse, output, exit codes
src/lardva/engine.py           hashes, paths, record, local state, plans, lock, journal, apply, undo
src/lardva/doctor.py           read-only diagnostics
src/lardva/history.json        known payload snapshots (ADR-0005)
scripts/gen_history.py         maintainer tool; not packaged
install.py                     unchanged (ADR-0007)
payload/                       unchanged location; packaged as lardva/payload
```

`payload_root()` resolves the payload location:
- `importlib.resources.files('lardva') / 'payload'` when that is a real directory;
- otherwise `<repo>/payload`, for a source checkout and for tests run with `PYTHONPATH=src`;
- anything else, such as a zipimport, exits 2 with "reinstall the tool".

Engine functions take the project root, the payload directory, the history and the state directory as arguments. Tests can therefore build synthetic old and new versions.

## 2. Hashes
Two hashes, each with one job (OD-4, ADR-0004):

| Name | Definition | Used for |
|---|---|---|
| text hash | SHA-256 of the bytes after every `\r\n` is replaced by `\n` | record `sha256`, `K(p)`, status, update, uninstall, adoption, record confirmation |
| raw hash | SHA-256 of the exact bytes | journal `before`/`after`, backup integrity, recovery decisions |

The text hash makes a Windows `autocrlf` checkout of a committed install compare as unmodified. The raw hash makes recovery exact: recovery never writes a target whose bytes differ in any way from what Lardva wrote.

A test asserts that every payload file is UTF-8 text with LF endings and no lone `\r`.

## 3. Paths

### 3.1 Fixed path roles
Roles come from the path. Neither the record nor a journal can change them.

| Role | Paths | Allowed record categories |
|---|---|---|
| project-profile | `.agents/PROJECT.md` | `user-config` |
| root-instructions | `AGENTS.md`, `CLAUDE.md` | `managed`, `external` |
| core | `.agents/**` except `PROJECT.md`, `lardva.json`, `context/**` | `managed`, `external` |
| adapter-claude | `.claude/**` | `managed`, `external` |
| adapter-codex | `.codex/**` | `managed`, `external` |
| forbidden | `.agents/lardva.json`, `.agents/context/**`, `.agent-runs/**`, anything else | none |

**Allowlist `P`:** the union of the current payload paths and every path in `history.json`. Lardva writes or deletes a payload-role path only if it is in `P`. Nothing can add a path to `P` except a new package.

### 3.2 Path grammar (`check_path`)
- A relative POSIX string. Each component matches `[A-Za-z0-9_][A-Za-z0-9._-]*` or `\.[A-Za-z0-9][A-Za-z0-9._-]*`.
- No component is empty, `.`, `..`, `.git` (any case), or a Windows reserved name (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, with or without an extension). No component ends with a dot.
- On Windows, `len(str(root)) + 1 + len(rel) + 16 <= 259`. The 16 characters cover temp-file suffixes.

A test asserts every payload path satisfies the grammar and no two payload paths collide under `casefold()`.

### 3.3 On-disk checks
These checks run at plan time and again immediately before each mutation. They cover every planned path, and also the runtime paths `.agent-runs`, `.agent-runs/lardva` and each file Lardva reads or writes in it.
- The root is not a link.
- Every existing component matches its on-disk spelling exactly (membership in `os.listdir` of its parent).
- No existing component is a symlink or a junction (`st_reparse_tag == 0xA0000003`).
- An existing target is a regular file, and an existing runtime directory is a directory.

A failure is a **blocker**: it is reported and never written. A runtime-path blocker stops the whole command before any write, with exit 1.

## 4. Install record — `.agents/lardva.json`
```json
{
  "schema": 1,
  "lardva_version": "2.0.0",
  "files": {
    ".agents/PROJECT.md": {"category": "user-config"},
    "AGENTS.md": {"category": "managed", "sha256": "<text hash>"},
    "CLAUDE.md": {"category": "external"}
  }
}
```
**Categories:**
- `managed`: Lardva wrote the bytes, or the user adopted them with `--adopt`.
- `user-config`: `.agents/PROJECT.md` only.
- `external`: a path the user kept with `--keep`.

`sha256` is present exactly for `managed` entries. It is the text hash of the bytes Lardva last wrote or adopted.

**Serialization:** `json.dumps(sort_keys=True, indent=2, ensure_ascii=True)` plus `\n`, written atomically. There are no timestamps, absolute paths, user or host names, or credentials (OD-4). The record may be committed.

**Validation, in order.** The first failure decides the result.
1. JSON parses to an object. Otherwise exit 2.
2. A `schema` newer than 1: exit 3, `newer_schema`.
3. The key set is exact, and `lardva_version` matches ADR-0009. Otherwise exit 2.
4. A `lardva_version` newer than the package: exit 3, `downgrade`, for every mutating command (`init`, `update`, `uninstall`). `status` and `doctor` report it as a warning (exit 1) and continue read-only.
5. Every path passes §3.2. Its role is not `forbidden`, its category is allowed for its role, and `sha256` is 64 lowercase hex characters exactly when `managed`. Otherwise exit 2, naming the field. A path is **not** required to be in `P`; see unknown entries.

**Unknown entries.** A valid entry whose path is not in `P` is **unknown**. An example is a path from an untagged build that a later build dropped. Unknown entries follow four rules:
- they are never written, adopted or deleted;
- they are reported (status state `unknown`, and a `keep` action with reason `unknown to this version`), which gives exit 1;
- they are carried into every rewritten record with their parsed path and value unchanged. Whitespace and escaping follow the canonical serialization above;
- `uninstall` lists them before it deletes the record. The files stay on disk.

**What the record proves:** nothing on its own. It is a claim. Destructive use of it also needs local confirmation (§5).

## 5. Local state and ownership confirmation (D-A)
A record can arrive from a clone or a merged pull request. Before Lardva replaces or deletes an existing file on the strength of a record, that record must be **confirmed on this machine**.

**State file:** one file per project, `<state>/projects/<sha256(normcase(realpath(root)))>.json`. `<state>` is the first of these that applies:
- `LARDVA_STATE_DIR` if set;
- on Windows, `%LOCALAPPDATA%\lardva`;
- elsewhere, `${XDG_STATE_HOME:-~/.local/state}/lardva`.

**State directory check (CX-S4-004):** let `S = normcase(realpath(<state>))` and `R = normcase(realpath(root))`. If `S == R`, or `S` is inside `R`, every command except `--version` exits 2 with "state directory is inside the project". This is the same `commonpath` test whichever way `<state>` was chosen. `realpath` resolves symlinks, junctions and aliases, so a link that resolves into the project is refused too.

The file contains `{"schema": 1, "root": "<R>", "record": "<text hash>"|null, "txn": {"journal": "<raw hash>", "done": <int>}|null}`. It lives outside the project, so a repository cannot supply it. It is written only under the project lock, with a temp file, `fsync`, and `os.replace`.

- **Confirmed** means `record` equals the text hash of the current record.
- **Destructive action:** a `replace` or `delete` of an existing file. Adds and record-only changes are not destructive.
- **Confirmation code:** the first 12 hex characters of `sha256(R + "\n" + <text hash of the record>)`. It binds the acknowledgment to this project's canonical identity and to the record content (CX-S4-003). It is an explicit user acknowledgment, not cryptographic authentication.
- **Rule:** if a plan has a destructive action and the record is not confirmed, the command writes nothing. It lists every destructive action and prints the confirmation code. It exits 1 with: `ownership not confirmed on this machine; review the actions above, then re-run with --trust-record <code>`. `--dry-run` prints the same list and code.
- **`--trust-record <code>`:** confirms the current record for this project only if `<code>` matches. A mismatch means one of two things: the record changed since it was displayed, or the code was shown for another checkout. Either way it is a usage error (exit 2), and nothing is written. A bare `--trust-record` is a usage error.
- **Writing `record`:** after a mutating command finishes, `record` is set to the new record hash only when one of these holds:
  - the record was confirmed at the start;
  - a matching `--trust-record` was given;
  - this command created the record (`init`).

  `uninstall` deletes the state file. **`recover` never writes `record`.** No journal content can confirm a record.
- **Consequences:**
  - A teammate who clones a committed install confirms once before their first destructive update or uninstall.
  - The owner confirms again after a pull that changed the record.
  - Moving the project directory needs one re-confirmation.

## 6. CLI contracts

### 6.1 Commands (frozen, Decision 2)
Form: `lardva [--version] <command> [PATH] [options]`. `PATH` defaults to `.`. Every command accepts `--json`.

| Command | Options | Mutates | Priority |
|---|---|---|---|
| `init` | `--dry-run`, `--adopt`, `--keep PATH` (repeatable) | yes | P0, `--adopt` P1 |
| `status` | — | no | P0 |
| `update` | `--dry-run`, `--keep PATH` (repeatable), `--trust-record CODE` | yes | P0 |
| `uninstall` | `--dry-run`, `--trust-record CODE` | yes | P0 |
| `recover` | `--dry-run` | yes | P0 |
| `doctor` | — | no | P0 |

There are no other commands or options. `init` always installs every payload path, both provider adapter groups included, which is what `install.py` does.

Option meanings:
- **`--adopt`:** confirms ownership of every listed pre-existing file whose text hash Lardva shipped (§7.1). The dry run lists each path that would be adopted.
- **`--keep PATH`:** records an allowlisted path as `external`. Lardva then never writes, adopts or deletes it. It works on any allowlisted path except `PROJECT.md`, whether or not the path conflicts or exists.
- **`--trust-record CODE`:** see §5.

### 6.2 Exit codes
| Code | Meaning |
|---|---|
| 0 | Success. Nothing needs attention. |
| 1 | Needs attention. One of:<br>- conflicts or blockers (nothing written);<br>- confirmation required (nothing written);<br>- a project changed during planning or apply;<br>- modified, unknown or missing files reported;<br>- recovery targets preserved;<br>- an unverified journal;<br>- status drift or not installed;<br>- doctor warnings, including a newer `lardva_version`;<br>- nothing to recover. |
| 2 | Usage error (including a wrong `--trust-record` code or a state directory inside the project), invalid record, unreadable journal, or a payload that is not a directory. |
| 3 | Record schema newer than supported (any command except `recover`), or a mutating command on a record whose `lardva_version` is newer than the package. A pending journal takes precedence (rule 3 below). |
| 4 | Another `lardva` holds the lock; or a journal exists and the command is `init`, `update` or `uninstall`; or an in-process undo failed and left its journal. |

**`recover`** checks, in order:
1. usage (2);
2. lock held (4);
3. no journal: "nothing to recover" (1);
4. unreadable journal (2);
5. unverified journal (1, nothing written; §8.6);
6. otherwise undo: 0, or 1 if anything was preserved.

`recover` never validates the current record, so a corrupt or newer record cannot block it.

**Every other command,** first match wins:
1. Usage error (2).
2. Unreadable journal (2).
3. A journal exists. Mutating commands exit 4, with `interrupted` (verified, run `lardva recover`) or `unverified_journal` (the manual step, §8.6). `status` and `doctor` report it and exit 1.
4. Newer schema (3).
5. Invalid record (2).
6. Newer `lardva_version` (3, mutating commands).
7. Conflicts or blockers (1).
8. Confirmation required (1).
9. Lock held (4).
10. Kept, unknown, missing or preserved (1).
11. Success (0).

`--dry-run` takes no lock and writes nothing. It returns the code the real command would, except rule 9.

### 6.3 Output
Human output is ASCII. It is a summary line, then paths grouped by action (`add`, `replace`, `delete`, `adopt`, `keep`, `conflict`, `skip`, `blocked`), each with a reason. Informational notes follow, such as a retained `.gitignore` line or leftover directories. Notes never affect the exit code.

`--json` prints exactly one object:
```json
{"schema": 1, "command": "update", "exit_code": 1, "dry_run": false,
 "error": {"code": "conflicts", "message": "..."},
 "result": {"from_version": "2.0.0", "to_version": "2.1.0", "confirmation_code": "0123456789ab",
            "actions": [{"path": "...", "action": "conflict", "reason": "modified"}],
            "notes": ["..."]}}
```
**`error.code`** per exit:
- **0:** `null`.
- **1:** `conflicts`, `blocked`, `confirmation_required`, `changed`, `unverified_journal`, `nothing_to_recover`, or `attention`. `attention` covers kept, modified, unknown, missing or preserved files, not installed, and doctor warnings.
- **2:** `usage`, `invalid_record`, `invalid_journal`, or `invalid_payload`.
- **3:** `newer_schema` or `downgrade`.
- **4:** `locked`, `interrupted`, or `unverified_journal`.

**`result`** is `null` for every exit 2 and 3 code, and for `locked`. Otherwise its shape depends on the command (CX-S4-008):
- **`init`, `update`, `uninstall`, `recover`:** `{from_version, to_version, confirmation_code, actions: [{path, action, reason, expected?}], notes}`. `actions` is the full list, conflicts and preserved targets included. `expected` is the raw hash given for a preserved target.
- **`status`:** `installed_version`, `package_version`, `confirmed: bool`, `transaction: null|"interrupted"|"unverified"`, `gitignore_line: bool`, `files: [{path, category, state}]` and `notes`. `state` is one of `clean`, `modified`, `missing`, `kept`, `unknown`.
- **`doctor`:** `checks: [{id, status: ok|warning|error|info, detail}]`.

Tests parse the JSON on every exit path.

## 7. Plans
Notation, for each path `p`:
- `R`: the record entry, if any.
- `B`: `R.sha256`.
- `L`: the current text hash, or `absent`.
- `N`: the payload text hash, or `absent`.
- `K(p)`: every text hash for `p` in `history.json`, plus `N`.

**I1, the ownership rule.** Lardva replaces or deletes an existing file only if all of these hold:
1. `p` has an ownership role (§3.1) and is in `P`;
2. `R.category == managed`;
3. `L == B`;
4. the record is confirmed (§5).

Adding at an absent path is always allowed when planned. Matching shipped bytes never make a file owned without `--adopt`.

Every planned path also passes §3.3. A blocker is a conflict for `init` and `update`, and a kept file for `uninstall`.

### 7.1 `init` without a record
| Situation | Action | Record |
|---|---|---|
| `.agents/PROJECT.md` absent | **seed** the payload template | `user-config` |
| `.agents/PROJECT.md` present | keep | `user-config` |
| `p` in `--keep` | keep, never written | `external` |
| `L` absent | **add** | `managed`, B := N |
| `L ∈ K(p)` | with `--adopt`: **adopt**; otherwise conflict "Lardva content; confirm with --adopt" | `managed`, B := L |
| `L ∉ K(p)` | conflict "foreign content; use --keep or move the file" | — |
| blocker | conflict | — |
| a history-only path (not in the payload) present with `L ∈ K(p)` | with `--adopt`: **adopt**, so the next update deletes it; otherwise ignored | `managed`, B := L |

- Any conflict aborts the whole plan. Nothing is written, not even `.agents/` or `.agent-runs/` (AC-002b).
- `.gitignore` must be absent or a regular file. Otherwise it is a conflict.

### 7.2 `init` with a record
- `init` does not change an existing install. It appends the `/.agent-runs/` line to `.gitignore` if that line is missing. It does so under the lock, with no journal, using the same rule as `install.py`. It then prints "already installed; use `lardva update`" and exits 0.
- `--adopt` or `--keep` with an existing record is a usage error (exit 2) that names `lardva update --keep`.

### 7.3 `update`
| R | L | N | Action | Record after |
|---|---|---|---|---|
| managed | `= B` | `= B` | none | unchanged |
| managed | `= B` | present, `≠ B` | **replace** (destructive) | B := N |
| managed | `= B` | absent | **delete** (destructive) | entry removed |
| managed | other present value, including `= N` | any | **conflict** "modified" | unchanged |
| managed | absent | present | **keep**, report `missing` | unchanged |
| managed | absent | absent | none | entry removed |
| user-config / external | — | — | none | unchanged |
| unknown (§4) | — | — | **keep**, report `unknown to this version` | unchanged |
| none | absent | present | **add** | `managed`, B := N |
| none | present | present | **conflict** "exists, not owned"; `--keep p` makes it `external` | — |
| `p` in `--keep` | — | — | keep | `external` |

- Any conflict aborts the whole update with exit 1, and nothing is written. To resolve a conflict, do one of these:
  - restore the recorded content (`L = B`), for example with `git checkout -- <path>`;
  - `--keep p`, which releases the path to the user permanently;
  - delete it, for the "exists, not owned" row only.
- A file that matches the new payload but not `B` is a conflict. Matching shipped bytes is not consent to re-baseline a user's edit (Decision 3).
- A deleted managed file stays deleted and is reported as `missing`. To bring it back, restore it from git. To stop the report, use `--keep p`.
- An empty plan means no file action and no record change. A record-only change, such as a version bump, is a transaction (CX-S2-023).
- `PROJECT.md` is never touched by `update`.

### 7.4 `uninstall`
| R | L | Action |
|---|---|---|
| managed | `= B` | **delete** (destructive) |
| managed | absent | none |
| managed | other, or a blocker | **keep**, report "modified" |
| user-config / external | — | keep, info |
| unknown (§4) | — | **keep**, report `unknown to this version` |

- The record is deleted at the end of every successful uninstall. Kept and unknown files become ordinary user files, and each is listed.
- The local state file is deleted.
- These are notes, not kept files, and they never change the exit code:
  - the `/.agent-runs/` line in `.gitignore` is retained (D-C), with a note to remove it by hand if wanted;
  - directories are never removed, so empty directories may remain;
  - `.agent-runs/**`, `.agents/context/**` and `PROJECT.md` are untouched.
- Exit 0, or 1 when any modified or unknown file was kept.
- A completed uninstall cannot be undone by Lardva. `lardva init` makes a new installation; it is not an inverse.

## 8. Transactions

### 8.1 Recovery, not rollback
A **transaction** is one run of `init`, `update` or `uninstall` that writes files. If it is interrupted, Lardva restores only what it can prove it changed and preserves everything else (§8.5). User-data preservation takes precedence over restoring the exact pre-transaction tree.

Phase 3 has **no rollback of a completed operation** (Decision 1). After a transaction finishes, its journal and backups are deleted. Earlier tracked files are restored with git or the user's own backups.

### 8.2 Location and lock
- Everything in the project lives under `.agent-runs/lardva/`. The runtime paths pass §3.3 before the first write there. Lardva never removes these directories.
- **Lock:** `.agent-runs/lardva/lock`, held with an OS advisory lock (`fcntl.flock` on POSIX, `msvcrt.locking` on Windows) for the whole command. The OS releases it when the process dies, so a killed run never leaves a stale lock. The lock file itself stays in place.
- A dry run, a conflicting plan, an unconfirmed destructive plan or an empty plan takes no lock and writes nothing.

### 8.3 Journal, backups and local progress
**In the project** (fixed names in `.agent-runs/lardva/`; none is taken from the journal):
- `journal.json`, written once per transaction and never rewritten:
  ```json
  {"schema": 1, "command": "init|update|uninstall",
   "entries": [{"path": "...", "op": "add|replace|delete", "before": "<raw>|null", "after": "<raw>|null"}]}
  ```
  The last entry is always the record: path `.agents/lardva.json`, op `add`, `replace` or `delete`.
- `backup/<index>`: the raw bytes of a `replace` or `delete` target before the transaction, the record included. A backup exists exactly for each entry whose `before` is not null.

**In the local state file** (§5), field `txn`:
```json
{"journal": "<raw hash of journal.json>", "done": 0}
```
- `journal` binds the transaction to this exact journal file.
- `done` is the number of entries completed, in order. It is advanced after each entry, so progress lives only in per-user state, which a repository cannot supply.

**Backup contents:** backed-up files are files that I1 allowed Lardva to replace or delete, plus the previous record. Normally these are shipped Lardva bytes. If the user confirmed a record that claims one of their own files (THREAT-MODEL T1 residual), its backup holds that file's content. Backups stay in the git-ignored runtime directory and are deleted when the transaction ends. Doctor warns when the `.gitignore` line is missing.

Two writes are **outside** the journal and are never undone:
- appending the `.gitignore` line (`init`), per D-C;
- seeding an absent `PROJECT.md` (`init`), by safe publish (§8.4).

### 8.4 Apply sequence
**Safe publish** is how Lardva creates a file that must not exist yet. It is used for every add, the `PROJECT.md` seed, and the restore of a deleted file:
1. Write the full content to a temp file in the target directory (`tempfile.mkstemp(dir=<parent>, prefix='.lardva-', suffix='.tmp')`) and `fsync` it.
2. `os.link(temp, target)`. This never replaces an existing file; it raises `FileExistsError` instead.
3. Unlink the temp file.

The target is therefore either absent or complete. Partial content is never published.

If the filesystem does not support hard links, the command fails safely: an `OSError` before anything is published, then an in-process undo, and exit 1. It names the limitation. There is no fallback to an overwriting write.

**Steps:**
1. Plan without the lock. Stop for a dry run, conflicts, blockers, a missing confirmation or an empty plan.
2. Check the runtime paths (§3.3), create `.agent-runs/lardva/`, and take the lock.
3. Re-plan under the lock. If a journal now exists, exit 4. If the plan differs, exit 1 with "project changed during planning". Nothing else is written.
4. For each entry with `before` not null, write `backup/<index>` (temp file plus `os.replace`), `fsync` it and verify its raw hash.
5. Serialize the journal and set `txn = {"journal": <raw hash of those bytes>, "done": 0}` in the local state file.
6. Write `journal.json` with exactly those bytes: temp file, `fsync`, `os.replace`, and on POSIX `fsync` the directory. From this point the transaction is **pending**.
7. `init` only:
   - append `/.agent-runs/` to `.gitignore` if no identical line exists, using the same rule as `install.py`;
   - seed `PROJECT.md` by safe publish if it is absent. If it now exists, keep it.
8. Process the entries in order, the record last. Immediately before each one, re-run §3.3 and re-check the target:
   - **add:** the target must be absent. Safe publish.
   - **replace:** the raw hash must equal `before`. Write a temp file, `fsync`, then `os.replace`.
   - **delete:** the raw hash must equal `before`, then `os.unlink`.

   On any error, this process unlinks its own temp file. After each entry succeeds, set `txn.done` to its index + 1 in the local state file (temp file plus `os.replace`).
9. Delete `journal.json`. From this point the transaction is **complete**.
10. Delete the backups. In the state file, clear `txn` and set `record` (§5), or delete the state file for `uninstall`. Release the lock.

**Failures:**
- A re-check mismatch or an `OSError` in steps 7–8 triggers an in-process undo (§8.5). If the undo succeeds, the command exits 1 with error `changed` and the list of preserved targets. If the undo itself fails, the journal stays and the command exits 4 with error `interrupted`.
- A kill before step 6 completes leaves no journal, so there is nothing to recover. A stale `txn` without a journal is ignored and overwritten by the next transaction. The project tree is unchanged.
- A kill or error in step 10 leaves the transaction complete. Leftover backups are harmless, because the next transaction overwrites them. A `record` that was not updated only means the next destructive command asks for confirmation again.
- **Residual race:** a writer that is not Lardva, acting between a re-check and the OS call for a replace or delete, is not detected. No portable compare-and-swap primitive exists. `POLICY.md` asks for a single writer.

### 8.5 Undo (in-process undo and `recover`)
Let `d` be `txn.done` from the local state file. Entries `0 … d-1` are **done**. Entry `d`, if any, was **in flight**. Later entries were never started.

**Validation.** Before any write, each entry is checked:
1. `op` is one of `add`, `replace` or `delete`, with `before` and `after` consistent with it (add: `before` null; replace: neither null; delete: `after` null). No path appears twice, and only the last entry is the record.
2. A file entry's path passes §3.2, is in `P` and has an ownership role. `PROJECT.md`, context, runtime and `.gitignore` never qualify.
3. The path is not `external` or `user-config` in either the current record or the backup record. The current record counts only if it parses and validates under §4. The backup record counts only if it validates.
4. The target passes §3.3.
5. If `before` is not null: `backup/<index>` is a regular file and its raw hash equals `before`. For the record entry, the backup must also validate under §4.

A structural failure of rule 1 makes the journal unreadable (exit 2). A failure of rules 2–5 makes that entry **preserved**.

**Per entry, in reverse order.** An absent target counts as a null hash. The record entry follows the same rules as files.

| Entry | Current state | Action |
|---|---|---|
| any | raw hash `== before` | nothing to do |
| done `replace` | raw hash `== after` | restore `backup/<index>`: temp file, `fsync`, `os.replace` |
| done `delete` | absent (`== after`) | restore `backup/<index>` by safe publish |
| any `add`, done or not | present | **preserved**, never deleted |
| in flight or never started, not at `before` | anything | **preserved** |
| any | anything else | **preserved** |

A preserved target is never written. It is reported with:
- its path;
- its expected content: the raw hash of `after`, or of `before` for the record;
- a manual step.

The manual steps are:
- **An added file:** delete it if unwanted. After an interrupted `init` (no record), `lardva init --adopt` can take ownership of shipped content instead. After an interrupted `update`, the file is unrecorded at a new payload path. The next `update` reports it as the conflict "exists, not owned" until the user deletes it or keeps it with `--keep`.
- **A replaced or deleted file:** compare it with the package or git, then restore it by hand.
- **The record:** inspect `.agents/lardva.json`. Restore it from git or delete it, by hand. Lardva never runs git.

**Finish:**
1. Delete `journal.json`, then the backups.
2. Clear `txn` in the state file. `record` is not changed.
3. Exit 0 if nothing was preserved, otherwise exit 1.

Undo is idempotent. If it is interrupted, the journal and `txn` remain. Running `recover` again resumes, because restored targets are now at `before`.

### 8.6 `lardva recover`
- `recover` is interruption recovery. It acts only on a **verified** journal: the local state file's `txn.journal` equals the raw hash of `journal.json`. It needs no record confirmation, because it only restores files that this machine changed and recorded as done in per-user state.
- **Unverified journal:** the hashes do not match, or there is no local `txn`. This happens when the journal came from a repository, when the state directory was lost, or when the project moved mid-transaction. In that case `recover` is **report-only**:
  - it writes nothing;
  - it lists each entry with its current state;
  - it exits 1 with the manual step: "inspect the listed files, restore any by hand if needed, then delete `.agent-runs/lardva/journal.json`".
- `recover --dry-run` prints the same per-entry decisions and writes nothing.
- `recover` reads the current record only for validation rule 3, and never requires it to be valid.

### 8.7 Durability
- **Guaranteed:** process termination and I/O errors.
- **Best effort:** power loss. Files, the journal and each state-file update are `fsync`ed. Directories are `fsync`ed on POSIX only, because Python offers no directory `fsync` on Windows.
- A kill during a safe publish or a replace can leave a temp file `.lardva-*.tmp` beside the target. Its name never collides. Lardva never deletes it later. `status` and `doctor` report `.lardva-*.tmp` files in directories of allowlisted paths, so the user can delete them.

## 9. Doctor
Read-only. It never executes a project file or an external program.

| Check | Method | Status if failing |
|---|---|---|
| Python ≥ 3.11 | `sys.version_info` | error |
| git on PATH | `shutil.which('git')` | warning |
| git worktree | a `.git` entry at or above the root | info |
| Record | §4 validation, plus a status summary | error for an invalid record (exit 2) or newer schema (exit 3); warning for a newer `lardva_version` |
| Confirmation | §5 | info, with the confirmation code |
| Journal | present: verified or unverified (§8.6) | warning, naming `lardva recover` or the manual step |
| `.gitignore` covers `/.agent-runs/` | exact line scan | warning (backups are only kept out of git by this line) |
| Leftover temp files | `.lardva-*.tmp` beside allowlisted paths | info |
| State directory | §5 check | error (exit 2) if inside the project |
| Root instruction pointer | an `external` `AGENTS.md` or `CLAUDE.md` that does not mention `.agents/` | warning, with manual steps (below) |
| Context manifest | `.agents/context/manifest.json` exists | info |
| Providers | `shutil.which('claude')`, `shutil.which('codex')` | warning if neither |

Manual integration steps printed for a kept root file (OD-1): "Add a line such as `Follow .agents/POLICY.md and the skills in .agents/skills/ (Lardva).` to `<file>`. Lardva will not edit this file."

Doctor exits 0 when every check is ok or info, and 1 on any warning. It exits 2 for an invalid record or a state directory inside the project, and 3 for a newer record schema, per §6.2. It prints no environment values, child output or file contents.

## 10. `history.json`
```json
{"schema": 1, "snapshots": {"legacy-v1.0": {"<path>": "<text hash>"}, "legacy-ec78356": {}, "legacy-<pr4-merge>": {}, "2.0.0": {}}}
```
- **Purpose:** `K(p)` for adoption, and the allowlist `P`. Ownership of recorded files does not depend on history (I1).
- **Untagged builds:** an install made from an untagged commit stays updatable for every path in `P`. A path that exists only in that untagged build becomes an unknown entry (§4) and is never touched.
- **Snapshots:**
  - `legacy-v1.0`: tag `v1.0`, commit `d95d8c8`, 58 payload files.
  - `legacy-ec78356`: the current `dev` head.
  - `legacy-<sha>`: the PR #4 merge commit (TASKS E0).
  - One entry per release, labeled by its version.
- **Generation:** `scripts/gen_history.py <label> <git-rev>` reads git blobs and applies the text hash. `--check` asserts that the entry for `__version__` equals the payload. The release checklist runs it. Snapshots are only ever added.
- There is no per-commit development versioning (OD-3).

## 11. Invariants
- **I1 (ownership rule):** an existing file is replaced or deleted only if it has an ownership role, is in `P`, is recorded `managed` and unmodified (`L == B`), and the record is confirmed on this machine.
- **I2:** these are never written or deleted:
  - `PROJECT.md` (except seeding an absent one);
  - `external` and unknown paths;
  - `.agents/context/**`;
  - `.agent-runs/**` outside `.agent-runs/lardva/`;
  - any path outside `P` except the record;
  - `.git`.

  `.gitignore` only ever gets the one line appended.
- **I3:** no directory is removed, and no `.gitignore` line is removed or rewritten, by any command.
- **I4:** no path outside the root is touched except the local state file. No link is followed, and a blocker is never written.
- **I5:** identical inputs produce byte-identical records.
- **I6:** a dry run, a conflicting plan, an unconfirmed destructive plan and an empty plan write nothing.
- **I7:** recovery writes a target only if all of these hold:
  - the journal is verified against local state;
  - the entry passes validation (§8.5);
  - the entry is done according to local state;
  - the entry is a `replace` or `delete`;
  - the target is exactly at `after`.

  Recovery never deletes a project file outside `.agent-runs/lardva/`. No journal content changes the local `record` confirmation.

## 12. Test mapping
| Requirement | Tests (proposed modules under `tests/`) |
|---|---|
| FR-001 | `test_packaging.py` (stdlib-only imports, payload grammar, text-only payload); CI `package` job |
| FR-002, FR-003 | `test_init.py`, `test_adopt.py` (legacy fixtures from git blobs); `test_install.py` unchanged |
| FR-004 | `test_status.py`, autocrlf clone test |
| FR-005 | `test_update.py`: one test per §7.3 row; dry run equals apply; record-only update; unknown entries preserved |
| FR-006 | `test_uninstall.py`: §7.4 rows; `.gitignore` byte-identical afterwards; directories left; unknown entries listed |
| FR-007 | `test_recover.py`, `test_faults.py` (TEST-STRATEGY §4 checkpoints; unverified journal; invalid current record; adds preserved); `test_publish.py` (safe publish on all three OSes; no overwrite; link-unsupported failure) |
| FR-009 | `test_doctor.py`: PATH stubs are never executed; pointer warning |
| FR-010 | `test_confirm.py`: clone without local state; a changed record; `--trust-record` code match and mismatch; code from another checkout rejected; state directory inside the project (direct, symlink, junction) rejected |
| FR-011, NFR-003 | `test_record.py` (golden bytes, validation order, unknown entries, privacy), `test_version.py` |
| NFR-001 | `test_paths.py` (grammar, links, junctions, case aliases, `.git`, reserved names, length, runtime-directory links); tampered record and journal tests |

## 13. Finding disposition
Revisions 2–4 were reviewed four times (S1: Codex 25, Claude 16; S2: Codex 23, Claude 5; S3: Codex 14, Claude 4; S4: Codex 16, Claude 7). Revision 5 applies the owner-approved closure fixes; there is no further review round. Each finding is judged against the approved threat model, Decisions 1–5 and the product scope.

Labels:
- **FIXED:** the cited mechanism now meets the requirement.
- **REFUTED_WITH_EVIDENCE:** the finding does not hold, with a citation.
- **ACCEPTED_LIMITATION:** the behavior stays as documented, and the limit is stated (Decision 4).
- **OUT_OF_SCOPE:** outside the approved scope. Findings about completed-update rollback are here, because Decision 1 removed it.

### Round S1
| ID | Label | Resolution |
|---|---|---|
| CX-S1-001 | FIXED | Interrupted transactions are handled by `recover` with per-target undo from `before` or `after` (§8.5). Rollback no longer exists |
| CX-S1-002 | FIXED | A journal is used only when its raw hash matches local state, and progress lives in that state (§8.3, §8.6); entries are validated; backups have fixed names (§8.5) |
| CX-S1-003 | FIXED | The record is the last journal entry with a raw `after` guard, and a backup that must validate (§8.5 rule 5) |
| CX-S1-004 | FIXED | I1 adds local confirmation (§5); `L == B` remains |
| CX-S1-005 | FIXED | Adoption only with explicit `--adopt` (§7.1); `update` never adopts; `install.py` writes no record |
| CX-S1-006 | FIXED | Fixed path roles (§3.1) |
| CX-S1-007 | FIXED | The `.gitignore` line is never removed (D-C, I3) |
| CX-S1-008 | ACCEPTED_LIMITATION | Non-overwriting safe publish for adds; re-plan under the lock; re-check before each operation. The residual race with writers that are not Lardva is documented (§8.4). An added file is never deleted by recovery (§8.5) |
| CX-S1-009 | FIXED | No directory is ever removed (I3) |
| CX-S1-010 | FIXED | No directory operations; `.gitignore` and the `PROJECT.md` seed are outside the journal; fault tests ignore retained directories (TEST-STRATEGY §4) |
| CX-S1-011 | ACCEPTED_LIMITATION | Power loss is best effort (§8.7) |
| CX-S1-012 | FIXED | `install.py` unchanged (D-D, ADR-0007) |
| CX-S1-013 | FIXED | No `origin` field. `--restore` is removed (Decision 2); a missing file is reported and never re-added with a stale hash |
| CX-S1-014 | FIXED | Resolution is `L = B`, `--keep`, or deletion of an unowned file. `L = N` is a conflict (§7.3) |
| CX-S1-015 | FIXED | `--provider` is removed (Decision 2); `init` installs every payload path |
| CX-S1-016 | FIXED | A single journal |
| CX-S1-017 | FIXED | `--probe` removed; doctor executes nothing (§9) |
| CX-S1-018 | FIXED | `.gitignore` is never copied. Backups hold only files I1 allowed Lardva to replace or delete, and the previous record (§8.3) |
| CX-S1-019 | FIXED | The wheel path is resolved explicitly (TEST-STRATEGY §2) |
| CX-S1-020 | FIXED | Fixtures from git blobs with `fetch-depth: 0` (TEST-STRATEGY §5) |
| CX-S1-021 | FIXED | First release: legacy-adoption smoke plus synthetic-payload engine tests. CLI-to-CLI upgrade from the second release (RELEASE-CHECKLIST) |
| CX-S1-022 | FIXED | Exit-code tables with precedence (§6.2) |
| CX-S1-023 | FIXED | Plain `MAJOR.MINOR.PATCH` only (ADR-0009) |
| CX-S1-024 | FIXED | `result` carries conflicts (§6.3) |
| CX-S1-025 | FIXED | Path grammar (§3.2) |
| CL-S1-01 | FIXED | Per-target undo of an interrupted transaction; the OS lock is released when a process dies (§8.2, §8.5) |
| CL-S1-02 | FIXED | `.gitignore` is never restored or rewritten (I3) |
| CL-S1-03 | FIXED | Foreign content is a conflict (§7.1); `install.py` unchanged |
| CL-S1-04 | FIXED | `init` with a record changes nothing except a missing `.gitignore` line (§7.2); no re-adding, no provider groups |
| CL-S1-05 | FIXED | I1 is stated once and applies to every replace and delete |
| CL-S1-06 | FIXED | Recorded installs from untagged commits stay updatable. A path only that build had becomes an inert unknown entry (§4, §10). Adoption of an *unrecorded* install from an arbitrary commit is an ACCEPTED_LIMITATION (SRS) |
| CL-S1-07 | FIXED | No directory removal |
| CL-S1-08 | FIXED | Lock under `.agent-runs/lardva/`; runtime paths link-checked; nothing written before the lock; no directory removal |
| CL-S1-09 | FIXED | The line is never removed |
| CL-S1-10 | FIXED | Three categories; `modified` and `unknown` are only states |
| CL-S1-11 | FIXED | §6.2 |
| CL-S1-12 | FIXED | Adoption path set in §7.1; the fixture assertion compares managed entries and file hashes (TEST-STRATEGY §5) |
| CL-S1-13 | FIXED | ADR-0009 |
| CL-S1-14 | FIXED | TASKS E8 corrects the CHANGELOG |
| CL-S1-15 | FIXED | `PYTHONPATH=src` (TEST-STRATEGY §1) |
| CL-S1-16 | FIXED | Five modules named (§1, NFR-006) |

### Round S2
| ID | Label | Resolution |
|---|---|---|
| CX-S2-001 | OUT_OF_SCOPE | Completed-transaction rollback is removed (Decision 1). Interrupted undo is resumable (§8.5) |
| CX-S2-002 | FIXED | Local journal-hash binding and local progress (§8.3, §8.6), validation rules 1–5 and fixed backup names (§8.5) |
| CX-S2-003 | FIXED | The record is a guarded entry; undo writes only at `after`; `.gitignore` is not journaled (§8.3, §8.5) |
| CX-S2-004 | ACCEPTED_LIMITATION | `--adopt` is one explicit confirmation covering the listed paths, and the dry run lists every path. Recovery of a damaged record is `git checkout` of the record (THREAT-MODEL) |
| CX-S2-005 | FIXED | The line is never removed (D-C) |
| CX-S2-006 | FIXED | Non-overwriting safe publish (§8.4); recovery never deletes an added file (§8.5) |
| CX-S2-007 | FIXED | No directory removal |
| CX-S2-008 | FIXED | No directory removal; undo creates missing parents; fault tests ignore retained directories |
| CX-S2-009 | FIXED | `install.py` unchanged |
| CX-S2-010 | FIXED | `origin` removed. Adoption is explicit ownership, so adopted files are `managed` like any other (§4) |
| CX-S2-011 | FIXED | OS advisory lock released on process death (§8.2). The fault matrix is per checkpoint (TEST-STRATEGY §4) |
| CX-S2-012 | OUT_OF_SCOPE | No rollback of `init` (Decision 1); the line is never removed |
| CX-S2-013 | FIXED | No line inversion exists |
| CX-S2-014 | FIXED | A single journal |
| CX-S2-015 | ACCEPTED_LIMITATION | As CX-S3-009: backup exposure is limited to the transaction and to the git-ignored runtime directory (§8.3) |
| CX-S2-016 | FIXED | §6.3 |
| CX-S2-017 | FIXED | `--skip-conflicts` removed |
| CX-S2-018 | FIXED | TEST-STRATEGY §5 |
| CX-S2-019 | FIXED | ADR-0009 |
| CX-S2-020 | FIXED | `--probe` removed |
| CX-S2-021 | FIXED | The ownership rule does not require `B ∈ K`, so restoring B resolves the conflict |
| CX-S2-022 | FIXED | Uninstall always deletes the record (§7.4) |
| CX-S2-023 | FIXED | A record-only change is a transaction (§7.3) |
| CL-S2-01 | FIXED | Validation rules 2–3 and local journal binding (§8.5, §8.6) |
| CL-S2-02 | FIXED | OS advisory lock (§8.2) |
| CL-S2-03 | FIXED | The line is never removed; notes do not affect the exit code (§6.3) |
| CL-S2-04 | FIXED | `.gitignore` is not in the journal |
| CL-S2-05 | FIXED | `install.py` unchanged |

### Round S3
| ID | Label | Resolution |
|---|---|---|
| CX-S3-001 | FIXED | `recover` acts only on a journal whose raw hash matches this machine's state, with progress kept in that state (§8.3, §8.6). Rule 3 checks both the current record and the backup record before any write. `recover` never writes trust |
| CX-S3-002 | FIXED | Fixed `backup/<index>` names, runtime paths link-checked, structural rule 1, and the restored record must validate (§8.3, §8.5) |
| CX-S3-003 | FIXED | Recovery never deletes an added file (§8.5) |
| CX-S3-004 | OUT_OF_SCOPE | Rollback removed (Decision 1) |
| CX-S3-005 | FIXED | The `L = N ≠ B` row is now a "modified" conflict (§7.3) |
| CX-S3-006 | FIXED | `recover` does not validate the current record and has its own precedence (§6.2, §8.6) |
| CX-S3-007 | FIXED | Fault matrix rewritten per checkpoint, ignoring retained directories (TEST-STRATEGY §4; AC-007a/b) |
| CX-S3-008 | OUT_OF_SCOPE | Rollback removed (Decision 1) |
| CX-S3-009 | ACCEPTED_LIMITATION | Backups normally hold shipped bytes and the previous record. They hold user content only after the user confirmed a record claiming that file. They live in the git-ignored runtime directory and are deleted at the end of the transaction. Doctor warns if the ignore line is missing (§8.3, §9) |
| CX-S3-010 | FIXED | Paths outside `P` are inert unknown entries, not an invalid record (§4, §10) |
| CX-S3-011 | OUT_OF_SCOPE | Rollback removed (Decision 1) |
| CX-S3-012 | FIXED | `init` with a record appends a missing `.gitignore` line with no journal (§7.2) |
| CX-S3-013 | FIXED | Test exit hook removed. Kills are injected by a test-only wrapper (TEST-STRATEGY §4) |
| CX-S3-014 | OUT_OF_SCOPE | Rollback removed (Decision 1). `recover` never writes trust (§5) |
| CL-S3-001 | OUT_OF_SCOPE | Rollback and its trust write are removed (Decision 1). No journal content can confirm a record (§5, I7) |
| CL-S3-002 | FIXED | The version check runs before path checks, and paths outside `P` are unknown entries, not errors (§4) |
| CL-S3-003 | FIXED | Safe publish never exposes a partial file; this process removes only its own temp file (§8.4) |
| CL-S3-004 | FIXED | Runtime paths pass §3.3 before any write (§3.3, §8.2) |

### Round S4 (closure; owner-approved fixes, no further review)
| ID | Label | Resolution |
|---|---|---|
| CX-S4-001 | FIXED | Recovery never deletes an added file. It preserves the file and reports its path, its expected hash and the manual step (§8.5). Leftover files are an approved limitation |
| CX-S4-002 | FIXED | Progress (`txn.done`) and the journal's raw hash live only in the per-user state file. An unverified journal gets report-only recovery (§8.3, §8.6) |
| CX-S4-003 | FIXED | The confirmation code is derived from the canonical project identity and the record hash (§5) |
| CX-S4-004 | FIXED | A state directory that resolves inside the project exits 2 (§5) |
| CX-S4-005 | FIXED | `PROJECT.md` is seeded by safe publish (temp file plus `os.link`), which never replaces it. If links are unsupported, the command fails safely (§8.4) |
| CX-S4-006 | FIXED | The in-flight record special case is removed. The record follows the same preserve rules (§8.5) |
| CX-S4-007 | FIXED | AC-011b defers to the journal precedence. Doctor and status treat a newer `lardva_version` as a warning (§4, §6.2, §9) |
| CX-S4-008 | FIXED | Per-exit error codes, including `invalid_payload`, and per-command result shapes (§6.3) |
| CX-S4-009 | FIXED | One rule for every entry; AC-007b, THREAT-MODEL and the fault matrix agree |
| CX-S4-010 | FIXED | The fault-test tree excludes `.lardva-*.tmp` and asserts that they are reported (TEST-STRATEGY §4) |
| CX-S4-011 | FIXED | Unknown entries keep their parsed path and value; the record stays canonical (§4) |
| CX-S4-012 | FIXED | ADR-0005: only actionable paths must be in `P` |
| CX-S4-013 | FIXED | The wheel check compares the bundled payload subtree, and checks package files and metadata separately (RELEASE-CHECKLIST, TEST-STRATEGY §2) |
| CX-S4-014 | FIXED | AC-005c and AC-006b exempt Lardva's own `.agent-runs/lardva/` |
| CX-S4-015 | ACCEPTED_LIMITATION | The backup claim is narrowed to what I1 guarantees (§8.3, T8) |
| CX-S4-016 | FIXED | AC-010b stores confirmation only while a record remains |
| CL-S4-001 | FIXED | As CX-S4-009 |
| CL-S4-002 | FIXED | In-process undo uses the same local `done` count. Backups of preserved entries are deleted, because the files they back are never written (§8.5) |
| CL-S4-003 | FIXED | As CX-S4-008; exit 4 after a failed undo is listed in §6.2 |
| CL-S4-004 | ACCEPTED_LIMITATION | Low. A future provider directory has the `forbidden` role for an older tool. Mutating commands exit 3 first; `status` and `doctor` exit 2. The answer is to upgrade the tool |
| CL-S4-005 | FIXED | As CX-S4-007 |
| CL-S4-006 | ACCEPTED_LIMITATION | Low. `recover` may create `.agent-runs/lardva/` to take the lock |
| CL-S4-007 | ACCEPTED_LIMITATION | Low. The payload holds no `__pycache__`; the packaging test asserts that |

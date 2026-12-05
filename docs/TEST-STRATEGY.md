# Cross-platform test strategy: Phase 3

Status: draft, revision 5

## 1. Layers
| Layer | Location | Runner | What it proves |
|---|---|---|---|
| Payload contract | `payload/.agents/scripts/test_*.py` (existing, unchanged) | `unittest` | The context and evidence contracts are preserved |
| Legacy installer | `tests/test_install.py` (existing, unchanged), plus one test asserting `install.py` is byte-identical to its pre-Phase-3 version | `unittest` | D-D |
| Engine unit | `tests/test_record.py`, `test_paths.py`, `test_version.py`, `test_plan.py`, `test_confirm.py` | `unittest` with synthetic payload directories and histories | Grammar, roles, hashes, versions, unknown entries, confirmation, every row of SDD §7 |
| CLI end-to-end | `tests/test_cli_*.py` | `unittest` + `subprocess` running `python -m lardva`, with `PYTHONPATH=<repo>/src` and `LARDVA_STATE_DIR=<temp>` set by the test | Commands, exit-code precedence, JSON on every exit path, dry run equals apply |
| Fault injection | `tests/test_faults.py`, `test_recover.py` | `unittest.mock` for I/O errors. For kills, a test-only wrapper script, `tests/kill_at.py`, patches `os.replace`, `os.link`, `os.unlink` or `os.fsync`, including the state-file progress update, to call `os._exit(70)` on the Nth call, then runs `lardva.cli.main` | Undo, recovery, resume, lock release, skipped targets |
| Packaging | CI job `package` | `uv build`, `uv tool install`, `pipx install` | FR-001, NFR-005 |

The runtime and the tests use only the standard library. The runtime has no test hook. Tests never touch the real per-user state directory, because `LARDVA_STATE_DIR` is always set.

## 2. CI matrix (proposed `.github/workflows/test.yml`)
- **Checkout:** `actions/checkout@v4` with `fetch-depth: 0`, because the legacy fixtures need old commits.
- **`test` job:** `ubuntu-latest`, `windows-latest` and `macos-latest` × Python `3.11` and `3.13`. It runs the existing installer and payload suites, then `python -B -m unittest discover -s tests`.
- **`package` job:** all three operating systems with Python 3.12.
  1. Install `astral-sh/setup-uv` (pinned).
  2. `uv build`.
  3. Resolve the wheel path in Python (`glob.glob('dist/*.whl')`, exactly one). Later steps use that literal path, because uv on Windows does not expand `*`.
  4. Compare the wheel's `lardva/payload/` subtree with `payload/` (AC-001c). Separately, assert the package modules, `history.json`, `LICENSE` and `.dist-info` metadata are present, and that `docs/`, `tests/`, `scripts/` and `__pycache__` are absent.
  5. Move `payload/` aside.
  6. `uv tool install <wheel>`. In a temp project, run `lardva --version`, `init`, `status`, `doctor`, `update` (no-op) and `uninstall`, and assert each exit code.
  7. Repeat with `pipx install <wheel>`. `pipx --version` must succeed, or the job fails.
- **`git+https` smoke test:** run by hand at release (RELEASE-CHECKLIST).

## 3. Platform-specific cases
| Case | Windows | Linux | macOS |
|---|---|---|---|
| Symlink in a target path, or as `.agent-runs` or `.agent-runs/lardva`, is a blocker | Real when privileged; otherwise mocked, with the skip reason recorded | Real | Real |
| Junction is a blocker | Real (`mklink /J`) | n/a | n/a |
| Case alias (`agents.md` where `AGENTS.md` is expected) | Real | Exact-name check | Real |
| autocrlf clone reports `clean` | Real | Real (forced setting) | Real |
| Locked or read-only file during update triggers undo | Read-only attribute or a held handle | Read-only directory; skipped as root | Same as Linux |
| OS lock released after a kill | `msvcrt.locking` | `fcntl.flock` | `fcntl.flock` |
| Path length over the bound is refused before any write | Real deep temp root | String check | String check |
| Reserved names and `.git` components | Real | Same validation | Same validation |
| ASCII-only console output | cp1252 console | n/a | n/a |

## 4. Fault injection, per checkpoint
**Tree:** the regular files of the project, as paths plus raw hashes. It excludes:
- `.agent-runs/lardva/**`;
- directories, so retained empty directories never fail a comparison;
- `.lardva-*.tmp` leftovers. Each one is asserted separately to be reported by `status`.
- for `init`, the appended `.gitignore` line and the seeded `PROJECT.md`;
- preserved targets. Each one is asserted separately to be reported with its path, expected hash and manual step, and to be byte-unchanged by recovery.

Each scenario runs for `init`, `update` and `uninstall`. The checkpoints follow SDD §8.4.

| # | Fault | Expected |
|---|---|---|
| 1 | `OSError` at each operation in step 8, and at the record write | In-process undo. Done replacements and deletions are restored; added files are preserved and listed. Exit 1 (`changed`). Tree equals the pre-command tree apart from preserved targets. No journal remains. |
| 2 | `OSError` inside a safe publish (before or at `os.link`) | No partial target exists. This process removes its own temp file. Then as #1. |
| 3 | As #1, and the undo's first write also fails | Exit 4 (`interrupted`). The journal remains. Other mutating commands exit 4, `status` exits 1, and `recover` then completes as #6. |
| 4 | Kill in steps 2–6, before the journal is published | No journal. Tree unchanged. The next command runs normally. Leftover backups or a stale `txn` have no effect. |
| 5 | Kill after the journal is published, before the first operation | `recover` exits 0 and writes no file. Tree unchanged. |
| 6 | Kill after operation k and its state-file progress update | `recover` restores done replacements and deletions among 0…k. It preserves and reports done adds. Exit 1 if any add or other target was preserved, else 0. |
| 7 | Kill after operation k, before its progress update | As #6 for 0…k-1. Entry k is preserved and reported. Exit 1. |
| 8 | Kill after the record write, before its progress update | The record is preserved and reported (no special case). Done file entries as #6. Exit 1. |
| 9 | Kill after the journal is deleted, before the state file update | No journal; the operation is complete. The next destructive command asks for confirmation; adds proceed. |
| 10 | Kill during `recover`, then `recover` again | The second run completes. Same final tree and report as an uninterrupted `recover`. |
| 11 | After a kill as #6, the user edits a done replaced target | `recover` leaves the edit intact, reports it, restores the rest and exits 1. |
| 12 | After a kill as #6, the user deletes a done added file and restores identical bytes from git | `recover` preserves the file (CX-S4-001). |
| 13 | After a kill as #6, the current record is replaced by merge-conflict text, or by a newer schema | `recover` still completes (AC-007i). |
| 14 | A journal committed to the repository, in a fresh clone | Report-only: `recover` writes nothing and exits 1. `update` exits 4 with `unverified_journal`. |
| 15 | After a kill as #6, a progress-like file committed to the repository under `.agent-runs/lardva/` | It is ignored; `done` comes only from the state file (CX-S4-002). |
| 16 | After a kill as #6, delete the state file | As #14 (report-only). |
| 17 | Kill during the `PROJECT.md` seed | `PROJECT.md` is either absent or complete, never partial. A leftover `.lardva-*.tmp` is reported. |
| 18 | A replace killed between temp write and `os.replace` | Target at `before`; the temp file is retained and reported; `recover` exits 0 for that entry. |

The lock is checked free after every kill.

**Safe publish** (`test_publish.py`), on Windows, Linux and macOS:
- an absent target is created complete;
- an existing target is never replaced, and `FileExistsError` is raised;
- a filesystem without hard links (simulated with `os.link` raising `OSError`) makes `init` fail safely with the limitation named, and leaves no partial or overwritten file.

## 5. Legacy fixtures
- Built at test time from git blobs (`git show <rev>:payload/<path>`) at `v1.0`, `ec78356` and the PR #4 merge commit. No network is needed.
- If a revision is missing, as in a shallow local clone, the test is skipped with a reason. CI checks that the skip count is zero.
- Assertions:
  - Without `--adopt`: exit 1, and nothing written.
  - With `--adopt`:
    - every existing file with `L ∈ K(p)` is `managed` with B = L;
    - `PROJECT.md` is `user-config`;
    - missing files are added;
    - no existing file's bytes change.
  - One edited file is a conflict until `--keep`.
  - After `update`, two things equal a fresh `init` of the same version: the set of `managed` entries, and the text hashes of those files. `PROJECT.md` and `external` entries are excluded. The trees are not compared byte-for-byte, because they differ in user-owned content.

## 6. Security regression tests
| Threat | Test |
|---|---|
| T1 | A fresh clone with a record claiming a user-authored `CLAUDE.md` with its true hash: `uninstall` exits 1, writes nothing, and prints the code and `--trust-record`. A stale code exits 2. `PROJECT.md` recorded as `managed`: exit 2. A path outside `P`: an unknown entry, reported and never touched. |
| T2 | `.agent-runs` or `.agent-runs/lardva` as a symlink or junction pointing outside the root: exit 1 and nothing written there or elsewhere. |
| T5 | `../x`, `C:/x`, `//server/x`, `a/./b`, `NUL`, `.git/x` in the record: exit 2, no writes. The same paths in a verified journal: entries preserved. |
| T7 | Stub `claude`, `claude.bat` and `codex` on PATH that write a marker file when run. After `doctor`, no marker exists. |
| T9 | `.gitignore` byte-identical after `uninstall` and `recover`, including CRLF, no final newline and duplicate lines. |
| T11 | A record from a newer `lardva_version` that lists a path the older package does not know: `update` and `uninstall` exit 3 with `downgrade`, not 2. A same-version record with an unknown path: preserved byte-for-byte by `update` and listed by `uninstall`. |
| T12 | Verified journal entries for: `PROJECT.md`; an `external` path (in the current or the backup record); a path outside `P`; op `chmod`; a duplicate path; a backup with the wrong hash; a backup record that fails validation; a target the user edited. Each is preserved (or exit 2 for structure), and nothing else is written. A verified journal's `add` entries are never deleted. |
| T14 | A committed state file or marker inside the project does not count as confirmation or progress. `LARDVA_STATE_DIR` set to the project, to a subdirectory, or to a symlink or junction resolving into it: exit 2. A confirmation code printed in one checkout is rejected in a second checkout with the same record. |

## 7. Acceptance gate for implementation
- Every AC in the SRS maps to at least one test (SDD §12). Each such test fails before its feature exists and passes after.
- All existing suites keep passing.
- The CI matrix and the `package` job are green on all three operating systems.
- Pass, fail and skip counts are reported per suite and per OS. Every skip carries its reason, and legacy-fixture skips are zero in CI.

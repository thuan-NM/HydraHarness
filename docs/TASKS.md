# Delivery tracker for Phase 3 (dependency-ordered epics)

Status: revision 5; implementation status as of the E9 dry run (uncommitted, branch `feat/portable-kit`). Implementation was authorized after PR #4 merged into `dev`.

| Epic/task | FR/NFR/AC | Scope | Risk | Prerequisites | Proof | Status | Evidence |
|---|---|---|---|---|---|---|---|
| E0/T01 Rebase onto `dev` after PR #4 merges. Record the merge SHA for the third legacy snapshot. | — | `docs/` | L0 | PR #4 merged | `git log` | VERIFIED | base `ea6b638`; PR #4 merge `df18a71` |
| E0/T02 Add `LICENSE` (MIT) and `.gitattributes` (`payload/** text eol=lf`). Update the README "License" section and the CONTRIBUTING line, keeping the third-party tool acknowledgments. | OD-2, ADR-0004 | repo root, docs | L0 | E0/T01 | LF re-checkout; existing tests green | VERIFIED | payload re-checked out LF (0 CR bytes); baseline 9 + 111 tests OK |
| E1/T01 **Spike:** hatchling force-include keeps every dot-directory in the wheel and the sdist | AC-001c, ADR-0001 | throwaway branch | L1 | E0 | wheel and sdist listings equal `payload/` | VERIFIED | wheel `lardva/payload` = 69 files byte-identical; sdist keeps `.claude`/`.codex` |
| E1/T02 `pyproject.toml` (MIT, hatchling), `src/lardva/__init__.py`, `__main__.py`, `cli.py` with `--version` | FR-001, FR-011 | packaging | L1 | E1/T01 | `uv tool install .`; `pipx install .`; stdlib-only test | VERIFIED | `uv tool install` and `pipx install` (via `uv tool run pipx`) on Windows; `test_packaging.py` |
| E1/T03 **Spike:** safe publish (`mkstemp` + `os.link` + unlink) and `msvcrt.locking`/`fcntl.flock` behave as specified on Windows, Linux and macOS CI runners, including `FileExistsError` on an existing target | AC-007k, SDD §8.4 | throwaway branch | L1 | E1/T01 | CI matrix run of a probe script | VERIFIED (Windows, Linux) | probe on Windows NTFS incl. OneDrive folder, WSL ext4 and `/mnt/c`; macOS not run |
| E2/T01 Engine core: text and raw hash, path grammar, roles and allowlist, version grammar | NFR-001, ADR-0004, ADR-0009 | `engine.py` | L2 | E1 | `test_paths.py`, `test_version.py` | VERIFIED | `test_paths.py`, `test_record.py` (VersionTests) |
| E2/T02 Record read, validate and write; `history.json` with 3 legacy snapshots; `scripts/gen_history.py` (`--check`) | FR-011, NFR-003, ADR-0002, ADR-0005 | `engine.py`, `history.json` | L2 | E2/T01 | `test_record.py`: golden bytes, privacy | VERIFIED | `test_record.py`; `gen_history.py --check` OK |
| E2/T03 Local state file (confirmation, journal hash, progress), state-directory-inside-project check, project-bound `--trust-record <code>` | FR-010, ADR-0002 | `engine.py` | L2 | E2/T02 | `test_confirm.py` | VERIFIED | `test_confirm.py`, `test_paths.py` |
| E2/T04 OS lock, runtime-path checks, safe publish, journal, fixed backups, apply sequence, validation, conservative undo | FR-007, NFR-002, ADR-0008 | `engine.py` | L2 | E2/T03 | `test_faults.py` (checkpoint matrix, `tests/kill_at.py`), `test_recover.py` | VERIFIED | `test_faults.py` (18 checkpoints), `test_recover.py`, `test_review_cr1.py` |
| E3/T01 `lardva init`: plan, conflicts, `--dry-run`, `--keep`, `.gitignore` append, `PROJECT.md` seed, existing-record behavior | FR-002 | cli + engine | L2 | E2 | `test_init.py` | VERIFIED | `test_init.py` |
| E3/T02 `lardva init --adopt` | FR-003 | engine | L2 | E3/T01 | `test_adopt.py` (three legacy fixtures); `test_install.py` unchanged | VERIFIED | `test_init.py` AdoptTests: v1.0, ec78356, df18a71 |
| E4/T01 `lardva status` | FR-004 | cli + engine | L1 | E3 | `test_status.py`, autocrlf clone test | VERIFIED | `test_confirm.py` StatusTests |
| E5/T01 `lardva update` (SDD §7.3, `--keep`, unknown entries, downgrade guard) | FR-005 | engine | L2 | E4 | per-row tests; dry run equals apply | VERIFIED | `test_update.py` |
| E5/T02 `lardva uninstall` | FR-006 | engine | L2 | E5/T01 | `test_uninstall.py`, T9 tests | VERIFIED | `test_update.py` UninstallTests |
| E5/T03 `lardva recover` | FR-007 | cli | L2 | E2/T04 | fault matrix (TEST-STRATEGY §4) | VERIFIED | `test_faults.py`, `test_recover.py` |
| E6/T02 `--json` on every command (P1) | SDD §6.3 | cli | L1 | E5 | JSON parsed on every exit path | VERIFIED | `test_doctor.py` JsonContractTests, `test_review_cr1.py` |
| E7/T01 `lardva doctor` | FR-009 | `doctor.py` | L1 | E4 | `test_doctor.py`, no-execution stub test | VERIFIED | `test_doctor.py` |
| E8/T01 CI: macOS, `fetch-depth: 0`, `setup-uv`, `package` job | NFR-004 | `.github/workflows/test.yml` | L1 | E1–E7 | green matrix on a PR | IMPLEMENTED; NOT RUN | workflow written; needs a push to run (not approved). Local: Windows py3.14 + 3.12, WSL Ubuntu py3.14 |
| E8/T02 Docs: README install (`uv tool install git+…@v2.0.0`, `pipx`), lifecycle, exit codes, ownership categories, limitations; remove the "No CLI" limitation; CHANGELOG 2.0.0, fixing the "not yet published as releases or tags" line | — | docs | L0 | E8/T01 | branding tests; links | VERIFIED | README, CHANGELOG, SECURITY, CONTRIBUTING updated; branding tests pass |
| E9/T01 Release-readiness dry run (RELEASE-CHECKLIST). No tag is pushed and nothing is published. | all | — | L1 | E8 | checklist evidence | PARTIAL | dry run done locally; tag, `git+https` smoke and macOS not run |

**Scope freeze (Decisions 1–2):** there is no rollback task, and no command or option beyond SDD §6.1. A task that seems to need one stops and goes back to the owner.

**Review gates:**
- An independent Claude + Codex review after E2, the safety core, and after E5, the lifecycle.
- Each review gets one fix and recheck cycle. Further rounds need owner approval.
- Reviewer contract: an `approve` findings document has empty `findings` and `limitations`, which `evidence.py` enforces. Advisory notes and disposition lines go in a separate advisory file. Original reviewer outputs are kept unchanged.

**Commits:** incremental, one per task, on `feat/portable-kit` off `dev`. Each commit needs the owner's approval.

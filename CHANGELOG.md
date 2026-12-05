# Changelog

All notable changes to this project are recorded here. Only `v1.0` has been tagged so far. `2.0.0` is the first packaged release; it is not tagged yet.

## [2.0.0] - unreleased

### Breaking
- New install lifecycle: the `lardva` command (`init`, `update`, `uninstall`, `status`, `doctor`, `recover`) and a committed install record `.agents/lardva.json`. Projects installed with `install.py` have no record; run `lardva init --adopt` once to manage them with the CLI.
- Destructive `update` and `uninstall` on a record that is not confirmed on this machine (a fresh clone, or a record changed by a pull) stop and ask for `--trust-record <code>`.
- `update` treats any modified Lardva file as a conflict, including one whose content already equals the new release.
- No rollback of completed operations. Uninstall keeps the `.gitignore` line and empty directories.
- `context.py stamp` now requires `--capture` from the new `context.py capture` command, taken before generation.
- `context.py check` exits 1 when a standard artifact is missing from the manifest; use `--allow-partial` for scoped manifests.
- `handoff-check` enforces the full handoff contract and reports pass results as per-claim `claims` instead of `recorded_pass_claims`; verification entries use `gate_fingerprint`.
- `discover` no longer infers `hybrid`; it adds `needs_confirmation`, `alternatives` and `evidence` to `mode_signal`.
- User-owned artifacts such as `.agents/PROJECT.md` now count as sources of the other artifacts, and `init` seeds PROJECT.md into every generated artifact's inputs. A full sync must stamp PROJECT.md before capturing the generated artifacts. Manifests stamped by earlier builds report the whole-repository artifacts stale once (PROJECT.md appears as a new source); regenerate and restamp them.
- `handoff-check` rejects approved scope entries that are excluded from fingerprinting.

### Fixed
- Context freshness: whole-repository defaults for code-dependent artifacts and detection of new relevant files outside targeted inputs.
- Context generated from one source version can no longer be stamped against another; concurrent stamps cannot lose updates.
- `evidence.py` rejects Windows junctions, which could expose excluded directories such as `.git`.
- `test_symlink` skips explicitly only when the platform denies symlink creation; junction and mock tests keep the assertion covered.
- Capture records each artifact's prior bytes; stamp refuses artifacts not regenerated after capture. Unreadable directories are reported, legacy narrow inputs require review, excluded VCS/secret paths match in any case, contradictory verification records and uncovered handoff scopes are rejected. Stamp refuses restored older output, requires `--accept-uncovered` for deliberate input exclusions, and does not require user-owned artifacts to be rewritten; editing inputs reports `inputs_changed` instead of an invalid manifest; manifest paths spelled differently from the file system are refused.
- Edits to user-owned PROJECT.md policy now invalidate dependent context artifacts; a handoff can no longer approve scope that is never fingerprinted.

### Changed
- Rebranded the project from HydraHarness to **Lardva**: README, installer output and help, installed `AGENTS.md` title, and the logo. The intended repository URL is `https://github.com/thuan-NM/lardva`. Skill names, file paths, schemas and utility interfaces are unchanged, so existing installations keep working.
- The installer now explains `--apply` and the `project` argument in `--help`, and prefixes console output with `Lardva:`.

### Added
- Python packaging (`pyproject.toml`, hatchling) with the payload bundled in the wheel; install with `uv tool install git+https://github.com/thuan-NM/Lardva.git@<tag-or-commit>` or `pipx install ...` (the `v2.0.0` tag is created at release).
- `lardva` CLI with ownership tracking, conflict reports, per-machine confirmation, interruption recovery, `--dry-run` and `--json`.
- MIT `LICENSE`; `.gitattributes` keeps payload files LF.
- CI on Ubuntu, Windows and macOS with a packaging job that installs the built wheel with uv and pipx.
- Project context management: the `context-sync`, `context-refresh`, `spec-reconciliation` and `session-handoff` skills (21 skills in total) and the deterministic `.agents/scripts/context.py` utility.
- `CONTRIBUTING.md`, `SECURITY.md`, a pull request template and a GitHub Actions test workflow.

## [1.0] - 2026-12-01

### Added
- Initial skill pack, published as **HydraHarness**: 17 skills, Claude Code and Codex adapters, `evidence.py` validator, templates and installer.

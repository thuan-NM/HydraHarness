# Packaging and release readiness checklist (Phase 3)

Status: draft, revision 5. In Phase 3, a "release" is a git tag `vX.Y.Z` that users install with `uv tool install git+https://github.com/thuan-NM/Lardva.git@vX.Y.Z`. Nothing is published to PyPI or any marketplace.

## Blocking prerequisites
- [ ] `LICENSE` (MIT, OD-2) is present. `pyproject.toml` has `license = "MIT"`. The README credits external tools as separate projects under their own licenses and claims no rights over them.
- [ ] `__version__ = "2.0.0"` (OD-3) is set only in `src/lardva/__init__.py`. Existing tags are re-checked with `git ls-remote --tags origin`; today only `v1.0` exists.
- [ ] The owner has approved tagging, which is a public action.

## Build and content
- [ ] `uv build` produces `lardva-2.0.0.tar.gz` and `lardva-2.0.0-py3-none-any.whl`.
- [ ] The wheel's `lardva/payload/` subtree equals the source payload inventory, byte for byte (AC-001c). Separately, the wheel contains the package modules (`__init__`, `__main__`, `cli`, `engine`, `doctor`), `history.json`, `LICENSE` and valid `.dist-info` metadata. It contains no `docs/`, `tests/`, top-level `scripts/` or `__pycache__`.
- [ ] The metadata has `Requires-Python >=3.11`, no runtime `Requires-Dist`, the console script `lardva`, the license and project URLs.
- [ ] All payload files are UTF-8 with LF endings.
- [ ] `scripts/gen_history.py 2.0.0 HEAD` has added the release snapshot, `gen_history.py --check` passes, and the legacy snapshots are unchanged.

## Verification
- [ ] CI is green: Ubuntu, Windows and macOS × Python 3.11 and 3.13, plus the `package` job.
- [ ] Manual smoke test from the pushed tag on Windows and at least one POSIX OS: `uv tool install git+…@v2.0.0`, then `lardva --version`, `init`, `status`, `doctor`, `update` (no-op) and `uninstall` in a scratch project. Afterwards, `.gitignore` still has its line and `PROJECT.md` remains.
- [ ] **Legacy smoke test:**
  1. Install with `install.py` from `v1.0`.
  2. `lardva init` exits 1 and names `--adopt`.
  3. `lardva init --adopt` succeeds.
  4. `lardva update` succeeds, then `lardva status` exits 0.
- [ ] **Clone smoke test:** commit an install and clone it into a second directory with a fresh `LARDVA_STATE_DIR`. A destructive `update` or `uninstall` there lists its actions and asks for `--trust-record <code>`. The printed code works, and a stale one exits 2.
- [ ] **From the second packaged release onward:** a CLI-to-CLI upgrade test. Install the previous tag, `init`, upgrade the tool, `update`, `status`.
- [ ] `pipx install git+…@v2.0.0` smoke test.
- [ ] Evidence recorded: commands, exit codes, OS, and pass, fail and skip counts.

## Documentation
- [ ] CHANGELOG `2.0.0` with Breaking, Added and Fixed entries. Breaking includes the `context.py` changes from PR #4 and the new install lifecycle. It includes a migration note: `lardva init --adopt` for installs made by `install.py`.
- [ ] The README shows the pinned install, the lifecycle commands, exit codes, ownership categories, confirmation, recovery (and that there is no rollback of completed operations) and the accepted limitations. It drops the "No `lardva` CLI" limitation and keeps `install.py` as the from-clone fallback.
- [ ] SECURITY.md recommends installing by tag or commit, and states that `lardva` uses no network and executes no programs.

## Phase 4 readiness (record only)
- [ ] Check whether the PyPI name `lardva` is available. Do not register it.
- [ ] Plan trusted publishing and provenance attestations.
- [ ] Decide on sdist reproducibility (`SOURCE_DATE_EPOCH`).

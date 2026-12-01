# Changelog

All notable changes to this project are recorded here. Versions are not yet published as releases or tags.

## [Unreleased]

### Changed
- Rebranded the project from HydraHarness to **Lardva**: README, installer output and help, installed `AGENTS.md` title, and the logo. The intended repository URL is `https://github.com/thuan-NM/lardva`. Skill names, file paths, schemas and utility interfaces are unchanged, so existing installations keep working.
- The installer now explains `--apply` and the `project` argument in `--help`, and prefixes console output with `Lardva:`.

### Added
- Project context management: the `context-sync`, `context-refresh`, `spec-reconciliation` and `session-handoff` skills (21 skills in total) and the deterministic `.agents/scripts/context.py` utility.
- `CONTRIBUTING.md`, `SECURITY.md`, a pull request template and a GitHub Actions test workflow.

## [1.0] - 2026-12-01

### Added
- Initial skill pack, published as **HydraHarness**: 17 skills, Claude Code and Codex adapters, `evidence.py` validator, templates and installer.

# ADR-0001: Package with hatchling, bundle the payload by force-include

Status: proposed, revision 5

## Context
- The `lardva` command must be installable with `uv tool install git+…` and with `pipx` (FR-001).
- The installed tool must work with no clone present.
- The runtime must stay standard-library only (NFR-006).
- The payload lives in `payload/`, a sibling of the future `src/`, and contains dot-directories (`.agents`, `.claude`, `.codex`).
- CI, the installer tests and the docs all reference `payload/`.

## Options
1. **hatchling with `[tool.hatch.build.targets.wheel.force-include] "payload" = "lardva/payload"`.** `payload/` stays where it is. hatchling is a single, widely used, pure-Python build backend.
2. **setuptools with `package-data`.** Bundling a directory outside the package needs a custom build step or symlink tricks, and hidden-file handling differs between sdist and wheel.
3. **Move `payload/` into `src/lardva/payload/`.** This is clean for any backend, but it rewrites CI, tests, docs and contributor muscle memory in one large diff.
4. **Zip the payload into the package as one archive.** This adds an extraction step and makes the wheel hard to audit.

## Decision and rationale
Option 1:
- It is the smallest diff that keeps every existing path.
- The build backend is a build-time-only dependency. Runtime stays stdlib-only.
- `[build-system] requires = ["hatchling>=1.21"]`. The exact floor is confirmed in E1.
- The sdist must include `payload/` through `[tool.hatch.build.targets.sdist] include`. The wheel must exclude `docs/`, `tests/` and the top-level maintainer `scripts/` directory. The bundled `payload/.agents/scripts` is still shipped.
- `license = "MIT"` and `license-files = ["LICENSE"]` (OD-2).

## Consequences and verification
- **Risk, reduced:** during spec review, both reviewers built a wheel with `uv build` (uv 0.13.1, Windows), and every payload file was byte-identical, including dot-directories. E1 still repeats this check on all three OSes in CI. It builds the wheel and the sdist, then asserts every payload file, byte-identical (AC-001c). If hatchling fails this, fall back to option 3 and amend this ADR.
- Installing from git needs network access to fetch hatchling. This is accepted and documented.
- Runtime reads the payload through `importlib.resources`. A zipped wheel install (zipimport) is refused with exit 2. `uv` and `pipx` install unpacked.

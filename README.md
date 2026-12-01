# HydraHarness — Portable Engineering Skill Pack v1.1

A shared skill pack for Claude Code and Codex, covering greenfield, brownfield, and spec-driven delivery. It synthesizes and rewrites principles from harnesses you have already used; it does not copy any company source code or business documents. This is an **instruction harness + local verification utilities**, not an automated runtime orchestrator or an ML router.

## Installation (Python 3.11+)

Unzip the archive and open a terminal in the extracted folder. The target project does not need to exist yet. The installer runs in dry-run mode by default, never overwrites files with different content, installs no dependencies, calls no providers, and does not touch global config.

```bash
python3 install.py /path/to/new-project
python3 install.py /path/to/new-project --apply
cd /path/to/new-project
```

If the repo already has an `AGENTS.md` or other existing config, the installer reports a conflict and does not install; merge manually with `payload/`. The only change made to `.gitignore` is appending the line `/.agent-runs/`. If you copy files by hand, remember this ignore line and copy the dotfiles too. Restart Claude Code/Codex to load the skills, then run `context-sync` (see below) to generate project context, or fill `.agents/PROJECT.md` by hand. Provider permissions, protected tests and budget in `PROJECT.md` are always yours to set. Upgrading an existing v1.0 install reports conflicts for the files changed in v1.1 (`AGENTS.md`, `PROJECT.md`, `agent-orchestrator`, `epic-delivery`, `prompts.md`); merge them manually as with any conflict. Do not run unattended until budget, scope, and permissions are clearly defined.

## Skills (21)

| Skill | When to use |
|---|---|
| agent-orchestrator | cross-check / adversarial debate / full review |
| spec-driven-design | produce SRS, SAD, SDD, ADR |
| epic-delivery | delivery loop for an approved epic |
| investigate-first | find the root cause of a bug |
| lean-build | build a feature that is lean but complete |
| surgical-patch | fix a bug and lock in a regression test |
| safe-refactor | refactor while preserving behavior |
| migration | migrations and compatibility |
| verify-and-stop | verify, then stop |
| evidence-review | evidence-backed review |
| context-engineering | optimize context / tool stack |
| security-review | check trust boundaries |
| performance-baseline | before/after benchmarks |
| agent-system-design | build an LLM/agent runtime |
| retrieval-evaluation | RAG/KBS and evaluation |
| research-experiment | benchmarks, ablations, telemetry |
| docs-traceability | map FR/AC → code → tests |
| context-sync | discover a greenfield/brownfield/hybrid repo and generate `.agents/context` |
| context-refresh | refresh only context artifacts whose sources changed |
| spec-reconciliation | classify requirements vs implementation and record drift |
| session-handoff | save/resume execution state across sessions and providers |

## One-prompt workflow

Start with `spec-driven-design`: ask the agent to read AGENTS.md, produce the SRS/SAD/SDD + epics, and lock down assumptions. Once approved, use the prompt template in `.agents/templates/prompts.md` and fill in scope, provider, runtime, budget, and permissions. `epic-delivery` guides the loop; `agent-orchestrator` splits work into L0/L1/L2; run a full review only when requested. The host owns the patch; the guest is read-only and independent. Stop-loss and quality gates are mandatory per the instructions, but they are not enforced by the runtime.

## Project context lifecycle

What is deterministic and what is not:

| Part | Kind | Guarantees |
|---|---|---|
| `.agents/scripts/context.py` | deterministic utility (stdlib, no LLM) | SHA-256 fingerprints, freshness, changed/added/deleted/renamed sources, affected artifacts, manifest and handoff validation, JSON output, exit codes |
| `context-sync`, `context-refresh`, `spec-reconciliation`, `session-handoff` | instruction-based agent workflows | none enforced: they guide the model, which may still err; review their output |

Generated context lives in `.agents/context/` (`architecture.md`, `codebase-map.md`, `conventions.md`, `business-invariants.md`, `verification.md`, `risk-map.md`, `spec-index.md`, `spec-drift.md`, `manifest.json`) plus the user-owned `.agents/PROJECT.md`. Every material claim is tagged VERIFIED, INFERRED or UNKNOWN with its source. The manifest records, per artifact, an owner (`generated` or `user`), its explicit input paths/globs, and the hashes of those inputs and of the artifact at the last stamp.

1. **Initial synchronization** — `context-sync`: `context.py discover` finds instructions, manifests, lockfiles, CI, tooling, specs and source roots and proposes a mode (INFERRED); the agent maps architecture, commands, invariants and risk from evidence; `context.py init` seeds the manifest (never overwrites); after writing, `context.py stamp` records hashes and `context.py check` must exit 0.
2. **Incremental refresh** — `context-refresh`: `context.py check` hashes current files (including uncommitted and untracked ones, so Git HEAD is not the only signal) and lists stale artifacts; `context.py affected --paths ...` maps a task's changed paths. Only stale artifacts are rewritten and re-stamped; `stamp` needs an explicit scope (`--artifact` or `--all`) and refuses an artifact whose sources changed but whose bytes did not (override with `--confirm-unchanged` after checking it). `codebase-map.md` depends on the whole repository so additions are never missed; unknown impact falls back to full sync.
3. **Specification reconciliation** — `spec-reconciliation` classifies each FR/NFR/AC/ADR/epic/invariant as IMPLEMENTED, PARTIAL, MISSING, DEVIATES, UNVERIFIED or NOT_APPLICABLE into `spec-drift.md`, keeping intended and observed behavior separate. It never edits specs or code.
4. **Session handoff and resume** — `session-handoff` SAVE writes `.agent-runs/<run-id>/handoff.json` (template `.agents/templates/handoff.json`) embedding `context.py fingerprint`; RESUME runs `context.py handoff-check`, which rejects other repositories, corrupted or edited fingerprints (a checksum, not a signature) and credential-like content, and reports HEAD, worktree (including staged index content), scoped-source, context and evidence-log changes that require revalidation. Repositories without Git or without commits report `identity_unverified` and are never `current`, but a different such project cannot be told apart (no exit 3). Intentional symlinks inside the repository make the default `.` input of `codebase-map.md` unstampable; replace it with explicit roots.

```bash
python3 .agents/scripts/context.py discover --root .
python3 .agents/scripts/context.py init --root .            # seeds .agents/context/manifest.json
python3 .agents/scripts/context.py stamp --root . --all     # after all artifacts are written; else --artifact <path>
python3 .agents/scripts/context.py check --root .           # 0 fresh, 1 stale, 2 invalid/missing
python3 .agents/scripts/context.py affected --root . --paths src/app.py docs/SRS.md
python3 .agents/scripts/context.py fingerprint --root . --paths src tests --out .agent-runs/demo/fingerprint.json
python3 .agents/scripts/context.py handoff-check --root . --handoff .agent-runs/demo/handoff.json   # 0 current, 1 stale, 2 invalid, 3 other repo
```

Default scans skip `.git`, `.agent-runs`, dependency/build/cache directories (`node_modules`, `.venv`, `vendor`, `dist`, `build`, `target`, ...), `.env*` and key/credential files, and generated binaries. Symlinks and junctions are reported in `rejected` and never followed; explicit unsafe paths (absolute, `..`, backslashes, excluded) are refused. Globs support `*`, `?` and `**` only.

### Example prompts

- `Read AGENTS.md. Use context-sync on this repository; do not modify source or specs; report readiness and open decisions.`
- `Use context-refresh after my last change; refresh only stale artifacts.`
- `Use spec-reconciliation for FR-010..FR-030 against the current code; run the focused test commands from verification.md.`
- `Use session-handoff SAVE for run 20260301-billing.` / `Use session-handoff RESUME from .agent-runs/20260301-billing/handoff.json.`

More in `.agents/templates/prompts.md`.

### Security and provider limitations

`context.py` excludes only well-known secret file names; secrets inside ordinary source files are hashed, never printed, but agents reading those files can still see them, so run in a sanitized workspace. The handoff credential scan is a pattern check, not a guarantee. Hashes are byte-exact, so line-ending conversion (`core.autocrlf`) on another machine shows files as modified. Stamping is an attestation by the agent; the utility cannot check that artifact text is semantically correct. Tool detection for GitNexus, RTK, Caveman, Ponytail and T3 Code is local evidence only; nothing is installed. Cross-provider review of context depends on authorized, installed providers; Codex versions that discover repository skills read `.agents/skills` directly; otherwise `AGENTS.md` tells every provider to open `.agents/skills/<name>/SKILL.md`.

## Evidence validator

```bash
mkdir -p .agent-runs/demo
python3 .agents/scripts/evidence.py snapshot --root . --paths src tests --out .agent-runs/demo/snapshot.json
python3 .agents/scripts/evidence.py validate --root . --snapshot .agent-runs/demo/snapshot.json --input .agent-runs/demo/review.json
python3 .agents/scripts/evidence.py check --root . --snapshot .agent-runs/demo/snapshot.json
```

Replace `src tests` with the real, approved files/directories; reviewers must quote source that is inside the snapshot. The snapshot stores SHA-256 hashes and detects files added, deleted, or modified within scope. After a fix, create a new snapshot under a new file name instead of overwriting. The validator checks exact lines + hashes + path containment, schema fields, and duplicate IDs, and returns an exit code; it does not verify the content of claims or the referenced artifacts. Use a separate snapshot for protected independent tests before building, and run `check` after changes. Store the manifest outside the builder's write permissions if you need strong enforcement. Do not snapshot secrets or directories containing sensitive documents. Reviewers should only receive source that is allowed to be shared.

## Verify the installation

```bash
python3 -B -m unittest discover -s .agents/scripts -p 'test_*.py' -v
```

Installer tests live in the kit repository, not in installed projects: `python3 -B -m unittest discover -s tests -v` from the kit root. On Windows without symlink privilege, the existing `test_symlink` evidence test errors at symlink creation; the context tests use a directory junction instead.

## External tool integration

See `.agents/providers.md`. RTK, Caveman, Ponytail, GitNexus, and T3 Code are **not bundled or installed automatically**. Upstream links are provided so you can use the exact versions you have vetted and avoid overwriting `AGENTS.md`/`CLAUDE.md`. Codex model IDs are not hardcoded; pick a model available in your current CLI. Claude aliases can be adjusted per account. CLIs and provider permissions must be checked on the actual machine. Gemini, Cursor, DeepSeek, and automatic runtime adapters are not integrated yet; the pack provides contracts for extending it.

## Limitations

There is no self-running daemon/controller, scheduler, budget enforcement, automatic resume, or ML router; resume is an agent workflow backed by deterministic staleness checks. The skills guide the coding runtime; they do not guarantee that the model complies. For sensitive data, use an isolated environment and restrict network, secret access, and real filesystem permissions. Do not use permission bypasses. The utility's tests do not prove that the Claude–Codex workflow has run end to end.

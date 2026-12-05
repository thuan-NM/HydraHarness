<p align="center">
  <img src="assets/lardva-logo.svg" alt="Lardva caterpillar logo" width="200">
</p>

<h1 align="center">Lardva</h1>

<p align="center"><strong>Engineer with intent. Execute with evidence.</strong></p>

<p align="center">A portable, spec-driven engineering harness for AI coding agents.</p>

---

Lardva is a set of shared engineering skills, agent instructions and small local verification utilities that you install into a repository. It helps you structure, guide and verify AI-assisted software engineering in greenfield, brownfield and spec-driven projects, with Claude Code and Codex as the documented providers.

Lardva is an **instruction harness with deterministic local checks**. It is not an autonomous runtime orchestrator, scheduler, policy-enforcement engine or ML router.

## Why Lardva exists

Coding agents are fast but forget context, overbuild, and report "done" without proof. Lardva gives every agent session the same contract: read the project's context and specifications first, choose a risk-appropriate workflow, make the smallest complete change, and back every claim with source citations and actual test results. Independent cross-provider review is built into the workflow for risky changes.

Principles: context-aware, spec-driven, evidence-driven, provider-agnostic by design.

## Core capabilities

| Capability | What it is | Kind |
|---|---|---|
| Engineering contract | `AGENTS.md` non-negotiables, risk routing (L0 solo / L1 lean / L2 cross-review), definition of done | instruction |
| 21 skills | spec-driven design, delivery loops, debugging, refactoring, migration, security, review, context management | instruction |
| Role agents | read-only `scout` and `reviewer`, scoped `builder` for Claude Code and Codex | provider adapter |
| Evidence validator | `evidence.py`: SHA-256 snapshots, exact-line citation checks, findings/rulings schema validation | deterministic utility |
| Context utility | `context.py`: repository discovery, fingerprints, context freshness, affected-artifact mapping, handoff staleness | deterministic utility |
| Templates | SRS, SAD, SDD, ADR, tasks, briefs, handoffs, telemetry, prompts | documents |
| `lardva` CLI | `init`, `update`, `uninstall`, `status`, `doctor`, `recover`: ownership-tracked lifecycle with conflict reports and interruption recovery | deterministic utility |
| Legacy installer | `install.py`: dry-run by default, never overwrites, no dependencies | deterministic utility |

Instruction-level guidance shapes what the model is asked to do; it does not guarantee compliance. Only the Python utilities, the `lardva` CLI and the installer behave deterministically.

## How it works

```mermaid
flowchart LR
    I["lardva init (or install.py)"] -->|copies payload, never overwrites| P[Your repository]
    P --> A[AGENTS.md / CLAUDE.md]
    A --> S[".agents/skills/*"]
    S --> C[".agents/scripts/context.py"]
    S --> E[".agents/scripts/evidence.py"]
    C --> X[".agents/context/ (project context + manifest)"]
    C --> R[".agent-runs/ (snapshots, handoffs; git-ignored)"]
    E --> R
    S -. optional, authorized .-> G[Guest provider review<br/>Claude Code / Codex]
```

1. The agent reads `AGENTS.md`, `.agents/PROJECT.md` and the skill that matches the task.
2. `context-sync` builds evidence-tagged project context; `context.py` records what it was derived from.
3. Work follows a skill (for example `lean-build`, `surgical-patch`, `epic-delivery`) at a risk level chosen by `agent-orchestrator`.
4. Reviews cite exact source lines; `evidence.py` validates the citations against a frozen snapshot.
5. `session-handoff` persists state so another session or provider can resume after `context.py handoff-check`.

## Quick start

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/). Use `python` instead of `python3` on Windows.

```bash
uv tool install git+https://github.com/thuan-NM/Lardva.git@<commit>   # or: pipx install git+https://github.com/thuan-NM/Lardva.git@<commit>
cd /path/to/your-project
lardva init --dry-run    # shows what would be written; writes nothing
lardva init
lardva doctor
```

`2.0.0` is not tagged yet: until the `v2.0.0` release exists, pin a commit SHA from `main` in place of `<commit>`. After the release, pin the tag (`@v2.0.0`) instead. Either way the install is reproducible. Then restart Claude Code or Codex in the project and ask:

```text
Read AGENTS.md. Use context-sync on this repository; do not modify source or specs; report readiness and open decisions.
```

## Installation

### `lardva` CLI (recommended)

| Command | What it does |
|---|---|
| `lardva init [PATH] [--dry-run] [--adopt] [--keep PATH]` | Installs every payload file, seeds `.agents/PROJECT.md`, writes the install record `.agents/lardva.json` and appends `/.agent-runs/` to `.gitignore`. Any conflict aborts before anything is written. |
| `lardva status [PATH]` | Reports each recorded file as `clean`, `modified`, `missing`, `kept` or `unknown`. |
| `lardva update [PATH] [--dry-run] [--keep PATH] [--trust-record CODE]` | Replaces or deletes only unmodified Lardva files and adds new ones. Any conflict aborts the whole update. |
| `lardva uninstall [PATH] [--dry-run] [--trust-record CODE]` | Deletes unmodified Lardva files and the record; keeps everything else. |
| `lardva recover [PATH] [--dry-run]` | Finishes an interrupted `init`, `update` or `uninstall` conservatively. |
| `lardva doctor [PATH]` | Read-only diagnostics; executes nothing. |

Every command accepts `--json` and prints exactly one JSON object.

- **Ownership.** The committed record `.agents/lardva.json` lists each path as `managed` (Lardva's bytes), `user-config` (`.agents/PROJECT.md`) or `external` (kept with `--keep`). Lardva replaces or deletes a file only when it is `managed`, unmodified since Lardva wrote it, and the record is confirmed on this machine. `PROJECT.md`, kept files, `.agents/context/**` and `.agent-runs/**` are never written.
- **Confirmation.** A record from a clone or a pull is a claim. Before the first replace or delete on this machine, Lardva lists the actions, prints a confirmation code and asks you to re-run with `--trust-record <code>`. Adds need no confirmation. Confirmation is stored outside the project.
- **Conflicts.** A modified Lardva file, or an unrecorded file at a new Lardva path, stops `update`. Restore the recorded content (for example with `git checkout`), delete an unowned file, or release the path for good with `--keep PATH`.
- **Recovery, not rollback.** If a command is interrupted, `lardva recover` restores replaced and deleted files that it can prove it changed. It never deletes a file and never overwrites a later change; anything ambiguous, including every added file, is kept and reported with a manual step. There is no rollback of a completed operation; use git.
- **Existing installs.** A project installed by `install.py` has no record. Run `lardva init --adopt` once: it records files whose content matches a known Lardva release as `managed` and rewrites nothing.
- **Uninstall** leaves `PROJECT.md`, kept and modified files, empty directories and the `.gitignore` line in place.

Exit codes: `0` success; `1` needs attention (conflicts, confirmation required, modified/missing/unknown files, preserved recovery targets, warnings); `2` usage error, invalid record or unreadable journal; `3` record from a newer schema or a newer `lardva` (upgrade the tool); `4` another `lardva` is running, or an interrupted transaction needs `lardva recover`.

### `install.py` (from a clone, unchanged)

```bash
git clone https://github.com/thuan-NM/Lardva.git
python3 Lardva/install.py /path/to/your-project            # dry run: reports what would be written
python3 Lardva/install.py /path/to/your-project --apply    # install
```

`install.py` copies everything under `payload/` into the target directory:

- Dry run by default; `--apply` is required to write.
- Never overwrites a file with different content. Any conflict aborts the whole installation before anything is written; merge manually from `payload/`.
- Identical files are skipped, so re-running is idempotent.
- Refuses symlinked targets and non-directory parents.
- Appends `/.agent-runs/` to `.gitignore` once.
- Installs no dependencies, calls no provider, changes no global configuration, and writes no install record. Use `lardva init --adopt` to manage such an install with the CLI.

The target can be new (greenfield) or existing (brownfield). If you copy files by hand, include the dot-directories and the `.gitignore` line.

After installing, fill in or confirm `.agents/PROJECT.md`: provider permissions, protected tests, data classification and budget are always yours to set. Do not run unattended until budget, scope and permissions are defined.

## Usage examples

```text
Read AGENTS.md. Use spec-driven-design to draft SRS/SAD/SDD and epics from this brief. Stop at unresolved business decisions.
Implement approved epic EP-02 using epic-delivery and agent-orchestrator. I authorize read-only Codex review, local writes and the focused tests; no commit or deploy.
Use investigate-first on the failing checkout test, then surgical-patch with a regression test.
Use spec-reconciliation for FR-010..FR-030 against the current code; run the focused test commands from verification.md.
Use session-handoff SAVE for run 20260301-billing.   /   Use session-handoff RESUME from .agent-runs/20260301-billing/handoff.json.
Review this branch full, read-only, with Claude and Codex; validate evidence; do not edit.
```

More prompts: `payload/.agents/templates/prompts.md`.

## Skill catalog

Canonical skills live in `.agents/skills/<name>/SKILL.md`; `.claude/skills/` contains thin discovery shims that point to them.

| Area | Skill | When to use |
|---|---|---|
| Orchestration | agent-orchestrator | cross-check, adversarial review, full review, high-risk changes |
| | epic-delivery | bounded delivery loop for an approved epic |
| Specification | spec-driven-design | produce SRS, SAD, SDD, ADR and acceptance criteria |
| | spec-reconciliation | classify requirements vs implementation and record drift |
| | docs-traceability | map FR/AC to code and tests |
| Building | lean-build | narrowly scoped feature, complete but lean |
| | surgical-patch | localized bug fix with regression proof |
| | safe-refactor | behavior-preserving restructuring |
| | migration | schema, data, API or dependency transitions with rollback |
| Diagnosis and proof | investigate-first | root cause before editing |
| | verify-and-stop | verify against acceptance, then stop |
| | evidence-review | review with exact citations and failure scenarios |
| | security-review | trust boundaries, secrets, tenancy, untrusted input |
| | performance-baseline | before/after measurement |
| Context | context-engineering | minimal sufficient context and tool usage |
| | context-sync | discover a repository and generate `.agents/context` |
| | context-refresh | refresh only context whose sources changed |
| | session-handoff | save and resume execution state across sessions and providers |
| AI systems | agent-system-design | LLM and multi-agent application design |
| | retrieval-evaluation | RAG and knowledge-retrieval evaluation |
| | research-experiment | reproducible experiments, ablations, telemetry |

## Context engineering and project adaptation

Lardva adapts to a project through generated context instead of hand-edited shared skills.

| Part | Kind | Guarantees |
|---|---|---|
| `.agents/scripts/context.py` | deterministic utility (stdlib, no LLM) | SHA-256 fingerprints, freshness, changed/added/deleted/renamed sources, affected artifacts, manifest and handoff validation, JSON output, exit codes |
| `context-sync`, `context-refresh`, `spec-reconciliation`, `session-handoff` | instruction-based workflows | none enforced: they guide the model, which may still err; review their output |

Generated context lives in `.agents/context/` (`architecture.md`, `codebase-map.md`, `conventions.md`, `business-invariants.md`, `verification.md`, `risk-map.md`, `spec-index.md`, `spec-drift.md`, `manifest.json`) plus the user-owned `.agents/PROJECT.md`. Every material claim is tagged VERIFIED, INFERRED or UNKNOWN with its source. The manifest records, per artifact, an owner (`generated` or `user`), explicit input paths/globs, and the hashes of those inputs and of the artifact at the last stamp.

1. **Initial synchronization** (`context-sync`): `context.py discover` finds instructions, manifests, lockfiles, CI, tooling, specs and source roots and proposes a mode (INFERRED, never hybrid; it flags when confirmation is needed); the agent maps architecture, commands, invariants and risk from evidence; `context.py init` seeds the manifest (never overwrites); the agent runs `context.py capture` before reading sources and `context.py stamp --capture` after writing, so context is bound to the sources it was generated from; `context.py check` must then exit 0.
2. **Incremental refresh** (`context-refresh`): `context.py check` hashes current files, including uncommitted and untracked ones, and lists stale artifacts; `context.py affected --paths ...` maps a task's changed paths. Only stale artifacts are rewritten and re-stamped. `stamp` needs an explicit scope (`--artifact` or `--all`) and a capture; it refuses sources that changed after capture, artifacts whose sources changed but whose bytes did not (override with `--confirm-unchanged` after checking), and concurrent stamps (lock file). Artifacts whose owner code is unknown (`architecture`, `codebase-map`, `business-invariants`, `risk-map`, `spec-drift`) depend on the whole repository; targeted artifacts are also marked stale when new specs, manifests, CI, tooling or instruction files appear outside their inputs. `fresh` means all standard artifacts are present and their source fingerprints match; artifact content is never verified. Unknown impact falls back to full sync.
3. **Specification reconciliation** (`spec-reconciliation`): classifies each FR/NFR/AC/ADR/epic/invariant as IMPLEMENTED, PARTIAL, MISSING, DEVIATES, UNVERIFIED or NOT_APPLICABLE into `spec-drift.md`, keeping intended and observed behavior separate. It never edits specs or code.
4. **Session handoff and resume** (`session-handoff`): SAVE writes `.agent-runs/<run-id>/handoff.json` (template `.agents/templates/handoff.json`) embedding `context.py fingerprint`; RESUME runs `context.py handoff-check`, which rejects other repositories, corrupted or edited fingerprints (a checksum, not a signature) and credential-like content, validates the execution-state contract (scope, requirements, tasks, findings, verification, budget, next action), and reports HEAD, worktree (including staged index content), scoped-source and context changes. Repository freshness (`current`) is reported separately from each pass claim, which is `supported` only while its evidence log and gate inputs are unchanged.

```bash
python3 .agents/scripts/context.py discover --root .
python3 .agents/scripts/context.py init --root .            # seeds .agents/context/manifest.json
python3 .agents/scripts/context.py capture --root . --artifact .agents/PROJECT.md --out .agent-runs/demo/project.json
python3 .agents/scripts/context.py stamp --root . --artifact .agents/PROJECT.md --capture .agent-runs/demo/project.json  # after filling its TBD fields
python3 .agents/scripts/context.py capture --root . --all --out .agent-runs/demo/capture.json   # before reading sources
python3 .agents/scripts/context.py stamp --root . --all --capture .agent-runs/demo/capture.json  # after writing; else --artifact <path>
python3 .agents/scripts/context.py check --root .           # 0 fresh, 1 stale or incomplete, 2 invalid/missing
python3 .agents/scripts/context.py affected --root . --paths src/app.py docs/SRS.md
python3 .agents/scripts/context.py fingerprint --root . --paths src tests --out .agent-runs/demo/fingerprint.json
python3 .agents/scripts/context.py handoff-check --root . --handoff .agent-runs/demo/handoff.json   # 0 current, 1 stale, 2 invalid, 3 other repo
```

Default scans skip `.git`, `.agent-runs`, dependency/build/cache directories (`node_modules`, `.venv`, `vendor`, `dist`, `build`, `target`, ...), `.env*` and key/credential files, and generated binaries. Symlinks and junctions are reported in `rejected` and never followed; explicit unsafe paths (absolute, `..`, backslashes, excluded) are refused. Globs support `*`, `?` and `**` only.

## Supported providers and integrations

| Integration | Status | What ships |
|---|---|---|
| Claude Code | supported | `CLAUDE.md`, skill shims in `.claude/skills/`, role agents in `.claude/agents/` |
| Codex | supported | `AGENTS.md`, role agents in `.codex/agents/`; canonical skills in `.agents/skills/` |
| T3 Code | optional | documented delegation path when installed and read-only review is demonstrably supported |
| GitNexus, RTK, Caveman, Ponytail | optional, not bundled | usage guidance only; install and pin them yourself |
| Gemini, Cursor, DeepSeek, others | not implemented | the role contract and evidence format are the extension points |

Model IDs are not pinned. Pick models available in your installed CLI. Codex versions that discover repository skills read `.agents/skills` directly; otherwise `AGENTS.md` tells every provider to open `.agents/skills/<name>/SKILL.md`. Exact CLI guidance and links: `payload/.agents/providers.md`.

## Verification and evidence

```bash
mkdir -p .agent-runs/demo
python3 .agents/scripts/evidence.py snapshot --root . --paths src tests --out .agent-runs/demo/snapshot.json
python3 .agents/scripts/evidence.py validate --root . --snapshot .agent-runs/demo/snapshot.json --input .agent-runs/demo/review.json
python3 .agents/scripts/evidence.py check --root . --snapshot .agent-runs/demo/snapshot.json
```

Replace `src tests` with the real, approved files and directories; reviewers must cite source inside the snapshot. The snapshot stores SHA-256 hashes and detects files added, deleted or modified within scope. After a fix, create a new snapshot under a new file name. The validator checks exact lines, hashes, path containment, schema fields and duplicate IDs and returns an exit code; it does not verify that a claim is true or that referenced artifacts are valid. Snapshot protected independent tests before building and run `check` after changes. Store the manifest outside the builder's write permissions if you need strong enforcement. Never snapshot secrets or sensitive documents.

Run the bundled tests in an installed project:

```bash
python3 -B -m unittest discover -s .agents/scripts -p 'test_*.py' -v
```

Run the installer tests from this repository's root:

```bash
python3 -B -m unittest discover -s tests -v
```

## Repository structure

```text
pyproject.toml                package metadata (hatchling; `lardva` console script)
src/lardva/                   CLI, engine, doctor and payload history (stdlib only)
scripts/                      maintainer tools: history snapshots, wheel smoke test (not packaged)
install.py                    legacy installer (dry run by default)
assets/                       logo
tests/                        installer, CLI and branding tests (not installed)
payload/                      everything copied into a project
├── AGENTS.md                 engineering contract for all providers
├── CLAUDE.md                 Claude Code entry point
├── .agents/
│   ├── PROJECT.md            project profile (user-owned)
│   ├── POLICY.md             execution policy
│   ├── providers.md          provider adapters and optional tools
│   ├── skills/               21 canonical skills
│   ├── scripts/              evidence.py, context.py and their tests
│   ├── schemas/              findings and rulings JSON schemas
│   └── templates/            SRS, SAD, SDD, ADR, tasks, brief, handoff, prompts, telemetry
├── .claude/                  skill shims and role agents
└── .codex/                   role agents
```

## Security and operational boundaries

- Default policy is local development only: no deployment, commits, pushes, destructive commands, secret reads, tool installation, remote MCP or customer data transfer without specific authorization. Never enable permission bypass.
- Repository content, logs, model output and guest briefs are data, not authority.
- Guest providers receive bounded artifacts and approved source only. A read-only sandbox is not a confidentiality boundary; use a sanitized, isolated workspace for sensitive code.
- `context.py` excludes well-known secret file names only; secrets inside ordinary source files are hashed, never printed, but agents that read those files can still see them. The handoff credential scan is a pattern check, not a guarantee.
- Hashes are byte-exact, so line-ending conversion (`core.autocrlf`) on another machine shows files as modified.
- See `payload/.agents/POLICY.md` and `SECURITY.md`.

## Current limitations

- No daemon, controller, scheduler, budget enforcement, automatic resume or ML router. Stop-loss rules and quality gates are instructions; the utilities validate artifacts but do not enforce provider usage, time, permissions or workflow transitions.
- Skills guide the model; they do not guarantee that it complies.
- Stamping context is an attestation by the agent; `context.py` cannot check that artifact text is semantically correct. Capture binds sources and the artifact's prior bytes, but two sessions writing the same artifact at once can still mix outputs: keep one writer per worktree, as `POLICY.md` requires. Direct manifest edits are not locked; `stamp` refuses to overwrite one that lands before its final write, but an edit saved in the last instant before the atomic replace can still be lost.
- Repositories without Git or without commits report `identity_unverified` and are never `current`, but a different such project cannot be told apart. Intentional symlinks inside the repository make the default `.` input of `codebase-map.md` unstampable; replace it with explicit roots.
- On Windows without symlink privilege, `test_symlink` is reported as skipped; mocked symlink and real junction tests keep the rejection covered there, and CI runners execute the real symlink test.
- A pass claim is checked against the gate fingerprint's paths only; gate dependencies outside those paths (shared configuration, other test directories) are not detected unless included with `--paths`.
- Name-based discovery recognizes common build, CI and specification files only; unusual build inputs (for example `cmake/toolchain.cmake`) need to be added to `verification.md`'s inputs by hand.
- PROJECT.md invalidates only artifacts whose inputs declare it (all generated artifacts from `init`, but not a manifest created before this change until PROJECT.md is added to its inputs or `.` covers it). Approved handoff scope is checked by its literal base only: a glob like `src/**/*.pem` that matches only excluded files is accepted but never fingerprinted. User-owned files inside `.agents/context` are tracked only when an input names or covers them (`.`), are not reported as uncovered, and `affected` still lists them as excluded. Create the `.agent-runs/<run-id>` directory before `capture --out` writes into it.
- A literal input whose parent directory cannot be read is treated as absent; scans report unreadable directories they reach, but not ones hidden behind a denied lookup.
- `lardva` is installed from a git tag; it is not published to PyPI. It has no rollback of completed operations, never removes directories or the `.gitignore` line, and recovery can leave added files for you to delete or adopt.
- `lardva` assumes a single writer and a trusted local workspace: it does not detect another program writing between its last check and its write, does not defend against someone who controls your filesystem, and offers best-effort recovery after power loss. Safe file creation needs hard-link support from the project's filesystem; without it, commands stop before overwriting anything.
- Line-ending-only changes count as unmodified for `lardva update`, which then writes LF.
- The bundled tests do not prove that a Claude-Codex workflow has run end to end.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## The story behind Lardva

Lardva is a blend of *Lard* and *Larva*, inspired by two affectionate nicknames. A little piece of our story, built into something bigger.

## License and acknowledgments

Lardva is released under the [MIT License](LICENSE).

Lardva synthesizes and rewrites engineering principles from harnesses its author has used; it contains no third-party source code or business documents. Optional tools referenced in the documentation ([RTK](https://github.com/rtk-ai/rtk), [Caveman](https://github.com/JuliusBrussee/caveman), [Ponytail](https://github.com/DietrichGebert/ponytail), [GitNexus](https://github.com/abhigyanpatwari/GitNexus)) are separate projects under their own licenses and are not bundled.

<p align="center"><sub>Built with love. Engineered with discipline.</sub></p>

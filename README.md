# HydraHarness — Portable Engineering Skill Pack v1.0

A shared skill pack for Claude Code and Codex, covering greenfield, brownfield, and spec-driven delivery. It synthesizes and rewrites principles from harnesses you have already used; it does not copy any company source code or business documents. This is an **instruction harness + local verification utilities**, not an automated runtime orchestrator or an ML router.

## Installation (Python 3.11+)

Unzip the archive and open a terminal in the extracted folder. The target project does not need to exist yet. The installer runs in dry-run mode by default, never overwrites files with different content, installs no dependencies, calls no providers, and does not touch global config.

```bash
python3 install.py /path/to/new-project
python3 install.py /path/to/new-project --apply
cd /path/to/new-project
```

If the repo already has an `AGENTS.md` or other existing config, the installer reports a conflict and does not install; merge manually with `payload/`. The only change made to `.gitignore` is appending the line `/.agent-runs/`. If you copy files by hand, remember this ignore line and copy the dotfiles too. Read `.agents/PROJECT.md` and fill in the stack, spec paths, test commands, protected tests, provider permissions, and budget. Restart Claude Code/Codex to load the skills. Do not run unattended until budget, scope, and permissions are clearly defined.

## Skills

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

## One-prompt workflow

Start with `spec-driven-design`: ask the agent to read AGENTS.md, produce the SRS/SAD/SDD + epics, and lock down assumptions. Once approved, use the prompt template in `.agents/templates/prompts.md` and fill in scope, provider, runtime, budget, and permissions. `epic-delivery` guides the loop; `agent-orchestrator` splits work into L0/L1/L2; run a full review only when requested. The host owns the patch; the guest is read-only and independent. Stop-loss and quality gates are mandatory per the instructions, but they are not enforced by the runtime.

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

## External tool integration

See `.agents/providers.md`. RTK, Caveman, Ponytail, GitNexus, and T3 Code are **not bundled or installed automatically**. Upstream links are provided so you can use the exact versions you have vetted and avoid overwriting `AGENTS.md`/`CLAUDE.md`. Codex model IDs are not hardcoded; pick a model available in your current CLI. Claude aliases can be adjusted per account. CLIs and provider permissions must be checked on the actual machine. Gemini, Cursor, DeepSeek, and automatic runtime adapters are not integrated yet; the pack provides contracts for extending it.

## Limitations

There is no self-running daemon/controller, scheduler, budget enforcement, resume automation, or ML router. The skills guide the coding runtime; they do not guarantee that the model complies. For sensitive data, use an isolated environment and restrict network, secret access, and real filesystem permissions. Do not use permission bypasses. The utility's tests do not prove that the Claude–Codex workflow has run end to end.

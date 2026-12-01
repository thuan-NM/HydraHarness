---
name: agent-orchestrator
description: Coordinate Claude and Codex in bounded independent cross-review; use for check chéo, đấm nhau, full review, multi-agent implementation or high-risk changes.
---

# agent-orchestrator

Leaf guard: no delegation by scout/builder/reviewer. Host owns integration; writer cannot be final reviewer. Read PROJECT and POLICY. Confirm providers, scope, permitted tools, runtime and budget before execution. Record a unique run directory `.agent-runs/<id>/` (ignored by git). Freeze review target and record base revision, diff, staged/untracked files, exact changed file list and snapshot hashes. Review a sanitized, immutable copy when possible. Do not send secrets or unrestricted company code to guest.

## Flow selection
- Solo: host acts, focused proof; no external calls.
- Lean build: optional guest scout (mandatory L2), host builder, host tests, guest independent review, host fixes/refutes, one guest recheck. Host may use native builder on big tasks. Lean review: no edits unless requested; guest review, host validates evidence and cross-examines disputed findings.
- Full: two independent reviewers see same frozen snapshot, neither sees builder's conclusions or other's findings initially. If host authored patch, host cannot be final independent reviewer; use two independent authorized sessions/providers, disclose any shared model. Cluster duplicates, cross-examine only unresolved disputes, request executable proof for material claims. Host integrates after review. One fix/recheck cycle; further rounds require approval.

## Artifacts
`brief.md` (task, FR/AC, paths, non-goals, permitted operations, budget); `scout.md` (path:line map, affected owners, tests, unknowns); `target.diff`; `snapshot.json`; `handoff.md` (changed paths, checks, actual results, uncertainty); `review-<provider>.json`; `fix.json`; `recheck.json`; `decision.md`. Guest receives paths, not entire conversation. Include untracked changes explicitly; git diff alone omits them. Add `context.json` from `python .agents/scripts/context.py fingerprint --root . --paths <scope> --out <run>/context.json` (repository identity, HEAD, dirty/untracked content hashes, context manifest hash) to every brief and handoff; reviewers and resumed sessions compare against it, and a changed fingerprint invalidates the review target. Pass only context artifacts relevant to the scope, never the whole `.agents/context` by default. Never trust a handoff as proof.

## Execute
1. Scout identifies callers, impacted invariants, spec IDs, test plan. Verify actual source; no edits. Host sets acceptance and protected tests before builder edits. Use `scripts/evidence.py snapshot --root . --out <run>/protected.json --paths <files/dirs>` to lock independent tests if available.
2. Builder implements smallest complete change. Run focused checks, then required gates. Host verifies claims and changed paths. Refresh target diff and snapshot. `python .agents/scripts/evidence.py snapshot --root . --out <run>/snapshot.json --paths <reviewable files/dirs>`; include unchanged evidence files if reviewers may cite them. Do not snapshot secrets, binaries or entire repo by default.
3. Guest review outputs schema `findings.schema.json` (see `.agents/schemas/`). Pass explicit `[LEAF]`, role, mode, artifact paths and snapshot ID. Read `.agents/providers.md` for CLI guidance. For T3 Code use delegation only if read-only and authorized; preserve session ID only when supported, otherwise fresh reviewer with full artifact chain. Never use permission bypass.
4. Validate findings: `python .agents/scripts/evidence.py validate --root . --snapshot <run>/snapshot.json --input <run>/review-codex.json`. Nonzero means invalid/unsupported evidence, not that no defect exists. Repair malformed citation once or mark UNVERIFIED. A valid citation is not proof of claim.
5. Host fixes confirmed issues or refutes with evidence. Rulings use `rulings.schema.json`. Refresh diff/snapshot after edits; check protected test hashes using `evidence.py check --root . --snapshot <run>/protected.json`. Rerun actual gates. Reviewer rechecks each original ID against new snapshot and flags new regressions. If session resume unavailable, re-send prior findings/fixes and identify it as a fresh session.
6. Classify each original ID: FIXED (verified fix), REFUTED (counterevidence), OPEN (real or unresolved), CONTESTED (disagreement), UNVERIFIED (missing/invalid evidence). No silent dropping. Final accepted only if required independent reviews/gates run successfully, protected checks unchanged, no open high findings and project acceptance is met. A reviewer approval cannot replace a test. Report limits and stop.

Record telemetry using the template in `.agents/templates/telemetry.json` without sensitive prompts. Actual provider latency/tokens only; unknown stays null. No hardcoded model names: choose installed available models from provider settings and user-approved tiers.

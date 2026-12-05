# Copyable prompts
## New project
Read AGENTS.md. Use spec-driven-design. Draft SRS/SAD/SDD, ADR and epics from the approved product brief. Stop at unresolved business decisions. Do not implement until specification is approved.

## Bounded epic loop
Read AGENTS.md and PROJECT.md. Implement the approved epic [ID], using epic-delivery and agent-orchestrator. I authorize [providers, read-only guest review, local writes, allowed tests] within [runtime, budget, max attempts]. Preserve protected tests, no commit/push/deploy. Use check chéo for L2; stop and report any blockers, failed required gate or unresolved high finding.

## Full independent review
Review [range/paths] full, read-only. I authorize [providers] on this sanitized repo with [budget]. Freeze target, independent review before debate, validate evidence, report unresolved findings; do not edit.

## Context
Read AGENTS.md. Use context-sync: discover this repository, generate .agents/context with VERIFIED/INFERRED/UNKNOWN sources, stamp the manifest and report readiness. Do not modify source or specs.

Use context-refresh: run context.py check, capture and refresh only stale artifacts, stamp them with the capture, report.

Use session-handoff SAVE for run [id] before stopping. / Use session-handoff RESUME from .agent-runs/[id]/handoff.json; reject stale or incompatible state.

## Brownfield
Use spec-reconciliation to map spec vs code (IMPLEMENTED/PARTIAL/MISSING/DEVIATES/UNVERIFIED/NOT_APPLICABLE); characterize current behavior before refactor; no feature changes in refactor. Check chéo with approved guest, verify API/transaction semantics and protected golden tests.

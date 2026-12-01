---
name: context-refresh
description: Incrementally refresh only the project context artifacts whose recorded sources changed; use after verified changes, dependency or spec updates, branch switches or before relying on .agents/context.
---

# context-refresh

Freshness is decided by `.agents/scripts/context.py`, not by memory or timestamps. Semantic updates are written by the agent; the utility only hashes. Never modify application source or specifications here.

## Steps
1. `python .agents/scripts/context.py check --root .` hashes current files (including uncommitted and untracked ones) for every artifact's declared inputs and reports `fresh`, `stale_artifacts`, per-artifact reasons and `modified/added/deleted/renamed` sources. Exit 0: reuse context as is and stop. Exit 1: continue. Exit 2 (missing or invalid manifest): run `context-sync`.
2. For paths changed by the current task, `context.py affected --root . --paths <changed paths>` maps them to artifacts. `unmapped` paths (and `unowned_additions` from `check`) are covered only by the whole-repository `codebase-map` input or by nothing: if relevant (new module, new manifest type, new instruction file), extend the owning artifact's `inputs` in the manifest; if ownership is unclear, fall back to `context-sync`.
3. Fall back to full `context-sync` when `full_sync_required` is true, an artifact reports `rejected_entries` (links or junctions inside its inputs), the mode changed (for example first implementation in a greenfield repo), module roots were added/renamed/removed, repository instructions changed materially, or impact cannot be established.
4. For each stale artifact re-read only its changed sources and the artifact. Update affected sections and keep VERIFIED/INFERRED/UNKNOWN tags; a claim whose source changed is UNKNOWN until re-verified. Deleted sources remove or downgrade claims citing them.
5. Ownership: `owner: user` artifacts (PROJECT.md by default) keep user-approved policies; propose changes and ask before editing policy, providers, budget or protected paths. `artifact_edited` on a generated artifact means a human edited it: merge the edit, do not discard it, ask on conflict.
6. Specification, ADR or invariant changes: refresh and stamp `spec-index.md` (and other stale artifacts) first, then run `spec-reconciliation` once for the affected IDs; it regenerates and stamps `spec-drift.md` itself, so do not wait for spec-drift to be fresh before calling it. Dependency or build configuration changes update `verification.md` commands only from evidence.
7. Stamp only refreshed artifacts: `context.py stamp --root . --artifact <path>` (repeatable). Stamping is an attestation that content reflects the current sources; never stamp to silence staleness. `stamp` refuses an artifact whose sources changed while its bytes did not; pass `--confirm-unchanged` only after verifying the existing content is still correct. Then `context.py check --root .`; report any artifact still stale and why.

Report refreshed artifacts, sources that drove each refresh, unmapped paths, fallbacks taken and final check status. Stop when check exits 0 or a blocker is named.

# Project profile — fill before implementation

- Mode: greenfield | brownfield | hybrid (choose explicitly; `context-sync` proposes an INFERRED signal)
- Generated context: `.agents/context/` (maintained by `context-sync` / `context-refresh`; this file stays user-owned)
- Purpose / stack / module map: TBD
- Approved requirements: `docs/SRS.md` (or actual path)
- Architecture/design: `docs/SAD.md`, `docs/SDD.md`; ADRs: `docs/adr/`
- Delivery plan / status: `docs/TASKS.md`
- Commands: build TBD; focused test TBD; full test TBD; lint/typecheck TBD; integration TBD; security TBD.
- Protected evaluation paths: list actual paths before any change (independent acceptance tests, golden baseline, grader, gate policy).
- High-risk domains: add project-specific invariants, trust boundaries, forbidden operations.
- Providers permitted for this repository and data classification: TBD (no guest until explicit approval).
- Allowed budget: task cap, runtime cap, model tiers, retry count. Record real quota where available.
- External tools: RTK / Caveman / Ponytail / GitNexus optional; verify locally. No network setup unless authorized.

TBD means unknown, not permission. Do not invent commands, metrics, or project requirements. For a new repo, use `spec-driven-design` to create docs before coding.

# Phase 3, Portable Developer Kit: specification index

Status: draft, revision 5 (specification closure). It applies the owner decisions D-A to D-D, OD-1 to OD-4 and the final scope reduction (Decisions 1–5: no rollback, frozen CLI). Implementation has not started. It waits for the owner's separate approval and for PR #4 to be merged into `dev`. The branch `spec/phase3-portable-kit` is based on `dev` (`ec78356`); PR #4 (head `2080dfe`) is not yet merged.

| # | Deliverable | Location |
|---|---|---|
| 1 | SRS | [SRS.md](SRS.md) |
| 2 | SAD | [SAD.md](SAD.md) |
| 3 | SDD | [SDD.md](SDD.md) |
| 4 | ADRs | [adr/](adr/): 0001 packaging, 0002 record and local confirmation, 0003 conflict policy, 0004 text and raw hashes, 0005 ownership rule and history, 0006 provider adapters, 0007 CLI defaults and unchanged `install.py`, 0008 interruption journal and conservative recovery (no rollback), 0009 versioning |
| 5 | Installation ownership model | [SAD §3](SAD.md#3-data-ownership), [SDD §3–§5](SDD.md#3-paths) |
| 6 | CLI command contracts | [SDD §6](SDD.md#6-cli-contracts), [SDD §9](SDD.md#9-doctor) |
| 7 | Update, uninstall and recovery state transitions | [SDD §7–§8](SDD.md#7-plans) |
| 8 | Threat model and failure recovery | [THREAT-MODEL.md](THREAT-MODEL.md), [SAD §5](SAD.md#5-failure-and-recovery) |
| 9 | Acceptance criteria | the ACs under each FR in the [SRS](SRS.md#functional-requirements); test mapping in [SDD §12](SDD.md#12-test-mapping) |
| 10 | Dependency-ordered epics | [TASKS.md](TASKS.md) |
| 11 | Cross-platform test strategy | [TEST-STRATEGY.md](TEST-STRATEGY.md) |
| 12 | Packaging and release readiness checklist | [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md) |

Each review finding is mapped in [SDD §13](SDD.md#13-finding-disposition). A draft MIT `LICENSE` is at the worktree root, uncommitted.

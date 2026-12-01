---
name: epic-delivery
description: Deliver an approved epic or multi-task plan using a bounded loop; use for one-prompt unattended development, fill epics, or backlog execution.
---

# epic-delivery

Read approved SRS/SAD/SDD and task tracker. Create dependency-ordered slices with FR/NFR/AC, scope, non-goals, risk, prerequisites, tests and stop condition. Before loop confirm explicit bounded unattended approval (allowed epics, providers, budget, time, no prod). Each iteration select next unblocked task; inspect working tree and saved state; apply appropriate skill and risk route; run required gates; record artifacts and status. Do not mark task done merely because code exists. Status: TODO, IN_PROGRESS, BLOCKED, VERIFIED, DEFERRED. Persist completed tasks, outstanding findings, current snapshot, budget and next step. Persist resumable state with `session-handoff` SAVE at each stop and resume through its RESUME check; rerun invalidated gates. After a task is VERIFIED, run `context-refresh` for the changed paths (`context.py affected`) so context stays fresh; never refresh context from unverified changes. Stop on deadline, budget, unapproved contract change, repeated failure, unavailable required reviewer or open high finding. No auto-commit/deploy; no endless retries. Human-readable summary of verified/deferred requirements and exact blockers.

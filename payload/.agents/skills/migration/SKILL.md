---
name: migration
description: Plan and implement reversible schema, data, API, dependency or protocol transitions with compatibility and rollback evidence.
---

# migration

Map readers/writers, current schema, ownership, data sizes, rollout overlap and rollback strategy. Prefer expand → backfill → verify → contract where needed. Ensure retries are idempotent and partial failures observable. Test migration forward and rollback on disposable representative data; validate old/new clients and constraints; check locks, downtime and recovery. A destructive step needs separate explicit approval; no production access by default. Stop at approved stage, record irreversible parts and deferred contraction.

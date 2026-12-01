# Execution policy

Default: local development only. No deployment, commits, pushes, destructive commands, secret reads, installing tools, remote MCP, or customer data transfer without specific authorization. Never enable permission bypass. Provider access requires data classification and approval, including for source supplied to a guest. Use a sanitized isolated workspace; read-only filesystem is not a confidentiality boundary. Keep credentials and production connectivity out of execution environment.

One active writer per worktree; reviewers consume a frozen snapshot. Use separate worktrees for parallel builders, disjoint ownership, and integration by host. No inherited transcript; only bounded artifacts and necessary source. Keep raw logs locally, redact secrets and do not commit `.agent-runs/`.

Default operational budget: one retry per failed stage, one fix/recheck cycle, no additional paid escalation. Set explicit runtime, model/tier and monetary caps before unattended runs; track provider usage if available, otherwise unknown. Do not claim subscription quota as API dollar spend. Stop on budget exhaustion, missing approvals, unsafe commands, stale snapshot, failed required gate or unresolved high finding. Never fabricate approvals. Persist phase, attempt, provider/model, snapshot ID, checks and stop reason.

An instruction policy is not sandbox enforcement. The helper scripts validate artifacts but do not enforce provider usage, time, permissions or workflow transitions. Host must use actual sandbox/tool restrictions; if read-only cannot be enforced, do not run guest automatically. Approval of review flow does not authorize commands beyond its scope.

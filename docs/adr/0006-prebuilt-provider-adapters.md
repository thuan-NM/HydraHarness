# ADR-0006: Pre-built provider adapters, always installed together

Status: proposed, revision 5 (Decision 2 removed `--provider`)

## Context
- The payload ships Claude adapters (`.claude/skills/*/SKILL.md` shims and `.claude/agents/*.md`) and Codex adapters (`.codex/agents/*.toml`). The canonical skills live in `.agents/skills`.
- Avoiding provider lock-in means no provider is privileged. Both are always available.
- Decision 2 froze the CLI. Options exist only for confirmation, adoption, keeping files, dry runs and JSON output.

## Options
1. **Ship adapters as files and select groups with `--provider`.** Revision 3 did this. It needs a recorded selection, a "group added later" path and its own tests.
2. **Generate shims at install time.** This means more code, and the output must still equal the tested shims.
3. **Ship adapters as files and always install every group,** as `install.py` does.

## Decision and rationale
Option 3.
- Adapters are `managed` entries in the adapter roles (SDD §3.1). They are the "generated provider adapters" ownership category.
- The record has no `providers` field.
- A user who does not want one group keeps it out of their workflow. Deleting its files is reported as `missing`, and `--keep` stops that report.

## Consequences and verification
- A new provider means a new payload directory. There is no plugin API and no selection flag.
- Tests:
  - the shim set equals the skill set;
  - `init` installs both groups;
  - `uninstall` deletes only unmodified managed adapter files.

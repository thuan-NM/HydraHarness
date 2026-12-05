# SAD: Phase 3, Portable Developer Kit

Status: draft, revision 5. Everything here is proposed. Nothing is implemented yet.

## 1. Context and boundaries
```mermaid
flowchart LR
  subgraph Dev machine
    UV[uv / pipx] -->|build + install wheel| TOOL[lardva tool env\npackage + bundled payload + history.json]
    TOOL -->|init / update / uninstall / recover| PROJ[(Target project)]
    TOOL -->|status / doctor: read-only| PROJ
    TOOL -->|confirmation + pending journal hash and progress| STATE[(per-user state dir\nprojects/root-hash.json)]
  end
  GH[GitHub thuan-NM/Lardva @ tag] -->|git+https| UV
  IDX[Package index] -->|hatchling build backend only| UV
  PROJ --> AG[Claude Code / Codex read the installed payload]
```
- `lardva` opens no network connections and executes no programs.
- After `init`, the project needs nothing from the tool or the clone.
- The only write outside the project is the per-user state file.

## 2. Components
| Component | Location | Responsibility |
|---|---|---|
| Package metadata | `pyproject.toml` (hatchling) | name, version, MIT license, console script, force-include `payload/` |
| CLI | `src/lardva/cli.py`, `__main__.py` | argparse, output, exit codes |
| Engine | `src/lardva/engine.py` | hashes, paths, record, local state, plans, lock, journal, apply, undo |
| Doctor | `src/lardva/doctor.py` | read-only diagnostics |
| History | `src/lardva/history.json` | known payload snapshots: legacy and releases |
| History generator | `scripts/gen_history.py` | maintainer-only; not packaged |
| Legacy installer | `install.py` | unchanged; independent of the engine |
| Payload | `payload/**` | 21 skills, adapters, scripts, templates, schemas |

There is no plugin system, provider registry, database or daemon.

## 3. Data ownership
A path's role is fixed by the path (SDD §3.1). The record claims ownership, but destructive use of a claim also needs local confirmation (SDD §5).

| Owner category | Paths | Update | Uninstall |
|---|---|---|---|
| Managed files (`managed`) | `AGENTS.md`, `CLAUDE.md`, `.agents/{POLICY.md,providers.md}`, `.agents/{skills,scripts,schemas,templates}/**` | replace or delete only under I1 | delete only under I1 |
| Generated provider adapters (`managed`, adapter role) | `.claude/**`, `.codex/**`, always both groups | same | same |
| User-owned configuration | `.agents/PROJECT.md` (`user-config`); kept files (`external`) | never | never |
| Unknown record entries | recorded paths outside the allowlist | never; reported and preserved | never; listed |
| Derived project context (not recorded) | `.agents/context/**` | never | never |
| Runtime execution artifacts (not recorded) | `.agent-runs/**`; Lardva's own state in `.agent-runs/lardva/` | never, except its own state | never |
| `.gitignore` | one appended `/.agent-runs/` line at `init` | never | never; reported for manual removal |

A user edit to a managed file, such as a custom `POLICY.md`, makes it modified, and Lardva then leaves it alone. `--keep` turns a path into user-owned configuration permanently.

## 4. Security architecture
See [THREAT-MODEL.md](THREAT-MODEL.md). The controls:
- **Ownership rule (I1):** an allowlisted ownership role, a `managed` entry, unmodified bytes, and a confirmed record.
- **Confirmation code:** `--trust-record` takes the code printed with the list of destructive actions, so confirmation binds to the displayed record.
- **Fixed roles and allowlist:** neither the record nor a journal can add paths or reclassify `PROJECT.md`, context or runtime.
- **Local confirmation:** kept outside the project, so a repository cannot supply it.
- **Path confinement:** a strict grammar; `.git` forbidden; exact spelling; no links or junctions, including in `.agent-runs/lardva/`. Checked again before each mutation.
- **Journal binding and validation:** a journal is used only if its raw hash matches local state, and progress is read only from local state. Each entry is checked for op, role, allowlist and not kept. Backups have fixed names and exact raw hashes, and a restored record must validate. Only entries proven done are undone.
- **No execution:** doctor uses `shutil.which` only.
- **Privacy:** the record holds relative paths and hashes. Backups hold files I1 allowed Lardva to change and the previous record. They stay in the git-ignored runtime directory and only for the duration of the transaction.

## 5. Failure and recovery
- **Recovery, not rollback:** Lardva undoes the proven part of an *incomplete* operation. It does not roll back a *completed* one (Decision 1); git does that.
- **Location:** a lock, one journal and fixed-name backups under `.agent-runs/lardva/`, covered by the root `.gitignore` line. The journal hash and progress live in the per-user state file.
- **Lock:** an OS advisory lock, released by the OS when a process dies. There is no stale lock.
- **No writes:** dry runs, conflicting plans, unconfirmed destructive plans and empty plans write nothing.
- **Order:**
  1. plan, then lock, then re-plan;
  2. backups, then the journal hash in local state, then the journal;
  3. operations, each re-checked before and counted done in local state after. Adds use safe publish: a complete temp file, then a non-overwriting `os.link`;
  4. the record;
  5. delete the journal, then the backups, then update local state.
- **Recovery (`lardva recover`):** runs only on a journal verified by local state; otherwise it is report-only. It restores done replacements and deletions exactly at `after`. It never deletes a project file outside `.agent-runs/lardva/`. Added files and anything ambiguous are preserved and reported with a manual step. It never gets stuck, never confirms a record and never runs git.
- **Not undone:** the appended `.gitignore` line and a seeded `PROJECT.md`.
- **Durability:** guaranteed for process termination and I/O errors; best effort for power loss.

## 6. Dependencies
- **Runtime:** Python 3.11+ standard library only.
- **Build:** `hatchling` (ADR-0001), at build time only.
- **Test:** `unittest`. CI exercises `uv` and `pipx`.
- **Payload scripts:** `context.py` and `evidence.py` are unchanged, and the engine does not import them.

## 7. Trade-offs
- **Pre-built adapters, always both (ADR-0006):** simple and diffable, at the cost of duplicate shim files and no group selection.
- **All-or-nothing update (ADR-0003):** strict. `--keep` is the single escape.
- **Two hashes (ADR-0004):** the text hash for portability, the raw hash for exact recovery.
- **Local confirmation (ADR-0002):** one code per new clone or changed record, in exchange for never deleting on a committed claim alone.
- **No cleanup of directories or the `.gitignore` line (D-C):** some leftovers, but zero risk to user-owned entries.
- **No completed-operation rollback (Decision 1):** git restores earlier files. Recovery covers interruptions only.
- **Manual steps for ambiguous ownership:** Lardva preserves a file it cannot prove it wrote, at the cost of a manual step.

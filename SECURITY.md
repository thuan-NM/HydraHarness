# Security policy

## Reporting a vulnerability

Please do not report security problems in public issues. Use GitHub's private vulnerability reporting ("Report a vulnerability" on the repository's Security tab) when it is enabled; otherwise contact the repository owner through their GitHub profile and share details only after a private channel is agreed.

Include the affected file or command, steps to reproduce, and the impact you observed.

## Scope

Relevant reports include path traversal or symlink escapes in `lardva`, `install.py`, `evidence.py` or `context.py`; any way a repository-supplied install record or journal makes `lardva` overwrite or delete a user file; secret exposure through snapshots, fingerprints or handoffs; and instructions that would lead agents to bypass the permissions in `payload/.agents/POLICY.md`.

Install `lardva` from a pinned tag or commit (`git+https://github.com/thuan-NM/Lardva.git@vX.Y.Z`). `lardva` opens no network connections and executes no programs; `lardva doctor` only looks tools up on PATH.

Lardva's skills are instructions to AI models, not a sandbox. Model non-compliance with an instruction is a limitation documented in the README, not a vulnerability by itself, unless the shipped instructions themselves direct unsafe behavior.

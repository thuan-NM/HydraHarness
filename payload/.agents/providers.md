# Provider adapters and optional tooling

Default model names are deliberately not pinned to speculative IDs. Native Claude role aliases sonnet/opus are editable; Codex inherits selected supported model, with role effort. Confirm actual availability and budget with installed CLI. If the provider rejects effort/sandbox fields, stop and adapt to supported version rather than removing safeguards. Both agents need authorized local access to sanitized source. No automatic provider installation or account changes.

## Codex guest (example, check `codex exec --help` locally)
From the sanitized repo, host creates run artifacts and executes, substituting actual path and bounded prompt:
```sh
codex exec --sandbox read-only --output-schema .agents/schemas/findings.schema.json -o "$RUN/review-codex.json" '[LEAF] Reviewer mode: review. Read the approved brief, diff and snapshot at the specified run path; return findings JSON.'
```
Set `$RUN` to a real path and include its exact path in the prompt (single-quoted example is illustrative). Select model/effort only if supported. Capture session ID from supported JSON event stream if resume needed; otherwise fresh recheck with original findings. Ensure local environment restricts network and secrets. Codex sandbox alone is not an information disclosure control.

## Claude guest
Check `claude --help` for installed flags. Prefer a reviewer with Read/Grep/Glob only and a read-only sandbox/worktree, e.g. `claude -p --agent reviewer --tools Read,Grep,Glob --permission-mode plan --output-format json "[LEAF] ..."`. Confirm this version really permits review output and restricts writes; if not, stop. If structured schema is supported, pass `--json-schema` with schema JSON and inspect envelope. Host saves raw output, extracts structured result, validates it. Resume only when session ID is actually captured and read-only policy remains active. Native role tools are not a substitute for isolation.

## T3 Code and other providers
T3 Code can delegate a scout/reviewer if installed and if it demonstrably supports approved provider, permissions, exact snapshot, structured output and (when needed) resume. Otherwise use CLI above or manual handoff. Gemini, Cursor, DeepSeek and others are future adapters, not implemented here. Same role contract, evidence format and trust boundaries apply; never assume model identities are independent if runtimes share underlying model.

## Optional external tooling (install separately, review and pin versions)
- RTK: https://github.com/rtk-ai/rtk — routine command compression. Confirm `rtk --help`; keep raw decisive evidence. Review hooks before enabling.
- Caveman: https://github.com/JuliusBrussee/caveman — terse style; do not compress evidence/contract semantics. Use locally approved version.
- Ponytail: https://github.com/DietrichGebert/ponytail — minimal implementation discipline. Never omit correctness or security.
- GitNexus: https://github.com/abhigyanpatwari/GitNexus — dependency mapping. Prefer `gitnexus analyze --index-only` if supported to avoid overwriting instruction files. Verify index is current and confirm edges in source. No index or stale index: use local rg/AST and report limitation.
- Reference: https://code.claude.com/docs/en/ and https://developers.openai.com/codex/ . Use installed CLI help as the final syntax check. Do not execute curl-to-shell or unpinned third-party code automatically.

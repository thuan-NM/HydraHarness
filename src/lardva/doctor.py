"""Read-only diagnostics (SDD §9). Executes nothing; uses shutil.which only."""
import os
import shutil
import sys

from lardva import engine
from lardva.engine import LardvaError

POINTER = 'Add a line such as `Follow .agents/POLICY.md and the skills in .agents/skills/ (Lardva).` to {}. Lardva will not edit this file.'


def run(ctx):
    checks = []

    def check(cid, ok, detail, failing='warning'):
        checks.append({'id': cid, 'status': 'ok' if ok is True else (ok or failing), 'detail': detail})

    check('python', sys.version_info >= (3, 11), f'Python {sys.version_info[0]}.{sys.version_info[1]}', 'error')
    check('git', bool(shutil.which('git')), 'git on PATH' if shutil.which('git') else 'git not found on PATH')
    root, cur = ctx.root, ctx.root
    while not os.path.exists(os.path.join(cur, '.git')) and os.path.dirname(cur) != cur:
        cur = os.path.dirname(cur)
    check('git-worktree', True if os.path.exists(os.path.join(cur, '.git')) else 'info',
          'inside a git worktree' if os.path.exists(os.path.join(cur, '.git')) else 'not inside a git worktree')
    js = engine.journal_status(ctx)  # raises invalid_journal (exit 2)
    from lardva.cli import load_record_after_journal
    notes = []
    rec, rec_bytes = load_record_after_journal(ctx, js, notes)  # newer_schema (3) / invalid (2) unless a journal exists
    if notes:
        check('record', 'error', notes[0])
    elif rec is None:
        check('record', 'warning', 'not installed; run lardva init')
    else:
        bad = [p for p, e in rec['files'].items() if p in ctx.P and e['category'] == 'managed'
               and (engine.disk_check(ctx.root, p) or engine.read_file(ctx.root, p) is None
                    or engine.text_hash(engine.read_file(ctx.root, p)) != e['sha256'])]
        unknown = [p for p in rec['files'] if p not in ctx.P]
        check('record', not bad and not unknown,
              f'{len(rec["files"])} recorded paths; {len(bad)} modified or missing; {len(unknown)} unknown to this version')
        newer = engine.version_tuple(rec['lardva_version']) > engine.version_tuple(ctx.version)
        check('version', not newer, f'record {rec["lardva_version"]}, package {ctx.version}'
              + ('; upgrade lardva' if newer else ''))
        confirmed = engine.load_state(ctx).get('record') == engine.text_hash(rec_bytes)
        check('confirmation', True if confirmed else 'info', 'record confirmed on this machine' if confirmed else
              f'record not confirmed on this machine (code {engine.confirmation_code(ctx, rec_bytes)})')
        for name in ('AGENTS.md', 'CLAUDE.md'):
            e = rec['files'].get(name)
            data = engine.read_file(root, name) if engine.disk_check(root, name) is None else None
            if e and e['category'] == 'external' and data is not None and b'.agents/' not in data:
                check(f'pointer-{name}', 'warning', f'{name} is kept and does not mention .agents/. ' + POINTER.format(name))
    check('journal', js is None, 'no pending transaction' if js is None else
          'interrupted transaction; run lardva recover' if js[2] else
          f'unverified journal; inspect files, then delete {engine.JOURNAL}')
    line = not engine.gitignore_missing(root)
    check('gitignore', line, f'.gitignore covers {engine.IGNORE_RULE}' if line else
          f'.gitignore lacks {engine.IGNORE_RULE}; runtime files and backups could be committed; run lardva init')
    leftovers = engine.tmp_leftovers(ctx)
    check('temp-files', True if not leftovers else 'info',
          'no leftover temp files' if not leftovers else f'{len(leftovers)} leftover .lardva-*.tmp file(s); delete them')
    check('context-manifest', True if os.path.isfile(os.path.join(root, '.agents', 'context', 'manifest.json')) else 'info',
          'context manifest present' if os.path.isfile(os.path.join(root, '.agents', 'context', 'manifest.json'))
          else 'no .agents/context/manifest.json yet; run context-sync')
    found = [n for n in ('claude', 'codex') if shutil.which(n)]
    check('providers', bool(found), f'on PATH: {", ".join(found)}' if found else 'neither claude nor codex found on PATH')
    result = {'checks': checks, 'notes': [], 'summary': f'{len(checks)} checks'}
    if any(c['status'] in ('warning', 'error') for c in checks):
        raise LardvaError(1, 'attention', 'doctor found warnings', result)
    return result

"""Command-line interface: argparse, output and exit codes (SDD §6)."""
import argparse
import json
import sys

from lardva import __version__, engine
from lardva.engine import LardvaError, RECORD

ORDER = ('add', 'replace', 'delete', 'adopt', 'keep', 'conflict', 'skip', 'blocked', 'preserve')


class UsageError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def _parser():
    p = Parser(prog='lardva', description='Install and manage the Lardva kit in a project.', allow_abbrev=False)
    p.add_argument('--version', action='version', version=f'lardva {__version__}')
    sub = p.add_subparsers(dest='command', required=True)

    def cmd(name, help_text):
        s = sub.add_parser(name, help=help_text, allow_abbrev=False)
        s.add_argument('path', nargs='?', default='.', help='project directory (default: .)')
        s.add_argument('--json', action='store_true', help='print one JSON object')
        return s

    s = cmd('init', 'install Lardva into a project')
    s.add_argument('--dry-run', action='store_true')
    s.add_argument('--adopt', action='store_true', help='take ownership of existing files with shipped Lardva content')
    s.add_argument('--keep', action='append', default=[], metavar='PATH', help='keep this path as a user file')
    cmd('status', 'show installed files and their state')
    s = cmd('update', 'update managed files to this version')
    s.add_argument('--dry-run', action='store_true')
    s.add_argument('--keep', action='append', default=[], metavar='PATH', help='release this path to the user')
    s.add_argument('--trust-record', metavar='CODE', help='confirm the install record shown with this code')
    s = cmd('uninstall', 'remove unmodified managed files')
    s.add_argument('--dry-run', action='store_true')
    s.add_argument('--trust-record', metavar='CODE', help='confirm the install record shown with this code')
    s = cmd('recover', 'recover an interrupted transaction')
    s.add_argument('--dry-run', action='store_true')
    cmd('doctor', 'read-only diagnostics')
    return p


def _ascii(s):
    return str(s).encode('ascii', 'replace').decode('ascii')


def emit(args, exit_code, error, result):
    if args.json:
        if result is not None:  # SDD §6.3 result shapes: presentation-only keys stay out of JSON
            result = {k: v for k, v in result.items()
                      if k != 'summary' and not (args.command == 'doctor' and k == 'notes')}
        print(json.dumps({'schema': 1, 'command': args.command, 'exit_code': exit_code,
                          'dry_run': bool(getattr(args, 'dry_run', False)), 'error': error, 'result': result},
                         sort_keys=True))
        return exit_code
    out = sys.stdout if exit_code == 0 else sys.stderr
    if error:  # summary line first, then grouped paths, then notes (SDD §6.3)
        print(_ascii(f'lardva {args.command}: {error["message"]}'), file=out)
    elif (result or {}).get('summary'):
        print(_ascii(result['summary']), file=out)
    if result and 'actions' in result:
        groups = {}
        for a in result['actions']:
            groups.setdefault(a['action'], []).append(a)
        for action in sorted(groups, key=lambda x: ORDER.index(x) if x in ORDER else 99):
            print(f'{action}:', file=out)
            for a in groups[action]:
                print(_ascii(f'  {a["path"]}  ({a["reason"]})'), file=out)
        if result.get('confirmation_code') and error and error['code'] == 'confirmation_required':
            print(f'confirmation code: {result["confirmation_code"]}', file=out)
    if result and 'files' in result:
        for f in result['files']:
            print(_ascii(f'  {f["state"]:<9} {f["category"]:<12} {f["path"]}'), file=out)
    if result and 'checks' in result:
        for c in result['checks']:
            print(_ascii(f'  [{c["status"]}] {c["id"]}: {c["detail"]}'), file=out)
    for n in (result or {}).get('notes', []):
        print(_ascii(f'note: {n}'), file=out)
    return exit_code


def _result(ctx, plan, from_version, code=None, extra=None):
    actions = list(plan.actions) + list(extra or [])
    return {'from_version': from_version, 'to_version': ctx.version, 'confirmation_code': code,
            'actions': actions, 'notes': plan.notes}


def _decisions_actions(decisions):
    out = []
    for d in decisions:
        a = {'path': d['path'], 'action': d['action'], 'reason': d['reason']}
        if 'expected' in d:
            a['expected'] = d['expected']
        out.append(a)
    return out


def run_mutating(args, ctx):
    engine.journal_block(ctx)
    rec, rec_bytes = engine.load_record(ctx, mutating=True)
    cmd = args.command
    if cmd == 'init':
        if rec is not None and (args.adopt or args.keep):
            raise LardvaError(2, 'usage', 'already installed; use lardva update --keep PATH')
        replan = (lambda: engine.plan_init_existing(ctx)) if rec is not None else \
            (lambda: engine.plan_init(ctx, adopt=args.adopt, keep=args.keep))
    elif rec is None:
        if getattr(args, 'trust_record', None) is not None:
            raise LardvaError(2, 'usage', '--trust-record: there is no install record to confirm')
        raise LardvaError(1, 'attention', 'not installed; run lardva init', None)
    elif cmd == 'update':
        replan = lambda: engine.plan_update(ctx, rec, rec_bytes, keep=args.keep)
    else:
        replan = lambda: engine.plan_uninstall(ctx, rec, rec_bytes)
    plan = replan()
    from_version = rec['lardva_version'] if rec else None
    code = engine.confirmation_code(ctx, rec_bytes) if rec_bytes else None
    trust = getattr(args, 'trust_record', None)
    if trust is not None and trust != code:
        raise LardvaError(2, 'usage', '--trust-record code does not match this project\'s current record; '
                          're-run without it to see the current code')
    if plan.conflicts:
        raise LardvaError(1, 'conflicts', f'{len(plan.conflicts)} conflict(s); nothing written', _result(ctx, plan, from_version, code))
    if not plan.empty:  # runtime blockers are reported before any write, dry run included (SDD §3.3)
        try:
            engine.check_runtime(ctx, *((f'{engine.BACKUP}/{i}', 'file') for i in range(len(plan.entries()))))
        except LardvaError as e:
            e.result = _result(ctx, plan, from_version, code)
            raise
    st = engine.load_state(ctx)
    confirmed = rec_bytes is not None and st.get('record') == engine.text_hash(rec_bytes)
    if plan.destructive and not confirmed and trust is None:
        raise LardvaError(1, 'confirmation_required',
                          f'ownership not confirmed on this machine; review the actions above, then re-run with --trust-record {code}',
                          _result(ctx, plan, from_version, code))
    result = _result(ctx, plan, from_version, code)
    attention = plan.attention
    if args.dry_run or plan.empty:
        result['summary'] = ('dry run; nothing written' if args.dry_run else 'nothing to do')
        if attention:
            raise LardvaError(1, 'attention', 'some files need attention', result)
        return result
    if cmd == 'init' and rec is None:
        set_record = engine.text_hash(engine.serialize_record(plan.new_record))
    elif cmd == 'uninstall':
        set_record = False
    elif confirmed or trust is not None:
        set_record = engine.text_hash(engine.serialize_record(plan.new_record))
    else:
        set_record = None
    try:
        engine.execute(ctx, plan, replan, set_record)
    except LardvaError as e:
        if isinstance(e.result, list):
            e.result = {**result, 'actions': _decisions_actions(e.result)}
        raise
    result['summary'] = f'{cmd} complete'
    if attention:
        raise LardvaError(1, 'attention', 'complete; some files need attention', result)
    return result


def run_recover(args, ctx):
    # SDD §6.2: a held lock is exit 4 before any journal check; probing never creates a lock file (AC-007f)
    lock = None if args.dry_run else engine.Lock(ctx, create=False)
    try:
        js = engine.journal_status(ctx)
        if js is not None and js[2] and lock is not None and lock.f is None:
            lock = engine.Lock(ctx)  # verified journal: take the real lock before writing
            js = engine.journal_status(ctx)
        if js is None:
            raise LardvaError(1, 'nothing_to_recover', 'nothing to recover', _empty_result(ctx))
        j, data, verified = js
        st = engine.load_state(ctx)
        if not verified:
            actions = []
            for e in j['entries']:
                cur = engine.read_file(ctx.root, e['path']) if engine.disk_check(ctx.root, e['path']) is None else None
                h = engine.raw_hash(cur) if cur is not None else None
                state = 'at before' if h == e['before'] else 'at after' if h == e['after'] else 'differs'
                actions.append({'path': e['path'], 'action': 'preserve', 'reason': f'{e["op"]}; {state}'})
            raise LardvaError(1, 'unverified_journal',
                              'journal not verified by this machine\'s state; nothing written. Inspect the listed files, '
                              f'restore any by hand if needed, then delete {engine.JOURNAL}',
                              {**_empty_result(ctx), 'actions': actions})
        try:
            decisions = engine.undo(ctx, j, st, dry=args.dry_run)
        except LardvaError as e:
            if isinstance(e.result, list):
                e.result = {**_empty_result(ctx), 'actions': _decisions_actions(e.result)}
            raise
        result = {**_empty_result(ctx), 'actions': _decisions_actions(decisions),
                  'summary': 'dry run; nothing written' if args.dry_run else 'recovery complete'}
        if any(d['action'] == 'preserve' for d in decisions):
            raise LardvaError(1, 'attention', 'recovery finished; preserved files need a manual step', result)
        return result
    finally:
        if lock:
            lock.release()


def _empty_result(ctx):
    return {'from_version': None, 'to_version': ctx.version, 'confirmation_code': None, 'actions': [], 'notes': []}


def load_record_after_journal(ctx, js, notes):
    """SDD §6.2 rule 3: a pending journal outranks record errors for status and doctor (exit 1, reported)."""
    try:
        return engine.load_record(ctx, mutating=False)
    except LardvaError as e:
        if js is None:
            raise
        notes.append(e.message)
        return None, None


def run_status(args, ctx):
    js = engine.journal_status(ctx)
    notes, attention = [], False
    rec, rec_bytes = load_record_after_journal(ctx, js, notes)
    if js is not None:
        attention = True
        notes.append('interrupted transaction; run lardva recover' if js[2] else
                     f'unverified journal; inspect files, then delete {engine.JOURNAL}')
    if rec is None:
        message = 'not installed; run lardva init' if js is None else 'pending transaction; see notes'
        raise LardvaError(1, 'attention', message,
                          {'installed_version': None, 'package_version': ctx.version, 'confirmed': False,
                           'transaction': None if js is None else 'interrupted' if js[2] else 'unverified',
                           'gitignore_line': not engine.gitignore_missing(ctx.root), 'files': [], 'notes': notes})
    files = []
    for p, e in sorted(rec['files'].items()):
        if p not in ctx.P:
            state = 'unknown'
        elif e['category'] != 'managed':
            state = 'kept'
        else:
            why = engine.disk_check(ctx.root, p)
            data = engine.read_file(ctx.root, p) if why is None else None
            state = 'missing' if why is None and data is None else \
                'clean' if data is not None and engine.text_hash(data) == e['sha256'] else 'modified'
        attention = attention or state in ('unknown', 'missing', 'modified')
        files.append({'path': p, 'category': e['category'], 'state': state})
    confirmed = engine.load_state(ctx).get('record') == engine.text_hash(rec_bytes)
    if not confirmed:
        notes.append(f'record not confirmed on this machine (code {engine.confirmation_code(ctx, rec_bytes)})')
    if engine.version_tuple(rec['lardva_version']) > engine.version_tuple(ctx.version):
        attention = True
        notes.append(f'record was written by lardva {rec["lardva_version"]}; upgrade lardva')
    line = not engine.gitignore_missing(ctx.root)
    if not line:
        notes.append(f'.gitignore does not contain {engine.IGNORE_RULE}; run lardva init to add it')
    for t in engine.tmp_leftovers(ctx):
        notes.append(f'leftover temp file {t}; delete it')
    result = {'installed_version': rec['lardva_version'], 'package_version': ctx.version, 'confirmed': confirmed,
              'transaction': None if js is None else 'interrupted' if js[2] else 'unverified',
              'gitignore_line': line, 'files': files, 'notes': notes,
              'summary': f'{len(files)} recorded paths'}
    if attention:
        raise LardvaError(1, 'attention', 'some files need attention', result)
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        args = _parser().parse_args(argv)
    except UsageError as e:
        args = argparse.Namespace(command=next((a for a in argv if not a.startswith('-')), None),
                                  json='--json' in argv, dry_run='--dry-run' in argv)
        return emit(args, 2, {'code': 'usage', 'message': str(e)}, None)
    ctx = None
    try:
        ctx = engine.Ctx(args.path)
        ctx.check_state_dir()
        if args.command == 'doctor':
            from lardva import doctor
            result = doctor.run(ctx)
        elif args.command == 'status':
            result = run_status(args, ctx)
        elif args.command == 'recover':
            result = run_recover(args, ctx)
        else:
            result = run_mutating(args, ctx)
        return emit(args, 0, None, result)
    except OSError as e:  # an unexpected I/O failure; a journal, if any, is left for lardva recover
        err = LardvaError(4 if args.command == 'recover' else 1, 'interrupted' if args.command == 'recover' else 'blocked',
                          f'I/O error: {e}; nothing further written' + ('; fix it and re-run lardva recover'
                                                                       if args.command == 'recover' else ''))
        return _emit_error(args, ctx, err)
    except LardvaError as e:
        return _emit_error(args, ctx, e)


def _emit_error(args, ctx, e):
    result = None
    if e.exit_code in (1, 4) and e.code != 'locked':
        result = e.result
        if result is None and ctx is not None:
            if args.command == 'doctor':
                result = {'checks': [{'id': 'io', 'status': 'error', 'detail': e.message}]}
            elif args.command == 'status':
                result = {'installed_version': None, 'package_version': ctx.version, 'confirmed': False,
                          'transaction': None, 'gitignore_line': False, 'files': [], 'notes': [e.message]}
            else:
                result = _empty_result(ctx)
    return emit(args, e.exit_code, {'code': e.code, 'message': e.message}, result)

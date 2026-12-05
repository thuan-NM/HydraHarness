"""Lardva engine: hashes, paths, record, local state, plans, lock, journal, apply and undo (SDD §2-§8)."""
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from importlib import resources
from pathlib import Path

from lardva import __version__

RECORD = '.agents/lardva.json'
PROFILE = '.agents/PROJECT.md'
RUNTIME = '.agent-runs/lardva'
JOURNAL = RUNTIME + '/journal.json'
LOCK = RUNTIME + '/lock'
BACKUP = RUNTIME + '/backup'
IGNORE_RULE = '/.agent-runs/'
CATEGORIES = ('managed', 'user-config', 'external')
HEX64 = re.compile(r'^[0-9a-f]{64}$')
VERSION_RE = re.compile(r'^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$')
COMPONENT = re.compile(r'^(?:[A-Za-z0-9_][A-Za-z0-9._-]*|\.[A-Za-z0-9][A-Za-z0-9._-]*)$')
RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
JUNCTION_TAG = 0xA0000003
TOO_LONG = 'path too long for this project location (Windows limit); use a shorter project path'


class LardvaError(Exception):
    """A command outcome with an exit code, an error code and an optional result."""

    def __init__(self, exit_code, code, message, result=None):
        super().__init__(message)
        self.exit_code, self.code, self.message, self.result = exit_code, code, message, result


class Changed(Exception):
    """A target no longer matches the plan; triggers in-process undo."""


# ---------- hashes and versions (SDD §2, ADR-0009) ----------

def raw_hash(data):
    return hashlib.sha256(data).hexdigest()


def text_hash(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def version_tuple(v):
    m = VERSION_RE.fullmatch(v) if isinstance(v, str) else None
    if not m:
        raise ValueError(f'invalid version {v!r}')
    return tuple(int(x) for x in m.groups())


# ---------- paths (SDD §3) ----------

def check_path(rel, root=None):
    if not isinstance(rel, str) or not rel:
        return False
    for c in rel.split('/'):
        if (not COMPONENT.fullmatch(c) or c.lower() == '.git' or c.endswith('.')
                or c.split('.')[0].upper() in RESERVED):
            return False
    if root is not None and os.name == 'nt' and len(str(root)) + 1 + len(rel) + 16 > 259:
        return False
    return True


def role(rel):
    if rel == PROFILE:
        return 'project-profile'
    if rel in ('AGENTS.md', 'CLAUDE.md'):
        return 'root-instructions'
    if rel == RECORD or rel == '.agents/context' or rel.startswith('.agents/context/'):
        return 'forbidden'
    for prefix, name in (('.agents/', 'core'), ('.claude/', 'adapter-claude'), ('.codex/', 'adapter-codex')):
        if rel.startswith(prefix):
            return name
    return 'forbidden'


def category_allowed(rel, category):
    r = role(rel)
    if r == 'forbidden':
        return False
    if r == 'project-profile':
        return category == 'user-config'
    return category in ('managed', 'external')


def ownership_role(rel):
    return role(rel) not in ('forbidden', 'project-profile')


def _abs(root, rel):
    return os.path.join(root, *rel.split('/'))


def is_link(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, 'st_reparse_tag', 0) == JUNCTION_TAG


def disk_check(root, rel, final='file'):
    """SDD §3.3. None when safe; otherwise the blocker reason."""
    if is_link(root):
        return 'project root is a link'
    cur = root
    parts = rel.split('/')
    for i, c in enumerate(parts):
        try:
            names = os.listdir(cur)
        except FileNotFoundError:
            return None
        except NotADirectoryError:
            return 'parent is not a directory'
        nxt = os.path.join(cur, c)
        if c not in names:
            return 'case alias of an existing name' if os.path.lexists(nxt) else None
        cur = nxt
        if is_link(cur):
            return 'link or junction'
        mode = os.lstat(cur).st_mode
        if i < len(parts) - 1:
            if not stat.S_ISDIR(mode):
                return 'parent is not a directory'
        elif final == 'file' and not stat.S_ISREG(mode):
            return 'not a regular file'
        elif final == 'dir' and not stat.S_ISDIR(mode):
            return 'not a directory'
    return None


def read_file(root, rel):
    try:
        with open(_abs(root, rel), 'rb') as f:
            return f.read()
    except FileNotFoundError:
        return None


# ---------- file primitives (SDD §8.4) ----------

def _fsync_dir(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _retry(fn, *args, guard=None):
    """Windows: retry a transient PermissionError, such as a sync client or scanner briefly holding a file.
    The operation either happens once or not at all. `guard` re-checks the target before every retry and
    raises Changed if it no longer matches, so a retry never acts on a file that changed meanwhile."""
    for delay in (0.05, 0.1, 0.2, 0.4, 0.5, 0.5, 0.5, 0.5):
        try:
            return fn(*args)
        except PermissionError:
            if os.name != 'nt':
                raise
            time.sleep(delay)
            if guard:
                guard()
    return fn(*args)


def target_guard(ctx, rel, expected):
    """A guard: rel must still pass §3.3 and have raw hash `expected` (None = absent)."""
    def check():
        why = disk_check(ctx.root, rel)
        cur = read_file(ctx.root, rel) if why is None else None
        if why or (raw_hash(cur) if cur is not None else None) != expected:
            raise Changed(f'{rel}: changed while retrying; left as is')
    return check


def _temp_beside(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.lardva-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        os.unlink(tmp)
        raise
    return tmp


def safe_publish(path, data):
    """Complete temp file, then a non-overwriting os.link. Raises FileExistsError if path exists."""
    tmp = _temp_beside(path, data)
    try:
        _retry(os.link, tmp, path)
    except FileExistsError:
        raise
    except OSError as e:
        raise OSError(e.errno, f'safe file creation needs hard-link support, which this filesystem refused ({e.strerror}); '
                      'no file was overwritten') from e
    finally:
        _retry(os.unlink, tmp)
    _fsync_dir(os.path.dirname(path))


def replace_file(path, data, guard=None):
    tmp = _temp_beside(path, data)
    try:
        _retry(os.replace, tmp, path, guard=guard)
    except BaseException:
        _retry(os.unlink, tmp)
        raise
    _fsync_dir(os.path.dirname(path))


atomic_write = replace_file


# ---------- payload and history ----------

def payload_root():
    try:
        p = Path(str(resources.files('lardva') / 'payload'))
        if p.is_dir():
            return p
    except (TypeError, ModuleNotFoundError):
        pass
    p = Path(__file__).resolve().parents[2] / 'payload'
    if p.is_dir():
        return p
    raise LardvaError(2, 'invalid_payload', 'bundled payload is not a directory; reinstall the tool')


def load_history():
    return json.loads(resources.files('lardva').joinpath('history.json').read_text(encoding='utf-8'))


def read_payload(pdir):
    pdir = Path(pdir)
    return {p.relative_to(pdir).as_posix(): p.read_bytes()
            for p in sorted(pdir.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}


def canonical(path):
    return os.path.normcase(os.path.realpath(path))


def default_state_dir():
    if os.environ.get('LARDVA_STATE_DIR'):
        return os.environ['LARDVA_STATE_DIR']
    if os.name == 'nt':
        return os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local'), 'lardva')
    return os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'lardva')


class Ctx:
    """Inputs of one command: project root, payload, history, state directory, package version."""

    def __init__(self, root, payload=None, history=None, state_dir=None, version=None):
        self.root = os.path.abspath(root)
        self.payload = payload if payload is not None else read_payload(payload_root())
        self.N = {p: text_hash(b) for p, b in self.payload.items()}
        hist = history if history is not None else load_history()
        self.K = {}
        for snap in hist['snapshots'].values():
            for p, h in snap.items():
                self.K.setdefault(p, set()).add(h)
        for p, h in self.N.items():
            self.K.setdefault(p, set()).add(h)
        self.P = set(self.K)
        self.version = version or __version__
        self.R = canonical(self.root)
        self.state_dir = state_dir or default_state_dir()

    def check_state_dir(self):
        """SDD §5 (CX-S4-004): the state directory must resolve outside the project."""
        s = canonical(self.state_dir)
        try:
            inside = s == self.R or os.path.commonpath([s, self.R]) == self.R
        except ValueError:
            inside = False
        if inside:
            raise LardvaError(2, 'usage', 'state directory is inside the project; set LARDVA_STATE_DIR elsewhere')


# ---------- record (SDD §4) ----------

def _invalid(msg):
    return LardvaError(2, 'invalid_record', f'{RECORD}: {msg}')


def parse_record(data, ctx, mutating):
    try:
        rec = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise _invalid('not valid JSON')
    if not isinstance(rec, dict):
        raise _invalid('not a JSON object')
    schema = rec.get('schema')
    if isinstance(schema, int) and not isinstance(schema, bool) and schema > 1:
        raise LardvaError(3, 'newer_schema', f'{RECORD}: schema {schema} is newer than supported; upgrade lardva')
    if set(rec) != {'schema', 'lardva_version', 'files'} or schema != 1 or isinstance(schema, bool):
        raise _invalid('field set or schema')
    if not isinstance(rec['lardva_version'], str) or not VERSION_RE.fullmatch(rec['lardva_version']):
        raise _invalid('lardva_version')
    if mutating and version_tuple(rec['lardva_version']) > version_tuple(ctx.version):
        raise LardvaError(3, 'downgrade', f'record was written by lardva {rec["lardva_version"]}; '
                          f'this is {ctx.version}; upgrade lardva')
    files = rec['files']
    if not isinstance(files, dict):
        raise _invalid('files')
    for p, e in files.items():
        if not check_path(p):
            raise _invalid(f'files: invalid path {p!r}')
        if not isinstance(e, dict) or e.get('category') not in CATEGORIES:
            raise _invalid(f'files.{p}.category')
        if not category_allowed(p, e['category']):
            raise _invalid(f'files.{p}: category {e["category"]} is not allowed for this path')
        keys = {'category', 'sha256'} if e['category'] == 'managed' else {'category'}
        if set(e) != keys or (e['category'] == 'managed' and not (isinstance(e['sha256'], str) and HEX64.fullmatch(e['sha256']))):
            raise _invalid(f'files.{p}: fields')
    return rec


def serialize_record(rec):
    return (json.dumps(rec, sort_keys=True, indent=2, ensure_ascii=True) + '\n').encode('ascii')


def load_record(ctx, mutating):
    """(record, bytes) or (None, None) when there is no record."""
    why = disk_check(ctx.root, RECORD)
    data = read_file(ctx.root, RECORD) if why is None else None
    if why is not None and os.path.lexists(_abs(ctx.root, RECORD)):
        raise _invalid(why)
    if data is None:
        return None, None
    return parse_record(data, ctx, mutating), data


# ---------- local state and confirmation (SDD §5) ----------

def state_path(ctx):
    return os.path.join(ctx.state_dir, 'projects', hashlib.sha256(ctx.R.encode('utf-8')).hexdigest() + '.json')


def load_state(ctx):
    try:
        with open(state_path(ctx), 'rb') as f:
            st = json.loads(f.read().decode('utf-8'))
        if isinstance(st, dict) and st.get('schema') == 1 and st.get('root') == ctx.R:
            return st
    except (OSError, ValueError):
        pass
    return {'schema': 1, 'root': ctx.R, 'record': None, 'txn': None}


def save_state(ctx, st):
    path = state_path(ctx)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write(path, json.dumps(st, sort_keys=True).encode('utf-8'))


def delete_state(ctx):
    try:
        os.unlink(state_path(ctx))
    except FileNotFoundError:
        pass


def confirmation_code(ctx, record_bytes):
    return hashlib.sha256((ctx.R + '\n' + text_hash(record_bytes)).encode('utf-8')).hexdigest()[:12]


# ---------- .gitignore (same rule as install.py) ----------

def gitignore_missing(root):
    p = os.path.join(root, '.gitignore')
    if os.path.lexists(p) and disk_check(root, '.gitignore') is not None:
        return True  # not a regular file: the line cannot be read, so treat it as missing
    existing = Path(p).read_text(encoding='utf-8', errors='surrogateescape') if os.path.exists(p) else ''
    return IGNORE_RULE not in existing.splitlines()


def append_gitignore(root):
    ignore = Path(root) / '.gitignore'
    existing = ignore.read_text(encoding='utf-8', errors='surrogateescape') if ignore.exists() else ''
    if IGNORE_RULE not in existing.splitlines():
        with ignore.open('a', encoding='utf-8') as f:
            f.write(('\n' if existing and not existing.endswith('\n') else '') + IGNORE_RULE + '\n')


# ---------- plans (SDD §7) ----------

class Plan:
    def __init__(self, command):
        self.command = command
        self.actions = []      # {path, action, reason}
        self.ops = []          # {path, op, before, after, data}
        self.record_op = None  # same shape; path RECORD
        self.new_record = None
        self.seed = False
        self.gitignore = False
        self.notes = []
        self.attention = False

    def act(self, path, action, reason, attention=False):
        self.actions.append({'path': path, 'action': action, 'reason': reason})
        self.attention = self.attention or attention

    @property
    def conflicts(self):
        return [a for a in self.actions if a['action'] == 'conflict']

    @property
    def destructive(self):
        return [o for o in self.ops if o['op'] in ('replace', 'delete')]

    @property
    def empty(self):
        return not self.ops and self.record_op is None and not self.seed and not self.gitignore

    def entries(self):
        return self.ops + ([self.record_op] if self.record_op else [])

    def key(self):
        strip = [{k: v for k, v in e.items() if k != 'data'} for e in self.entries()]
        return json.dumps([self.actions, strip, self.seed, self.gitignore], sort_keys=True)


def _op(path, op, before, after, data):
    return {'path': path, 'op': op, 'before': before, 'after': after, 'data': data}


def check_keep(ctx, keep):
    for k in keep:
        if not check_path(k) or k not in ctx.P or not ownership_role(k):
            raise LardvaError(2, 'usage', f'--keep {k}: not a path Lardva manages (PROJECT.md is always user-owned)')


def _record_entry_op(plan, current_bytes, new_rec):
    new_bytes = serialize_record(new_rec)
    plan.new_record = new_rec
    if current_bytes is None:
        plan.record_op = _op(RECORD, 'add', None, raw_hash(new_bytes), new_bytes)
    elif current_bytes != new_bytes:
        plan.record_op = _op(RECORD, 'replace', raw_hash(current_bytes), raw_hash(new_bytes), new_bytes)


def plan_init(ctx, adopt=False, keep=()):
    keep = set(keep)
    check_keep(ctx, keep)
    plan, files, root = Plan('init'), {}, ctx.root
    for p in sorted(ctx.P - {PROFILE}):
        in_payload = p in ctx.payload
        if p in keep:
            plan.act(p, 'keep', 'kept with --keep; Lardva never writes it')
            files[p] = {'category': 'external'}
            continue
        if not ownership_role(p):
            continue
        why = disk_check(root, p) or (None if check_path(p, root) else TOO_LONG)
        data = read_file(root, p) if why is None else None
        if not in_payload:  # history-only path: adopt with --adopt, otherwise ignore
            if why is None and data is not None and adopt and text_hash(data) in ctx.K[p]:
                plan.act(p, 'adopt', 'Lardva content from an earlier version')
                files[p] = {'category': 'managed', 'sha256': text_hash(data)}
            continue
        if why is not None:
            plan.act(p, 'conflict', why)
        elif data is None:
            plan.ops.append(_op(p, 'add', None, raw_hash(ctx.payload[p]), ctx.payload[p]))
            plan.act(p, 'add', 'new')
            files[p] = {'category': 'managed', 'sha256': ctx.N[p]}
        elif text_hash(data) in ctx.K[p]:
            if adopt:
                plan.act(p, 'adopt', 'Lardva content')
                files[p] = {'category': 'managed', 'sha256': text_hash(data)}
            else:
                plan.act(p, 'conflict', 'Lardva content; confirm with --adopt')
        else:
            plan.act(p, 'conflict', 'foreign content; use --keep or move the file')
    why = disk_check(root, PROFILE) or (None if check_path(PROFILE, root) else TOO_LONG)
    if why is not None:
        plan.act(PROFILE, 'conflict', why)
    elif read_file(root, PROFILE) is None:
        plan.seed = PROFILE in ctx.payload
        plan.act(PROFILE, 'add', 'seeded template; user-owned from now on')
    else:
        plan.act(PROFILE, 'keep', 'user-owned')
    files[PROFILE] = {'category': 'user-config'}
    why = disk_check(root, '.gitignore')
    if why is not None:
        plan.act('.gitignore', 'conflict', why)
    elif gitignore_missing(root):
        plan.gitignore = True
        plan.notes.append(f'append {IGNORE_RULE} to .gitignore')
    _record_entry_op(plan, None, {'schema': 1, 'lardva_version': ctx.version, 'files': files})
    return plan


def plan_init_existing(ctx):
    plan = Plan('init')
    why = disk_check(ctx.root, '.gitignore')
    if why is not None:
        plan.act('.gitignore', 'conflict', why)
    elif gitignore_missing(ctx.root):
        plan.gitignore = True
        plan.notes.append(f'append {IGNORE_RULE} to .gitignore')
    plan.notes.append('already installed; use lardva update')
    return plan


def plan_update(ctx, rec, rec_bytes, keep=()):
    keep = set(keep)
    check_keep(ctx, keep)
    plan, root, files, new = Plan('update'), ctx.root, rec['files'], {}
    for p in sorted(set(files) | (set(ctx.payload) - {PROFILE}) | keep):
        e = files.get(p)
        if p == PROFILE:
            new[p] = e
            continue
        if p in keep:
            plan.act(p, 'keep', 'kept with --keep; Lardva never writes it')
            new[p] = {'category': 'external'}
            continue
        if e is not None and p not in ctx.P:
            plan.act(p, 'keep', 'unknown to this version', attention=True)
            new[p] = e
            continue
        if e is not None and e['category'] != 'managed':
            new[p] = e
            continue
        n = ctx.N.get(p)
        why = disk_check(root, p) or (None if check_path(p, root) else TOO_LONG)
        data = read_file(root, p) if why is None else None
        if e is not None:
            b = e['sha256']
            if why is not None:
                plan.act(p, 'conflict', why)
                new[p] = e
            elif data is None:
                if n is not None:
                    plan.act(p, 'keep', 'missing; restore it from git, or --keep it', attention=True)
                    new[p] = e
            elif text_hash(data) != b:
                plan.act(p, 'conflict', 'modified')
                new[p] = e
            elif n is None:
                plan.ops.append(_op(p, 'delete', raw_hash(data), None, None))
                plan.act(p, 'delete', 'removed upstream')
            elif n == b:
                new[p] = e
            else:
                plan.ops.append(_op(p, 'replace', raw_hash(data), raw_hash(ctx.payload[p]), ctx.payload[p]))
                plan.act(p, 'replace', 'changed upstream')
                new[p] = {'category': 'managed', 'sha256': n}
        elif n is not None:
            if why is not None:
                plan.act(p, 'conflict', why)
            elif data is None:
                plan.ops.append(_op(p, 'add', None, raw_hash(ctx.payload[p]), ctx.payload[p]))
                plan.act(p, 'add', 'new upstream')
                new[p] = {'category': 'managed', 'sha256': n}
            else:
                plan.act(p, 'conflict', 'exists, not owned; delete it or use --keep')
    _record_entry_op(plan, rec_bytes, {'schema': 1, 'lardva_version': ctx.version, 'files': new})
    return plan


def plan_uninstall(ctx, rec, rec_bytes):
    plan, root = Plan('uninstall'), ctx.root
    for p, e in sorted(rec['files'].items()):
        if p not in ctx.P:
            plan.act(p, 'keep', 'unknown to this version; left in place', attention=True)
        elif e['category'] != 'managed':
            plan.act(p, 'keep', 'user-owned' if e['category'] == 'user-config' else 'kept (external)')
        else:
            why = disk_check(root, p)
            data = read_file(root, p) if why is None else None
            if why is not None:
                plan.act(p, 'keep', why, attention=True)
            elif data is None:
                continue
            elif text_hash(data) == e['sha256']:
                plan.ops.append(_op(p, 'delete', raw_hash(data), None, None))
                plan.act(p, 'delete', 'unmodified')
            else:
                plan.act(p, 'keep', 'modified', attention=True)
    plan.record_op = _op(RECORD, 'delete', raw_hash(rec_bytes), None, None)
    plan.notes.append(f'the {IGNORE_RULE} line in .gitignore is kept; remove it by hand if wanted')
    plan.notes.append('directories are never removed; empty directories may remain')
    return plan


# ---------- runtime directory, lock, journal (SDD §8) ----------

def check_runtime(ctx, *rels):
    for rel, kind in (('.agent-runs', 'dir'), (RUNTIME, 'dir'), (BACKUP, 'dir'), (LOCK, 'file'), (JOURNAL, 'file'), *rels):
        why = disk_check(ctx.root, rel, kind)
        if why is not None:
            raise LardvaError(1, 'blocked', f'{rel}: {why}; nothing written')


class Lock:
    def __init__(self, ctx, create=True):
        """create=False probes an existing lock file only and never creates one (report-only recover)."""
        check_runtime(ctx)
        if not create:
            if not os.path.exists(_abs(ctx.root, LOCK)):
                self.f = None  # no lock file: no other lardva holds the lock
                return
            self.f = open(_abs(ctx.root, LOCK), 'r+b')
        else:
            os.makedirs(_abs(ctx.root, RUNTIME), exist_ok=True)
            self.f = open(_abs(ctx.root, LOCK), 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            raise LardvaError(4, 'locked', 'another lardva process holds the project lock')

    def release(self):
        if self.f is None:
            return
        try:
            if os.name == 'nt':
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        self.f.close()


def validate_journal(data, ctx):
    """Structural rule 1 of SDD §8.5. Returns the journal or raises invalid_journal."""
    bad = LardvaError(2, 'invalid_journal', f'{JOURNAL} is unreadable; inspect it, restore files by hand if needed, then delete it')
    try:
        j = json.loads(data.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise bad
    if (not isinstance(j, dict) or set(j) != {'schema', 'command', 'entries'} or j['schema'] != 1
            or j['command'] not in ('init', 'update', 'uninstall') or not isinstance(j['entries'], list) or not j['entries']):
        raise bad
    seen = set()
    for i, e in enumerate(j['entries']):
        if not isinstance(e, dict) or set(e) != {'path', 'op', 'before', 'after'} or not isinstance(e['path'], str):
            raise bad
        b, a, op = e['before'], e['after'], e['op']
        ok_hash = lambda h: h is None or (isinstance(h, str) and HEX64.fullmatch(h))
        if not (ok_hash(b) and ok_hash(a)) or op not in ('add', 'replace', 'delete'):
            raise bad
        if (op == 'add') != (b is None) or (op == 'delete') != (a is None) or (op == 'replace' and (b is None or a is None)):
            raise bad
        if e['path'] in seen or ((e['path'] == RECORD) != (i == len(j['entries']) - 1)):
            raise bad
        seen.add(e['path'])
    return j


def journal_status(ctx):
    """None, or (journal, raw bytes, verified) for an existing journal. Raises invalid_journal."""
    why = disk_check(ctx.root, JOURNAL)
    if why is not None:
        if os.path.lexists(_abs(ctx.root, JOURNAL)) or 'link' in why:
            raise LardvaError(1, 'blocked', f'{JOURNAL}: {why}; inspect and remove it by hand; nothing written')
        return None
    data = read_file(ctx.root, JOURNAL)
    if data is None:
        return None
    j = validate_journal(data, ctx)
    txn = load_state(ctx).get('txn')
    verified = isinstance(txn, dict) and txn.get('journal') == raw_hash(data)
    return j, data, verified


def journal_block(ctx):
    """Mutating-command precedence rule 2-3 of SDD §6.2."""
    js = journal_status(ctx)
    if js is None:
        return
    if js[2]:
        raise LardvaError(4, 'interrupted', 'an interrupted transaction exists; run lardva recover')
    raise LardvaError(4, 'unverified_journal', f'{JOURNAL} was not created by this machine\'s lardva; '
                      'inspect the listed files, restore any by hand if needed, then delete the journal')


def _manual_step(e):
    if e['path'] == RECORD:
        return f'inspect {RECORD}; restore it from git or delete it by hand'
    if e['op'] == 'add':
        return 'delete it if unwanted (after an interrupted init: lardva init --adopt can own it; after update: delete it or --keep it)'
    return 'compare it with the package or git, then restore it by hand'


def undo(ctx, j, st, dry=False):
    """SDD §8.5. Returns per-entry decisions; writes only when not dry. Never deletes a project file."""
    entries, done = j['entries'], (st.get('txn') or {}).get('done', 0)
    try:
        data = read_file(ctx.root, RECORD) if disk_check(ctx.root, RECORD) is None else None
        cur_rec = parse_record(data, ctx, False) if data is not None else None
    except LardvaError:
        cur_rec = None
    backup_rec = None
    last = len(entries) - 1
    if entries[last]['before'] is not None:
        bdata = read_file(ctx.root, f'{BACKUP}/{last}') if disk_check(ctx.root, f'{BACKUP}/{last}') is None else None
        if bdata is not None and raw_hash(bdata) == entries[last]['before']:
            try:
                backup_rec = parse_record(bdata, ctx, False)
            except LardvaError:
                backup_rec = None
    protected = set()
    for r in (cur_rec, backup_rec):
        if r:
            protected |= {p for p, e in r['files'].items() if e['category'] != 'managed'}

    def invalid(i, e):
        p = e['path']
        if p != RECORD and (not check_path(p, ctx.root) or p not in ctx.P or not ownership_role(p)):
            return 'path is not a Lardva-managed path'
        if p in protected:
            return 'path is user-owned or kept'
        why = disk_check(ctx.root, p)
        if why:
            return why
        if e['before'] is not None:
            b = f'{BACKUP}/{i}'
            bdata = read_file(ctx.root, b) if disk_check(ctx.root, b) is None else None
            if bdata is None or raw_hash(bdata) != e['before']:
                return 'backup missing or does not match'
            if p == RECORD and backup_rec is None:
                return 'backup record is invalid'
        return None

    reasons = {i: invalid(i, e) for i, e in enumerate(entries)}
    decisions, failed = [], []
    for i in range(last, -1, -1):
        e = entries[i]
        p, cur = e['path'], None
        if reasons[i] is None:
            cur = read_file(ctx.root, p)
        h = raw_hash(cur) if cur is not None else None
        decision = {'path': p, 'op': e['op']}
        if reasons[i] is None and h == e['before']:
            decision.update(action='skip', reason='already at its previous state')
        elif reasons[i] is None and i < done and e['op'] == 'replace' and h == e['after']:
            decision.update(action='replace', reason='restored from backup')
            if not dry:
                try:
                    replace_file(_abs(ctx.root, p), read_file(ctx.root, f'{BACKUP}/{i}'),
                                 guard=target_guard(ctx, p, e['after']))
                except (OSError, Changed) as exc:
                    failed.append(p)
                    decision.update(action='preserve', reason=f'restore failed ({exc}); fix the cause and re-run lardva recover',
                                    expected=e['after'])
        elif reasons[i] is None and i < done and e['op'] == 'delete' and cur is None:
            decision.update(action='add', reason='restored from backup')
            if not dry:
                target = _abs(ctx.root, p)
                try:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    safe_publish(target, read_file(ctx.root, f'{BACKUP}/{i}'))
                except (OSError, Changed) as exc:
                    failed.append(p)
                    decision.update(action='preserve', reason=f'restore failed ({exc}); fix the cause and re-run lardva recover',
                                    expected=None)
        else:
            why = reasons[i] or ('added by the interrupted transaction' if e['op'] == 'add' and cur is not None
                                 else 'not provably restorable' if i >= done else 'changed after the transaction')
            decision.update(action='preserve', reason=f'{why}; {_manual_step(e)}',
                            expected=e['before'] if p == RECORD else e['after'])
        decisions.append(decision)
    if failed:  # keep the journal, backups and txn so that lardva recover can finish later (idempotent)
        raise LardvaError(4, 'interrupted', f'could not restore {", ".join(failed)}; fix the cause and re-run lardva recover',
                          decisions)
    if not dry:
        finish_journal(ctx, len(entries))
        st['txn'] = None
        save_state(ctx, st)
    return decisions


def finish_journal(ctx, count):
    try:
        _retry(os.unlink, _abs(ctx.root, JOURNAL))
    except FileNotFoundError:
        pass
    for i in range(count):  # after the journal is gone, a leftover backup is harmless (SDD §8.4)
        try:
            os.unlink(_abs(ctx.root, f'{BACKUP}/{i}'))
        except OSError:
            pass


def _apply_entry(ctx, e):
    p = e['path']
    why = disk_check(ctx.root, p)
    if why:
        raise Changed(f'{p}: {why}')
    cur = read_file(ctx.root, p)
    target = _abs(ctx.root, p)
    if e['op'] == 'add':
        if cur is not None:
            raise Changed(f'{p}: appeared during apply')
        os.makedirs(os.path.dirname(target), exist_ok=True)
        try:
            safe_publish(target, e['data'])
        except FileExistsError:
            raise Changed(f'{p}: appeared during apply')
    elif cur is None or raw_hash(cur) != e['before']:
        raise Changed(f'{p}: changed during apply')
    elif e['op'] == 'replace':
        replace_file(target, e['data'], guard=target_guard(ctx, p, e['before']))
    else:
        _retry(os.unlink, target, guard=target_guard(ctx, p, e['before']))


def execute(ctx, plan, replan, set_record):
    """SDD §8.4 steps 2-10. set_record: text hash to store as confirmed, None to leave, False to delete state."""
    lock = Lock(ctx)
    try:
        if journal_status(ctx) is not None:
            raise LardvaError(4, 'interrupted', 'a transaction journal appeared; run lardva recover')
        if replan().key() != plan.key():
            raise LardvaError(1, 'changed', 'project changed during planning; nothing written')
        if plan.command == 'init' and plan.record_op is None:  # existing install: .gitignore repair only
            if plan.gitignore:
                why = disk_check(ctx.root, '.gitignore')
                if why:
                    raise LardvaError(1, 'changed', f'.gitignore: {why}; nothing written')
                append_gitignore(ctx.root)
            return []
        entries = plan.entries()
        check_runtime(ctx, *((f'{BACKUP}/{i}', 'file') for i in range(len(entries))))
        for i, e in enumerate(entries):
            if e['before'] is not None:
                os.makedirs(_abs(ctx.root, BACKUP), exist_ok=True)
                data = read_file(ctx.root, e['path'])
                if data is None or raw_hash(data) != e['before']:
                    raise LardvaError(1, 'changed', f'{e["path"]}: changed during planning; nothing written')
                replace_file(_abs(ctx.root, f'{BACKUP}/{i}'), data)
                if raw_hash(read_file(ctx.root, f'{BACKUP}/{i}')) != e['before']:
                    raise LardvaError(1, 'changed', 'backup verification failed; nothing written')
        jbytes = (json.dumps({'schema': 1, 'command': plan.command,
                              'entries': [{k: e[k] for k in ('path', 'op', 'before', 'after')} for e in entries]},
                             sort_keys=True, indent=2) + '\n').encode('ascii')
        st = load_state(ctx)
        st['txn'] = {'journal': raw_hash(jbytes), 'done': 0}
        save_state(ctx, st)
        atomic_write(_abs(ctx.root, JOURNAL), jbytes)
        j = json.loads(jbytes)
        try:
            if plan.gitignore:
                why = disk_check(ctx.root, '.gitignore')  # SDD §3.3: re-check immediately before each mutation
                if why:
                    raise Changed(f'.gitignore: {why}')
                append_gitignore(ctx.root)
            if plan.seed:
                why = disk_check(ctx.root, PROFILE)
                if why:
                    raise Changed(f'{PROFILE}: {why}')
                target = _abs(ctx.root, PROFILE)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                try:
                    safe_publish(target, ctx.payload[PROFILE])
                except FileExistsError:
                    pass  # the user created it meanwhile; keep theirs
            for i, e in enumerate(entries):
                _apply_entry(ctx, e)
                st['txn']['done'] = i + 1
                try:
                    save_state(ctx, st)
                except OSError:
                    # use what local state actually holds (I7): the replace may have landed before the error
                    disk = load_state(ctx).get('txn') or {}
                    st['txn']['done'] = disk.get('done', i) if disk.get('journal') == st['txn']['journal'] else i
                    raise
        except (OSError, Changed) as exc:
            try:
                decisions = undo(ctx, j, st)
            except LardvaError as exc2:
                raise LardvaError(4, 'interrupted', f'{exc}; undo incomplete: {exc2.message}', exc2.result)
            except OSError as exc2:
                raise LardvaError(4, 'interrupted', f'{exc}; undo also failed ({exc2}); run lardva recover')
            raise LardvaError(1, 'changed', f'{exc}; changes undone', decisions)
        try:
            finish_journal(ctx, len(entries))
        except OSError as exc:
            raise LardvaError(4, 'interrupted', f'all changes applied, but the journal could not be removed ({exc}); '
                              'run lardva recover')
        try:
            if set_record is False:
                delete_state(ctx)
            else:
                st['txn'] = None
                if set_record is not None:
                    st['record'] = set_record
                save_state(ctx, st)
        except OSError as exc:
            raise LardvaError(1, 'attention', f'complete, but local confirmation was not saved ({exc}); '
                              'the next destructive command asks for --trust-record again')
        return []
    finally:
        lock.release()


def tmp_leftovers(ctx):
    dirs = {os.path.dirname(_abs(ctx.root, p)) for p in ctx.P}
    out = []
    for d in sorted(dirs):
        try:
            out += [os.path.relpath(os.path.join(d, n), ctx.root).replace(os.sep, '/')
                    for n in os.listdir(d) if n.startswith('.lardva-') and n.endswith('.tmp')]
        except OSError:
            pass
    return out

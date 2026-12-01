#!/usr/bin/env python3
"""Deterministic project-context fingerprints, freshness and handoff checks.

Python 3.11+, standard library only. Hashes files and compares recorded
fingerprints. Never calls an LLM provider, never edits application source and
never decides semantic content: agents write context artifacts, this utility
only verifies which recorded sources changed.

Exit codes: 0 ok/fresh, 1 stale or changed, 2 invalid input/manifest/unsafe
path, 3 incompatible repository (handoff from another repository).
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

VERSION = 1
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # Windows junction; Path.is_junction needs 3.12
MANIFEST = '.agents/context/manifest.json'
CONTEXT_DIR = '.agents/context'
OWNERS = ('generated', 'user')
MODES = ('greenfield', 'brownfield', 'hybrid', 'unknown')
VERIFY_STATUS = ('pass', 'fail', 'skipped', 'blocked', 'not_run')

# Dependency, cache, build and runtime directories never scanned by default.
EXCLUDED_DIRS = {
    '.git', '.hg', '.svn', '.agent-runs', 'node_modules', 'bower_components', 'vendor',
    '.venv', 'venv', '__pycache__', '.mypy_cache', '.pytest_cache', '.ruff_cache',
    '.tox', '.nox', '.gradle', '.next', '.nuxt', '.turbo', '.cache', '.parcel-cache',
    '.terraform', '.idea', '.vs', 'dist', 'build', 'target', 'coverage', 'htmlcov',
}
SECRET_NAMES = {
    'id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519', '.npmrc', '.pypirc', '.netrc',
    '.git-credentials', 'credentials', 'credentials.json', 'secrets.json',
}
SECRET_SUFFIXES = {'.pem', '.key', '.p12', '.pfx', '.jks', '.keystore', '.kdbx', '.age', '.gpg'}
BINARY_SUFFIXES = {
    '.pyc', '.pyo', '.class', '.o', '.obj', '.a', '.so', '.dll', '.dylib', '.exe', '.bin',
    '.jar', '.war', '.whl', '.egg', '.zip', '.tar', '.gz', '.tgz', '.bz2', '.xz', '.7z',
    '.rar', '.log', '.tmp', '.swp', '.db', '.sqlite', '.sqlite3',
}

# Standard artifacts and the discovery categories that seed their inputs.
ARTIFACTS = {
    '.agents/PROJECT.md': ('user', ('instructions', 'manifests')),
    '.agents/context/architecture.md': ('generated', ('specs', 'manifests', 'source_roots')),
    '.agents/context/codebase-map.md': ('generated', ('source_roots', 'manifests')),
    '.agents/context/conventions.md': ('generated', ('instructions', 'tooling')),
    '.agents/context/business-invariants.md': ('generated', ('specs',)),
    '.agents/context/verification.md': ('generated', ('manifests', 'lockfiles', 'ci', 'tooling')),
    '.agents/context/risk-map.md': ('generated', ('source_roots', 'specs')),
    '.agents/context/spec-index.md': ('generated', ('specs',)),
    '.agents/context/spec-drift.md': ('generated', ('specs', 'source_roots')),
}

DISCOVERY = {
    'manifests': {'package.json', 'pyproject.toml', 'setup.py', 'setup.cfg', 'Pipfile', 'go.mod',
                  'Cargo.toml', 'pom.xml', 'build.gradle', 'build.gradle.kts', 'settings.gradle',
                  'settings.gradle.kts', 'Gemfile', 'composer.json', 'mix.exs', 'pubspec.yaml',
                  'Package.swift', 'CMakeLists.txt', 'Makefile', 'Dockerfile', 'docker-compose.yml',
                  'docker-compose.yaml', 'compose.yml', 'compose.yaml', 'deno.json'},
    'lockfiles': {'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lock', 'poetry.lock',
                  'uv.lock', 'Pipfile.lock', 'go.sum', 'Cargo.lock', 'Gemfile.lock', 'composer.lock',
                  'gradle.lockfile', 'pubspec.lock', 'packages.lock.json', 'mix.lock'},
    'instructions': {'AGENTS.md', 'CLAUDE.md', 'GEMINI.md', '.cursorrules', 'CONTRIBUTING.md',
                     '.editorconfig', 'copilot-instructions.md'},
    'tooling': {'ruff.toml', '.ruff.toml', 'tox.ini', 'pytest.ini', '.flake8', 'mypy.ini',
                'noxfile.py', '.pre-commit-config.yaml', '.golangci.yml', '.golangci.yaml',
                'phpunit.xml', 'phpunit.xml.dist', '.prettierrc', '.eslintrc', '.eslintrc.json',
                '.eslintrc.js', '.eslintrc.cjs', '.eslintrc.yml', 'biome.json', 'turbo.json',
                'nx.json', 'lerna.json', 'babel.config.js'},
}
TOOLING_PREFIXES = ('eslint.config.', 'jest.config.', 'vitest.config.', 'tsconfig', 'webpack.config.',
                    'vite.config.', 'playwright.config.', 'cypress.config.', 'karma.conf.')
CI_FILES = {'.gitlab-ci.yml', 'azure-pipelines.yml', 'Jenkinsfile', 'bitbucket-pipelines.yml'}
CI_DIRS = ('.github/workflows/', '.circleci/', '.buildkite/')
SPEC_DIRS = {'docs', 'doc', 'spec', 'specs', 'adr', 'adrs', 'decisions', 'requirements', 'rfcs'}
SPEC_NAME = re.compile(r'(^|[-_.])(srs|sad|sdd|adr|prd|requirements?|architecture|design|epics?)'
                       r'([-_.]|\d|$)', re.I)
HARNESS = {'.agents', '.claude', '.codex', '.github', '.vscode', '.cursor', '.devcontainer'}
DOC_ONLY = {'readme', 'license', 'licence', 'changelog', 'notice', '.gitignore', '.gitattributes'}

SECRET_KEY = re.compile(r'^(password|passwd|secret|client[_-]?secret|api[_-]?key|access[_-]?token|'
                        r'auth[_-]?token|refresh[_-]?token|private[_-]?key)$', re.I)
SECRET_VALUE = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|'
                          r'\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}|'
                          r'\bsk-[A-Za-z0-9_-]{20,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|'
                          r'Bearer\s+[A-Za-z0-9._~+/=-]{20,}')


class Invalid(ValueError):
    """Invalid input, manifest or unsafe path (exit 2)."""


class Incompatible(ValueError):
    """Handoff belongs to a different repository (exit 3)."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def hash_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def excluded(rel):
    """Return why a repository-relative POSIX path is excluded by default, or None."""
    parts = PurePosixPath(rel).parts
    if any(p in EXCLUDED_DIRS for p in parts[:-1]) or (parts and parts[-1] in EXCLUDED_DIRS):
        return 'dependency, cache or runtime directory'
    if rel == CONTEXT_DIR or rel.startswith(CONTEXT_DIR + '/'):
        return 'context artifact directory'
    name = parts[-1] if parts else ''
    low = name.lower()
    if low.startswith('.env') or name in SECRET_NAMES or PurePosixPath(low).suffix in SECRET_SUFFIXES:
        return 'possible secret'
    if PurePosixPath(low).suffix in BINARY_SUFFIXES:
        return 'generated binary or runtime artifact'
    return None


def check_rel(name, allow_glob=False, allow_root=False):
    """Validate a repository-relative POSIX path or pattern."""
    if not isinstance(name, str) or not name or '\\' in name or '\x00' in name:
        raise Invalid(f'expected repository-relative POSIX path: {name!r}')
    if name == '.':
        if allow_root:
            return name
        raise Invalid('repository root is not allowed here')
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ':' in p.parts[0] or '..' in p.parts or '.' in p.parts or p.as_posix() != name:
        raise Invalid(f'unsafe or noncanonical path: {name}')
    return name


def unsafe_entry(path, root):
    """Return a reason if a filesystem entry is a link, junction or escapes root."""
    if path.is_symlink():
        return 'symlink not followed'
    try:
        if getattr(os.lstat(path), 'st_reparse_tag', 0) == IO_REPARSE_TAG_MOUNT_POINT:
            return 'junction not followed'
        if not path.resolve().is_relative_to(root):
            return 'path escapes repository root'
    except OSError as exc:
        return f'unresolvable path: {exc}'
    return None


def literal_base(pattern):
    if pattern == '.':
        return ''
    parts = []
    for part in pattern.split('/'):
        if '*' in part or '?' in part:
            break
        parts.append(part)
    return '/'.join(parts)


def pattern_regex(pattern):
    if pattern == '.':
        return re.compile(r'.*', re.S)
    out, parts = [], pattern.split('/')
    for i, part in enumerate(parts):
        last = i == len(parts) - 1
        if part == '**':
            out.append('.*' if last else '(?:[^/]+/)*')
            continue
        out.append(''.join('[^/]*' if c == '*' else '[^/]' if c == '?' else re.escape(c) for c in part))
        if not last:
            out.append('/')
    return re.compile(''.join(out), re.S)


def matches(rel, pattern, _cache={}):
    """True when rel is matched by pattern or lies under a matched directory."""
    rx = _cache.get(pattern) or _cache.setdefault(pattern, pattern_regex(pattern))
    parts = rel.split('/')
    return any(rx.fullmatch('/'.join(parts[:i])) for i in range(len(parts), 0, -1))


def blocks(rel, pattern):
    """True when a rejected entry matches pattern or could hide matching descendants."""
    base = literal_base(pattern)
    return matches(rel, pattern) or not base or rel == base or rel.startswith(base + '/')


def resolve_base(root, base):
    """Return filesystem path for a literal base, rejecting link traversal on the way."""
    target = root
    if base:
        for part in base.split('/'):
            target = target / part
            if not os.path.lexists(target):
                return None
            reason = unsafe_entry(target, root)
            if reason:
                raise Invalid(f'{base}: {reason}')
    return target


def collect(root, patterns):
    """Hash every non-excluded regular file matched by patterns.

    Returns (files, rejected): files maps rel path to SHA-256, rejected lists
    links and escapes found inside scanned directories (never followed).
    """
    files, rejected, seen = {}, {}, set()
    for pattern in sorted(set(patterns)):
        check_rel(pattern, allow_glob=True, allow_root=True)
        base = literal_base(pattern)
        if base == pattern and pattern != '.' and excluded(pattern):
            raise Invalid(f'{pattern}: explicitly requested path is excluded ({excluded(pattern)})')
        top = resolve_base(root, base)
        if top is None or base in seen:
            continue
        seen.add(base)
        if top.is_file():
            if not excluded(base):
                files[base] = hash_file(top)
            continue
        if not top.is_dir():
            rejected[base] = 'not a regular file or directory'
            continue
        for current, dirs, names in os.walk(top):
            cur = Path(current)
            keep = []
            for d in sorted(dirs):
                rel = (cur / d).relative_to(root).as_posix()
                if excluded(rel):
                    continue
                reason = unsafe_entry(cur / d, root)
                if reason:
                    rejected[rel] = reason
                else:
                    keep.append(d)
            dirs[:] = keep
            for n in names:
                path = cur / n
                rel = path.relative_to(root).as_posix()
                if excluded(rel):
                    continue
                reason = unsafe_entry(path, root) or (None if path.is_file() else 'not a regular file')
                if reason:
                    rejected[rel] = reason
                else:
                    files[rel] = hash_file(path)
    selected = {k: v for k, v in files.items() if any(matches(k, p) for p in patterns)}
    bad = {k: v for k, v in rejected.items() if any(blocks(k, p) for p in patterns)}
    return dict(sorted(selected.items())), [{'path': k, 'reason': v} for k, v in sorted(bad.items())]


def diff_sources(recorded, current):
    modified = sorted(k for k in recorded.keys() & current.keys() if recorded[k] != current[k])
    added = sorted(current.keys() - recorded.keys())
    deleted = sorted(recorded.keys() - current.keys())
    renamed = []
    for old in list(deleted):
        new = next((a for a in added if current[a] == recorded[old]), None)
        if new:
            renamed.append({'from': old, 'to': new})
            deleted.remove(old)
            added.remove(new)
    return {'modified': modified, 'added': added, 'deleted': deleted, 'renamed': renamed}


def has_changes(d):
    return any(d[k] for k in ('modified', 'added', 'deleted', 'renamed'))


# ---------------------------------------------------------------- git identity

def git(root, *args):
    env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'GIT_TERMINAL_PROMPT': '0'}
    try:
        r = subprocess.run(['git', '--no-optional-locks', '-c', 'core.quotepath=off', '-C', str(root), *args],
                           capture_output=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.decode('utf-8', 'surrogateescape') if r.returncode == 0 else None


def parse_status(raw):
    """Parse `git status --porcelain=v1 -z`; rename/copy entries carry an extra source path."""
    tokens, entries, i = raw.split('\x00'), [], 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if len(tok) < 4:
            continue
        code, path = tok[:2], tok[3:]
        entry = {'status': code, 'path': path}
        if 'R' in code or 'C' in code:
            entry['from'] = tokens[i] if i < len(tokens) else ''
            i += 1
        entries.append(entry)
    return entries


def repository(root):
    """Repository identity and worktree fingerprint. Git HEAD alone is not enough:
    dirty and untracked file contents are hashed too."""
    top = git(root, 'rev-parse', '--show-toplevel')
    if top is None:
        return {'vcs': None}
    top = Path(top.strip()).resolve()
    head = git(root, 'rev-parse', '--verify', '-q', 'HEAD')
    head = head.strip() if head else None
    roots = sorted((git(root, 'rev-list', '--max-parents=0', 'HEAD') or '').split()) if head else []
    branch = git(root, 'symbolic-ref', '-q', '--short', 'HEAD')
    staged = {}
    raw = git(root, 'diff', '--cached', '--raw', '-z', '--no-renames', '--full-index')
    if raw is None:
        raise Invalid('git diff --cached failed; index state unknown')
    toks = raw.split('\x00')
    for meta, path in zip(toks[0::2], toks[1::2]):
        if meta.startswith(':'):
            f = meta.split()
            staged[path] = f'{f[1]} {f[3]}'  # staged mode and blob id
    entries = []
    status = git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if status is None:
        raise Invalid('git status failed; worktree state unknown')
    for e in parse_status(status):
        reason = excluded(e['path'])
        if reason and reason != 'possible secret' and reason != 'context artifact directory':
            continue  # runtime/dependency noise, e.g. .agent-runs
        path = top / e['path']
        if reason == 'possible secret':
            e['sha256'], e['note'] = None, 'secret-like path; content not read'
        elif not os.path.lexists(path):
            e['sha256'] = None
        elif unsafe_entry(path, top) or not path.is_file():
            e['sha256'], e['note'] = None, 'not a regular in-repository file; content not read'
        else:
            e['sha256'] = hash_file(path)
        if e['path'] in staged:
            e['index'] = 'staged' if reason == 'possible secret' else staged[e['path']]
        entries.append(e)
    entries.sort(key=lambda x: (x['path'], x['status']))
    return {'vcs': 'git', 'root_commits': roots, 'head': head,
            'branch': branch.strip() if branch else None,
            'worktree': {'dirty': bool(entries), 'entries': entries,
                         'sha256': digest(canonical(entries))}}


def fingerprint(root, paths):
    files, rejected = collect(root, paths) if paths else ({}, [])
    mp = resolve_base(root, MANIFEST)  # rejects links in any component
    ctx_hash = hash_file(mp) if mp is not None and mp.is_file() else None
    body = {'version': VERSION, 'repository': repository(root), 'paths': sorted(set(paths)),
            'files': files, 'rejected': rejected, 'context_manifest': ctx_hash}
    return {**body, 'fingerprint_id': digest(canonical(body))}


# ---------------------------------------------------------------- discovery

def discover(root):
    """Name/path-based discovery only. Semantic interpretation belongs to context-sync."""
    files, rejected = collect(root, ['.'])
    cats = {k: [] for k in ('instructions', 'manifests', 'lockfiles', 'ci', 'tooling', 'specs')}
    roots, code = set(), []
    for rel in files:
        parts = rel.split('/')
        name = parts[-1]
        for cat, names in DISCOVERY.items():
            if name in names:
                cats[cat].append(rel)
        if name.endswith('.csproj') or name.endswith('.sln') or name.startswith('requirements') and name.endswith('.txt'):
            cats['manifests'].append(rel)
        if name.startswith(TOOLING_PREFIXES):
            cats['tooling'].append(rel)
        if name in CI_FILES or rel.startswith(CI_DIRS):
            cats['ci'].append(rel)
        if rel.startswith('.cursor/rules/'):
            cats['instructions'].append(rel)
        low = name.lower()
        pip = low.startswith('requirements') and low.endswith('.txt')  # dependency manifest, not a spec
        is_spec = not pip and low.endswith(('.md', '.rst', '.adoc', '.txt')) and (
            any(p.lower() in SPEC_DIRS for p in parts[:-1]) or SPEC_NAME.search(PurePosixPath(name).stem))
        if is_spec and not rel.startswith('.agents/'):
            cats['specs'].append(rel)
        harness = parts[0] in HARNESS or rel in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md')
        doc = PurePosixPath(name).stem.lower() in DOC_ONLY
        if not (harness or doc or is_spec or rel in cats['instructions']):
            code.append(rel)
            if len(parts) > 1 and parts[0] not in SPEC_DIRS:
                roots.add(parts[0])
    cats = {k: sorted(set(v)) for k, v in cats.items()}
    top_level_code = sorted(r for r in code if '/' not in r and r not in sum(cats.values(), []))
    cats['source_roots'] = sorted(roots) + top_level_code
    if not code:
        mode, rule = 'greenfield', 'no implementation files outside harness, instructions and documents'
    elif not cats['specs']:
        mode, rule = 'brownfield', 'implementation files present; no specification documents found'
    else:
        mode, rule = 'hybrid', 'implementation files and specification documents both present; confirm with user'
    return {'ok': True, 'files_scanned': len(files), 'categories': cats, 'rejected': rejected,
            'mode_signal': {'value': mode, 'basis': 'INFERRED', 'rule': rule}}


# ---------------------------------------------------------------- manifest

def manifest_path(root, name):
    """Manifest must be a repository-relative path reached without links."""
    check_rel(name)
    resolve_base(root, name)
    return root / name


def drop_manifest(files, root, mpath):
    """Remove the active manifest from sources, matching case-insensitively where the OS does."""
    own = os.path.normcase(mpath.relative_to(root).as_posix())
    for k in [k for k in files if os.path.normcase(k) == own]:
        del files[k]


def load_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise Invalid(f'missing file: {path}')
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise Invalid(f'invalid JSON in {path}: {exc}')


def validate_manifest(m):
    if not isinstance(m, dict) or set(m) != {'version', 'mode', 'artifacts'}:
        raise Invalid('manifest needs exactly: version, mode, artifacts')
    if m['version'] != VERSION or m['mode'] not in MODES:
        raise Invalid('unsupported manifest version or mode')
    if not isinstance(m['artifacts'], dict) or not m['artifacts']:
        raise Invalid('artifacts must be a non-empty object')
    for name, a in m['artifacts'].items():
        check_rel(name)
        if name == MANIFEST or excluded(name) not in (None, 'context artifact directory'):
            raise Invalid(f'{name}: artifact path not allowed')
        if not isinstance(a, dict) or set(a) != {'owner', 'inputs', 'fingerprint'}:
            raise Invalid(f'{name}: artifact needs exactly owner, inputs, fingerprint')
        if a['owner'] not in OWNERS:
            raise Invalid(f'{name}: owner must be generated or user')
        if not isinstance(a['inputs'], list):
            raise Invalid(f'{name}: inputs must be a list')
        for p in a['inputs']:
            check_rel(p, allow_glob=True, allow_root=True)
        fp = a['fingerprint']
        if fp is None:
            continue
        if not a['inputs']:
            raise Invalid(f'{name}: stamped artifact must declare inputs')
        if not isinstance(fp, dict) or set(fp) != {'artifact', 'sources'}:
            raise Invalid(f'{name}: fingerprint needs exactly artifact, sources')
        sha = re.compile(r'^[0-9a-f]{64}$')
        if not isinstance(fp['artifact'], str) or not sha.match(fp['artifact']):
            raise Invalid(f'{name}: invalid artifact hash')
        if not isinstance(fp['sources'], dict):
            raise Invalid(f'{name}: sources must be an object')
        for src, h in fp['sources'].items():
            check_rel(src)
            if not isinstance(h, str) or not sha.match(h):
                raise Invalid(f'{name}: invalid hash for {src}')
            if not any(matches(src, p) for p in a['inputs']):
                raise Invalid(f'{name}: recorded source {src} is outside declared inputs')
    return m


def artifact_file(root, name):
    p = resolve_base(root, name)
    if p is None or not p.is_file():
        return None
    return p


def init(root, out, mode):
    found = discover(root)
    cats = found['categories']
    artifacts = {}
    for name, (owner, keys) in ARTIFACTS.items():
        inputs = {x for k in keys for x in cats[k]}
        if 'specs' in keys:
            inputs |= SPEC_DIRS  # anchors: specs added later still mark spec artifacts stale
        if 'ci' in keys:
            inputs |= CI_FILES | {d.rstrip('/') for d in CI_DIRS}
        if name.endswith('codebase-map.md') or not inputs:
            inputs = {'.'}  # whole-repository coverage: no added file goes unnoticed
        artifacts[name] = {'owner': owner, 'inputs': sorted(inputs), 'fingerprint': None}
    m = {'version': VERSION, 'mode': mode or 'unknown', 'artifacts': artifacts}
    validate_manifest(m)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open('x', encoding='utf-8') as f:
            json.dump(m, f, indent=2, sort_keys=True)
            f.write('\n')
    except FileExistsError:
        raise Invalid(f'{out} exists; refusing to overwrite user or generated context')
    return {'ok': True, 'manifest': str(out), 'mode_signal': found['mode_signal'],
            'artifacts': sorted(artifacts), 'note': 'inputs are seeds; review them before stamping'}


def write_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, sort_keys=True)
            f.write('\n')
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise


def stamp(root, mpath, selected, confirm_unchanged=False, all_artifacts=False):
    m = validate_manifest(load_json(mpath))
    if bool(selected) == bool(all_artifacts):
        raise Invalid('name artifacts with --artifact, or pass --all to attest every artifact')
    names = selected or sorted(m['artifacts'])
    unknown = [n for n in names if n not in m['artifacts']]
    if unknown:
        raise Invalid(f'unknown artifacts: {unknown}')
    for name in names:
        a = m['artifacts'][name]
        if not a['inputs']:
            raise Invalid(f'{name}: declare inputs before stamping')
        f = artifact_file(root, name)
        if f is None:
            raise Invalid(f'{name}: artifact file missing; generate it before stamping')
        sources, rejected = collect(root, a['inputs'])
        drop_manifest(sources, root, mpath)
        if rejected:
            raise Invalid(f'{name}: inputs contain rejected entries {rejected}')
        fp, art = a['fingerprint'], hash_file(f)
        if fp and fp['sources'] != sources and fp['artifact'] == art and not confirm_unchanged:
            raise Invalid(f'{name}: sources changed but artifact is unchanged; refresh it, or pass '
                          '--confirm-unchanged after verifying the content is still correct')
        a['fingerprint'] = {'artifact': art, 'sources': sources}
    validate_manifest(m)
    write_atomic(mpath, m)
    return {'ok': True, 'stamped': names}


def check(root, mpath):
    m = validate_manifest(load_json(mpath))
    all_inputs = sorted({p for a in m['artifacts'].values() for p in a['inputs']})
    files, rejected = collect(root, all_inputs)
    drop_manifest(files, root, mpath)
    report = {}
    union = {k: set() for k in ('modified', 'added', 'deleted', 'renamed')}
    for name, a in sorted(m['artifacts'].items()):
        current = {k: v for k, v in files.items() if any(matches(k, p) for p in a['inputs'])}
        fp, reasons, changes = a['fingerprint'], [], None
        f = artifact_file(root, name)
        if fp is None:
            reasons.append('never_stamped')
        else:
            changes = diff_sources(fp['sources'], current)
            if has_changes(changes):
                reasons.append('sources_changed')
                for k, v in changes.items():
                    union[k].update((x['from'], x['to']) if k == 'renamed' else x for x in v)
            if f is None:
                reasons.append('artifact_missing')
            elif hash_file(f) != fp['artifact']:
                reasons.append('artifact_edited')
        if any(any(blocks(r['path'], p) for p in a['inputs']) for r in rejected):
            reasons.append('rejected_entries')
        if f is None and 'artifact_missing' not in reasons:
            reasons.append('artifact_missing')
        stale = [r for r in reasons if not (r == 'artifact_edited' and a['owner'] == 'user')]
        report[name] = {'status': 'stale' if stale else 'fresh', 'owner': a['owner'], 'reasons': reasons,
                        'changes': changes}
    changes = {k: sorted(v) for k, v in union.items()}
    changes['renamed'] = [{'from': f, 'to': t} for f, t in changes['renamed']]
    stale = sorted(n for n, r in report.items() if r['status'] == 'stale')
    unowned = sorted(f for f in changes['added'] + [r['to'] for r in changes['renamed']]
                     if not any(i != '.' and matches(f, i) for a in m['artifacts'].values() for i in a['inputs']))
    return {'ok': True, 'fresh': not stale, 'stale_artifacts': stale, 'changes': changes,
            'rejected': rejected, 'artifacts': report, 'unowned_additions': unowned,
            'full_sync_required': all(a['fingerprint'] is None for a in m['artifacts'].values())}


def affected(root, mpath, paths):
    m = validate_manifest(load_json(mpath))
    out, unmapped, skipped = {}, [], []
    for p in sorted(set(paths)):
        check_rel(p)
        if excluded(p):
            skipped.append({'path': p, 'reason': excluded(p)})
            continue
        hits = [n for n, a in m['artifacts'].items() if any(matches(p, i) for i in a['inputs'])]
        owners = [n for n, a in m['artifacts'].items() if any(i != '.' and matches(p, i) for i in a['inputs'])]
        for n in hits:
            out.setdefault(n, []).append(p)
        if not owners:
            unmapped.append(p)  # only whole-repository coverage matched: decide ownership
    return {'ok': True, 'affected': dict(sorted(out.items())), 'unmapped': unmapped, 'excluded': skipped}


# ---------------------------------------------------------------- handoff

def find_secrets(obj, where='$'):
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if SECRET_KEY.match(str(k)) and v not in (None, '', [], {}):
                hits.append(f'{where}.{k}')
            hits += find_secrets(v, f'{where}.{k}')
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits += find_secrets(v, f'{where}[{i}]')
    elif isinstance(obj, str) and SECRET_VALUE.search(obj):
        hits.append(where)
    return hits


def validate_handoff(h):
    if not isinstance(h, dict) or h.get('version') != VERSION:
        raise Invalid('handoff must be an object with version 1')
    for k in ('run_id', 'task', 'next_action'):
        if not isinstance(h.get(k), str) or not h[k].strip():
            raise Invalid(f'handoff field {k} must be a non-empty string')
    fp = h.get('fingerprint')
    if not isinstance(fp, dict) or not {'repository', 'paths', 'files', 'context_manifest', 'fingerprint_id'} <= set(fp):
        raise Invalid('handoff fingerprint must come from `context.py fingerprint`')
    if not (isinstance(fp['paths'], list) and isinstance(fp['repository'], dict) and isinstance(fp['files'], dict)
            and all(isinstance(v, str) for v in fp['files'].values())
            and (fp['context_manifest'] is None or isinstance(fp['context_manifest'], str))):
        raise Invalid('fingerprint fields have invalid types')
    for p in fp['paths']:
        check_rel(p, allow_glob=True, allow_root=True)
    body = {k: v for k, v in fp.items() if k != 'fingerprint_id'}
    if digest(canonical(body)) != fp['fingerprint_id']:
        raise Invalid('fingerprint_id does not match recorded fingerprint (edited or corrupted; checksum, not signature)')
    if not isinstance(h.get('verification', []), list):
        raise Invalid('verification must be a list')
    for item in h.get('verification', []):
        if not isinstance(item, dict) or item.get('status') not in VERIFY_STATUS:
            raise Invalid(f'verification status must be one of {VERIFY_STATUS}')
        if item.get('evidence_sha256') is not None:
            if not isinstance(item.get('evidence'), str) or not re.fullmatch(r'[0-9a-f]{64}', str(item['evidence_sha256'])):
                raise Invalid('evidence_sha256 needs a 64-hex hash and an evidence path')
            check_rel(item['evidence'])
    secrets = find_secrets(h)
    if secrets:
        raise Invalid(f'handoff appears to contain credentials at {secrets}; remove them')
    return h


def handoff_check(root, hpath):
    h = validate_handoff(load_json(hpath))
    old = h['fingerprint']
    new = fingerprint(root, old['paths'])
    ro, rn = old['repository'], new['repository']
    if ro.get('vcs') != rn.get('vcs') or (ro.get('root_commits') and ro.get('root_commits') != rn.get('root_commits')):
        raise Incompatible('handoff was recorded in a different repository')
    reasons = []
    if not ro.get('root_commits') or not rn.get('root_commits'):
        reasons.append('identity_unverified')  # no git or no commits: repository identity cannot be proven
    if ro.get('head') != rn.get('head'):
        reasons.append('head_changed')
    if (ro.get('worktree') or {}).get('sha256') != (rn.get('worktree') or {}).get('sha256'):
        reasons.append('worktree_changed')
    changes = diff_sources(old['files'], new['files'])
    if has_changes(changes):
        reasons.append('scoped_sources_changed')
    if old.get('context_manifest') != new['context_manifest']:
        reasons.append('context_changed')
    if new['rejected'] or old.get('rejected'):
        reasons.append('rejected_entries')  # links inside scope: coverage incomplete
    for item in h.get('verification', []):
        if item.get('evidence_sha256') is None:
            continue
        ev = resolve_base(root, item['evidence'])
        if ev is None or not ev.is_file():
            reasons.append('evidence_missing')
        elif hash_file(ev) != item['evidence_sha256']:
            reasons.append('evidence_changed')
    claims = [v for v in h.get('verification', []) if v.get('status') == 'pass']
    return {'ok': True, 'current': not reasons, 'reasons': reasons, 'changes': changes,
            'head': {'recorded': ro.get('head'), 'current': rn.get('head')},
            'revalidate': bool(reasons), 'recorded_pass_claims': len(claims),
            'note': 'Recorded results are claims; rerun gates whose inputs changed. Completion claims are not evidence.'}


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    cmds = {
        'discover': 'name-based repository discovery and INFERRED mode signal',
        'fingerprint': 'repository identity, worktree fingerprint and optional scoped file hashes',
        'init': 'create a seeded manifest; never overwrites',
        'validate': 'validate manifest structure and paths',
        'stamp': 'record verified source and artifact hashes after context is written',
        'check': 'report fresh/stale artifacts and modified/added/deleted/renamed sources',
        'affected': 'map changed paths to context artifacts through recorded inputs',
        'handoff-check': 'validate a session handoff and detect stale repository state',
    }
    for name, help_ in cmds.items():
        p = sp.add_parser(name, help=help_)
        p.add_argument('--root', type=Path, default=Path('.'))
        if name in ('init', 'validate', 'stamp', 'check', 'affected'):
            p.add_argument('--manifest', default=MANIFEST)
        if name == 'fingerprint':
            p.add_argument('--paths', nargs='*', default=[])
            p.add_argument('--out', type=Path)
        if name == 'init':
            p.add_argument('--mode', choices=MODES)
        if name == 'stamp':
            p.add_argument('--artifact', action='append', default=[])
            p.add_argument('--all', action='store_true', help='attest every artifact was regenerated from current sources')
            p.add_argument('--confirm-unchanged', action='store_true',
                           help='allow stamping artifacts whose content did not change although sources did')
        if name == 'affected':
            p.add_argument('--paths', nargs='+', required=True)
        if name == 'handoff-check':
            p.add_argument('--handoff', type=Path, required=True)
    a = ap.parse_args(argv)
    root = a.root.resolve()
    code = 0
    try:
        if not root.is_dir():
            raise Invalid(f'root is not a directory: {root}')
        if a.cmd == 'discover':
            result = discover(root)
        elif a.cmd == 'fingerprint':
            result = fingerprint(root, a.paths)
            if a.out:
                with a.out.open('x', encoding='utf-8') as f:
                    json.dump(result, f, indent=2, sort_keys=True)
                    f.write('\n')
        elif a.cmd == 'init':
            result = init(root, manifest_path(root, a.manifest), a.mode)
        elif a.cmd == 'validate':
            validate_manifest(load_json(manifest_path(root, a.manifest)))
            result = {'ok': True}
        elif a.cmd == 'stamp':
            result = stamp(root, manifest_path(root, a.manifest), a.artifact, a.confirm_unchanged, a.all)
        elif a.cmd == 'check':
            result = check(root, manifest_path(root, a.manifest))
            code = 0 if result['fresh'] else 1
        elif a.cmd == 'affected':
            result = affected(root, manifest_path(root, a.manifest), a.paths)
        else:
            result = handoff_check(root, a.handoff)
            code = 0 if result['current'] else 1
    except Incompatible as exc:
        result, code = {'ok': False, 'error': str(exc), 'incompatible': True}, 3
    except (Invalid, OSError, TypeError, AttributeError, KeyError, IndexError) as exc:
        result, code = {'ok': False, 'error': str(exc), 'full_sync_required': True}, 2
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())

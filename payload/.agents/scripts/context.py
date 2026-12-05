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
import contextlib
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
PROJECT = '.agents/PROJECT.md'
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

# Never scanned under any spelling: case-insensitive filesystems resolve '.GIT' to '.git'.
CI_EXCLUDED = {'.git', '.hg', '.svn', '.agent-runs'}

# Standard artifacts and the discovery categories that seed their inputs.
ARTIFACTS = {
    '.agents/PROJECT.md': ('user', ('instructions', 'manifests')),
    '.agents/context/architecture.md': ('generated', ('specs', 'manifests', 'source_roots')),
    '.agents/context/codebase-map.md': ('generated', ('source_roots', 'manifests')),
    '.agents/context/conventions.md': ('generated', ('instructions', 'tooling')),
    '.agents/context/business-invariants.md': ('generated', ('specs', 'source_roots')),
    '.agents/context/verification.md': ('generated', ('manifests', 'lockfiles', 'ci', 'tooling')),
    '.agents/context/risk-map.md': ('generated', ('source_roots', 'specs')),
    '.agents/context/spec-index.md': ('generated', ('specs',)),
    '.agents/context/spec-drift.md': ('generated', ('specs', 'source_roots')),
}

RELEVANT = {name: set(keys) - {'source_roots'} for name, (_, keys) in ARTIFACTS.items()}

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
                'nx.json', 'lerna.json', 'babel.config.js', 'CMakePresets.json', 'CMakeUserPresets.json',
                'meson.build', 'WORKSPACE', 'WORKSPACE.bazel', 'MODULE.bazel', 'BUILD.bazel', '.bazelrc',
                'justfile', 'Taskfile.yml', '.tool-versions', '.nvmrc', '.python-version'},
}
TOOLING_PREFIXES = ('eslint.config.', 'jest.config.', 'vitest.config.', 'tsconfig', 'webpack.config.',
                    'vite.config.', 'playwright.config.', 'cypress.config.', 'karma.conf.')
CI_FILES = {'.gitlab-ci.yml', 'azure-pipelines.yml', 'Jenkinsfile', 'bitbucket-pipelines.yml'}
CI_DIRS = ('.github/workflows/', '.github/actions/', '.circleci/', '.buildkite/')
SPEC_DIRS = {'docs', 'doc', 'spec', 'specs', 'adr', 'adrs', 'decisions', 'requirements', 'rfcs'}
SPEC_NAME = re.compile(r'(^|[-_.])(srs|sad|sdd|adr|prd|requirements?|architecture|design|epics?)'
                       r'([-_.]|\d|$)', re.I)
FORMAL_SPEC_DIRS = SPEC_DIRS - {'docs', 'doc'}  # generic docs need a spec-like name to count as formal
IMPL_EXT = {'.py', '.pyi', '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.go', '.rs', '.java', '.kt', '.kts',
            '.scala', '.cs', '.fs', '.vb', '.rb', '.php', '.swift', '.m', '.mm', '.c', '.h', '.cc', '.cpp',
            '.cxx', '.hpp', '.dart', '.ex', '.exs', '.erl', '.clj', '.lua', '.pl', '.r', '.jl', '.vue',
            '.svelte', '.sql', '.sh', '.ps1', '.groovy', '.hs', '.ml', '.zig', '.sol'}
TEST_HINT = re.compile(r'(^|/)(tests?|__tests__)/|(^|/)test_[^/]*$|[._-](test|spec)\.[^/]+$|_test\.[^/]+$')
# Artifacts whose owner code cannot be known at init depend on the whole repository.
WHOLE_REPO = {'.agents/context/architecture.md', '.agents/context/codebase-map.md',
              '.agents/context/business-invariants.md', '.agents/context/risk-map.md',
              '.agents/context/spec-drift.md'}
FINDING_STATUS = ('OPEN', 'FIXED', 'REFUTED', 'CONTESTED', 'UNVERIFIED')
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
    if any(p in EXCLUDED_DIRS or p.lower() in CI_EXCLUDED for p in parts):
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
            parent, target = target, target / part
            if not os.path.lexists(target):
                return None
            reason = unsafe_entry(target, root)
            if reason:
                raise Invalid(f'{base}: {reason}')
            if part not in os.listdir(parent):
                return None  # present only under another case spelling: treated as absent everywhere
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
        if '.' in patterns and pattern != '.':
            continue  # the whole-repository walk already covers this base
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
        def unreadable(err):
            rel = Path(err.filename).relative_to(root).as_posix() if err.filename else base
            rejected[rel] = f'unreadable directory: {err.strerror}'

        for current, dirs, names in os.walk(top, onerror=unreadable):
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

def classify(rel):
    """Name/path categories of one repository-relative file; no content is read."""
    parts = rel.split('/')
    name = parts[-1]
    low = name.lower()
    cats = {cat for cat, names in DISCOVERY.items() if name in names}
    pip = low.startswith('requirements') and low.endswith('.txt')  # dependency manifest, not a spec
    if name.endswith(('.csproj', '.sln')) or pip:
        cats.add('manifests')
    if name.startswith(TOOLING_PREFIXES):
        cats.add('tooling')
    if name in CI_FILES or rel.startswith(CI_DIRS):
        cats.add('ci')
    if rel.startswith('.cursor/rules/'):
        cats.add('instructions')
    dirs = [p.lower() for p in parts[:-1]]
    spec_name = bool(SPEC_NAME.search(PurePosixPath(name).stem))
    if (not pip and low.endswith(('.md', '.rst', '.adoc', '.txt')) and not rel.startswith('.agents/')
            and (spec_name or any(d in SPEC_DIRS for d in dirs))):
        cats.add('specs')
        if spec_name or any(d in FORMAL_SPEC_DIRS for d in dirs):
            cats.add('formal_specs')
    harness = parts[0] in HARNESS or rel in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md')
    if not harness and PurePosixPath(low).suffix in IMPL_EXT and not cats & {'manifests', 'tooling'}:
        cats.add('implementation')
        if TEST_HINT.search(rel):
            cats.add('tests')
    return cats


def discover(root):
    """Name/path-based discovery only. Semantic interpretation belongs to context-sync."""
    files, rejected = collect(root, ['.'])
    cats = {k: [] for k in ('instructions', 'manifests', 'lockfiles', 'ci', 'tooling', 'specs')}
    roots, code, impl, tests, formal = set(), [], [], [], []
    for rel in files:
        parts = rel.split('/')
        c = classify(rel)
        for k in cats:
            if k in c:
                cats[k].append(rel)
        if 'implementation' in c:
            impl.append(rel)
        if 'tests' in c:
            tests.append(rel)
        if 'formal_specs' in c:
            formal.append(rel)
        harness = parts[0] in HARNESS or rel in ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md')
        doc = PurePosixPath(parts[-1]).stem.lower() in DOC_ONLY
        if not (harness or doc or 'specs' in c or 'instructions' in c):
            code.append(rel)
            if len(parts) > 1 and parts[0] not in SPEC_DIRS:
                roots.add(parts[0])
    cats = {k: sorted(set(v)) for k, v in cats.items()}
    top_level_code = sorted(r for r in code if '/' not in r and r not in sum(cats.values(), []))
    cats['source_roots'] = sorted(roots) + top_level_code
    # Hybrid is never inferred from files: it is a decision about planned work.
    app = [f for f in impl if f not in set(tests)]
    if not impl:
        mode, confirm, alt = 'greenfield', False, []
        rule = 'no implementation source files (only specs, docs, configuration or manifests, if any)'
    elif not app:
        mode, confirm, alt = 'greenfield', True, ['brownfield']
        rule = 'only test files, no application source: confirm'
    elif formal:
        mode, confirm, alt = 'brownfield', True, ['hybrid']
        rule = ('implementation and formal specifications present; brownfield unless parts are being newly '
                'built or modernized against the specs (hybrid): confirm')
    elif not tests:
        mode, confirm, alt = 'brownfield', True, ['greenfield']
        rule = 'implementation without tests or formal specifications; may be a fresh scaffold: confirm'
    else:
        mode, confirm, alt = 'brownfield', False, []
        rule = 'implementation and tests present; no formal specifications found'
    return {'ok': True, 'files_scanned': len(files), 'categories': cats, 'rejected': rejected,
            'mode_signal': {'value': mode, 'basis': 'INFERRED', 'rule': rule, 'needs_confirmation': confirm,
                            'alternatives': alt,
                            'evidence': {'implementation_files': len(app), 'test_files': len(tests),
                                         'formal_specs': formal[:20]}}}


# ---------------------------------------------------------------- manifest

def manifest_path(root, name):
    """Manifest must be a repository-relative path reached without links."""
    check_rel(name)
    target = root
    for part in name.split('/'):
        parent, target = target, target / part
        if not os.path.lexists(target):
            break  # the rest is created fresh by init
        reason = unsafe_entry(target, root)
        if reason:
            raise Invalid(f'{name}: {reason}')
        if part not in os.listdir(parent):
            raise Invalid(f'{name}: {part} differs in spelling from the file system entry; use its exact name')
    return root / name


def outputs(artifacts, name=None):
    """Generated artifacts are outputs, never sources; user-owned ones (PROJECT.md policies) feed the others."""
    return [n for n, x in artifacts.items() if x['owner'] != 'user' or n == name]


def policy_files(artifacts):
    """User-owned artifacts inside the context directory: the scan never reads it, so they are added directly."""
    return {n for n, x in artifacts.items() if x['owner'] == 'user' and excluded(n)}


def add_policies(files, root, artifacts, patterns, skip=None):
    for n in sorted(policy_files(artifacts) - {skip}):
        f = artifact_file(root, n)
        if f is not None and any(matches(n, p) for p in patterns):
            files[n] = hash_file(f)


def drop_manifest(files, root, mpath, artifacts=()):
    """Remove the active manifest and the given artifact paths from sources,
    matching case-insensitively where the OS does."""
    own = {os.path.normcase(mpath.relative_to(root).as_posix())} | {os.path.normcase(a) for a in artifacts}
    for k in [k for k in files if os.path.normcase(k) in own]:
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
    user = {n for n, a in m['artifacts'].items() if isinstance(a, dict) and a.get('owner') == 'user'}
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
            if p != '.' and literal_base(p) == p and excluded(p) and p not in user:  # user-owned policy may be an input
                raise Invalid(f'{name}: input {p} is excluded ({excluded(p)})')
        fp = a['fingerprint']
        if fp is None:
            continue
        if not a['inputs']:
            raise Invalid(f'{name}: stamped artifact must declare inputs')
        if not isinstance(fp, dict) or not {'artifact', 'sources'} <= set(fp) <= {'artifact', 'sources', 'uncovered', 'inputs'}:
            raise Invalid(f'{name}: fingerprint needs artifact, sources and optionally uncovered, inputs')
        if 'inputs' in fp and (not isinstance(fp['inputs'], list) or any(not isinstance(x, str) for x in fp['inputs'])):
            raise Invalid(f'{name}: fingerprint inputs must be a list of patterns')
        unc = fp.get('uncovered', [])
        if not isinstance(unc, list) or any(not isinstance(x, str) for x in unc) or unc != sorted(set(unc)):
            raise Invalid(f'{name}: uncovered must be a sorted list of paths')
        for x in unc:
            check_rel(x)
        sha = re.compile(r'^[0-9a-f]{64}$')
        if not isinstance(fp['artifact'], str) or not sha.match(fp['artifact']):
            raise Invalid(f'{name}: invalid artifact hash')
        if not isinstance(fp['sources'], dict):
            raise Invalid(f'{name}: sources must be an object')
        for src, h in fp['sources'].items():
            check_rel(src)
            if not isinstance(h, str) or not sha.match(h):
                raise Invalid(f'{name}: invalid hash for {src}')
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
        if name in WHOLE_REPO or not inputs:
            inputs = {'.'}  # owner code unknown at init: conservative whole-repository dependency
        elif owner == 'generated':
            inputs.add(PROJECT)  # user-owned policy (commands, requirement paths, protected paths) feeds context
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


def select(m, selected, all_artifacts):
    if bool(selected) == bool(all_artifacts):
        raise Invalid('name artifacts with --artifact, or pass --all for every artifact')
    names = sorted(set(selected)) if selected else sorted(m['artifacts'])
    unknown = [n for n in names if n not in m['artifacts']]
    if unknown:
        raise Invalid(f'unknown artifacts: {unknown}')
    return names


def uncovered(name, inputs, all_files):
    """Relevant files (by name category) that a standard artifact's inputs do not cover."""
    cats = RELEVANT.get(name)
    if not cats or '.' in inputs:
        return []
    return sorted(f for f in all_files if classify(f) & cats and not any(matches(f, p) for p in inputs))


def repo_files(root, mpath):
    files, _ = collect(root, ['.'])
    drop_manifest(files, root, mpath)
    return files


def observe(root, mpath, name, a, all_files, artifacts):
    if not a['inputs']:
        raise Invalid(f'{name}: declare inputs first')
    sources, rejected = collect(root, [p for p in a['inputs'] if p not in policy_files(artifacts)])
    add_policies(sources, root, artifacts, a['inputs'], skip=name)
    drop_manifest(sources, root, mpath, outputs(artifacts, name))
    if rejected:
        raise Invalid(f'{name}: inputs contain rejected entries {rejected}')
    return {'sources': sources, 'uncovered': uncovered(name, a['inputs'], all_files)}


def capture(root, mpath, selected, all_artifacts, out):
    """Record the sources an agent is about to read, before it generates context."""
    m = validate_manifest(load_json(mpath))
    names = select(m, selected, all_artifacts)
    all_files = repo_files(root, mpath)
    arts = {}
    since = {}
    for n in names:
        a = m['artifacts'][n]
        f = artifact_file(root, n)
        arts[n] = {'inputs': sorted(a['inputs']), 'artifact': hash_file(f) if f else None,
                   **observe(root, mpath, n, a, all_files, m['artifacts'])}
        fp = a['fingerprint']
        since[n] = diff_sources(fp['sources'], arts[n]['sources']) if fp else 'never_stamped: read all inputs'
    body = {'version': VERSION, 'artifacts': arts}
    result = {**body, 'capture_id': digest(canonical(body))}
    with out.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write('\n')
    return {'ok': True, 'capture': str(out), 'capture_id': result['capture_id'], 'artifacts': names,
            'changes_since_stamp': since}


def load_capture(path):
    c = load_json(path)
    if not isinstance(c, dict) or set(c) != {'version', 'artifacts', 'capture_id'} or c['version'] != VERSION:
        raise Invalid('capture must come from `context.py capture`')
    if digest(canonical({'version': c['version'], 'artifacts': c['artifacts']})) != c['capture_id']:
        raise Invalid('capture_id mismatch (edited or corrupted; checksum, not signature)')
    if not isinstance(c['artifacts'], dict) or any(
            not isinstance(v, dict) or set(v) != {'inputs', 'artifact', 'sources', 'uncovered'} for v in c['artifacts'].values()):
        raise Invalid('invalid capture artifacts')
    return c


@contextlib.contextmanager
def manifest_lock(mpath):
    """Exclusive lock file next to the manifest; never broken automatically."""
    lock = mpath.with_name('.' + mpath.name + '.lock.tmp')
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Invalid(f'manifest is locked by another session: {lock}; delete it only if no stamp is running')
    os.close(fd)
    try:
        yield
    finally:
        os.unlink(lock)


def stamp(root, mpath, selected, confirm_unchanged=False, all_artifacts=False, capture_path=None,
          accept_uncovered=False):
    if capture_path is None:
        raise Invalid('stamp needs --capture from `context.py capture` taken before generation')
    cap = load_capture(capture_path)
    with manifest_lock(mpath):
        raw = mpath.read_bytes()
        m = validate_manifest(load_json(mpath))  # reloaded under the lock: no lost updates
        names = select(m, selected, all_artifacts)
        all_files = repo_files(root, mpath)
        for name in names:
            a = m['artifacts'][name]
            c = cap['artifacts'].get(name)
            if c is None:
                raise Invalid(f'{name}: not in capture; capture it before generating')
            if sorted(a['inputs']) != c['inputs']:
                raise Invalid(f'{name}: inputs changed since capture; capture again, then regenerate')
            f = artifact_file(root, name)
            if f is None:
                raise Invalid(f'{name}: artifact file missing; generate it before stamping')
            now = observe(root, mpath, name, a, all_files, m['artifacts'])
            if now != {'sources': c['sources'], 'uncovered': c['uncovered']}:
                changed = diff_sources(c['sources'], now['sources'])
                raise Invalid(f'{name}: sources changed after capture (during generation) {changed}; '
                              'capture again and regenerate')
            fp, art = a['fingerprint'], hash_file(f)
            moved = not fp or fp['sources'] != now['sources'] or fp.get('uncovered', []) != now['uncovered']
            noop = fp and not moved and art == fp['artifact']
            # User-owned artifacts are attested by their owner, not regenerated.
            untouched = art == c['artifact'] or (moved and fp and art == fp['artifact'])
            # User-owned content is attested by its owner: first stamp, or bytes the owner changed since the last stamp.
            attested_by_owner = a['owner'] == 'user' and (not fp or art != fp['artifact'])
            if untouched and not noop and not attested_by_owner and not confirm_unchanged:
                raise Invalid(f'{name}: artifact was not regenerated after capture (its sources or bytes differ '
                              'from the last stamp); capture before generating, or pass --confirm-unchanged '
                              'after verifying the content is still correct')
            narrowed = name in WHOLE_REPO and '.' not in a['inputs'] and (
                not fp or 'uncovered' not in fp or fp.get('inputs') != sorted(a['inputs'])
                or any(not any(matches(x, q) for q in a['inputs']) for x in fp['sources']))
            if narrowed and not accept_uncovered:
                raise Invalid(f'{name}: inputs are narrower than the whole repository, so owner code or tests outside '
                              'them are not tracked; verify the narrowed inputs, then pass --accept-uncovered')
            newly = sorted(set(now['uncovered']) - set(fp.get('uncovered', []) if fp else []))
            if newly and not accept_uncovered:
                raise Invalid(f'{name}: inputs do not cover relevant files {newly}; add them to inputs, or pass '
                              '--accept-uncovered to record a deliberate exclusion (their later edits are not tracked)')
            a['fingerprint'] = {'artifact': art, 'inputs': sorted(a['inputs']), **now}
        validate_manifest(m)
        if mpath.read_bytes() != raw:  # an unlocked direct edit landed meanwhile: do not overwrite it
            raise Invalid('manifest changed during stamp by an unlocked edit; review it and stamp again')
        write_atomic(mpath, m)
    return {'ok': True, 'stamped': names, 'capture_id': cap['capture_id']}


def check(root, mpath, partial=False):
    m = validate_manifest(load_json(mpath))
    missing = [] if partial else sorted(set(ARTIFACTS) - set(m['artifacts']))
    all_inputs = sorted({p for a in m['artifacts'].values() for p in a['inputs']} | {'.'})
    files, rejected = collect(root, [p for p in all_inputs if p not in policy_files(m['artifacts'])])
    add_policies(files, root, m['artifacts'], all_inputs)
    drop_manifest(files, root, mpath, outputs(m['artifacts']))
    report = {}
    union = {k: set() for k in ('modified', 'added', 'deleted', 'renamed')}
    for name, a in sorted(m['artifacts'].items()):
        current = {k: v for k, v in files.items() if any(matches(k, p) for p in a['inputs'])
                   and os.path.normcase(k) != os.path.normcase(name)}  # never its own source
        fp, reasons, changes, new_unc = a['fingerprint'], [], None, []
        f = artifact_file(root, name)
        if fp is None:
            reasons.append('never_stamped')
        else:
            changes = diff_sources(fp['sources'], current)
            if fp.get('inputs', sorted(a['inputs'])) != sorted(a['inputs']) or any(
                    not any(matches(src, q) for q in a['inputs']) for src in fp['sources']):
                reasons.append('inputs_changed')  # inputs edited after the last stamp
            if has_changes(changes):
                reasons.append('sources_changed')
                for k, v in changes.items():
                    union[k].update((x['from'], x['to']) if k == 'renamed' else x for x in v)
            scanned = {k: v for k, v in files.items() if k not in policy_files(m['artifacts'])}  # as capture sees it
            new_unc = sorted(set(uncovered(name, a['inputs'], scanned)) - set(fp.get('uncovered', [])))
            if new_unc:
                reasons.append('new_relevant_sources')
            if name in WHOLE_REPO and '.' not in a['inputs'] and ('uncovered' not in fp or 'inputs' not in fp):
                reasons.append('dependencies_unreviewed')  # stamped before owner code/tests were required
            if f is None:
                reasons.append('artifact_missing')
            elif hash_file(f) != fp['artifact']:
                reasons.append('artifact_edited')
        if any(any(blocks(r['path'], p) for p in a['inputs']) for r in rejected):
            reasons.append('rejected_entries')
        if f is None and 'artifact_missing' not in reasons:
            reasons.append('artifact_missing')
        stale = [r for r in reasons if not (r == 'artifact_edited' and a['owner'] == 'user')]
        source_stale = [r for r in reasons if r not in ('artifact_edited', 'artifact_missing')]
        report[name] = {'status': 'stale' if stale else 'fresh', 'sources_fresh': not source_stale,
                        'owner': a['owner'], 'reasons': reasons,
                        'changes': changes, 'new_relevant_sources': new_unc}
    changes = {k: sorted(v) for k, v in union.items()}
    changes['renamed'] = [{'from': f, 'to': t} for f, t in changes['renamed']]
    stale = sorted(n for n, r in report.items() if r['status'] == 'stale')
    unowned = sorted(f for f in changes['added'] + [r['to'] for r in changes['renamed']]
                     if not any(i != '.' and matches(f, i) for a in m['artifacts'].values() for i in a['inputs']))
    return {'ok': True, 'fresh': not stale and not missing, 'stale_artifacts': stale, 'changes': changes,
            'structure_valid': True, 'complete': not missing, 'missing_artifacts': missing,
            'sources_fresh': all(r['sources_fresh'] for r in report.values()), 'semantics': 'not_checked',
            'rejected': rejected, 'artifacts': report, 'unowned_additions': unowned,
            'full_sync_required': bool(missing) or all(a['fingerprint'] is None for a in m['artifacts'].values()),
            'note': 'fresh means complete and source fingerprints match; artifact content is not verified'}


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


def validate_fingerprint(fp, label):
    keys = {'repository', 'paths', 'files', 'rejected', 'context_manifest', 'fingerprint_id'}
    if not isinstance(fp, dict) or not keys <= set(fp):
        raise Invalid(f'{label} must come from `context.py fingerprint`')
    if not (isinstance(fp['paths'], list) and isinstance(fp['repository'], dict) and isinstance(fp['files'], dict)
            and isinstance(fp['rejected'], list) and all(isinstance(v, str) for v in fp['files'].values())
            and (fp['context_manifest'] is None or isinstance(fp['context_manifest'], str))):
        raise Invalid(f'{label} fields have invalid types')
    for p in fp['paths']:
        check_rel(p, allow_glob=True, allow_root=True)
    body = {k: v for k, v in fp.items() if k != 'fingerprint_id'}
    if digest(canonical(body)) != fp['fingerprint_id']:
        raise Invalid(f'{label} fingerprint_id mismatch (edited or corrupted; checksum, not signature)')


def str_list(value, label, required=True):
    if value is None and not required:
        return
    if not isinstance(value, list) or any(not isinstance(x, str) or not x.strip() for x in value):
        raise Invalid(f'handoff {label} must be a list of non-empty strings')


def uncovered_scope(scope, paths):
    """Scope entries not provably covered: a literal must lie under a literal or equal path; a glob must be
    repeated exactly."""
    if '.' in paths:
        return []
    return [x for x in scope if not any(
        x == q or (literal_base(x) == x and literal_base(q) == q and matches(x, q)) for q in paths)]


def validate_handoff(h, path=None):
    """Structural contract for execution state. Handoffs carry state, not authority."""
    if not isinstance(h, dict) or h.get('version') != VERSION:
        raise Invalid('handoff must be an object with version 1')
    for k in ('run_id', 'task', 'next_action'):
        if not isinstance(h.get(k), str) or not h[k].strip():
            raise Invalid(f'handoff field {k} must be a non-empty string')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', h['run_id']):
        raise Invalid('run_id may contain only letters, digits, dot, underscore and hyphen')
    if path is not None and path.parent.parent.name == '.agent-runs' and path.parent.name != h['run_id']:
        raise Invalid(f'run_id {h["run_id"]} does not match run directory {path.parent.name}')
    validate_fingerprint(h.get('fingerprint'), 'handoff fingerprint')
    scope = h.get('scope')
    if not isinstance(scope, dict):
        raise Invalid('handoff scope must be an object with approved_paths and non_goals')
    str_list(scope.get('approved_paths'), 'scope.approved_paths')
    if not scope['approved_paths']:
        raise Invalid('handoff scope.approved_paths must not be empty')
    for p in scope['approved_paths']:
        check_rel(p, allow_glob=True, allow_root=True)
        parts = literal_base(p).split('/')
        prefixes = ['/'.join(parts[:i + 1]) for i in range(len(parts))]
        why = next(filter(None, (excluded(q.lower() if os.path.normcase('A') == 'a' else q) for q in prefixes)), None)
        if why:
            raise Invalid(f'scope entry {p} is excluded ({why}) and not fingerprinted; remove it from approved_paths')
    fp_paths = h['fingerprint']['paths']
    gaps = uncovered_scope(scope['approved_paths'], fp_paths)
    if gaps:
        raise Invalid(f'handoff fingerprint does not cover approved scope {gaps}; fingerprint with those --paths')
    str_list(scope.get('non_goals'), 'scope.non_goals')
    str_list(h.get('requirements'), 'requirements')
    tasks = h.get('tasks')
    if not isinstance(tasks, dict) or set(tasks) != {'completed', 'pending', 'blocked'}:
        raise Invalid('handoff tasks needs exactly completed, pending, blocked')
    seen = []
    for k in ('completed', 'pending', 'blocked'):
        str_list(tasks[k], f'tasks.{k}')
        seen += tasks[k]
    if len(seen) != len(set(seen)):
        raise Invalid('a task appears in more than one of completed, pending, blocked')
    findings = h.get('findings')
    if not isinstance(findings, list) or any(
            not isinstance(f, dict) or not isinstance(f.get('id'), str) or not f['id'].strip()
            or f.get('status') not in FINDING_STATUS for f in findings):
        raise Invalid(f'handoff findings must be objects with id and status in {FINDING_STATUS}')
    budget = h.get('budget')
    if not isinstance(budget, dict) or not budget or any(isinstance(v, (dict, list)) for v in budget.values()):
        raise Invalid('handoff budget must be an object of scalar or null limits (unknown stays null)')
    str_list(h.get('assumptions'), 'assumptions', required=False)
    str_list(h.get('decisions_pending'), 'decisions_pending', required=False)
    verification = h.get('verification')
    if not isinstance(verification, list):
        raise Invalid('handoff verification must be a list')
    for item in verification:
        if not isinstance(item, dict) or item.get('status') not in VERIFY_STATUS:
            raise Invalid(f'verification status must be one of {VERIFY_STATUS}')
        if not isinstance(item.get('command'), str) or not item['command'].strip():
            raise Invalid('verification command must be a non-empty string')
        if item.get('exit_code') is not None and type(item['exit_code']) is not int:
            raise Invalid('verification exit_code must be an integer or null')
        if item['status'] == 'pass' and item.get('exit_code') != 0:
            raise Invalid('a pass result needs exit_code 0')
        if item['status'] == 'fail' and item.get('exit_code') == 0:
            raise Invalid('a fail result cannot have exit_code 0')
        if item.get('evidence') is not None:
            if not isinstance(item['evidence'], str):
                raise Invalid('verification evidence must be a path or null')
            check_rel(item['evidence'])
        sha = item.get('evidence_sha256')
        if sha is not None and not (isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{64}', sha)):
            raise Invalid('evidence_sha256 must be a 64-hex hash or null')
        if item.get('gate_fingerprint') is not None:
            validate_fingerprint(item['gate_fingerprint'], 'gate_fingerprint')
    secrets = find_secrets(h)
    if secrets:
        raise Invalid(f'handoff appears to contain credentials at {secrets}; remove them')
    return h


def claim(root, item, scope):
    """Is a recorded pass still backed by unchanged evidence and unchanged gate inputs?"""
    missing = [k for k in ('evidence', 'evidence_sha256', 'gate_fingerprint') if item.get(k) is None]
    if missing:
        return 'unsupported', f'missing {missing}'
    ev = resolve_base(root, item['evidence'])
    if ev is None or not ev.is_file():
        return 'unsupported', 'evidence log missing'
    if hash_file(ev) != item['evidence_sha256']:
        return 'unsupported', 'evidence log changed'
    gate = item['gate_fingerprint']
    if not gate['paths']:
        return 'unsupported', 'gate_fingerprint has no --paths, so gate inputs are unknown'
    if gate['rejected']:
        return 'unsupported', f'gate_fingerprint recorded rejected entries {gate["rejected"]}; coverage was incomplete'
    gaps = uncovered_scope(scope, gate['paths'])
    if gaps:
        return 'unsupported', f'gate_fingerprint does not cover approved scope {gaps}'
    now = fingerprint(root, gate['paths'])
    if gate['repository'].get('head') != now['repository'].get('head'):
        return 'stale', 'HEAD changed since the gate ran'
    if gate['files'] != now['files'] or now['rejected']:
        return 'stale', f'gate inputs changed {diff_sources(gate["files"], now["files"])}'
    return 'supported', 'evidence log and gate inputs unchanged'


def handoff_check(root, hpath):
    h = validate_handoff(load_json(hpath), hpath.resolve())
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
    claims = []
    for item in h['verification']:
        if item['status'] == 'pass':
            status, detail = claim(root, item, h['scope']['approved_paths'])
            claims.append({'command': item['command'], 'claim': status, 'detail': detail})
    return {'ok': True, 'current': not reasons, 'reasons': reasons, 'changes': changes,
            'head': {'recorded': ro.get('head'), 'current': rn.get('head')},
            'revalidate': bool(reasons) or any(c['claim'] != 'supported' for c in claims),
            'claims': claims, 'completed_tasks': h['tasks']['completed'],
            'note': ('current describes repository state only. Completed tasks and pass results are claims; '
                     'a supported claim still needs its log to show the command and exit status.')}


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    cmds = {
        'discover': 'name-based repository discovery and INFERRED mode signal',
        'fingerprint': 'repository identity, worktree fingerprint and optional scoped file hashes',
        'init': 'create a seeded manifest; never overwrites',
        'validate': 'validate manifest structure and paths',
        'capture': 'record the sources of artifacts before generating them',
        'stamp': 'record source and artifact hashes after generation; requires a matching capture',
        'check': 'report fresh/stale artifacts and modified/added/deleted/renamed sources',
        'affected': 'map changed paths to context artifacts through recorded inputs',
        'handoff-check': 'validate a session handoff and detect stale repository state',
    }
    for name, help_ in cmds.items():
        p = sp.add_parser(name, help=help_)
        p.add_argument('--root', type=Path, default=Path('.'))
        if name in ('init', 'validate', 'capture', 'stamp', 'check', 'affected'):
            p.add_argument('--manifest', default=MANIFEST)
        if name == 'fingerprint':
            p.add_argument('--paths', nargs='*', default=[])
            p.add_argument('--out', type=Path)
        if name == 'init':
            p.add_argument('--mode', choices=MODES)
        if name in ('capture', 'stamp'):
            p.add_argument('--artifact', action='append', default=[])
            p.add_argument('--all', action='store_true', help='every artifact in the manifest')
        if name == 'capture':
            p.add_argument('--out', type=Path, required=True)
        if name == 'check':
            p.add_argument('--allow-partial', action='store_true',
                           help='accept a scoped manifest without every standard artifact')
        if name == 'stamp':
            p.add_argument('--capture', type=Path, required=True, help='capture taken before generation')
            p.add_argument('--accept-uncovered', action='store_true',
                           help='record relevant files deliberately left out of an artifact\'s inputs')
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
            result = stamp(root, manifest_path(root, a.manifest), a.artifact, a.confirm_unchanged, a.all, a.capture,
                           a.accept_uncovered)
        elif a.cmd == 'capture':
            result = capture(root, manifest_path(root, a.manifest), a.artifact, a.all, a.out)
        elif a.cmd == 'check':
            result = check(root, manifest_path(root, a.manifest), a.allow_partial)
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

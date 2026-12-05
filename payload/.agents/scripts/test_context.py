import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import context as ctx

HAS_GIT = shutil.which('git') is not None
GIT_ENV = {'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
SKILLS = {
    'agent-orchestrator', 'agent-system-design', 'context-engineering', 'context-refresh', 'context-sync',
    'docs-traceability', 'epic-delivery', 'evidence-review', 'investigate-first', 'lean-build', 'migration',
    'performance-baseline', 'research-experiment', 'retrieval-evaluation', 'safe-refactor', 'security-review',
    'session-handoff', 'spec-driven-design', 'spec-reconciliation', 'surgical-patch', 'verify-and-stop',
}


HANDOFF = {'version': 1, 'run_id': 'r1', 'task': 'EP-01/T02', 'scope': {'approved_paths': ['src'], 'non_goals': []},
           'requirements': ['FR-1'], 'tasks': {'completed': ['T01'], 'pending': ['T02'], 'blocked': []},
           'verification': [], 'findings': [{'id': 'R1', 'status': 'OPEN'}], 'assumptions': [],
           'decisions_pending': [], 'budget': {'retries_left': 1, 'runtime_remaining': None},
           'next_action': 'implement T02'}


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = ctx.main(list(argv))
    return code, json.loads(out.getvalue())


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = mock.patch.dict(os.environ, GIT_ENV)
        env.start()
        self.addCleanup(env.stop)

    def write(self, rel, text='x\n'):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding='utf-8')
        return p

    def cli(self, cmd, *args):
        if cmd == 'stamp' and '--capture' not in args:
            # Capture right before stamping (no generation in between) unless a test supplies its own capture.
            sel = [a for i, a in enumerate(args) if a in ('--all', '--artifact', '--manifest')
                   or (i and args[i - 1] in ('--artifact', '--manifest'))]
            cap = Path(tempfile.mkdtemp()) / 'capture.json'
            code, out = run('capture', '--root', str(self.root), *sel, '--out', str(cap))
            if code:
                return code, out
            args = (*args, '--capture', str(cap))
        return run(cmd, '--root', str(self.root), *args)

    def brownfield(self):
        self.write('AGENTS.md', '# rules\n')
        self.write('package.json', '{"scripts":{"test":"jest"}}\n')
        self.write('package-lock.json', '{}\n')
        self.write('src/app.js', 'export const a = 1;\n')
        self.write('src/billing/charge.js', 'export function charge() {}\n')
        self.write('tests/app.test.js', 'test("a", () => {});\n')
        self.write('.github/workflows/ci.yml', 'on: push\n')
        self.write('.eslintrc.json', '{}\n')
        self.write('node_modules/dep/index.js', 'dep\n')
        self.write('.env', 'API_KEY=hunter2\n')
        self.write('dist/bundle.js', 'built\n')
        self.write('.agent-runs/r1/log.txt', 'runtime\n')

    def regen(self, *sel, manifest=None, stamp_args=()):
        """Documented order: capture, then (re)generate the captured artifacts, then stamp with the capture."""
        mf = ['--manifest', manifest] if manifest else []
        mpath = self.root / (manifest or ctx.MANIFEST)
        owners = json.loads(mpath.read_text(encoding='utf-8'))['artifacts'] if mpath.is_file() else {}
        names = owners if '--all' in sel else [sel[i + 1] for i, x in enumerate(sel) if x == '--artifact']
        self.generation = getattr(self, 'generation', 0) + 1
        user = [n for n in names if owners.get(n, {}).get('owner') == 'user']
        for name in user:  # user-owned policy is settled before the generated artifacts read it
            self.write(name, f'# {name} (generation {self.generation})\nVERIFIED: example\n')
        cap = Path(tempfile.mkdtemp()) / 'capture.json'
        code, out = self.cli('capture', *sel, *mf, '--out', str(cap))
        if code:
            return code, out
        for name in json.loads(cap.read_text(encoding='utf-8'))['artifacts']:
            if name not in user:
                self.write(name, f'# {name} (generation {self.generation})\nVERIFIED: example\n')
        return self.cli('stamp', *sel, *mf, '--capture', str(cap), *stamp_args)

    def generate(self):
        """Simulate context-sync regenerating every artifact."""
        return self.regen('--all')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                        '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=', '-c', 'core.autocrlf=false', *args],
                       check=True, capture_output=True)


class DiscoveryTests(Repo):
    def test_greenfield_initialization(self):
        self.write('AGENTS.md')
        self.write('.agents/skills/lean-build/SKILL.md')
        code, found = self.cli('discover')
        self.assertEqual((code, found['mode_signal']['value'], found['mode_signal']['basis']), (0, 'greenfield', 'INFERRED'))
        code, out = self.cli('init')
        self.assertEqual(code, 0)
        m = json.loads((self.root / ctx.MANIFEST).read_text(encoding='utf-8'))
        self.assertEqual(sorted(m['artifacts']), sorted(ctx.ARTIFACTS))
        self.assertEqual(m['artifacts']['.agents/PROJECT.md'], {'owner': 'user', 'inputs': ['AGENTS.md'], 'fingerprint': None})
        code, chk = self.cli('check')
        self.assertEqual(code, 1)
        self.assertTrue(chk['full_sync_required'])
        self.assertIn('never_stamped', chk['artifacts']['.agents/context/spec-index.md']['reasons'])

    def test_brownfield_discovery_fixture(self):
        self.brownfield()
        code, found = self.cli('discover')
        c = found['categories']
        self.assertEqual(code, 0)
        self.assertEqual(found['mode_signal']['value'], 'brownfield')
        self.assertEqual(c['manifests'], ['package.json'])
        self.assertEqual(c['lockfiles'], ['package-lock.json'])
        self.assertEqual(c['ci'], ['.github/workflows/ci.yml'])
        self.assertEqual(c['tooling'], ['.eslintrc.json'])
        self.assertEqual(c['instructions'], ['AGENTS.md'])
        self.assertEqual(c['source_roots'], ['src', 'tests'])
        flat = json.dumps(found)
        for hidden in ('node_modules', '.env', 'dist/bundle.js', '.agent-runs'):
            self.assertNotIn(hidden, flat)
        self.write('docs/SRS.md', '# FR-1\n')
        self.write('docs/adr/0001-db.md', '# ADR\n')
        _, found = self.cli('discover')
        # Code plus formal specs is never auto-classified hybrid; it asks for confirmation.
        self.assertEqual((found['mode_signal']['value'], found['mode_signal']['needs_confirmation'],
                          found['mode_signal']['alternatives']), ('brownfield', True, ['hybrid']))
        self.assertEqual(found['categories']['specs'], ['docs/SRS.md', 'docs/adr/0001-db.md'])

    def test_init_never_overwrites_existing_context(self):
        self.brownfield()
        user = self.write(ctx.MANIFEST, '{"user": "owned"}\n')
        self.write('.agents/context/architecture.md', 'user notes\n')
        code, out = self.cli('init')
        self.assertEqual(code, 2)
        self.assertEqual(user.read_text(encoding='utf-8'), '{"user": "owned"}\n')
        self.assertEqual((self.root / '.agents/context/architecture.md').read_text(encoding='utf-8'), 'user notes\n')


class FreshnessTests(Repo):
    def setUp(self):
        super().setUp()
        self.brownfield()
        self.write('docs/SRS.md', '# FR-1 charge once\n')
        self.assertEqual(self.cli('init', '--mode', 'hybrid')[0], 0)
        self.assertEqual(self.generate()[0], 0)

    def test_unchanged_context_reused(self):
        code, chk = self.cli('check')
        self.assertEqual((code, chk['fresh'], chk['stale_artifacts']), (0, True, []))
        self.assertFalse(chk['full_sync_required'])
        # Excluded noise never invalidates context.
        self.write('node_modules/dep/index.js', 'changed\n')
        self.write('.env', 'API_KEY=other\n')
        self.write('.agent-runs/r2/log.txt', 'x\n')
        self.assertEqual(self.cli('check')[0], 0)

    def test_modified_added_deleted_renamed(self):
        self.write('src/app.js', 'export const a = 2;\n')
        self.write('src/new.js', 'new\n')
        (self.root / 'tests/app.test.js').unlink()
        (self.root / 'src/billing/charge.js').rename(self.root / 'src/billing/pay.js')
        code, chk = self.cli('check')
        self.assertEqual(code, 1)
        self.assertEqual(chk['changes'], {'modified': ['src/app.js'], 'added': ['src/new.js'],
                                          'deleted': ['tests/app.test.js'],
                                          'renamed': [{'from': 'src/billing/charge.js', 'to': 'src/billing/pay.js'}]})
        self.assertIn('.agents/context/codebase-map.md', chk['stale_artifacts'])
        self.assertNotIn('.agents/context/spec-index.md', chk['stale_artifacts'])
        self.assertNotIn('.agents/context/conventions.md', chk['stale_artifacts'])

    def test_specification_change_targets_spec_artifacts(self):
        self.write('docs/SRS.md', '# FR-1 charge at most once\n')
        code, chk = self.cli('check')
        self.assertEqual(code, 1)
        self.assertEqual(chk['changes']['modified'], ['docs/SRS.md'])
        for name in ('spec-index.md', 'spec-drift.md', 'business-invariants.md', 'architecture.md'):
            self.assertIn('.agents/context/' + name, chk['stale_artifacts'])
        self.assertNotIn('.agents/context/conventions.md', chk['stale_artifacts'])

    def test_affected_and_selective_restamp(self):
        code, out = self.cli('affected', '--paths', 'package-lock.json', '.env')
        expect = sorted(ctx.WHOLE_REPO | {'.agents/context/verification.md'})
        self.assertEqual(sorted(out['affected']), expect)
        self.assertEqual(out['excluded'][0]['path'], '.env')
        self.write('package-lock.json', '{"v":2}\n')
        both = [x for n in expect for x in ('--artifact', n)]
        # Stamping is refused when sources changed but the artifact was not regenerated.
        self.assertEqual(self.cli('stamp', *both)[0], 2)
        self.write('.agents/context/verification.md', 'refreshed\n')
        self.assertEqual(self.cli('stamp', *both)[0], 2)  # whole-repo artifacts still unchanged
        self.assertEqual(self.cli('stamp', *both, '--confirm-unchanged')[0], 0)
        self.assertEqual(self.cli('check')[1]['stale_artifacts'], [])

    def test_artifact_edits_and_user_ownership(self):
        self.write('.agents/context/risk-map.md', 'hand edited\n')
        self.write('.agents/PROJECT.md', 'user policy edit\n')
        code, chk = self.cli('check')
        # Generated artifacts are not sources; the user-owned policy file is (init seeds it into every input).
        self.assertEqual(chk['stale_artifacts'], sorted(set(ctx.ARTIFACTS) - {ctx.PROJECT}))
        self.assertEqual(chk['changes']['modified'], ['.agents/PROJECT.md'])
        self.assertEqual(chk['artifacts']['.agents/context/codebase-map.md']['reasons'], ['sources_changed'])
        self.assertEqual(chk['artifacts']['.agents/PROJECT.md']['status'], 'fresh')
        self.assertEqual(chk['artifacts']['.agents/PROJECT.md']['reasons'], ['artifact_edited'])
        (self.root / '.agents/context/risk-map.md').unlink()
        self.assertIn('artifact_missing', self.cli('check')[1]['artifacts']['.agents/context/risk-map.md']['reasons'])
        self.assertEqual(self.cli('stamp', '--all')[0], 2)  # cannot stamp a missing artifact
        self.assertEqual(self.cli('stamp')[0], 2)  # bare stamp needs explicit scope

    def test_added_specs_modules_and_ci_detected(self):
        self.write('docs/adr/0001-new.md', '# ADR\n')
        self.write('services/new.js', 'x\n')
        self.write('.github/workflows/deploy.yml', 'on: push\n')
        self.write('adr/0002.md', '# ADR\n')
        code, chk = self.cli('check')
        self.assertEqual(code, 1)
        self.assertEqual(chk['changes']['added'], ['.github/workflows/deploy.yml', 'adr/0002.md',
                                                   'docs/adr/0001-new.md', 'services/new.js'])
        for name in ('codebase-map.md', 'spec-index.md', 'verification.md'):
            self.assertIn('.agents/context/' + name, chk['stale_artifacts'])
        self.assertEqual(chk['unowned_additions'], ['services/new.js'])
        out = self.cli('affected', '--paths', 'services/new.js', 'SRS.txt')[1]
        self.assertEqual(out['unmapped'], ['SRS.txt', 'services/new.js'])

    def test_stale_manifest_hash(self):
        mp = self.root / ctx.MANIFEST
        m = json.loads(mp.read_text(encoding='utf-8'))
        m['artifacts']['.agents/context/codebase-map.md']['fingerprint']['sources']['src/app.js'] = '0' * 64
        mp.write_text(json.dumps(m), encoding='utf-8')
        code, chk = self.cli('check')
        self.assertEqual((code, chk['stale_artifacts']), (1, ['.agents/context/codebase-map.md']))


class ManifestValidationTests(Repo):
    def setUp(self):
        super().setUp()
        self.write('src/a.py', 'a\n')
        self.write('ctx.md', 'c\n')
        self.good = {'version': 1, 'mode': 'brownfield',
                     'artifacts': {'ctx.md': {'owner': 'generated', 'inputs': ['src'], 'fingerprint': None}}}

    def bad(self, m):
        (self.root / 'm.json').write_text(json.dumps(m), encoding='utf-8')
        code, out = self.cli('validate', '--manifest', 'm.json')
        self.assertEqual(code, 2, out)
        self.assertFalse(out['ok'])

    def test_valid(self):
        (self.root / 'm.json').write_text(json.dumps(self.good), encoding='utf-8')
        self.assertEqual(self.cli('validate', '--manifest', 'm.json')[0], 0)

    def test_invalid_manifests(self):
        self.bad({**self.good, 'version': 2})
        self.bad({**self.good, 'extra': 1})
        self.bad({**self.good, 'mode': 'legacy'})
        self.bad({**self.good, 'artifacts': {}})
        for art in ({'owner': 'bot', 'inputs': ['src'], 'fingerprint': None},
                    {'owner': 'generated', 'inputs': ['../x'], 'fingerprint': None},
                    {'owner': 'generated', 'inputs': ['src'], 'fingerprint': {'artifact': 'zz', 'sources': {}}},
                    {'owner': 'generated', 'inputs': [], 'fingerprint': {'artifact': '0' * 64, 'sources': {}}}):
            self.bad({**self.good, 'artifacts': {'ctx.md': art}})
        self.bad({**self.good, 'artifacts': {'../ctx.md': self.good['artifacts']['ctx.md']}})
        (self.root / 'm.json').write_text('{not json', encoding='utf-8')
        self.assertEqual(self.cli('validate', '--manifest', 'm.json')[0], 2)
        self.assertEqual(self.cli('check', '--manifest', 'missing.json')[0], 2)

    def test_stamp_requires_inputs(self):
        self.good['artifacts']['ctx.md']['inputs'] = []
        (self.root / 'm.json').write_text(json.dumps(self.good), encoding='utf-8')
        self.assertEqual(self.cli('stamp', '--all', '--manifest', 'm.json')[0], 2)


class PathSafetyTests(Repo):
    def test_unsafe_paths_rejected(self):
        for bad in ('', '/etc/passwd', '../x', 'a/../b', 'a\\b', './a', 'a//b', 'C:/x'):
            self.assertRaises(ctx.Invalid, ctx.check_rel, bad, True, False)
        self.assertRaises(ctx.Invalid, ctx.collect, self.root, ['.env'])
        self.assertRaises(ctx.Invalid, ctx.collect, self.root, ['node_modules'])
        self.assertEqual(self.cli('fingerprint', '--paths', '../outside')[0], 2)

    def test_glob_semantics(self):
        self.write('pkg/a/src/x.py')
        self.write('pkg/b/test/y.py')
        files, _ = ctx.collect(self.root, ['pkg/*/src', '**/y.py'])
        self.assertEqual(sorted(files), ['pkg/a/src/x.py', 'pkg/b/test/y.py'])

    def test_symlink_traversal_rejected(self):
        self.write('src/a.py')
        self.write('outside/secret.txt')
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda p: p.name in ('link', 'linkdir') or real(p)):
            self.write('src/link')
            (self.root / 'src/linkdir').mkdir()
            self.write('src/linkdir/inner.py')
            files, rejected = ctx.collect(self.root, ['src'])
            self.assertEqual(sorted(files), ['src/a.py'])
            self.assertEqual([r['path'] for r in rejected], ['src/link', 'src/linkdir'])
            self.assertRaises(ctx.Invalid, ctx.collect, self.root, ['src/linkdir/inner.py'])

    def test_real_link_or_junction_not_followed(self):
        self.write('src/a.py')
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        (Path(outside.name) / 'leak.txt').write_text('leak', encoding='utf-8')
        link = self.root / 'src/ext'
        try:
            link.symlink_to(outside.name, target_is_directory=True)
        except OSError:
            if sys.platform != 'win32':
                self.skipTest('symlinks unavailable')
            r = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), outside.name], capture_output=True)
            if r.returncode != 0:
                self.skipTest('neither symlink nor junction available')
        self.addCleanup(lambda: os.rmdir(link) if sys.platform == 'win32' else None)
        files, rejected = ctx.collect(self.root, ['src'])
        self.assertEqual(sorted(files), ['src/a.py'])
        self.assertEqual([r['path'] for r in rejected], ['src/ext'])
        self.assertRaises(ctx.Invalid, ctx.collect, self.root, ['src/ext'])


class ReviewRegressionTests(Repo):
    def test_custom_manifest_not_its_own_source(self):
        self.write('AGENTS.md')
        self.assertEqual(self.cli('init', '--manifest', 'context.json')[0], 0)
        self.assertEqual(self.regen('--all', manifest='context.json')[0], 0)
        self.assertEqual(self.cli('check', '--manifest', 'context.json')[0], 0)

    def test_manifest_path_must_be_safe(self):
        self.assertEqual(self.cli('validate', '--manifest', str(self.root / 'm.json'))[0], 2)
        self.assertEqual(self.cli('validate', '--manifest', '../m.json')[0], 2)
        (self.root / '.agents').mkdir()
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda p: p.name == '.agents' or real(p)):
            self.assertEqual(self.cli('init')[0], 2)
        self.assertFalse((self.root / ctx.MANIFEST).exists())

    def test_atomic_write_keeps_existing_tmp_sibling(self):
        target = self.write('m.json', '{}')
        sibling = self.write('m.json.tmp', 'precious\n')
        ctx.write_atomic(target, {'a': 1})
        self.assertEqual(sibling.read_text(encoding='utf-8'), 'precious\n')
        self.assertEqual(json.loads(target.read_text(encoding='utf-8')), {'a': 1})
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['m.json', 'm.json.tmp'])

    def test_noncanonical_root_path_is_json_error(self):
        code, out = self.cli('fingerprint', '--paths', './')
        self.assertEqual((code, out['ok']), (2, False))

    def test_requirements_txt_is_manifest_not_spec(self):
        self.write('src/main.py')
        self.write('requirements.txt', 'flask\n')
        _, found = self.cli('discover')
        self.assertEqual(found['mode_signal']['value'], 'brownfield')
        self.assertEqual(found['categories']['specs'], [])
        self.assertEqual(found['categories']['manifests'], ['requirements.txt'])
        self.write('docs/requirements-dev.txt', 'pytest\n')
        self.write('SRS.txt', 'FR-1\n')
        _, found = self.cli('discover')
        self.assertEqual(found['categories']['specs'], ['SRS.txt'])

    def test_literal_paths_with_glob_characters(self):
        self.write('app/[id]/page.tsx')
        self.write('ctx.md')
        m = {'version': 1, 'mode': 'brownfield',
             'artifacts': {'ctx.md': {'owner': 'generated', 'inputs': ['app'], 'fingerprint': None}}}
        (self.root / 'm.json').write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(self.regen('--all', manifest='m.json')[0], 0)
        self.assertEqual(self.cli('fingerprint', '--paths', 'app/[id]/page.tsx')[1]['files'].keys() >= {'app/[id]/page.tsx'}, True)
        code, out = self.cli('affected', '--manifest', 'm.json', '--paths', 'app/[id]/page.tsx')
        self.assertEqual((code, out['affected']), (0, {'ctx.md': ['app/[id]/page.tsx']}))
        self.assertEqual(self.cli('check', '--manifest', 'm.json')[0], 1)  # incomplete by default
        self.assertEqual(self.cli('check', '--manifest', 'm.json', '--allow-partial')[0], 0)

    def test_junction_detected_by_reparse_tag(self):
        self.write('src/a.py')
        (self.root / 'src/j').mkdir()
        self.write('src/j/x.py')
        real = os.lstat

        class Fake:
            def __init__(self, st):
                self.st = st
                self.st_reparse_tag = ctx.IO_REPARSE_TAG_MOUNT_POINT

            def __getattr__(self, name):
                return getattr(self.st, name)

        with mock.patch.object(ctx.os, 'lstat', lambda p, *a, **k: Fake(real(p)) if Path(p).name == 'j' else real(p)):
            files, rejected = ctx.collect(self.root, ['src'])
        self.assertEqual(sorted(files), ['src/a.py'])
        self.assertEqual(rejected, [{'path': 'src/j', 'reason': 'junction not followed'}])

    def test_new_link_inside_inputs_marks_stale(self):
        self.write('src/a.py')
        self.write('ctx.md')
        m = {'version': 1, 'mode': 'brownfield',
             'artifacts': {'ctx.md': {'owner': 'generated', 'inputs': ['src'], 'fingerprint': None}}}
        (self.root / 'm.json').write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(self.regen('--all', manifest='m.json')[0], 0)
        self.write('src/link')
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda p: p.name == 'link' or real(p)):
            code, chk = self.cli('check', '--manifest', 'm.json')
        self.assertEqual(code, 1)
        self.assertIn('rejected_entries', chk['artifacts']['ctx.md']['reasons'])

    def test_rejected_directory_under_glob_scope(self):
        self.write('src/a.py')
        (self.root / 'src/linkdir').mkdir()
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda p: p.name == 'linkdir' or real(p)):
            files, rejected = ctx.collect(self.root, ['src/**/*.py'])
        self.assertEqual((sorted(files), rejected), (['src/a.py'], [{'path': 'src/linkdir', 'reason': 'symlink not followed'}]))

    def test_custom_manifest_case_alias(self):
        if os.path.normcase('A') != 'a':
            self.skipTest('case-sensitive filesystem')
        self.write('AGENTS.md')
        self.assertEqual(self.cli('init', '--manifest', 'Context.json')[0], 0)
        self.assertEqual(self.regen('--all', manifest='Context.json')[0], 0)
        code, out = self.cli('check', '--manifest', 'context.json')  # alias spelling is refused, not misread
        self.assertEqual(code, 2)
        self.assertIn('spelling', out['error'])

    def test_failed_git_status_is_not_clean(self):
        with mock.patch.object(ctx, 'git', lambda root, *a: None if a[0] == 'status' else ('/x' if a[0] == 'rev-parse' else None)):
            self.assertRaises(ctx.Invalid, ctx.repository, self.root)

    def test_handoff_without_git_identity_is_not_current(self):
        self.write('src/a.py')
        with mock.patch.object(ctx, 'git', lambda *a: None):
            h = {**HANDOFF, 'run_id': 'r', 'fingerprint': ctx.fingerprint(self.root, ['src'])}
            p = self.write('h.json', json.dumps(h))
            code, out = self.cli('handoff-check', '--handoff', str(p))
            self.assertEqual((code, out['reasons']), (1, ['identity_unverified']))
            for bad in ({'verification': None}, {'fingerprint': {**h['fingerprint'], 'repository': []}}):
                p.write_text(json.dumps({**h, **bad}), encoding='utf-8')
                self.assertEqual(self.cli('handoff-check', '--handoff', str(p))[0], 2, bad)


@unittest.skipUnless(HAS_GIT, 'git not installed')
class GitTests(Repo):
    def setUp(self):
        super().setUp()
        self.write('src/a.py', 'a = 1\n')
        self.write('.gitignore', '/.agent-runs/\n')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'init')

    def test_parse_status_renames(self):
        raw = 'R  new.py\x00old.py\x00 M src/a.py\x00?? b.txt\x00'
        self.assertEqual(ctx.parse_status(raw), [{'status': 'R ', 'path': 'new.py', 'from': 'old.py'},
                                                 {'status': ' M', 'path': 'src/a.py'},
                                                 {'status': '??', 'path': 'b.txt'}])

    def test_dirty_worktree_detected_beyond_head(self):
        clean = ctx.fingerprint(self.root, ['src'])
        self.assertFalse(clean['repository']['worktree']['dirty'])
        self.write('src/a.py', 'a = 2\n')
        dirty1 = ctx.fingerprint(self.root, ['src'])
        self.assertEqual(dirty1['repository']['head'], clean['repository']['head'])
        self.assertNotEqual(dirty1['repository']['worktree']['sha256'], clean['repository']['worktree']['sha256'])
        self.write('src/a.py', 'a = 3\n')  # same status code, different content
        dirty2 = ctx.fingerprint(self.root, ['src'])
        self.assertNotEqual(dirty1['repository']['worktree']['sha256'], dirty2['repository']['worktree']['sha256'])
        self.write('notes/untracked.md', 'n\n')
        dirty3 = ctx.fingerprint(self.root, ['src'])
        self.assertIn('notes/untracked.md', [e['path'] for e in dirty3['repository']['worktree']['entries']])
        self.write('.env', 'TOKEN=1\n')
        entry = next(e for e in ctx.fingerprint(self.root, [])['repository']['worktree']['entries'] if e['path'] == '.env')
        self.assertIsNone(entry['sha256'])

    def handoff(self, **extra):
        h = {**HANDOFF, 'fingerprint': ctx.fingerprint(self.root, ['src']),
             'verification': [{'command': 'pytest', 'status': 'pass', 'exit_code': 0,
                               'evidence': '.agent-runs/r1/pytest.log'}],
             **extra}
        path = self.root / '.agent-runs/r1/handoff.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        return path

    def test_handoff_current_then_stale(self):
        path = self.handoff()
        code, out = self.cli('handoff-check', '--handoff', str(path))
        self.assertEqual((code, out['current']), (0, True))
        self.assertEqual(out['claims'][0]['claim'], 'unsupported')  # no evidence hash or gate fingerprint
        self.write('src/a.py', 'a = 9\n')
        code, out = self.cli('handoff-check', '--handoff', str(path))
        self.assertEqual(code, 1)
        self.assertEqual(out['reasons'], ['worktree_changed', 'scoped_sources_changed'])
        self.assertTrue(out['revalidate'])

    def test_staged_only_change_detected(self):
        self.write('src/a.py', 'a = 2\n')
        self.git('add', 'src/a.py')
        self.write('src/a.py', 'a = 3\n')
        before = ctx.fingerprint(self.root, [])
        self.write('src/a.py', 'a = 4\n')
        self.git('add', 'src/a.py')
        self.write('src/a.py', 'a = 3\n')  # same disk bytes and MM status, different index
        after = ctx.fingerprint(self.root, [])
        self.assertNotEqual(before['repository']['worktree']['sha256'], after['repository']['worktree']['sha256'])
        self.git('update-index', '--chmod=+x', 'src/a.py')  # index-only mode change
        mode = ctx.fingerprint(self.root, [])
        self.assertNotEqual(after['repository']['worktree']['sha256'], mode['repository']['worktree']['sha256'])

    def test_staged_secret_has_no_blob_id(self):
        self.write('.env', 'TOKEN=1\n')
        self.git('add', '-f', '.env')
        entry = next(e for e in ctx.fingerprint(self.root, [])['repository']['worktree']['entries'] if e['path'] == '.env')
        self.assertEqual((entry['sha256'], entry['index']), (None, 'staged'))

    def test_unborn_repository_fingerprint(self):
        other = self.root / 'unborn'
        other.mkdir()
        subprocess.run(['git', 'init', '-q', str(other)], check=True)
        (other / 'a.txt').write_text('a', encoding='utf-8')
        subprocess.run(['git', '-C', str(other), 'add', 'a.txt'], check=True)
        repo = ctx.fingerprint(other, [])['repository']
        self.assertEqual((repo['head'], repo['root_commits']), (None, []))
        self.assertIn('index', repo['worktree']['entries'][0])

    def test_evidence_log_hash_checked(self):
        log = self.write('.agent-runs/r1/pytest.log', 'exit 0\n')
        gate = ctx.fingerprint(self.root, ['src'])
        path = self.handoff(verification=[{'command': 'pytest', 'status': 'pass', 'exit_code': 0,
                                           'evidence': '.agent-runs/r1/pytest.log',
                                           'evidence_sha256': ctx.hash_file(log), 'gate_fingerprint': gate}])

        def claim():
            return self.cli('handoff-check', '--handoff', str(path))[1]['claims'][0]['claim']

        self.assertEqual(claim(), 'supported')
        log.write_text('', encoding='utf-8')
        self.assertEqual(claim(), 'unsupported')
        log.unlink()
        self.assertEqual(claim(), 'unsupported')

    def test_handoff_detects_new_commit_and_context_change(self):
        self.write(ctx.MANIFEST, '{}\n')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'ctx')
        path = self.handoff()
        self.assertIsNotNone(json.loads(path.read_text(encoding='utf-8'))['fingerprint']['context_manifest'])
        self.write(ctx.MANIFEST, '{"changed": 1}\n')
        self.git('commit', '-q', '-am', 'change ctx')
        code, out = self.cli('handoff-check', '--handoff', str(path))
        self.assertEqual(code, 1)
        self.assertEqual(out['reasons'], ['head_changed', 'context_changed'])

    def test_handoff_rejected_for_other_repo_tamper_or_secret(self):
        path = self.handoff()
        h = json.loads(path.read_text(encoding='utf-8'))
        other = dict(h)
        other['fingerprint'] = json.loads(json.dumps(h['fingerprint']))
        other['fingerprint']['repository']['root_commits'] = ['f' * 40]
        body = {k: v for k, v in other['fingerprint'].items() if k != 'fingerprint_id'}
        other['fingerprint']['fingerprint_id'] = ctx.digest(ctx.canonical(body))
        path.write_text(json.dumps(other), encoding='utf-8')
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[0], 3)
        tampered = dict(h, fingerprint={**h['fingerprint'], 'files': {}})
        path.write_text(json.dumps(tampered), encoding='utf-8')
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[0], 2)
        for leak in ({'api_key': 'abc'}, {'notes': 'token ghp_' + 'a' * 36}, {'verification': [{'status': 'passed'}]}):
            path.write_text(json.dumps({**h, **leak}), encoding='utf-8')
            self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[0], 2, leak)


class HardeningTests(Repo):
    """Regression tests for the pre-release hardening findings (P1-01..P2-02)."""
    CTX = '.agents/context/'

    def setUp(self):
        super().setUp()
        self.write('AGENTS.md')
        self.write('package.json', '{}\n')
        self.write('src/billing/charge.js', 'charge once\n')
        self.write('tests/charge.test.js', 'test\n')
        self.write('docs/SRS.md', 'INV-1 charge once\n')
        self.assertEqual(self.cli('init')[0], 0)
        self.assertEqual(self.generate()[0], 0)

    def status(self):
        code, chk = self.cli('check')
        return code, chk, {k.split('/')[-1]: v['status'] for k, v in chk['artifacts'].items()}

    def capture(self, *names):
        out = Path(tempfile.mkdtemp()) / 'cap.json'
        code, res = self.cli('capture', *[x for n in names for x in ('--artifact', self.CTX + n)], '--out', str(out))
        self.assertEqual(code, 0, res)
        return str(out)

    # P1-01 dependency coverage
    def test_changed_invariant_owner_code_and_tests(self):
        for path in ('src/billing/charge.js', 'tests/charge.test.js'):
            self.write(path, 'changed ' + path)
            code, _, st = self.status()
            self.assertEqual(code, 1)
            for name in ('business-invariants.md', 'architecture.md', 'risk-map.md', 'spec-drift.md'):
                self.assertEqual(st[name], 'stale', (path, name))
            self.assertEqual((st['spec-index.md'], st['conventions.md']), ('fresh', 'fresh'))
            self.assertEqual(self.generate()[0], 0)

    def test_new_spec_and_configuration_files(self):
        self.write('pytest.ini', '[pytest]\n')
        self.write('services/api/package.json', '{}\n')
        self.write('SRS-v2.md', 'FR-2\n')
        self.write('ci/Jenkinsfile', 'pipeline\n')
        code, chk, st = self.status()
        self.assertEqual(code, 1)
        self.assertEqual((st['verification.md'], st['spec-index.md'], st['PROJECT.md']), ('stale', 'stale', 'stale'))
        self.assertEqual(chk['artifacts'][self.CTX + 'verification.md']['new_relevant_sources'],
                         ['ci/Jenkinsfile', 'pytest.ini', 'services/api/package.json'])
        self.assertEqual(chk['artifacts'][self.CTX + 'spec-index.md']['new_relevant_sources'], ['SRS-v2.md'])
        self.assertEqual(st['conventions.md'], 'stale')  # pytest.ini is tooling

    def test_narrowed_inputs_are_not_stuck_stale(self):
        self.write('docs/old/legacy-design.md', 'superseded\n')
        self.assertEqual(self.status()[2]['spec-index.md'], 'stale')
        # Owner deliberately keeps old docs out of spec-index: restamp acknowledges the uncovered file.
        mp = self.root / ctx.MANIFEST
        m = json.loads(mp.read_text(encoding='utf-8'))
        m['artifacts'][self.CTX + 'spec-index.md']['inputs'] = ['docs/SRS.md']
        mp.write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(self.regen('--artifact', self.CTX + 'spec-index.md')[0], 2)  # exclusion must be explicit
        self.assertEqual(self.regen('--artifact', self.CTX + 'spec-index.md', stamp_args=['--accept-uncovered'])[0], 0)
        self.assertEqual(self.status()[2]['spec-index.md'], 'fresh')

    def test_unrelated_edit_keeps_targeted_artifacts_fresh(self):
        self.write('src/billing/charge.js', 'refactor\n')
        st = self.status()[2]
        self.assertEqual((st['spec-index.md'], st['conventions.md'], st['verification.md']), ('fresh',) * 3)

    # P1-02 completeness
    def test_missing_mandatory_artifacts(self):
        mp = self.root / ctx.MANIFEST
        m = json.loads(mp.read_text(encoding='utf-8'))
        del m['artifacts'][self.CTX + 'risk-map.md']
        mp.write_text(json.dumps(m), encoding='utf-8')
        code, chk = self.cli('check')
        self.assertEqual((code, chk['fresh'], chk['complete'], chk['sources_fresh']), (1, False, False, True))
        self.assertEqual(chk['missing_artifacts'], [self.CTX + 'risk-map.md'])
        self.assertTrue(chk['full_sync_required'])
        self.assertEqual(chk['semantics'], 'not_checked')
        self.assertEqual(self.cli('check', '--allow-partial')[0], 0)

    # P1-03 snapshot consistency
    def test_stale_generation_snapshot_rejected(self):
        cap = self.capture('spec-index.md')
        self.write('docs/SRS.md', 'INV-1 version A read by the agent\n')
        self.write(self.CTX + 'spec-index.md', 'index of A\n')
        code, out = self.cli('stamp', '--artifact', self.CTX + 'spec-index.md', '--capture', cap)
        self.assertEqual(code, 2)
        self.assertIn('changed after capture', out['error'])
        self.assertEqual(self.status()[2]['spec-index.md'], 'stale')

    def test_unrelated_change_during_generation_allowed(self):
        cap = self.capture('spec-index.md')
        self.write('src/billing/charge.js', 'other session edit\n')
        self.write(self.CTX + 'spec-index.md', 'regenerated\n')
        self.assertEqual(self.cli('stamp', '--artifact', self.CTX + 'spec-index.md', '--capture', cap)[0], 0)

    def test_capture_binding_rules(self):
        cap = self.capture('spec-index.md')
        self.write(self.CTX + 'risk-map.md', 'new\n')
        code, out = self.cli('stamp', '--artifact', self.CTX + 'risk-map.md', '--capture', cap)
        self.assertEqual(code, 2)
        self.assertIn('not in capture', out['error'])
        data = json.loads(Path(cap).read_text(encoding='utf-8'))
        data['artifacts'][self.CTX + 'spec-index.md']['sources'] = {}
        Path(cap).write_text(json.dumps(data), encoding='utf-8')
        self.assertIn('capture_id', self.cli('stamp', '--artifact', self.CTX + 'spec-index.md', '--capture', cap)[1]['error'])
        with self.assertRaisesRegex(ctx.Invalid, 'needs --capture'):  # the CLI also marks --capture required
            ctx.stamp(self.root, self.root / ctx.MANIFEST, [], all_artifacts=True)

    def test_concurrent_stamp_cannot_lose_updates(self):
        cap = self.capture('spec-index.md', 'risk-map.md')
        self.write(self.CTX + 'spec-index.md', 'idx v2\n')
        self.write(self.CTX + 'risk-map.md', 'risk v2\n')
        inside, release, results = threading.Event(), threading.Event(), {}
        real = ctx.repo_files

        def slow(root, mpath):
            inside.set()
            release.wait(10)
            return real(root, mpath)

        def session_a():
            with mock.patch.object(ctx, 'repo_files', slow):
                results['a'] = ctx.stamp(self.root, self.root / ctx.MANIFEST, [self.CTX + 'spec-index.md'],
                                         capture_path=Path(cap))
        t = threading.Thread(target=session_a)
        t.start()
        self.assertTrue(inside.wait(10))
        with self.assertRaisesRegex(ctx.Invalid, 'locked by another session'):
            ctx.stamp(self.root, self.root / ctx.MANIFEST, [self.CTX + 'risk-map.md'], capture_path=Path(cap))
        release.set()
        t.join(10)
        self.assertEqual(results['a']['stamped'], [self.CTX + 'spec-index.md'])
        ctx.stamp(self.root, self.root / ctx.MANIFEST, [self.CTX + 'risk-map.md'], capture_path=Path(cap))
        st = self.status()[2]
        self.assertEqual((st['spec-index.md'], st['risk-map.md']), ('fresh', 'fresh'))  # both updates kept
        self.assertEqual([p.name for p in (self.root / ctx.CONTEXT_DIR).glob('*.tmp')], [])

    def test_full_sync_capture_generate_stamp(self):
        # Generated artifacts are outputs, never sources, so all of them may be rewritten between capture and
        # stamp. User-owned PROJECT.md is a source of the whole-repo artifacts: rewriting it after their capture
        # is refused, because they were generated from the old policy.
        self.write('src/billing/charge.js', 'new behaviour\n')
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--all', '--out', str(cap))[0], 0)
        for name in json.loads((self.root / ctx.MANIFEST).read_text(encoding='utf-8'))['artifacts']:
            self.write(name, f'# {name} regenerated\n')
        code, out = self.cli('stamp', '--all', '--capture', str(cap))
        self.assertEqual(code, 2, out)
        self.assertIn('.agents/PROJECT.md', out['error'])
        self.assertEqual(self.generate()[0], 0)  # documented order: settle PROJECT.md, then capture the rest
        self.assertEqual(self.cli('check')[0], 0)

    def test_legacy_fingerprint_without_uncovered_still_valid(self):
        mp = self.root / ctx.MANIFEST
        m = json.loads(mp.read_text(encoding='utf-8'))
        for a in m['artifacts'].values():
            a['fingerprint'].pop('uncovered')
        mp.write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(self.cli('validate')[0], 0)
        self.assertEqual(self.cli('check')[0], 0)


class ModeInferenceTests(Repo):
    def mode(self, *files):
        for f in files:
            self.write(f)
        ms = self.cli('discover')[1]['mode_signal']
        return ms['value'], ms['needs_confirmation'], ms['alternatives']

    def test_greenfield_cases(self):
        self.assertEqual(self.mode(), ('greenfield', False, []))
        self.assertEqual(self.mode('docs/SRS.md', 'docs/adr/0001.md'), ('greenfield', False, []))
        self.assertEqual(self.mode('package.json', 'package-lock.json', 'tsconfig.json', 'Makefile'),
                         ('greenfield', False, []))

    def test_scaffold_asks_for_confirmation(self):
        self.assertEqual(self.mode('package.json', 'src/index.js'), ('brownfield', True, ['greenfield']))

    def test_application_without_specs(self):
        self.assertEqual(self.mode('src/app.py', 'tests/test_app.py', 'docs/usage.md', 'README.md'),
                         ('brownfield', False, []))

    def test_application_with_formal_specs_never_auto_hybrid(self):
        self.assertEqual(self.mode('src/app.py', 'tests/test_app.py', 'docs/SAD.md'), ('brownfield', True, ['hybrid']))


@unittest.skipUnless(HAS_GIT, 'git not installed')
class HandoffContractTests(Repo):
    def setUp(self):
        super().setUp()
        self.write('src/a.py', 'a = 1\n')
        self.write('.gitignore', '/.agent-runs/\n')
        subprocess.run(['git', '-C', str(self.root), 'init', '-q'], check=True)
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.root), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                        '-c', 'commit.gpgsign=false', 'commit', '-q', '-m', 'i'], check=True)

    def save(self, h):
        path = self.root / '.agent-runs' / h.get('run_id', 'r1') / 'handoff.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        return self.cli('handoff-check', '--handoff', str(path))

    def base(self, **extra):
        return {**HANDOFF, 'fingerprint': ctx.fingerprint(self.root, ['src']), **extra}

    def test_template_validates_once_fingerprint_is_filled(self):
        tpl = Path(__file__).resolve().parents[1] / 'templates/handoff.json'
        h = json.loads(tpl.read_text(encoding='utf-8'))
        h['fingerprint'] = ctx.fingerprint(self.root, ['src'])
        h['scope']['approved_paths'] = ['src']
        h['run_id'] = 'r1'
        code, out = self.save(h)
        self.assertEqual(code, 0, out)

    def test_malformed_handoffs_rejected(self):
        bad = [
            {'tasks': 'all done'},
            {'tasks': {'completed': ['T1'], 'pending': ['T1'], 'blocked': []}},
            {'requirements': 5},
            {'scope': {'approved_paths': [], 'non_goals': []}},
            {'scope': {'approved_paths': ['../etc'], 'non_goals': []}},
            {'findings': [{'id': 'F1', 'status': 'done'}]},
            {'findings': None},
            {'budget': 'unlimited'},
            {'verification': [{'command': '', 'status': 'pass'}]},
            {'verification': [{'command': 'pytest', 'status': 'pass', 'exit_code': '0'}]},
            {'run_id': 'r1/../x'},
        ]
        for extra in bad:
            self.assertEqual(self.save(self.base(**extra))[0], 2, extra)
        h = self.base()
        del h['scope']
        self.assertEqual(self.save(h)[0], 2)
        h = self.base()
        path = self.root / '.agent-runs/other/handoff.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        self.assertIn('run directory', self.cli('handoff-check', '--handoff', str(path))[1]['error'])

    def test_stale_verification_evidence(self):
        log = self.write('.agent-runs/r1/pytest.log', 'pytest: 3 passed, exit 0\n')
        gate = ctx.fingerprint(self.root, ['src'])
        # Documented order: gate passes, context-refresh rewrites .agents/context, then SAVE.
        self.write(ctx.MANIFEST, '{}\n')
        item = {'command': 'pytest', 'status': 'pass', 'exit_code': 0, 'evidence': '.agent-runs/r1/pytest.log',
                'evidence_sha256': ctx.hash_file(log), 'gate_fingerprint': gate}
        code, out = self.save(self.base(verification=[item]))
        self.assertEqual(out['claims'][0]['claim'], 'supported', out)
        self.assertEqual(out['completed_tasks'], ['T01'])
        self.write('src/a.py', 'a = 2\n')  # gate input changed after the run
        code, out = self.save(self.base(verification=[item]))
        self.assertEqual((out['current'], out['claims'][0]['claim']), (True, 'stale'))
        self.assertTrue(out['revalidate'])


class CrossReviewRegressionTests(Repo):
    """Regression tests for confirmed cross-review findings (CL-*, CX-*)."""
    CTX = '.agents/context/'

    def setUp(self):
        super().setUp()
        self.write('AGENTS.md')
        self.write('package.json', '{}\n')
        self.write('src/billing/charge.js', 'charge once\n')
        self.write('tests/charge.test.js', 'test\n')
        self.write('docs/SRS.md', 'INV-1 charge once\n')
        self.assertEqual(self.cli('init')[0], 0)
        self.assertEqual(self.generate()[0], 0)

    def manifest(self, edit=None):
        mp = self.root / ctx.MANIFEST
        m = json.loads(mp.read_text(encoding='utf-8'))
        if edit:
            edit(m)
            mp.write_text(json.dumps(m), encoding='utf-8')
        return m

    def test_cl01_late_capture_rejected(self):
        self.write(self.CTX + 'spec-index.md', 'index generated from version A\n')
        self.write('docs/SRS.md', 'INV-1 version B\n')
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', self.CTX + 'spec-index.md', '--out', str(cap))[0], 0)
        code, out = self.cli('stamp', '--artifact', self.CTX + 'spec-index.md', '--capture', str(cap))
        self.assertEqual(code, 2)
        self.assertIn('not regenerated after capture', out['error'])

    def test_cx03_legacy_narrow_inputs_require_review(self):
        def legacy(m):
            a = m['artifacts'][self.CTX + 'business-invariants.md']
            a['inputs'] = ['docs/SRS.md']
            a['fingerprint'] = {'artifact': a['fingerprint']['artifact'],
                                'sources': {'docs/SRS.md': ctx.hash_file(self.root / 'docs/SRS.md')}}
        self.manifest(legacy)
        code, chk = self.cli('check')
        art = chk['artifacts'][self.CTX + 'business-invariants.md']
        self.assertEqual((code, art['status']), (1, 'stale'))
        self.assertIn('dependencies_unreviewed', art['reasons'])
        # Reviewing and restamping (new fingerprint records coverage) is the explicit dependency decision.
        self.manifest(lambda m: m['artifacts'][self.CTX + 'business-invariants.md'].__setitem__(
            'inputs', ['docs/SRS.md', 'src/billing', 'tests/charge.test.js']))
        self.assertEqual(self.regen('--artifact', self.CTX + 'business-invariants.md')[0], 2)
        self.assertEqual(self.regen('--artifact', self.CTX + 'business-invariants.md',
                                    stamp_args=['--accept-uncovered'])[0], 0)
        self.assertEqual(self.cli('check')[1]['artifacts'][self.CTX + 'business-invariants.md']['status'], 'fresh')

    def test_r3_cx03_legacy_warning_not_cleared_by_plain_stamp(self):
        def legacy(m):
            a = m['artifacts'][self.CTX + 'business-invariants.md']
            a['inputs'] = ['docs/SRS.md']
            a['fingerprint'] = {'artifact': a['fingerprint']['artifact'],
                                'sources': {'docs/SRS.md': ctx.hash_file(self.root / 'docs/SRS.md')}}
        self.manifest(legacy)
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        name = self.CTX + 'business-invariants.md'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap))[0], 0)
        code, out = self.cli('stamp', '--artifact', name, '--capture', str(cap))
        self.assertEqual(code, 2)
        self.assertIn('--accept-uncovered', out['error'])
        self.assertIn('dependencies_unreviewed', self.cli('check')[1]['artifacts'][name]['reasons'])

    def test_r4_cx01_narrowed_declaration_with_same_files_detected(self):
        name = self.CTX + 'business-invariants.md'
        self.manifest(lambda m: m['artifacts'][name].__setitem__('inputs', ['docs', 'src', 'tests']))
        self.assertIn('inputs_changed', self.cli('check')[1]['artifacts'][name]['reasons'])
        self.assertEqual(self.regen('--artifact', name)[0], 2)  # narrower than '.', needs a decision
        self.assertEqual(self.regen('--artifact', name, stamp_args=['--accept-uncovered'])[0], 0)
        self.assertEqual(self.cli('check')[1]['artifacts'][name]['status'], 'fresh')
        self.assertEqual(self.manifest()['artifacts'][name]['fingerprint']['inputs'], ['docs', 'src', 'tests'])

    def test_r5_cx01_pre_round5_fingerprint_narrowed_needs_review(self):
        name = self.CTX + 'business-invariants.md'
        self.manifest(lambda m: m['artifacts'][name]['fingerprint'].pop('inputs'))  # fingerprint from before inputs were recorded
        self.manifest(lambda m: m['artifacts'][name].__setitem__('inputs', ['docs', 'src', 'tests']))
        code, chk = self.cli('check')
        self.assertEqual((code, chk['artifacts'][name]['status']), (1, 'stale'))
        self.assertIn('dependencies_unreviewed', chk['artifacts'][name]['reasons'])
        self.assertEqual(self.regen('--artifact', name)[0], 2)
        self.assertEqual(self.regen('--artifact', name, stamp_args=['--accept-uncovered'])[0], 0)
        self.assertEqual(self.cli('check')[1]['artifacts'][name]['status'], 'fresh')

    def test_r4_cl01_owner_edit_of_user_artifact_needs_no_flag(self):
        name = '.agents/PROJECT.md'
        self.write('AGENTS.md', 'changed instructions\n')
        self.write(name, 'owner updated the profile\n')  # owner edit lands before the capture (the R4 case)
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap))[0], 0)
        self.assertEqual(self.cli('stamp', '--artifact', name, '--capture', str(cap))[0], 0)
        self.assertEqual(self.cli('check')[1]['artifacts'][name]['status'], 'fresh')

    def test_r3_cl01_user_owned_stale_restamp_needs_confirmation(self):
        self.write('AGENTS.md', 'changed instructions\n')
        name = '.agents/PROJECT.md'
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap))[0], 0)
        self.assertEqual(self.cli('stamp', '--artifact', name, '--capture', str(cap))[0], 2)
        self.assertEqual(self.cli('stamp', '--artifact', name, '--capture', str(cap), '--confirm-unchanged')[0], 0)

    def test_r2_cx02_verified_narrow_scope_ignores_unrelated_code(self):
        self.manifest(lambda m: m['artifacts'][self.CTX + 'business-invariants.md'].__setitem__(
            'inputs', ['docs/SRS.md', 'src/billing', 'tests/charge.test.js']))
        self.assertIn('inputs_changed', self.cli('check')[1]['artifacts'][self.CTX + 'business-invariants.md']['reasons'])
        self.assertEqual(self.regen('--artifact', self.CTX + 'business-invariants.md',
                                    stamp_args=['--accept-uncovered'])[0], 0)
        self.write('scripts/maintenance.py', 'print(1)\n')
        art = self.cli('check')[1]['artifacts'][self.CTX + 'business-invariants.md']
        self.assertEqual(art['status'], 'fresh')
        self.write('src/billing/refund.js', 'refund\n')
        self.assertEqual(self.cli('check')[1]['artifacts'][self.CTX + 'business-invariants.md']['status'], 'stale')

    def test_r3_cl01_restored_older_bytes_rejected(self):
        name = self.CTX + 'spec-index.md'
        old = (self.root / name).read_bytes()
        self.assertEqual(self.regen('--artifact', name)[0], 0)
        (self.root / name).write_bytes(old)  # stale output restored, sources unchanged
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap))[0], 0)
        code, out = self.cli('stamp', '--artifact', name, '--capture', str(cap))
        self.assertEqual(code, 2)
        self.assertIn('not regenerated', out['error'])
        cap2 = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap2))[0], 0)
        self.write(name, 'regenerated again\n')
        self.assertEqual(self.cli('stamp', '--artifact', name, '--capture', str(cap2))[0], 0)

    def test_r3_cx02_capture_reports_changes_since_stamp(self):
        self.write('docs/SRS.md', 'INV-1 changed\n')
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        code, out = self.cli('capture', '--artifact', self.CTX + 'spec-index.md', '--out', str(cap))
        self.assertEqual(out['changes_since_stamp'][self.CTX + 'spec-index.md']['modified'], ['docs/SRS.md'])

    def test_cx04_build_and_ci_configuration(self):
        self.write('CMakePresets.json', '{}\n')
        self.write('.github/actions/setup/action.yml', 'runs: {}\n')
        art = self.cli('check')[1]['artifacts'][self.CTX + 'verification.md']
        self.assertEqual(art['status'], 'stale')
        self.assertEqual(art['new_relevant_sources'], ['CMakePresets.json'])
        self.assertEqual(art['changes']['added'], ['.github/actions/setup/action.yml'])  # seeded CI anchor

    def test_cx05_unreadable_directory_reported(self):
        real = os.walk

        def walk(top, onerror=None, **kw):
            onerror(PermissionError(13, 'Permission denied', str(Path(top) / 'secret')))
            yield from real(top, onerror=onerror, **kw)

        with mock.patch.object(ctx.os, 'walk', walk):
            _, rejected = ctx.collect(self.root, ['src'])
        self.assertEqual(rejected, [{'path': 'src/secret', 'reason': 'unreadable directory: Permission denied'}])

    def test_cx06_unlocked_edit_during_stamp_not_overwritten(self):
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--artifact', self.CTX + 'risk-map.md', '--out', str(cap))[0], 0)
        self.write(self.CTX + 'risk-map.md', 'risk v2\n')
        real = ctx.repo_files
        mp = self.root / ctx.MANIFEST

        def edit_meanwhile(root, mpath):
            m = json.loads(mp.read_text(encoding='utf-8'))
            m['artifacts'][self.CTX + 'spec-index.md']['inputs'].append('notes')
            mp.write_text(json.dumps(m), encoding='utf-8')
            return real(root, mpath)

        with mock.patch.object(ctx, 'repo_files', edit_meanwhile):
            with self.assertRaisesRegex(ctx.Invalid, 'unlocked edit'):
                ctx.stamp(self.root, mp, [self.CTX + 'risk-map.md'], capture_path=cap)
        self.assertIn('notes', self.manifest()['artifacts'][self.CTX + 'spec-index.md']['inputs'])

    def test_cx07_output_edit_is_not_source_staleness(self):
        self.write(self.CTX + 'risk-map.md', 'hand edit\n')
        code, chk = self.cli('check')
        self.assertEqual((code, chk['fresh'], chk['sources_fresh']), (1, False, True))
        self.assertEqual(chk['artifacts'][self.CTX + 'risk-map.md']['sources_fresh'], True)

    def test_cl04_case_variant_anchor_is_consistent(self):
        self.write('Docs/srs.md', 'FR-9\n')
        m = {'version': 1, 'mode': 'brownfield',
             'artifacts': {'ctx.md': {'owner': 'generated', 'inputs': ['docs', 'Docs'], 'fingerprint': None}}}
        (self.root / 'm.json').write_text(json.dumps(m), encoding='utf-8')
        self.assertEqual(self.regen('--all', manifest='m.json')[0], 0)
        self.assertEqual(self.cli('check', '--manifest', 'm.json', '--allow-partial')[0], 0)
        self.assertEqual(self.regen('--all', manifest='m.json')[0], 0)  # restamp stays consistent

    def test_cl05_excluded_literal_inputs_invalid(self):
        for bad in ('build', '.env', 'node_modules'):
            self.manifest(lambda m: m['artifacts'][self.CTX + 'spec-index.md'].__setitem__('inputs', ['docs', bad]))
            self.assertEqual(self.cli('validate')[0], 2, bad)


class FirstSyncTests(Repo):
    def test_r2_cl01_first_sync_keeps_user_owned_project_md(self):
        self.write('AGENTS.md')
        self.write('src/app.py')
        self.write('.agents/PROJECT.md', 'filled in by the owner\n')
        self.assertEqual(self.cli('init')[0], 0)
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--all', '--out', str(cap))[0], 0)
        for name, art in json.loads((self.root / ctx.MANIFEST).read_text(encoding='utf-8'))['artifacts'].items():
            if art['owner'] == 'generated':
                self.write(name, f'# {name}\n')
        code, out = self.cli('stamp', '--all', '--capture', str(cap))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.cli('check')[0], 0)

    def test_r3_cx01_new_manifest_alias_with_deeper_link_rejected(self):
        if os.path.normcase('A') != 'a':
            self.skipTest('case-sensitive filesystem')
        (self.root / '.agents/context').mkdir(parents=True)
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda q: q.name == 'context' or real(q)):
            code, out = self.cli('init', '--manifest', '.AGENTS/context/manifest.json')
        self.assertEqual(code, 2)
        self.assertFalse((self.root / '.agents/context/manifest.json').exists())
        code, out = self.cli('init', '--manifest', '.AGENTS/context/manifest.json')
        self.assertEqual(code, 2)  # spelling alias refused even without links
        self.assertIn('spelling', out['error'])

    def test_r2_cx01_manifest_alias_through_link_rejected(self):
        if os.path.normcase('A') != 'a':
            self.skipTest('case-sensitive filesystem')
        (self.root / '.agents/context').mkdir(parents=True)
        real = Path.is_symlink
        with mock.patch.object(Path, 'is_symlink', lambda q: q.name.lower() == '.agents' or real(q)):
            code, out = self.cli('validate', '--manifest', '.AGENTS/context/manifest.json')
        self.assertEqual(code, 2)
        self.assertIn('symlink', out['error'])


class CrossReviewDiscoveryTests(Repo):
    def test_cx10_tests_only_repository(self):
        self.write('tests/test_app.py')
        ms = self.cli('discover')[1]['mode_signal']
        self.assertEqual((ms['value'], ms['needs_confirmation'], ms['alternatives']), ('greenfield', True, ['brownfield']))

    def test_cx11_excluded_dirs_any_case(self):
        self.assertTrue(ctx.excluded('.GIT/config'))
        self.assertTrue(ctx.excluded('src/.Agent-Runs/x'))


@unittest.skipUnless(HAS_GIT, 'git not installed')
class CrossReviewHandoffTests(Repo):
    def setUp(self):
        super().setUp()
        self.write('src/a.py', 'a = 1\n')
        self.write('lib/b.py', 'b = 1\n')

    def check_h(self, **extra):
        h = {**HANDOFF, 'fingerprint': ctx.fingerprint(self.root, ['src']), **extra}
        path = self.root / '.agent-runs/r1/handoff.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        return self.cli('handoff-check', '--handoff', str(path))

    def test_cx08_cl03_contradictory_verification_and_empty_budget(self):
        for v in ({'command': 'pytest', 'status': 'pass', 'exit_code': 1},
                  {'command': 'pytest', 'status': 'pass', 'exit_code': None},
                  {'command': 'pytest', 'status': 'fail', 'exit_code': 0}):
            self.assertEqual(self.check_h(verification=[v])[0], 2, v)
        self.assertEqual(self.check_h(budget={})[0], 2)

    def test_cx09_fingerprint_must_cover_approved_scope(self):
        code, out = self.check_h(scope={'approved_paths': ['src', 'lib'], 'non_goals': []})
        self.assertEqual(code, 2)
        self.assertIn("['lib']", out['error'])
        code, out = self.check_h(scope={'approved_paths': ['src/a.py'], 'non_goals': []})
        self.assertEqual((code, out['reasons']), (1, ['identity_unverified']))  # valid; fixture has no git

    def test_r3_cx09_glob_scope_needs_identical_pattern(self):
        h = {**HANDOFF, 'fingerprint': ctx.fingerprint(self.root, ['src?']),
             'scope': {'approved_paths': ['src*'], 'non_goals': []}}
        path = self.root / '.agent-runs/r1/handoff.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[0], 2)

    def test_r3_cl02_gate_must_cover_scope(self):
        log = self.write('.agent-runs/r1/t.log', 'ok exit 0\n')
        item = {'command': 'pytest', 'status': 'pass', 'exit_code': 0, 'evidence': '.agent-runs/r1/t.log',
                'evidence_sha256': ctx.hash_file(log), 'gate_fingerprint': ctx.fingerprint(self.root, ['lib'])}
        out = self.check_h(verification=[item])[1]
        self.assertEqual(out['claims'][0]['claim'], 'unsupported')
        self.assertIn('does not cover', out['claims'][0]['detail'])

    def test_r4_cx02_gate_with_recorded_rejections_unsupported(self):
        log = self.write('.agent-runs/r1/t.log', 'ok exit 0\n')
        gate = ctx.fingerprint(self.root, ['src'])
        gate['rejected'] = [{'path': 'src/linkdir', 'reason': 'symlink not followed'}]
        gate['fingerprint_id'] = ctx.digest(ctx.canonical({k: v for k, v in gate.items() if k != 'fingerprint_id'}))
        item = {'command': 'pytest', 'status': 'pass', 'exit_code': 0, 'evidence': '.agent-runs/r1/t.log',
                'evidence_sha256': ctx.hash_file(log), 'gate_fingerprint': gate}
        claim = self.check_h(verification=[item])[1]['claims'][0]
        self.assertEqual(claim['claim'], 'unsupported')
        self.assertIn('rejected', claim['detail'])

    def test_cl02_gate_without_paths_unsupported(self):
        log = self.write('.agent-runs/r1/t.log', 'ok exit 0\n')
        item = {'command': 'pytest', 'status': 'pass', 'exit_code': 0, 'evidence': '.agent-runs/r1/t.log',
                'evidence_sha256': ctx.hash_file(log), 'gate_fingerprint': ctx.fingerprint(self.root, [])}
        out = self.check_h(verification=[item])[1]
        self.assertEqual(out['claims'][0]['claim'], 'unsupported')


class KitConsistencyTests(unittest.TestCase):
    """Runs inside the kit payload and in installed projects."""
    root = Path(__file__).resolve().parents[2]

    def frontmatter(self, path):
        lines = path.read_text(encoding='utf-8').splitlines()
        end = lines.index('---', 1)
        return dict(line.split(': ', 1) for line in lines[1:end])

    def test_canonical_skills_have_claude_adapters(self):
        canonical = {p.parent.name for p in (self.root / '.agents/skills').glob('*/SKILL.md')}
        self.assertTrue(SKILLS <= canonical, SKILLS - canonical)
        for name in SKILLS:
            meta = self.frontmatter(self.root / '.agents/skills' / name / 'SKILL.md')
            shim = self.root / '.claude/skills' / name / 'SKILL.md'
            self.assertEqual(self.frontmatter(shim), meta, name)
            self.assertEqual(meta['name'], name)
            self.assertIn(f'.agents/skills/{name}/SKILL.md', shim.read_text(encoding='utf-8'))


class FinalRecheckTests(Repo):
    """H-01: user-owned policy edits must invalidate dependents; H-02: scope must be fingerprintable."""
    CTX = CrossReviewRegressionTests.CTX
    manifest = CrossReviewRegressionTests.manifest

    def setUp(self):
        super().setUp()
        self.write('AGENTS.md')
        self.write('package.json', '{}\n')
        self.write('src/billing/charge.js', 'charge once\n')
        self.write('tests/charge.test.js', 'test\n')
        self.write('docs/SRS.md', 'INV-1 charge once\n')
        self.assertEqual(self.cli('init')[0], 0)
        self.assertEqual(self.generate()[0], 0)

    def test_h01_project_md_policy_edit_marks_dependents_stale(self):
        self.write('.agents/PROJECT.md', 'High-risk domains: billing must charge exactly once per order\n')
        out = self.cli('check')[1]
        for name in ('risk-map.md', 'business-invariants.md', 'architecture.md'):
            self.assertIn('sources_changed', out['artifacts'][self.CTX + name]['reasons'], name)
        self.assertFalse(out['fresh'])
        # Attesting the policy edit alone must not refresh artifacts generated from the old policy.
        self.assertEqual(self.cli('stamp', '--artifact', '.agents/PROJECT.md')[0], 0)
        self.assertIn(self.CTX + 'risk-map.md', self.cli('check')[1]['stale_artifacts'])
        self.assertEqual(self.generate()[0], 0)
        self.assertEqual(self.cli('check')[0], 0)

    def test_h01_full_sync_settles_project_md_before_capturing_dependents(self):
        self.write('src/billing/charge.js', 'charge once, v2\n')
        self.write('.agents/PROJECT.md', 'filled: commands, stack\n')
        self.assertEqual(self.cli('stamp', '--artifact', '.agents/PROJECT.md')[0], 0)
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        self.assertEqual(self.cli('capture', '--all', '--out', str(cap))[0], 0)
        for name, a in self.manifest()['artifacts'].items():
            if a['owner'] == 'generated':
                self.write(name, f'# {name} regenerated\n')
        self.assertEqual(self.cli('stamp', '--all', '--capture', str(cap))[0], 0)
        self.assertEqual(self.cli('check')[0], 0)

    def test_h01_project_md_commands_edit_marks_literal_input_artifacts_stale(self):
        self.write('.agents/PROJECT.md', 'Commands: full test `npm test -- --ci`\n')
        stale = self.cli('check')[1]['stale_artifacts']
        for name in ('verification.md', 'conventions.md', 'spec-index.md'):
            self.assertIn(self.CTX + name, stale)

    def test_cx_r6_03_user_owned_context_policy_feeds_dependents(self):
        conv, ver = self.CTX + 'conventions.md', self.CTX + 'verification.md'

        def own(m):
            m['artifacts'][conv]['owner'] = 'user'
            m['artifacts'][ver]['inputs'].append(conv)  # explicit input naming the user-owned policy
        self.manifest(own)
        self.assertEqual(self.cli('validate')[0], 0)
        self.assertEqual(self.generate()[0], 0)
        self.assertEqual(self.cli('check')[0], 0)
        self.write(conv, 'two reviewers required\n')
        out = self.cli('check')[1]
        for name in (self.CTX + 'risk-map.md', ver):  # whole-repo input and explicit input
            self.assertIn('sources_changed', out['artifacts'][name]['reasons'], name)
        self.assertNotIn('sources_changed', out['artifacts'][conv]['reasons'])  # never its own source
        self.assertEqual(self.cli('stamp', '--artifact', conv)[0], 0)
        self.assertIn(self.CTX + 'risk-map.md', self.cli('check')[1]['stale_artifacts'])
        self.assertEqual(self.generate()[0], 0)
        self.assertEqual(self.cli('check')[0], 0)

    def test_cx_r7_01_user_owned_context_file_uses_same_inventory_for_uncovered(self):
        extra = self.CTX + 'AGENTS.md'
        self.write(extra, 'preserved user instructions\n')
        self.manifest(lambda m: m['artifacts'].__setitem__(extra, {'owner': 'user', 'inputs': ['AGENTS.md'],
                                                                   'fingerprint': None}))
        self.assertEqual(self.regen('--all', stamp_args=['--accept-uncovered'])[0], 0)
        code, out = self.cli('check')
        self.assertEqual(code, 0, out['artifacts'])

    def test_h01_project_md_with_whole_repo_input_is_not_its_own_source(self):
        name = '.agents/PROJECT.md'
        self.manifest(lambda m: m['artifacts'][name].__setitem__('inputs', ['.']))
        self.write(name, 'owner edit\n')
        self.assertEqual(self.cli('stamp', '--artifact', name, '--accept-uncovered')[0], 0)
        self.assertNotIn('sources_changed', self.cli('check')[1]['artifacts'][name]['reasons'])

    def test_h01_unstamped_project_md_edit_during_generation_rejected(self):
        cap = Path(tempfile.mkdtemp()) / 'cap.json'
        name = self.CTX + 'risk-map.md'
        self.assertEqual(self.cli('capture', '--artifact', name, '--out', str(cap))[0], 0)
        self.write(name, '# risk map from the old policy\n')
        self.write('.agents/PROJECT.md', 'new policy written after the agent read the old one\n')
        self.assertEqual(self.cli('stamp', '--artifact', name, '--capture', str(cap))[0], 2)

    def test_h02_excluded_scope_entries_rejected(self):
        self.write('dist/bundle.js', 'built\n')
        self.write('config/credentials/settings.json', '{}\n')
        scopes = [['dist/bundle.js'], ['src', '.env'], ['.agents/context/risk-map.md'], ['build/**'],
                  ['config/credentials/settings.json']]  # CX-R6-02: the scan prunes the credentials directory
        if os.path.normcase('A') == 'a':
            scopes.append(['.agents/Context/risk-map.md'])  # CX-R6-02: case alias of the context directory
        for scope in scopes:
            h = {**HANDOFF, 'scope': {'approved_paths': scope, 'non_goals': []},
                 'fingerprint': ctx.fingerprint(self.root, ['.'])}
            path = self.root / '.agent-runs/r1/handoff.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(h), encoding='utf-8')
            code, out = self.cli('handoff-check', '--handoff', str(path))
            self.assertEqual(code, 2, (scope, out))
            self.assertIn('not fingerprinted', out['error'])


if __name__ == '__main__':
    unittest.main()

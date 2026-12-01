import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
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

    def generate(self):
        """Simulate context-sync writing every artifact, then stamp."""
        m = json.loads((self.root / ctx.MANIFEST).read_text(encoding='utf-8'))
        for name in m['artifacts']:
            self.write(name, f'# {name}\nVERIFIED: example\n')
        return self.cli('stamp', '--all')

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
        self.assertEqual(found['mode_signal']['value'], 'hybrid')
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
        self.assertEqual(out['affected'], {'.agents/context/codebase-map.md': ['package-lock.json'],
                                           '.agents/context/verification.md': ['package-lock.json']})
        self.assertEqual(out['excluded'][0]['path'], '.env')
        self.write('package-lock.json', '{"v":2}\n')
        both = ['--artifact', '.agents/context/verification.md', '--artifact', '.agents/context/codebase-map.md']
        # Stamping is refused when sources changed but the artifact was not regenerated.
        self.assertEqual(self.cli('stamp', *both)[0], 2)
        self.write('.agents/context/verification.md', 'refreshed\n')
        self.assertEqual(self.cli('stamp', *both)[0], 2)  # codebase-map still unchanged
        self.assertEqual(self.cli('stamp', *both, '--confirm-unchanged')[0], 0)
        self.assertEqual(self.cli('check')[1]['stale_artifacts'], [])

    def test_artifact_edits_and_user_ownership(self):
        self.write('.agents/context/risk-map.md', 'hand edited\n')
        self.write('.agents/PROJECT.md', 'user policy edit\n')
        code, chk = self.cli('check')
        self.assertEqual(chk['stale_artifacts'], ['.agents/context/codebase-map.md', '.agents/context/risk-map.md'])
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
                    {'owner': 'generated', 'inputs': [], 'fingerprint': {'artifact': '0' * 64, 'sources': {}}},
                    {'owner': 'generated', 'inputs': ['src'],
                     'fingerprint': {'artifact': '0' * 64, 'sources': {'lib/x.py': '0' * 64}}}):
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
        m = json.loads((self.root / 'context.json').read_text(encoding='utf-8'))
        for name in m['artifacts']:
            self.write(name)
        self.assertEqual(self.cli('stamp', '--all', '--manifest', 'context.json')[0], 0)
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
        self.assertEqual(self.cli('stamp', '--all', '--manifest', 'm.json')[0], 0)
        self.assertEqual(self.cli('fingerprint', '--paths', 'app/[id]/page.tsx')[1]['files'].keys() >= {'app/[id]/page.tsx'}, True)
        code, out = self.cli('affected', '--manifest', 'm.json', '--paths', 'app/[id]/page.tsx')
        self.assertEqual((code, out['affected']), (0, {'ctx.md': ['app/[id]/page.tsx']}))
        self.assertEqual(self.cli('check', '--manifest', 'm.json')[0], 0)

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
        self.assertEqual(self.cli('stamp', '--all', '--manifest', 'm.json')[0], 0)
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
        for name in json.loads((self.root / 'Context.json').read_text(encoding='utf-8'))['artifacts']:
            self.write(name)
        self.assertEqual(self.cli('stamp', '--all', '--manifest', 'Context.json')[0], 0)
        self.assertEqual(self.cli('check', '--manifest', 'context.json')[0], 0)

    def test_failed_git_status_is_not_clean(self):
        with mock.patch.object(ctx, 'git', lambda root, *a: None if a[0] == 'status' else ('/x' if a[0] == 'rev-parse' else None)):
            self.assertRaises(ctx.Invalid, ctx.repository, self.root)

    def test_handoff_without_git_identity_is_not_current(self):
        self.write('src/a.py')
        with mock.patch.object(ctx, 'git', lambda *a: None):
            h = {'version': 1, 'run_id': 'r', 'task': 't', 'next_action': 'n', 'fingerprint': ctx.fingerprint(self.root, ['src'])}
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
        h = {'version': 1, 'run_id': 'r1', 'task': 'EP-01/T02', 'fingerprint': ctx.fingerprint(self.root, ['src']),
             'requirements': ['FR-1'],
             'tasks': {'completed': ['T01'], 'pending': ['T02'], 'blocked': []},
             'verification': [{'command': 'pytest', 'status': 'pass', 'evidence': '.agent-runs/r1/pytest.log'}],
             'findings': [], 'assumptions': [], 'decisions': [], 'budget': {'retries_left': 1},
             'next_action': 'implement T02', **extra}
        path = self.root / '.agent-runs/r1/handoff.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(h), encoding='utf-8')
        return path

    def test_handoff_current_then_stale(self):
        path = self.handoff()
        code, out = self.cli('handoff-check', '--handoff', str(path))
        self.assertEqual((code, out['current'], out['recorded_pass_claims']), (0, True, 1))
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
        path = self.handoff(verification=[{'command': 'pytest', 'status': 'pass', 'evidence': '.agent-runs/r1/pytest.log',
                                           'evidence_sha256': ctx.hash_file(log)}])
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[0], 0)
        log.write_text('', encoding='utf-8')
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[1]['reasons'], ['evidence_changed'])
        log.unlink()
        self.assertEqual(self.cli('handoff-check', '--handoff', str(path))[1]['reasons'], ['evidence_missing'])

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


if __name__ == '__main__':
    unittest.main()

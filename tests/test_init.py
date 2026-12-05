"""FR-002 and FR-003 (adoption): lardva init."""
import shutil
import subprocess
import unittest

from lardva_helpers import Base, KIT, V1, V2, engine, history_of, th

PAYLOAD = KIT / 'payload'


class InitRealPayloadTests(Base):
    def test_fresh_init_new_directory(self):  # AC-002a
        target = self.tmp / 'new' / 'proj'
        out = self.lardva('init', root=target)
        self.assertEqual(out['exit_code'], 0, out)
        for p in PAYLOAD.rglob('*'):
            if p.is_file():
                rel = p.relative_to(PAYLOAD).as_posix()
                self.assertEqual((target / rel).read_bytes(), p.read_bytes(), rel)
        rec = engine.parse_record((target / '.agents/lardva.json').read_bytes(), self.ctx(V1), False)
        self.assertEqual(rec['files']['.agents/PROJECT.md'], {'category': 'user-config'})
        self.assertEqual(sum(e['category'] == 'managed' for e in rec['files'].values()), 68)
        self.assertIn('/.agent-runs/', (target / '.gitignore').read_text().splitlines())
        self.assertTrue((target / '.claude').is_dir() and (target / '.codex').is_dir())
        st = self.lardva('status', root=target)
        self.assertEqual(st['exit_code'], 0)
        self.assertTrue(st['result']['confirmed'])

    def test_conflict_writes_nothing(self):  # AC-002b, AC-002f
        self.write('AGENTS.md', b'my own instructions\n')
        out = self.lardva('init')
        self.assertEqual((out['exit_code'], out['error']['code']), (1, 'conflicts'))
        self.assertIn({'path': 'AGENTS.md', 'action': 'conflict', 'reason': 'foreign content; use --keep or move the file'},
                      out['result']['actions'])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['AGENTS.md'])

    def test_gitignore_not_regular_file_conflicts(self):
        (self.root / '.gitignore').mkdir()
        out = self.lardva('init')
        self.assertEqual(out['exit_code'], 1)
        self.assertFalse((self.root / '.agents').exists())

    def test_keep_root_instructions(self):  # AC-002f
        self.write('CLAUDE.md', b'mine\n')
        out = self.lardva('init', '--keep', 'CLAUDE.md')
        self.assertEqual(out['exit_code'], 0, out)
        self.assertEqual(self.read('CLAUDE.md'), b'mine\n')
        self.assertEqual(self.record()['files']['CLAUDE.md'], {'category': 'external'})
        doc = self.lardva('doctor')
        pointer = [c for c in doc['result']['checks'] if c['id'] == 'pointer-CLAUDE.md']
        self.assertEqual(pointer[0]['status'], 'warning')
        self.assertIn('Lardva will not edit this file', pointer[0]['detail'])

    def test_dry_run_equals_apply_and_writes_nothing(self):  # AC-002c
        dry = self.lardva('init', '--dry-run')
        self.assertEqual(list(self.root.iterdir()), [])
        real = self.lardva('init')
        self.assertEqual(dry['result']['actions'], real['result']['actions'])
        self.assertEqual(dry['exit_code'], real['exit_code'])

    def test_reinit_is_noop_and_repairs_gitignore_only(self):  # AC-002d
        self.assertEqual(self.lardva('init')['exit_code'], 0)
        (self.root / '.agents/POLICY.md').unlink()
        (self.root / '.gitignore').write_text('node_modules/\n')
        before = self.tree()
        out = self.lardva('init')
        self.assertEqual(out['exit_code'], 0)
        self.assertFalse((self.root / '.agents/POLICY.md').exists())
        self.assertEqual((self.root / '.gitignore').read_text().splitlines(), ['node_modules/', '/.agent-runs/'])
        after = self.tree()
        after.pop('.gitignore'), before.pop('.gitignore')
        self.assertEqual(before, after)
        self.assertEqual(self.lardva('init', '--adopt')['error']['code'], 'usage')

    def test_existing_profile_is_kept(self):
        self.write('.agents/PROJECT.md', b'my project\n')
        self.assertEqual(self.lardva('init')['exit_code'], 0)
        self.assertEqual(self.read('.agents/PROJECT.md'), b'my project\n')


class AdoptTests(Base):
    """FR-003 with legacy installs built from git blobs (TEST-STRATEGY §5)."""

    def legacy(self, rev):
        if not shutil.which('git'):
            self.skipTest('git unavailable')
        names = subprocess.run(['git', 'ls-tree', '-r', '--name-only', rev, '--', 'payload'], cwd=KIT,
                               capture_output=True, text=True)
        if names.returncode:
            self.skipTest(f'revision {rev} unavailable (shallow clone?)')
        for n in names.stdout.splitlines():
            data = subprocess.run(['git', 'show', f'{rev}:{n}'], cwd=KIT, capture_output=True, check=True).stdout
            self.write(n[len('payload/'):], data)

    def check_adopt(self, rev):
        self.legacy(rev)
        before = self.tree()
        out = self.lardva('init')
        self.assertEqual((out['exit_code'], out['error']['code']), (1, 'conflicts'))
        self.assertTrue(any('--adopt' in a['reason'] for a in out['result']['actions']))
        self.assertEqual(self.tree(), before)
        dry = self.lardva('init', '--adopt', '--dry-run')
        adopted = sorted(a['path'] for a in dry['result']['actions'] if a['action'] == 'adopt')
        self.assertTrue(adopted)
        out = self.lardva('init', '--adopt')
        self.assertEqual(out['exit_code'], 0, out)
        for p, h in before.items():
            self.assertEqual(self.tree()[p], h, f'{p} rewritten')
        files = self.record()['files']
        self.assertEqual(files['.agents/PROJECT.md'], {'category': 'user-config'})
        for p in adopted:
            self.assertEqual(files[p]['sha256'], th(self.read(p)))
        up = self.lardva('update')
        self.assertEqual(up['exit_code'], 0, up)
        fresh_root = self.tmp / 'fresh'
        self.assertEqual(self.lardva('init', root=fresh_root)['exit_code'], 0)
        fresh = engine.parse_record((fresh_root / '.agents/lardva.json').read_bytes(), self.ctx(V1), False)['files']
        managed = {p: e for p, e in self.record()['files'].items() if e['category'] == 'managed'}
        self.assertEqual(managed, {p: e for p, e in fresh.items() if e['category'] == 'managed'})

    def test_adopt_v1_0(self):
        self.check_adopt('d95d8c8')

    def test_adopt_ec78356(self):
        self.check_adopt('ec78356')

    def test_adopt_pr4_merge(self):
        self.check_adopt('df18a71')

    def test_edited_legacy_file_conflicts_until_keep(self):
        self.legacy('df18a71')
        self.write('.agents/POLICY.md', b'custom policy\n')
        out = self.lardva('init', '--adopt')
        self.assertEqual(out['exit_code'], 1)
        self.assertEqual(self.lardva('init', '--adopt', '--keep', '.agents/POLICY.md')['exit_code'], 0)
        self.assertEqual(self.read('.agents/POLICY.md'), b'custom policy\n')

    def test_history_only_path_adopted_then_deleted_by_update(self):
        hist = history_of({**V1, '.agents/old.md': b'old\n'}, V1)
        self.write('.agents/old.md', b'old\n')
        self.assertEqual(self.run_cmd(self.ctx(V1, hist), 'init', adopt=True)[0], 0)
        self.assertEqual(self.record()['files']['.agents/old.md']['category'], 'managed')
        self.assertEqual(self.run_cmd(self.ctx(V1, hist, version='1.0.1'), 'update')[0], 0)
        self.assertIsNone(self.read('.agents/old.md'))


if __name__ == '__main__':
    unittest.main()
